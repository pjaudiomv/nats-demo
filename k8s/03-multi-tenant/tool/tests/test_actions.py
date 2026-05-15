"""Action-layer tests using fake Nsc + Kube collaborators.

Each fake records the calls it received so we can assert the right
primitives ran in the right order without touching docker/kubectl.
"""

from dataclasses import dataclass, field

import pytest

from natsync import actions
from natsync.comparable import Limits, Permissions, Tenant, User
from natsync.kube import LABEL_MANAGED, LABEL_TENANT, LABEL_USER, ManagedSecret


@dataclass
class FakeNsc:
    accounts: dict[str, dict] = field(default_factory=dict)
    users: dict[tuple[str, str], dict] = field(default_factory=dict)
    calls: list[tuple[str, tuple, dict]] = field(default_factory=list)

    def _record(self, _call, *args, **kwargs):
        self.calls.append((_call, args, kwargs))

    def account_exists(self, name):
        self._record("account_exists", name)
        return name in self.accounts

    def describe_account(self, name):
        self._record("describe_account", name)
        return self.accounts.get(name)

    def account_has_signing_key(self, name):
        self._record("account_has_signing_key", name)
        return bool(((self.accounts.get(name) or {}).get("nats") or {}).get("signing_keys"))

    def add_account(self, name):
        self._record("add_account", name)
        self.accounts[name] = {"sub": f"A{name.upper()}KEY", "nats": {"signing_keys": []}}

    def add_account_signing_key(self, name):
        self._record("add_account_signing_key", name)
        self.accounts[name]["nats"]["signing_keys"] = [f"A{name.upper()}SK"]

    def edit_account_limits(self, name, *, conns, subs, payload, data):
        self._record("edit_account_limits", name, conns=conns, subs=subs, payload=payload, data=data)

    def push_account(self, name):
        self._record("push_account", name)

    def delete_account(self, name):
        self._record("delete_account", name)
        self.accounts.pop(name, None)

    def user_exists(self, account, name):
        self._record("user_exists", account, name)
        return (account, name) in self.users

    def describe_user(self, account, name):
        self._record("describe_user", account, name)
        return self.users.get((account, name))

    def add_user(self, account, name, perms):
        self._record("add_user", account, name, perms)
        self.users[(account, name)] = {"sub": f"U{name.upper()}KEY", "nats": {}}

    def edit_user_permissions(self, account, name, perms):
        self._record("edit_user_permissions", account, name, perms)

    def generate_creds(self, account, name):
        self._record("generate_creds", account, name)
        return f"-----BEGIN NATS USER JWT-----\n{account}/{name}\n-----END NATS USER JWT-----\n"

    def revoke_user(self, account, name):
        self._record("revoke_user", account, name)


@dataclass
class FakeKube:
    secrets: dict[tuple[str, str], dict] = field(default_factory=dict)  # (ns, name) -> body
    namespaces: set[str] = field(default_factory=set)
    calls: list[tuple[str, tuple, dict]] = field(default_factory=list)

    def _record(self, _call, *args, **kwargs):
        self.calls.append((_call, args, kwargs))

    def ensure_namespace(self, name):
        self._record("ensure_namespace", name)
        self.namespaces.add(name)

    def namespace_exists(self, name):
        return name in self.namespaces

    def apply_secret(self, *, namespace, name, string_data, labels=None):
        self._record("apply_secret", namespace=namespace, name=name, string_data=string_data, labels=labels)
        self.secrets[(namespace, name)] = {"data": dict(string_data), "labels": dict(labels or {})}

    def delete_secret(self, namespace, name):
        self._record("delete_secret", namespace, name)
        self.secrets.pop((namespace, name), None)

    def list_managed_secrets(self):
        out = []
        for (ns, sname), body in self.secrets.items():
            labels = body.get("labels") or {}
            if labels.get(LABEL_MANAGED) != "true":
                continue
            out.append(ManagedSecret(
                name=sname, namespace=ns,
                tenant=labels.get(LABEL_TENANT, ""),
                user=labels.get(LABEL_USER, ""),
            ))
        return out

    def label_secret(self, namespace, name, labels):
        self._record("label_secret", namespace, name, labels)
        body = self.secrets.setdefault((namespace, name), {"data": {}, "labels": {}})
        for k, v in labels.items():
            if v is None:
                body["labels"].pop(k, None)
            else:
                body["labels"][k] = v


@pytest.fixture
def t_alpha():
    return Tenant(
        name="team-alpha",
        namespace="team-alpha-prod",
        limits=Limits(connections=200, subscriptions=2000, payload_bytes=1_048_576, data_bytes=104_857_600),
        users=[],
    )


def _call_names(fake):
    return [c[0] for c in fake.calls]


def test_onboard_creates_new_account(t_alpha):
    nsc, kube = FakeNsc(), FakeKube()
    account_id = actions.onboard_tenant(nsc, kube, t_alpha, create_default_user=False)

    assert account_id == "ATEAM-ALPHAKEY"
    assert "team-alpha" in nsc.accounts
    assert _call_names(nsc) == [
        "account_exists",
        "add_account",
        "account_has_signing_key",
        "add_account_signing_key",
        "edit_account_limits",
        "push_account",
        "describe_account",
    ]


def test_onboard_idempotent_for_existing_account(t_alpha):
    nsc = FakeNsc(accounts={"team-alpha": {"sub": "Aexisting", "nats": {"signing_keys": ["sk"]}}})
    kube = FakeKube()
    actions.onboard_tenant(nsc, kube, t_alpha, create_default_user=False)

    # add_account and add_account_signing_key should NOT have run.
    names = _call_names(nsc)
    assert "add_account" not in names
    assert "add_account_signing_key" not in names
    assert "edit_account_limits" in names
    assert "push_account" in names


