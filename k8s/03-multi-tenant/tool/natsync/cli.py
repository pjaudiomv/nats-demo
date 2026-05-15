"""natsync CLI: plan / apply / onboard / issue-user / adopt / abandon."""

import argparse
import os
import sys
from pathlib import Path

from . import actions
from .comparable import Limits, Permissions, Tenant, User
from .kube import Kube
from .nsc import Nsc, NscError
from .plan import Plan
from .state import ActualState, ExpectedState, ExpectedStateLoadError


def _tool_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _default_out_dir() -> Path:
    env_dir = os.environ.get("NATSYNC_OUT_DIR")
    if env_dir:
        return Path(env_dir)
    return _tool_root().parent / "_out"


def _make_clients(out_dir: Path | None = None) -> tuple[Nsc, Kube]:
    nats_host = os.environ.get("NATS_HOST", "localhost")
    nats_port = int(os.environ.get("NATS_PORT", "4222"))
    return Nsc(out_dir or _default_out_dir(), nats_host=nats_host, nats_port=nats_port), Kube()


def _confirm(prompt: str) -> bool:
    return input(prompt + " ").strip() == "yes"


def _cmd_plan(args: argparse.Namespace) -> int:
    expected = _load_expected(args.config_dir)
    if expected is None:
        return 1
    nsc, kube = _make_clients()
    actual = ActualState(nsc, kube)
    Plan(expected, actual).print()
    return 0


def _cmd_apply(args: argparse.Namespace) -> int:
    expected = _load_expected(args.config_dir)
    if expected is None:
        return 1
    nsc, kube = _make_clients()
    actual = ActualState(nsc, kube)
    plan = Plan(expected, actual)
    plan.print()

    if not plan.has_changes:
        return 0
    if not args.force and not _confirm("Do you want to apply? [yes/no]"):
        return 0
    print()

    # Tenants — create or update (onboard_tenant is idempotent on both paths).
    for tenant in plan.tenants.to_create:
        print(f"  onboard {tenant.name}")
        actions.onboard_tenant(nsc, kube, tenant, create_default_user=False)
    for upd in plan.tenants.to_update:
        print(f"  update {upd.new.name}")
        actions.onboard_tenant(nsc, kube, upd.new, create_default_user=False)

    # Users — create or update via issue_user (idempotent).
    for user in plan.users.to_create + [u.new for u in plan.users.to_update]:
        ns = _tenant_namespace(plan, user.tenant)
        print(f"  issue-user {user.tenant}/{user.name} -> {ns}")
        actions.issue_user(nsc, kube, user.tenant, ns, user)

    # User removals — revoke + delete Secret.
    for user in plan.users.to_remove:
        secret = next(
            (s for s in plan.secrets.to_remove if s.tenant == user.tenant and s.user == user.name),
            None,
        )
        ns = secret.namespace if secret else "nats-platform"
        print(f"  remove-user {user.tenant}/{user.name}")
        actions.remove_user(nsc, kube, user.tenant, ns, user.name)

    # Tenant removals — offboard wipes the account + all labeled Secrets.
    for tenant in plan.tenants.to_remove:
        print(f"  offboard {tenant.name}")
        actions.offboard_tenant(nsc, kube, tenant.name)

    # Sweep any orphan Secrets (e.g., from a tenant we no longer know about,
    # or a user removed manually). offboard_tenant already nuked the ones it
    # could see, so this catches edge cases.
    handled_pairs = {(u.tenant, u.name) for u in plan.users.to_remove}
    for t in plan.tenants.to_remove:
        handled_pairs |= {(t.name, u.name) for u in t.users}
    for s in plan.secrets.to_remove:
        if (s.tenant, s.user) in handled_pairs:
            continue
        print(f"  delete-secret {s.namespace}/{s.name}")
        kube.delete_secret(s.namespace, s.name)

    print("Done.")
    return 0


def _cmd_onboard(args: argparse.Namespace) -> int:
    nsc, kube = _make_clients()
    if args.delete:
        if not args.force and not _confirm(f"Offboard tenant '{args.tenant}'? [yes/no]"):
            return 0
        actions.offboard_tenant(nsc, kube, args.tenant)
        print(f"Offboarded {args.tenant}.")
        return 0

    tenant = Tenant(
        name=args.tenant,
        namespace=args.namespace,
        limits=Limits(
            connections=args.conns,
            subscriptions=args.subs,
            payload_bytes=args.payload,
            data_bytes=args.data,
        ),
        users=[],
    )
    account_id = actions.onboard_tenant(
        nsc, kube, tenant,
        create_default_user=not args.no_default_user,
    )
    print(f"Onboarded {args.tenant} (account_id={account_id}).")
    if not args.no_default_user:
        print(f"  Secret: nats-user-{args.tenant}-app  (namespace {args.namespace})")
    return 0


