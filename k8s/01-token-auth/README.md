# 01 — Token Authentication

The simplest NATS auth: every client presents the same shared token.

## What this deploys

- `nats/nats` Helm chart with `authorization.token` set from a Kubernetes Secret.
- 4 demo apps (publisher / subscriber / responder / requester) wired to read the
  same token from the same Secret.
- NodePort service exposing `4222` (client) and `8222` (monitoring) on the host.

## Run it

```sh
# 1. Cluster (pick one)
../clusters/k3d-setup.sh
# or
../clusters/kind-setup.sh

# 2. Build & import the demo app image
../clusters/load-app-image.sh

# 3. Install NATS + apps
./deploy.sh
```

## Verify

```sh
kubectl logs -n nats-token -l app=subscriber -f
kubectl logs -n nats-token -l app=requester -f
```

From the host:

```sh
curl http://localhost:8222/healthz
nats --server nats://localhost:4222 --token s3cret-demo-token sub 'demo.>'
```

A client with the wrong token is rejected:

```sh
nats --server nats://localhost:4222 --token wrong sub 'demo.>'
# nats: error: nats: Authorization Violation
```

## Clean up

```sh
helm uninstall -n nats-token nats
kubectl delete namespace nats-token
```
