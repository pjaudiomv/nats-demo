"""Plan: diff ExpectedState (YAML) against ActualState (cluster + nsc)."""

from dataclasses import dataclass

from .comparable import Tenant, User
from .kube import ManagedSecret
from .state import ActualState, ExpectedState


@dataclass
class TenantUpdate:
    old: Tenant
    new: Tenant


@dataclass
class UserUpdate:
    old: User
    new: User


class TenantsPlan:
    def __init__(self, expected: ExpectedState, actual: ActualState):
        actual_by_name = {t.name: t for t in actual.tenants}
        expected_by_name = {t.name: t for t in expected.tenants}

        self.to_create: list[Tenant] = []
        self.to_update: list[TenantUpdate] = []
        self.to_remove: list[Tenant] = []

        for et in expected.tenants:
            at = actual_by_name.get(et.name)
            if at is None:
                self.to_create.append(et)
            elif et.get_changed_fields(at):
                self.to_update.append(TenantUpdate(old=at, new=et))

        for at in actual.tenants:
            if at.name not in expected_by_name:
                self.to_remove.append(at)

        self.to_create.sort(key=lambda t: t.name)
        self.to_update.sort(key=lambda u: u.new.name)
        self.to_remove.sort(key=lambda t: t.name)

    @property
    def has_changes(self) -> bool:
        return bool(self.to_create or self.to_update or self.to_remove)

    def print(self) -> None:
        if self.to_create:
            print("  tenants to create:")
            for t in self.to_create:
                print(f"    {t.name}  (namespace={t.namespace}, conns={t.limits.connections}, subs={t.limits.subscriptions}, payload={t.limits.payload_bytes}, data={t.limits.data_bytes})")
            print()
        if self.to_update:
            print("  tenants to update:")
            for u in self.to_update:
                print(f"    {u.new.name}")
                for f in u.old.get_changed_fields(u.new):
                    print(f"      {f}: {getattr(u.old, f)} -> {getattr(u.new, f)}")
            print()
        if self.to_remove:
            print("  tenants to remove:")
            for t in self.to_remove:
                print(f"    {t.name}")
            print()


class UsersPlan:
    def __init__(self, expected: ExpectedState, actual: ActualState):
        expected_by_key = {(u.tenant, u.name): u for u in expected.users}
        actual_by_key = {(u.tenant, u.name): u for u in actual.users}

        expected_tenants = {t.name for t in expected.tenants}
        actual_tenants = {t.name for t in actual.tenants}
        # Only diff users within tenants present in BOTH states. Tenants that
        # are being created/removed get their users handled implicitly.
        common_tenants = expected_tenants & actual_tenants

        self.to_create: list[User] = []
        self.to_update: list[UserUpdate] = []
        self.to_remove: list[User] = []

        for (tenant, name), eu in expected_by_key.items():
            if tenant not in expected_tenants:
                continue
            au = actual_by_key.get((tenant, name))
            if au is None:
                self.to_create.append(eu)
            elif tenant in common_tenants and au.permissions != eu.permissions:
                self.to_update.append(UserUpdate(old=au, new=eu))

        for (tenant, name), au in actual_by_key.items():
            if tenant in common_tenants and (tenant, name) not in expected_by_key:
                self.to_remove.append(au)

        self.to_create.sort(key=lambda u: (u.tenant, u.name))
        self.to_update.sort(key=lambda x: (x.new.tenant, x.new.name))
        self.to_remove.sort(key=lambda u: (u.tenant, u.name))

    @property
    def has_changes(self) -> bool:
        return bool(self.to_create or self.to_update or self.to_remove)

    def print(self) -> None:
        def fmt_perms(p) -> str:
            parts = []
            if p.allow_pub: parts.append(f"pub.allow={list(p.allow_pub)}")
            if p.deny_pub:  parts.append(f"pub.deny={list(p.deny_pub)}")
            if p.allow_sub: parts.append(f"sub.allow={list(p.allow_sub)}")
            if p.deny_sub:  parts.append(f"sub.deny={list(p.deny_sub)}")
            return ", ".join(parts) if parts else "(no restrictions)"

        if self.to_create:
            print("  users to create:")
            for u in self.to_create:
                print(f"    {u.tenant}/{u.name}  {fmt_perms(u.permissions)}")
            print()
        if self.to_update:
            print("  users to update:")
            for x in self.to_update:
                print(f"    {x.new.tenant}/{x.new.name}")
                print(f"      old: {fmt_perms(x.old.permissions)}")
                print(f"      new: {fmt_perms(x.new.permissions)}")
            print()
        if self.to_remove:
            print("  users to remove:")
            for u in self.to_remove:
                print(f"    {u.tenant}/{u.name}")
            print()


class SecretsPlan:
    """Orphan-Secret detection: managed Secrets in the cluster that don't
    correspond to any expected (tenant,user) pair. Created Secrets are
    written by onboard.sh / issue-user.sh during the tenant/user create
    flow; this plan only handles cleanup of stale Secrets that linger
    after a tenant/user is removed from the manifest set."""

    def __init__(self, expected: ExpectedState, actual: ActualState):
        expected_pairs = {(u.tenant, u.name) for u in expected.users}
        self.to_remove: list[ManagedSecret] = [
            s for s in actual.secrets if (s.tenant, s.user) not in expected_pairs
        ]
        self.to_remove.sort(key=lambda s: (s.tenant, s.user))

    @property
    def has_changes(self) -> bool:
        return bool(self.to_remove)

    def print(self) -> None:
        if self.to_remove:
            print("  k8s Secrets to delete:")
            for s in self.to_remove:
                print(f"    {s.namespace}/{s.name}  (tenant={s.tenant}, user={s.user})")
            print()


class Plan:
    def __init__(self, expected: ExpectedState, actual: ActualState):
        self.tenants = TenantsPlan(expected, actual)
        self.users = UsersPlan(expected, actual)
        self.secrets = SecretsPlan(expected, actual)

    @property
    def has_changes(self) -> bool:
        return self.tenants.has_changes or self.users.has_changes or self.secrets.has_changes

    def print(self) -> None:
        if not self.has_changes:
            print("No changes.")
            return
        print("Plan:")
        self.tenants.print()
        self.users.print()
        self.secrets.print()
