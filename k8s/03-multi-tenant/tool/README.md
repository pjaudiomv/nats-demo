# natsync

Reconciles a NATS multi-tenant platform against a directory of YAML
manifests, Terraform-style. Manages only tenants/users whose k8s Secrets
carry the `nats-platform.io/managed=true` label — anything else in the
cluster is ignored.

## Prerequisites

`natsync` shells out to three tools. Install them on your host (or use the
bundled [Docker image](#docker) which carries them for you).

| Tool                   | What for                                  | Install                                |
|------------------------|-------------------------------------------|----------------------------------------|
| `nsc`                  | Mint and edit operator/account/user JWTs  | `brew install nats-io/nats-tools/nsc`  |
| `nats`                 | (Optional, for ad-hoc testing)            | `brew install nats-io/nats-tools/nats` |
| `kubectl`              | Read/write managed Secrets in the cluster | `brew install kubectl`                 |
| Python ≥ 3.13 + Poetry | Run `natsync` itself                      | `brew install python@3.13 poetry`      |

`bootstrap.sh` (`k8s/03-multi-tenant/bootstrap.sh`) also requires `nsc` —
same install.

## Local development

```sh
cd tool
poetry sync
poetry run pytest -v
poetry run natsync plan  ../tenants/manifests           # dry-run diff
poetry run natsync apply ../tenants/manifests           # prompts before apply
poetry run natsync apply ../tenants/manifests --force   # CI-friendly
```

## Docker

Skips the host installs — the image bundles `nsc`, `nats`, and `kubectl`.

```sh
# Build (from this directory)
docker build -t natsync .

# Plan (from k8s/03-multi-tenant/)
docker run --rm \
  --add-host host.docker.internal:host-gateway \
  -e NATS_HOST=host.docker.internal \
  -e NATSYNC_OUT_DIR=/work/_out \
  -v $HOME/.kube:/home/natsync/.kube:ro \
  -v "$PWD":/work \
  natsync plan /work/tenants/manifests

# Apply (same flags + --force)
docker run --rm \
  --add-host host.docker.internal:host-gateway \
  -e NATS_HOST=host.docker.internal \
  -e NATSYNC_OUT_DIR=/work/_out \
  -v $HOME/.kube:/home/natsync/.kube:ro \
  -v "$PWD":/work \
  natsync apply /work/tenants/manifests --force
```

`NATS_HOST=host.docker.internal` is needed so `nsc push` from inside the
container reaches the host's port-forwarded NodePort.

**Kubeconfig auto-rewrite.** The entrypoint patches any mounted kubeconfig
whose API server points at `0.0.0.0`, `127.0.0.1`, or `localhost` —
swapping for `host.docker.internal` and forcing `insecure-skip-tls-verify`
on those clusters. This is what k3d/kind kubeconfigs look like on the host
and they'd otherwise dial the *container's* loopback inside the container.
The patched copy lives in `/tmp/kubeconfig-natsync`; your mounted file is
read-only and untouched. Disable with `-e NATSYNC_PATCH_KUBECONFIG=0`,
needed on Linux when running with `--network host` (where the original
loopback URLs already work and `host.docker.internal` doesn't exist).

## Runtime configuration

| Env var | Description |
| --- | --- |
| `NATSYNC_OUT_DIR` | Path to the platform's nsc store. Default: `<tool>/../_out`. |
| `NATS_HOST` | Host for `nsc push -u nats://HOST:PORT`. Default: `localhost`. |
| `NATS_PORT` | Port for `nsc push`. Default: `4222`. |
| `KUBECONFIG` | Standard kubectl behavior — must point at the cluster you want to manage. |
| `NATSYNC_PATCH_KUBECONFIG` | (Docker only) Rewrite host-loopback API server URLs in the kubeconfig to `host.docker.internal`. Default: enabled. Set to `0` to disable. |

## CLI

| Command                                                                                                                                | Description                                                     |
|----------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------|
| `natsync plan <config_dir>`                                                                                                            | Print the diff between manifests and the cluster.               |
| `natsync apply <config_dir> [--force]`                                                                                                 | Apply the diff. Prunes unmanaged tenants/users.                 |
| `natsync onboard <tenant> [-n <ns>] [--conns N] [--subs N] [--payload N] [--data N] [--no-default-user] [-d --force]`                  | Imperative: create or offboard one tenant.                      |
| `natsync issue-user <tenant> <user> [-n <ns>] [--allow-pub LIST] [--deny-pub LIST] [--allow-sub LIST] [--deny-sub LIST] [--no-secret]` | Imperative: mint or update one user (idempotent).               |
| `natsync adopt <tenant> <user> [-n <ns>] [--force]`                                                                                    | Label an existing Secret so natsync starts managing it.         |
| `natsync abandon <tenant> <user> [-n <ns>] [--force]`                                                                                  | Un-label a Secret so natsync stops managing it (no revocation). |

## Manifest schema

```yaml
apiVersion: nats-platform/v1
kind: Tenant
metadata:
  name: team-alpha             # required
  namespace: team-alpha-prod   # optional, default: nats-platform
spec:
  limits:                      # all optional, defaults applied
    connections: 200
    subscriptions: 2000
    payloadBytes: 1048576
    dataBytes: 104857600
  users:                       # optional, default: [{name: app}]
    - name: app                # no `permissions` => full access within the account
    - name: orders-svc
      permissions:
        publish:
          allow: ["orders.>"]
          deny: []
        subscribe:
          allow: ["_INBOX.>", "orders.replies.>"]
          deny: []
```

Files can hold one Tenant or many `---`-separated docs. Subdirectories are
recursed into, so `manifests/team-alpha/`, `manifests/team-beta/` work.

## Internals

- `comparable.py` — Pydantic dataclasses (`Tenant`, `User`, `Limits`, `Permissions`).
- `state.py` — `ExpectedState` (YAML dir) and `ActualState` (k8s labeled
  Secrets + nsc account/user details).
- `plan.py` — `Plan` with sub-plans for tenants, users, secrets. Each
  sub-plan exposes `to_create / to_update / to_remove`.
- `nsc.py` — wraps the host's `nsc` binary. Sets HOME/XDG env per call so the
  platform's `_out/nsc-home` store is used. Exposes both read and write
  primitives (add_account, edit_account_limits, add_user,
  edit_user_permissions, push_account, delete_account, revoke_user, …).
- `kube.py` — wraps `kubectl` (list/apply/delete/label managed Secrets,
  ensure_namespace).
- `actions.py` — high-level reconcile verbs (onboard_tenant, offboard_tenant,
  issue_user, remove_user, adopt_user, abandon_user). Composes `nsc` + `kube`
  primitives; takes them as args so tests can substitute fakes.
- `cli.py` — argparse entrypoint mapping subcommands to actions.

`natsync` owns every operation that mutates tenant state. The sibling
`bootstrap.sh` and `deploy.sh` stay in shell because they orchestrate Helm +
initial cluster setup, which is genuinely shell-shaped.