def _cmd_issue_user(args: argparse.Namespace) -> int:
    nsc, kube = _make_clients()
    perms = Permissions(
        allow_pub=tuple(args.allow_pub.split(",")) if args.allow_pub else (),
        deny_pub=tuple(args.deny_pub.split(",")) if args.deny_pub else (),
        allow_sub=tuple(args.allow_sub.split(",")) if args.allow_sub else (),
        deny_sub=tuple(args.deny_sub.split(",")) if args.deny_sub else (),
    )
    user = User(tenant=args.tenant, name=args.user, permissions=perms)
    creds = actions.issue_user(nsc, kube, args.tenant, args.namespace, user, make_secret=not args.no_secret)
    print(f"Issued {args.tenant}/{args.user}.")
    if not args.no_secret:
        print(f"  Secret: nats-user-{args.tenant}-{args.user}  (namespace {args.namespace})")
    else:
        # Dump creds to stdout so the caller can pipe / save them.
        print()
        print(creds)
    return 0


def _cmd_adopt(args: argparse.Namespace) -> int:
    if not args.force and not _confirm(f"Adopt {args.tenant}/{args.user}? [yes/no]"):
        return 0
    _, kube = _make_clients()
    actions.adopt_user(kube, args.namespace, args.tenant, args.user)
    print(f"Adopted {args.tenant}/{args.user}.")
    return 0


def _cmd_abandon(args: argparse.Namespace) -> int:
    if not args.force and not _confirm(f"Abandon {args.tenant}/{args.user}? [yes/no]"):
        return 0
    _, kube = _make_clients()
    actions.abandon_user(kube, args.namespace, args.tenant, args.user)
    print(f"Abandoned {args.tenant}/{args.user} (Secret retained, no longer managed).")
    return 0


def _load_expected(config_dir: str) -> ExpectedState | None:
    if not os.path.isdir(config_dir):
        print(f"Config dir '{config_dir}' does not exist.")
        return None
    try:
        return ExpectedState(config_dir)
    except ExpectedStateLoadError as e:
        print(f"Error(s) loading {os.path.basename(e.filename)}:")
        for err in e.errors:
            print(f"  {err}")
        return None


def _tenant_namespace(plan: Plan, name: str) -> str:
    for t in plan.tenants.to_create:
        if t.name == name:
            return t.namespace
    for u in plan.tenants.to_update:
        if u.new.name == name:
            return u.new.namespace
    return "nats-platform"


def cli() -> int:
    parser = argparse.ArgumentParser(prog="natsync")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("plan", help="Show the diff between manifests and the cluster.")
    p.add_argument("config_dir")
    p.set_defaults(func=_cmd_plan)

    a = sub.add_parser("apply", help="Show + apply the diff (with confirmation).")
    a.add_argument("config_dir")
    a.add_argument("--force", action="store_true", help="Skip the apply confirmation prompt.")
    a.set_defaults(func=_cmd_apply)

    o = sub.add_parser("onboard", help="Imperative: create or offboard a single tenant.")
    o.add_argument("tenant")
    o.add_argument("-n", "--namespace", default="nats-platform")
    o.add_argument("--conns", type=int, default=100)
    o.add_argument("--subs", type=int, default=1000)
    o.add_argument("--payload", type=int, default=1_048_576)
    o.add_argument("--data", type=int, default=10_485_760)
    o.add_argument("--no-default-user", action="store_true",
                   help="Don't mint the default 'app' user (natsync apply uses this).")
    o.add_argument("-d", "--delete", action="store_true", help="Offboard the tenant.")
    o.add_argument("--force", action="store_true", help="Skip the offboard confirmation prompt.")
    o.set_defaults(func=_cmd_onboard)

    iu = sub.add_parser("issue-user", help="Imperative: create or update a single user.")
    iu.add_argument("tenant")
    iu.add_argument("user")
    iu.add_argument("-n", "--namespace", default="nats-platform")
    iu.add_argument("--allow-pub", default="", help="Comma-separated subjects.")
    iu.add_argument("--deny-pub",  default="")
    iu.add_argument("--allow-sub", default="")
    iu.add_argument("--deny-sub",  default="")
    iu.add_argument("--no-secret", action="store_true",
                   help="Print .creds to stdout instead of writing a Secret.")
    iu.set_defaults(func=_cmd_issue_user)

    adopt = sub.add_parser("adopt", help="Label an existing Secret so natsync starts managing it.")
    adopt.add_argument("tenant")
    adopt.add_argument("user")
    adopt.add_argument("-n", "--namespace", default="nats-platform")
    adopt.add_argument("--force", action="store_true")
    adopt.set_defaults(func=_cmd_adopt)

    abandon = sub.add_parser("abandon", help="Un-label a Secret so natsync stops managing it.")
    abandon.add_argument("tenant")
    abandon.add_argument("user")
    abandon.add_argument("-n", "--namespace", default="nats-platform")
    abandon.add_argument("--force", action="store_true")
    abandon.set_defaults(func=_cmd_abandon)

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except NscError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(cli())
