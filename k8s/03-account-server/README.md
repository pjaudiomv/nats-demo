# 03 — Account Server (Decentralized Auth)

Full NATS 2.0 decentralized auth: an `nsc`-managed identity tree of operator →
accounts → users, with `nats-account-server` distributing account JWTs and
`nats-server` resolving them on demand.

## Identity tree

```
Operator: DemoOp
├─ Account: SYS         (system events; required when using URL resolver)
└─ Account: APP
   ├─ User: publisher   (pub: demo.events)
   ├─ User: subscriber  (sub: demo.events)
   ├─ User: responder   (sub: demo.greet,  pub: _INBOX.>)
   └─ User: requester   (pub: demo.greet,  sub: _INBOX.>)
```

## Components

- `nats/nats-account-server` Helm chart — HTTP server that holds account JWTs.
- `nats/nats` chart — `nats-server` configured with the operator JWT and a URL
  resolver pointing at the account server.
- 4 app Deployments, each mounting its `user.creds` from a Secret.

## Run it

```sh
# 0. Cluster + image (see ../README.md)
../clusters/k3d-setup.sh           # or kind-setup.sh
../clusters/load-app-image.sh

# 1. Generate identities with nsc-in-Docker
./bootstrap.sh                     # writes _out/

# 2. Install both charts + apps
./deploy.sh
```

## Verify

```sh
kubectl logs -n nats-accountsrv -l app=subscriber -f
kubectl logs -n nats-accountsrv -l app=requester -f
```

From the host with the nats CLI:

```sh
nats --server nats://localhost:4222 --creds _out/users/subscriber.creds sub 'demo.>'
nats --server nats://localhost:4222 --creds _out/users/requester.creds  req demo.greet 'splinter'
```

Cross-permission test — the publisher creds cannot subscribe:

```sh
nats --server nats://localhost:4222 --creds _out/users/publisher.creds sub demo.events
# nats: error: nats: Permissions Violation for Subscription to "demo.events"
```

## How it fits together at startup

1. `bootstrap.sh` (nsc-in-Docker) generates the operator, two account JWTs, and
   four user `.creds` files into `_out/`.
2. `deploy.sh` packs the operator JWT and both account JWTs into the Secret
   `nats-account-server-jwts`, and each user creds file into its own Secret.
3. The account-server pod's init container lays the JWTs out as
   `/jwt/operator.jwt` + `/jwt/accounts/<account-pubkey>.jwt`.
4. `nats-server` boots with `operator: /etc/nats-jwts/operator.jwt` and
   `resolver: URL("http://nats-account-server:9090/jwt/v1/accounts/")`. The
   first connection that references an account triggers a fetch.
5. Each app pod mounts its user `.creds` at `/creds/user.creds`; the app reads
   `NATS_CREDS_FILE` and uses `credsAuthenticator`.

## Clean up

```sh
helm uninstall -n nats-accountsrv nats nats-account-server
kubectl delete namespace nats-accountsrv
rm -rf _out
```

## Notes

- The `nats-account-server` project is in maintenance mode; modern deployments
  usually use the built-in `nats-resolver` instead. This example is kept
  because the user asked for it and it's still a useful illustration of how
  the operator/account/user JWT model works.
- If your `nats-account-server` chart version uses different value keys than
  this example assumes (`config:`, `extraVolumes:`, `initContainers:`), see
  `helm show values nats/nats-account-server` and adjust
  `account-server-values.yaml`.
