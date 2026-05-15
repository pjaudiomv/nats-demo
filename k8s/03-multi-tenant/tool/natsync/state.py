"""Expected (from YAML manifests) and Actual (from nsc + kubectl) states."""

import glob
import os
from pathlib import Path

import yaml
from pydantic import ValidationError

from .comparable import Limits, Permissions, Tenant, User
from .kube import Kube, ManagedSecret
from .nsc import Nsc

PLATFORM_ACCOUNTS = {"SYS"}  # never managed by natsync


class ExpectedStateLoadError(Exception):
    def __init__(self, filename: str, errors: list[str]):
        self.filename = filename
        self.errors = errors
        super().__init__(f"Error loading {filename}: {', '.join(errors)}")


class ExpectedState:
    """Tenants the operator wants to exist, loaded from a directory of YAML."""

    def __init__(self, config_dir: str):
        self._config_dir = config_dir
        self._tenants: list[Tenant] = []
        self.load()

    def load(self) -> None:
        self._tenants = []
        seen: set[str] = set()
        files = sorted(glob.glob(os.path.join(self._config_dir, "**", "*.yaml"), recursive=True)) \
            + sorted(glob.glob(os.path.join(self._config_dir, "**", "*.yml"), recursive=True))
        for path in files:
            with open(path) as f:
                try:
                    docs = list(yaml.safe_load_all(f))
                except yaml.YAMLError as e:
                    raise ExpectedStateLoadError(path, [str(e)])
            for doc in docs:
                if not doc:
                    continue
                if doc.get("kind") != "Tenant":
                    continue
                try:
                    tenant = Tenant.from_yaml(doc)
                except (ValidationError, ValueError, KeyError, TypeError) as e:
                    msgs = (
                        [f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors()]
                        if isinstance(e, ValidationError)
                        else [str(e)]
                    )
                    raise ExpectedStateLoadError(path, msgs)
                if tenant.name in seen:
                    raise ExpectedStateLoadError(path, [f"duplicate tenant '{tenant.name}'"])
                seen.add(tenant.name)
                self._tenants.append(tenant)

    @property
    def tenants(self) -> list[Tenant]:
        return self._tenants

    @property
    def users(self) -> list[User]:
        return [u for t in self._tenants for u in t.users]


class ActualState:
    """Tenants natsync is currently managing in the cluster.

    Membership rule: a tenant/user pair is "managed" iff at least one k8s
    Secret labeled `nats-platform.io/managed=true` exists for them. The
    Secret's labels also tell us the namespace. nsc is consulted only for
    account-level details (limits) on tenants we already know are managed.
    """

    def __init__(self, nsc: Nsc, kube: Kube):
        self._nsc = nsc
        self._kube = kube
        self._tenants: list[Tenant] = []
        self._secrets: list[ManagedSecret] = []
        self.load()

    def load(self) -> None:
        self._secrets = self._kube.list_managed_secrets()

        # Group secrets by tenant; each tenant's namespace is whichever the
        # secrets agree on (we take the first; drift across namespaces would
        # be a separate concern surfaced by the plan if we modeled it).
        tenants_by_name: dict[str, dict] = {}
        for s in self._secrets:
            entry = tenants_by_name.setdefault(s.tenant, {"namespace": s.namespace, "users": []})
            if s.user not in {u.name for u in entry["users"]}:
                entry["users"].append(User(tenant=s.tenant, name=s.user, permissions=self._read_user_perms(s.tenant, s.user)))

        self._tenants = []
        for name, entry in tenants_by_name.items():
            if name in PLATFORM_ACCOUNTS:
                continue
            limits = self._read_account_limits(name)
            self._tenants.append(Tenant(
                name=name,
                namespace=entry["namespace"],
                limits=limits,
                users=entry["users"],
            ))

    def _read_account_limits(self, account: str) -> Limits:
        desc = self._nsc.describe_account(account) or {}
        nats = desc.get("nats") or {}
        L = nats.get("limits") or {}
        return Limits(
            connections=int(L.get("conn", 100)) if int(L.get("conn", 100)) >= 0 else 100,
            subscriptions=int(L.get("subs", 1000)) if int(L.get("subs", 1000)) >= 0 else 1000,
            payload_bytes=int(L.get("payload", 1_048_576)) if int(L.get("payload", 1_048_576)) >= 0 else 1_048_576,
            data_bytes=int(L.get("data", 10_485_760)) if int(L.get("data", 10_485_760)) >= 0 else 10_485_760,
        )

    def _read_user_perms(self, account: str, user: str) -> Permissions:
        desc = self._nsc.describe_user(account, user) or {}
        nats = desc.get("nats") or {}
        pub = nats.get("pub") or {}
        sub = nats.get("sub") or {}
        return Permissions(
            allow_pub=tuple(pub.get("allow", []) or []),
            deny_pub=tuple(pub.get("deny", []) or []),
            allow_sub=tuple(sub.get("allow", []) or []),
            deny_sub=tuple(sub.get("deny", []) or []),
        )

    @property
    def tenants(self) -> list[Tenant]:
        return self._tenants

    @property
    def users(self) -> list[User]:
        return [u for t in self._tenants for u in t.users]

    @property
    def secrets(self) -> list[ManagedSecret]:
        return self._secrets
