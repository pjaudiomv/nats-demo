"""Plan diff logic. Stubs ActualState so tests don't need docker/nsc/kubectl."""

from dataclasses import dataclass

from natsync.comparable import Limits, Permissions, Tenant, User
from natsync.kube import ManagedSecret
from natsync.plan import Plan


@dataclass
class _FakeExpected:
    tenants: list[Tenant]

    @property
    def users(self) -> list[User]:
        return [u for t in self.tenants for u in t.users]


@dataclass
class _FakeActual:
    tenants: list[Tenant]
    secrets: list[ManagedSecret]

    @property
    def users(self) -> list[User]:
        return [u for t in self.tenants for u in t.users]


def _t(name, namespace="nats-platform", limits=None, users=None):
    return Tenant(
        name=name,
        namespace=namespace,
        limits=limits or Limits(),
        users=users or [User(tenant=name, name="app")],
    )


def _ms(tenant, user, ns="nats-platform"):
    return ManagedSecret(name=f"nats-user-{tenant}-{user}", namespace=ns, tenant=tenant, user=user)


def test_plan_no_changes():
    t = _t("team-alpha")
    expected = _FakeExpected(tenants=[t])
    actual = _FakeActual(tenants=[t], secrets=[_ms("team-alpha", "app")])
    plan = Plan(expected, actual)
    assert not plan.has_changes


def test_plan_create_tenant():
    expected = _FakeExpected(tenants=[_t("team-alpha")])
    actual = _FakeActual(tenants=[], secrets=[])
    plan = Plan(expected, actual)
    assert [t.name for t in plan.tenants.to_create] == ["team-alpha"]
    assert not plan.tenants.to_update
    assert not plan.tenants.to_remove


def test_plan_remove_tenant():
    expected = _FakeExpected(tenants=[])
    actual = _FakeActual(tenants=[_t("team-alpha")], secrets=[_ms("team-alpha", "app")])
    plan = Plan(expected, actual)
    assert [t.name for t in plan.tenants.to_remove] == ["team-alpha"]
    # Orphan Secrets get cleaned by SecretsPlan.
    assert [(s.tenant, s.user) for s in plan.secrets.to_remove] == [("team-alpha", "app")]


def test_plan_update_tenant_limits():
    expected = _FakeExpected(tenants=[_t("team-alpha", limits=Limits(connections=500))])
    actual = _FakeActual(tenants=[_t("team-alpha")], secrets=[_ms("team-alpha", "app")])
    plan = Plan(expected, actual)
    assert len(plan.tenants.to_update) == 1
    upd = plan.tenants.to_update[0]
    assert upd.new.limits.connections == 500
    assert upd.old.limits.connections == 100


def test_plan_create_user_in_existing_tenant():
    expected_users = [User(tenant="team-alpha", name="app"), User(tenant="team-alpha", name="orders-svc")]
    actual_users = [User(tenant="team-alpha", name="app")]
    expected = _FakeExpected(tenants=[_t("team-alpha", users=expected_users)])
    actual = _FakeActual(tenants=[_t("team-alpha", users=actual_users)], secrets=[_ms("team-alpha", "app")])
    plan = Plan(expected, actual)
    assert [u.name for u in plan.users.to_create] == ["orders-svc"]


def test_plan_remove_user_in_existing_tenant():
    expected_users = [User(tenant="team-alpha", name="app")]
    actual_users = [User(tenant="team-alpha", name="app"), User(tenant="team-alpha", name="orders-svc")]
    expected = _FakeExpected(tenants=[_t("team-alpha", users=expected_users)])
    actual = _FakeActual(
        tenants=[_t("team-alpha", users=actual_users)],
        secrets=[_ms("team-alpha", "app"), _ms("team-alpha", "orders-svc")],
    )
    plan = Plan(expected, actual)
    assert [u.name for u in plan.users.to_remove] == ["orders-svc"]
    assert ("team-alpha", "orders-svc") in {(s.tenant, s.user) for s in plan.secrets.to_remove}


def test_plan_update_user_permissions():
    e_user = User(tenant="t", name="u", permissions=Permissions(allow_pub=("orders.>",)))
    a_user = User(tenant="t", name="u", permissions=Permissions(allow_pub=("legacy.>",)))
    expected = _FakeExpected(tenants=[_t("t", users=[e_user])])
    actual = _FakeActual(tenants=[_t("t", users=[a_user])], secrets=[_ms("t", "u")])
    plan = Plan(expected, actual)
    assert len(plan.users.to_update) == 1
    upd = plan.users.to_update[0]
    assert upd.old.permissions.allow_pub == ("legacy.>",)
    assert upd.new.permissions.allow_pub == ("orders.>",)


def test_plan_users_in_removed_tenant_handled_via_tenant_removal():
    """When a tenant is being removed, its users don't show up on the
    UsersPlan; they're implicit in the tenant deletion."""
    expected = _FakeExpected(tenants=[])
    actual = _FakeActual(
        tenants=[_t("team-alpha", users=[User(tenant="team-alpha", name="app"), User(tenant="team-alpha", name="orders-svc")])],
        secrets=[_ms("team-alpha", "app"), _ms("team-alpha", "orders-svc")],
    )
    plan = Plan(expected, actual)
    assert plan.tenants.to_remove and not plan.users.to_create and not plan.users.to_update
    assert not plan.users.to_remove   # users belong to a removed tenant; handled implicitly
