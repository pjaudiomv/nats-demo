# NATS on Kubernetes — Helm examples

Three self-contained examples that deploy NATS with progressively richer
authentication, each using the official Helm charts and the demo Node.js
publisher/subscriber/responder/requester app from `../app/`.

| # | Example | Auth | Helm chart(s) |
| --- | --- | --- | --- |
| 01 | [token-auth](./01-token-auth) | Shared bearer token | `nats/nats` |
| 02 | [user-pass-auth](./02-user-pass-auth) | User/password with subject permissions | `nats/nats` |
| 03 | [account-server](./03-account-server) | Operator → accounts → users (JWT) | `nats/nats` + `nats/nats-account-server` |

## Prerequisites

- Docker
- `kubectl` and `helm` 3.x
- Either `k3d` **or** `kind` (the examples support both)
- (Optional) `nats` CLI on the host for ad-hoc testing — `brew install nats-io/nats-tools/nats`

## Shared workflow

Each example follows the same three-step pattern:

```sh
# 1. Start a local cluster — pick one
k8s/clusters/k3d-setup.sh
# or
k8s/clusters/kind-setup.sh

# 2. Build & load the demo app image into the cluster
k8s/clusters/load-app-image.sh

# 3. Deploy the example
k8s/<example>/deploy.sh
```

Both cluster scripts publish the same host ports so the example URLs in each
README work regardless of which one you picked:

| Host port | NodePort | Use |
| --- | --- | --- |
| `4222` | `30422` | NATS client connections |
| `8222` | `30822` | NATS monitoring endpoints (`/healthz`, `/varz`) |
| `9090` | `30909` | `nats-account-server` HTTP (example 03 only) |

## Running one example at a time

The three examples all claim the same NodePorts (30422/30822, plus 30909 for
03). Run one at a time — uninstall before switching:

```sh
helm uninstall -n <namespace> nats [nats-account-server]
kubectl delete namespace <namespace>
```

## Tear down

```sh
k8s/clusters/teardown.sh        # deletes the nats-demo cluster on whichever flavor created it
```

## Pinned versions

- `nats/nats` chart: `2.14.0` (override with `CHART_VERSION=...`)
- `nats/nats-account-server` chart: `0.8.4` (override with `AS_CHART_VERSION=...`)
- Demo app image tag: `nats-demo-app:latest`

## How the demo app picks an auth mode

`app/index.js` chooses authentication from environment variables, in this
priority order:

1. `NATS_CREDS_FILE` — path to a `.creds` file (used by example 03)
2. `NATS_TOKEN` — bearer token (example 01)
3. `NATS_USER` + `NATS_PASSWORD` (example 02)
4. None — anonymous (the docker-compose demo in the repo root)

Each example's Deployment manifests wire the appropriate Secret entries into
those env vars.
