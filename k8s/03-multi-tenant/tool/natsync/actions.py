"""High-level reconcile actions composed from `Nsc` + `Kube` primitives.

These are pure functions taking `nsc` and `kube` instances, so tests can
swap in fakes. Anything that talks to the outside world goes through those
two objects — never via subprocess directly.
"""

from .comparable import Tenant, User
from .kube import LABEL_MANAGED, LABEL_TENANT, LABEL_USER, Kube
from .nsc import Nsc


def _secret_name(tenant: str, user: str) -> str:
    return f"nats-user-{tenant}-{user}"


def _user_labels(tenant: str, user: str) -> dict[str, str]:
    return {
        LABEL_MANAGED: "true",
        LABEL_TENANT: tenant,
        LABEL_USER: user,
    }


def onboard_tenant(
    nsc: Nsc,
    kube: Kube,
    tenant: Tenant,
    *,
    create_default_user: bool = True,
) -> str:
    """Create or update an account; push its JWT to the resolver.

    Returns the account public key. If `create_default_user` is True, also
    mints/refreshes a default `app` user and its labeled Secret.
    """
    if not nsc.account_exists(tenant.name):
        nsc.add_account(tenant.name)
    if not nsc.account_has_signing_key(tenant.name):
        nsc.add_account_signing_key(tenant.name)
    nsc.edit_account_limits(
        tenant.name,
        conns=tenant.limits.connections,
        subs=tenant.limits.subscriptions,
        payload=tenant.limits.payload_bytes,
        data=tenant.limits.data_bytes,
    )
    nsc.push_account(tenant.name)

    if create_default_user:
        issue_user(nsc, kube, tenant.name, tenant.namespace, User(tenant=tenant.name, name="app"))

    desc = nsc.describe_account(tenant.name) or {}
    return desc.get("sub", "")


def offboard_tenant(nsc: Nsc, kube: Kube, tenant_name: str) -> None:
    """Revoke the account in nsc, delete every labeled Secret for the tenant."""
    nsc.delete_account(tenant_name)
    for s in kube.list_managed_secrets():
        if s.tenant == tenant_name:
            kube.delete_secret(s.namespace, s.name)


def issue_user(
    nsc: Nsc,
    kube: Kube,
    tenant: str,
    namespace: str,
    user: User,
    *,
    make_secret: bool = True,
) -> str:
    """Create or update a user inside an existing account.

    Idempotent: if the user exists, permissions are reset to match.
    Returns the user's creds (also written to a labeled Secret if requested).
    """
    if not nsc.account_exists(tenant):
        raise RuntimeError(f"account '{tenant}' does not exist; onboard the tenant first")

    if nsc.user_exists(tenant, user.name):
        nsc.edit_user_permissions(tenant, user.name, user.permissions)
    else:
        nsc.add_user(tenant, user.name, user.permissions)

    creds = nsc.generate_creds(tenant, user.name)

    if make_secret:
        kube.ensure_namespace(namespace)
        kube.apply_secret(
            namespace=namespace,
            name=_secret_name(tenant, user.name),
            string_data={"user.creds": creds},
            labels=_user_labels(tenant, user.name),
        )

    return creds


def remove_user(nsc: Nsc, kube: Kube, tenant: str, namespace: str, username: str) -> None:
    """Revoke a user, push the updated account JWT, delete the user's Secret."""
    nsc.revoke_user(tenant, username)
    nsc.push_account(tenant)
    kube.delete_secret(namespace, _secret_name(tenant, username))


def adopt_user(kube: Kube, namespace: str, tenant: str, username: str) -> None:
    """Label an existing Secret so natsync starts managing it."""
    kube.label_secret(namespace, _secret_name(tenant, username), _user_labels(tenant, username))


def abandon_user(kube: Kube, namespace: str, tenant: str, username: str) -> None:
    """Strip the managed label so natsync stops managing the Secret (no revocation)."""
    kube.label_secret(
        namespace,
        _secret_name(tenant, username),
        {LABEL_MANAGED: None, LABEL_TENANT: None, LABEL_USER: None},
    )