def test_onboard_mints_default_user_and_secret(t_alpha):
    nsc, kube = FakeNsc(), FakeKube()
    actions.onboard_tenant(nsc, kube, t_alpha, create_default_user=True)

    assert ("team-alpha", "app") in nsc.users
    secret_key = ("team-alpha-prod", "nats-user-team-alpha-app")
    assert secret_key in kube.secrets
    assert kube.secrets[secret_key]["labels"] == {
        LABEL_MANAGED: "true",
        LABEL_TENANT: "team-alpha",
        LABEL_USER: "app",
    }
    assert "BEGIN NATS USER JWT" in kube.secrets[secret_key]["data"]["user.creds"]


def test_offboard_tenant_revokes_and_drops_all_secrets():
    nsc = FakeNsc(accounts={"team-alpha": {"sub": "A1"}})
    kube = FakeKube(secrets={
        ("team-alpha-prod", "nats-user-team-alpha-app"): {
            "data": {}, "labels": {LABEL_MANAGED: "true", LABEL_TENANT: "team-alpha", LABEL_USER: "app"},
        },
        ("team-alpha-prod", "nats-user-team-alpha-orders"): {
            "data": {}, "labels": {LABEL_MANAGED: "true", LABEL_TENANT: "team-alpha", LABEL_USER: "orders"},
        },
        ("team-beta-prod", "nats-user-team-beta-app"): {
            "data": {}, "labels": {LABEL_MANAGED: "true", LABEL_TENANT: "team-beta", LABEL_USER: "app"},
        },
    })
    actions.offboard_tenant(nsc, kube, "team-alpha")

    assert "team-alpha" not in nsc.accounts
    # team-alpha Secrets gone, team-beta untouched.
    remaining = set(kube.secrets.keys())
    assert remaining == {("team-beta-prod", "nats-user-team-beta-app")}


def test_issue_user_creates_new_user_with_permissions():
    nsc = FakeNsc(accounts={"team-alpha": {"sub": "A1"}})
    kube = FakeKube()
    perms = Permissions(allow_pub=("orders.>",), allow_sub=("_INBOX.>",))
    user = User(tenant="team-alpha", name="orders-svc", permissions=perms)

    actions.issue_user(nsc, kube, "team-alpha", "team-alpha-prod", user)

    assert ("team-alpha", "orders-svc") in nsc.users
    # Saw 'add_user' (not 'edit_user_permissions') because the user didn't exist.
    user_calls = [c for c in nsc.calls if c[0] in ("add_user", "edit_user_permissions")]
    assert len(user_calls) == 1
    assert user_calls[0][0] == "add_user"
    assert user_calls[0][1][2] == perms

    secret_key = ("team-alpha-prod", "nats-user-team-alpha-orders-svc")
    assert secret_key in kube.secrets


def test_issue_user_edits_permissions_when_user_exists():
    nsc = FakeNsc(
        accounts={"team-alpha": {"sub": "A1"}},
        users={("team-alpha", "orders-svc"): {"sub": "U1", "nats": {}}},
    )
    kube = FakeKube()
    new_perms = Permissions(allow_pub=("new.>",))
    user = User(tenant="team-alpha", name="orders-svc", permissions=new_perms)

    actions.issue_user(nsc, kube, "team-alpha", "team-alpha-prod", user)

    user_calls = [c for c in nsc.calls if c[0] in ("add_user", "edit_user_permissions")]
    assert len(user_calls) == 1
    assert user_calls[0][0] == "edit_user_permissions"


def test_issue_user_refuses_for_missing_account():
    nsc, kube = FakeNsc(), FakeKube()
    with pytest.raises(RuntimeError, match="does not exist"):
        actions.issue_user(nsc, kube, "ghost", "ghost-ns", User(tenant="ghost", name="x"))


def test_issue_user_no_secret_returns_creds_skips_kube():
    nsc = FakeNsc(accounts={"t": {"sub": "A1"}})
    kube = FakeKube()
    creds = actions.issue_user(nsc, kube, "t", "ns", User(tenant="t", name="u"), make_secret=False)

    assert "BEGIN NATS USER JWT" in creds
    assert kube.secrets == {}
    assert not any(c[0] == "apply_secret" for c in kube.calls)


def test_remove_user_revokes_pushes_and_deletes_secret():
    nsc = FakeNsc(
        accounts={"t": {"sub": "A1"}},
        users={("t", "u"): {"sub": "UKEY"}},
    )
    kube = FakeKube(secrets={
        ("ns", "nats-user-t-u"): {"data": {}, "labels": {LABEL_MANAGED: "true", LABEL_TENANT: "t", LABEL_USER: "u"}},
    })
    actions.remove_user(nsc, kube, "t", "ns", "u")

    names = _call_names(nsc)
    assert names == ["revoke_user", "push_account"]
    assert ("ns", "nats-user-t-u") not in kube.secrets


def test_adopt_user_labels_existing_secret():
    nsc, kube = FakeNsc(), FakeKube()
    actions.adopt_user(kube, "ns", "t", "u")

    assert kube.calls[-1] == ("label_secret", ("ns", "nats-user-t-u", {
        LABEL_MANAGED: "true",
        LABEL_TENANT: "t",
        LABEL_USER: "u",
    }), {})


def test_abandon_user_removes_labels():
    nsc, kube = FakeNsc(), FakeKube()
    actions.abandon_user(kube, "ns", "t", "u")

    assert kube.calls[-1] == ("label_secret", ("ns", "nats-user-t-u", {
        LABEL_MANAGED: None,
        LABEL_TENANT: None,
        LABEL_USER: None,
    }), {})
