# 03 — Multi-Tenant Platform (NATS as a Service)

The "platform engineer offers NATS to internal app teams" model. One NATS
cluster, the built-in `nats-resolver` for account JWTs, one *account per team*
for hard isolation, and the [`natsync`](./tool) tool to manage tenants
declaratively or imperatively.

No `nats-account-server` — that project is in maintenance mode. The built-in
resolver does the same job inside nats-server.

## What this gives you

- **Hard tenant isolation.** Two teams can both publish to `events` and never
  see each other's messages — accounts are independent subject namespaces.
- **Per-tenant limits.** `natsync` enforces connection / subscription /
  payload / data caps on each account so one team can't starve the cluster.
- **HA out of the box.** 3-replica nats-server cluster (StatefulSet with one
  PVC per replica for the resolver). A single pod can die without dropping
  any client connections that were on another replica; publishers and
  subscribers reconnect transparently.
- **Declarative onboarding.** Tenants defined in YAML, applied
  Terraform-style: `plan` → `apply`, with prune.
- **Imperative escape hatch.** `natsync onboard` and `natsync issue-user`
  cover one-off changes that don't need a manifest.
- **System account.** Reserved for platform ops (push JWTs, monitor `$SYS.>`).

## Identity tree

```
Operator: DemoPlatform              (root + account signing keys)
└─ Account: SYS                     (platform ops; system events)
   └─ User: sys-admin               (used by natsync to push tenant JWTs)

(Tenants live here; natsync manages them)
└─ Account: team-alpha
   ├─ User: app
   ├─ User: orders-svc              (scoped via JWT permissions)
   └─ User: payments-svc
└─ Account: team-beta
   └─ User: app
```

## Run the full demo

```sh
# 0. Cluster + image (see ../README.md)
../clusters/k3d-setup.sh
../clusters/load-app-image.sh

# 1. Platform identities (operator + SYS). Writes _out/.
./bootstrap.sh

# 2. Install NATS with the built-in resolver, SYS preloaded.
./deploy.sh

# 3. Reconcile tenants from YAML.
cd tool
poetry sync
poetry run natsync apply ../tenants/manifests --force
cd ..

# 4. Deploy the demo apps under team-alpha.
kubectl apply -n team-alpha-prod -f apps/
```

## Verify tenant isolation

```sh
# team-alpha sees its own pub/sub traffic
kubectl logs -n team-alpha-prod -l app=subscriber --tail=5

# team-beta connecting to the same subject sees nothing -- separate account
# namespace, not a permissions denial:
nats --server nats://localhost:4222 \
  --creds _out/tenants/team-beta/users/app.creds \
  sub 'demo.events' --count=5 --timeout=10s
# Receives 0 messages.
```

## Declarative onboarding (`natsync`)

Define tenants in YAML and let `natsync` reconcile the cluster against them,
Terraform-style.

```yaml
# tenants/manifests/team-alpha.yaml
apiVersion: nats-platform/v1
kind: Tenant
metadata:
  name: team-alpha
  namespace: team-alpha-prod
spec:
  limits:
    connections: 200
    subscriptions: 2000
    payloadBytes: 1048576
    dataBytes: 104857600
  users:
    - name: app
    - name: orders-svc
      permissions:
        publish:
          allow: ["orders.>"]
        subscribe:
          allow: ["_INBOX.>", "orders.replies.>"]
```

```sh
cd tool
poetry run natsync plan  ../tenants/manifests           # dry-run diff
poetry run natsync apply ../tenants/manifests           # prompts before apply
poetry run natsync apply ../tenants/manifests --force   # CI-friendly
```

Reconciliation is **full** — anything in the cluster that is no longer in the
manifest set gets removed (tenants offboarded, users revoked, Secrets
deleted). natsync identifies what's hers by the `nats-platform.io/managed`
label on Secrets. See [`tool/README.md`](./tool/README.md) for the schema and
internals.

## Imperative one-offs

For changes that don't merit a manifest update:

```sh
# Create or offboard a tenant directly.
poetry run natsync onboard team-alpha -n team-alpha-prod --conns 200
poetry run natsync onboard team-alpha --delete --force

# Mint or refresh a single user.
poetry run natsync issue-user team-alpha orders-svc -n team-alpha-prod \
  --allow-pub 'orders.>' --allow-sub '_INBOX.>,orders.replies.>'

# Just print the .creds (no Secret created) -- useful for one-off delivery.
poetry run natsync issue-user team-alpha sandbox-user -n team-alpha-prod --no-secret

# Bring an unmanaged Secret under management, or push it back out.
poetry run natsync adopt   team-alpha legacy-user -n team-alpha-prod
poetry run natsync abandon team-alpha legacy-user -n team-alpha-prod
```

## Getting credentials to app teams

Three patterns, in increasing order of "real platform":

### 1. Platform pushes the Secret into the team's namespace

`natsync apply` (with `metadata.namespace: team-x-prod` in the manifest) and
`natsync issue-user -n team-x-prod` land the Secret directly in the team's
namespace; the team references it from their Deployment by name and never
touches the raw `.creds`. See
[`tenants/team-deployment.example.yaml`](./tenants/team-deployment.example.yaml)
for a realistic team-owned manifest (note the cross-namespace Service DNS
to reach the platform's NATS).

### 2. Hand them the `.creds` file once

`natsync issue-user --no-secret` prints creds to stdout. Deliver them via
1Password, sealed-secrets, External Secrets Operator + Vault, etc. The team
creates their own k8s Secret from it. NATS creds become just another secret
in the existing distribution pipeline.

### 3. Account signing-key delegation (self-service)

Give each team their account *signing key* once and they mint their own user
creds without platform involvement. Today both `onboard` and `issue-user`
share the platform's `_out/` nsc store. In a real platform, the team would
run their own nsc store seeded only with their account's signing key.

> Note: minting a user does NOT require a push to NATS — the user JWT is
> validated against the account signing key, which already travels inside
> the account JWT the server has. Only *account* changes need `nsc push`.

## Where to take this next

This baseline gives you a 3-replica clustered NATS with per-replica PVCs and
tenant lifecycle via natsync. Things you'd still want for a production
platform offering:

- **JetStream**, enabled with per-account storage/streams/consumers limits
  via `nsc edit account --js-disk-storage ... --js-streams ...`. (Deferred —
  v1 is core NATS for live observation streams.)
- **Pod anti-affinity / topology spread** so the 3 replicas land on
  different nodes (the k3d demo cluster only has 2 nodes; the chart's
  `podTemplate.topologySpreadConstraints` is the knob).
- **Account signing-key delegation** (give teams their own nsc store seeded
  with just their account's signing key).
- **Onboarding gates** in front of `natsync apply` (RBAC, ticket integration,
  delivery of creds, etc.).
- **Monitoring on `$SYS.>` events** — connect/disconnect, account usage,
  slow consumers.

## Clean up

```sh
# Offboard everything natsync owns (interactive prompts).
cd tool
poetry run natsync apply <(echo '')   # empty manifest set = prune everything; or per-tenant:
poetry run natsync onboard team-alpha --delete --force
poetry run natsync onboard team-beta  --delete --force
cd ..

./deploy.sh -d
rm -rf _out
```
