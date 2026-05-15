"""Comparable, frozen-when-keyed data types for the NATS multi-tenant plan.

ExpectedState (YAML manifests) and ActualState (nsc + kubectl) both produce
instances of these. `Tenant == Tenant` means "no drift" — fields excluded
from comparison are marked `compare=False`.
"""

import dataclasses

from pydantic.dataclasses import dataclass


@dataclass(frozen=True)
class Permissions:
    allow_pub: tuple[str, ...] = ()
    deny_pub: tuple[str, ...] = ()
    allow_sub: tuple[str, ...] = ()
    deny_sub: tuple[str, ...] = ()

    @staticmethod
    def from_yaml(d: dict | None) -> "Permissions":
        d = d or {}
        pub = d.get("publish") or {}
        sub = d.get("subscribe") or {}
        return Permissions(
            allow_pub=tuple(pub.get("allow", []) or []),
            deny_pub=tuple(pub.get("deny", []) or []),
            allow_sub=tuple(sub.get("allow", []) or []),
            deny_sub=tuple(sub.get("deny", []) or []),
        )

    @property
    def is_empty(self) -> bool:
        return not (self.allow_pub or self.deny_pub or self.allow_sub or self.deny_sub)


@dataclass(frozen=True)
class Limits:
    connections: int = 100
    subscriptions: int = 1000
    payload_bytes: int = 1_048_576
    data_bytes: int = 10_485_760

    @staticmethod
    def from_yaml(d: dict | None) -> "Limits":
        d = d or {}
        return Limits(
            connections=int(d.get("connections", 100)),
            subscriptions=int(d.get("subscriptions", 1000)),
            payload_bytes=int(d.get("payloadBytes", 1_048_576)),
            data_bytes=int(d.get("dataBytes", 10_485_760)),
        )


@dataclass(frozen=True)
class User:
    tenant: str
    name: str
    permissions: Permissions = Permissions()

    def __repr__(self) -> str:
        return f"user={self.tenant}/{self.name}"


@dataclass
class Tenant:
    name: str
    namespace: str
    limits: Limits
    # Users are tracked for diffing but excluded from Tenant equality so a
    # change to limits-vs-users is visible as a tenant-level update; user
    # diffs live on the UsersPlan.
    users: list[User] = dataclasses.field(compare=False)

    def __repr__(self) -> str:
        return f"tenant={self.name}"

    @staticmethod
    def from_yaml(doc: dict) -> "Tenant":
        meta = doc.get("metadata") or {}
        spec = doc.get("spec") or {}
        name = meta.get("name")
        if not name:
            raise ValueError("metadata.name is required")
        namespace = meta.get("namespace", "nats-platform")
        limits = Limits.from_yaml(spec.get("limits"))

        users_raw = spec.get("users")
        if users_raw is None:
            users_raw = [{"name": "app"}]
        users = [
            User(
                tenant=name,
                name=u["name"],
                permissions=Permissions.from_yaml(u.get("permissions")),
            )
            for u in users_raw
        ]
        return Tenant(name=name, namespace=namespace, limits=limits, users=users)

    def get_changed_fields(self, other: "Tenant") -> list[str]:
        changed = []
        for field_name in ("namespace", "limits"):
            if getattr(self, field_name) != getattr(other, field_name):
                changed.append(field_name)
        return changed
