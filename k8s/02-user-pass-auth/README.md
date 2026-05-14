# 02 — User / Password Authentication with Permissions

Distinct user per role, each with subject-scoped publish/subscribe permissions.
Demonstrates least-privilege access without needing NKeys or JWTs.

## Users defined

| User       | Publish              | Subscribe        |
| ---------- | -------------------- | ---------------- |
| admin      | `>`                  | `>`              |
| publisher  | `demo.events`        | (none)           |
| subscriber | (none)               | `demo.events`    |
| responder  | `_INBOX.>`           | `demo.greet`     |
| requester  | `demo.greet`         | `_INBOX.>`       |

> NATS request/reply uses `_INBOX.>` for the reply subject, so request/reply
> participants need permission to publish or subscribe there.

## Run it

```sh
# Cluster (pick one) + image import — see ../README.md
./deploy.sh
```

## Verify

```sh
kubectl logs -n nats-userpass -l app=subscriber -f
kubectl logs -n nats-userpass -l app=requester -f
```

The publisher cannot subscribe (try it from inside the pod):

```sh
kubectl exec -n nats-userpass deploy/publisher -- \
  node -e 'import("@nats-io/transport-node").then(async ({connect}) => {
    const nc = await connect({servers: "nats://nats:4222", user: "publisher", pass: "pub-demo-pw"});
    const sub = nc.subscribe("demo.events");
    for await (const m of sub) console.log(m.string());
  })'
# Permissions violation reported by the server.
```

From the host:

```sh
nats --server nats://localhost:4222 --user admin --password admin-demo-pw sub 'demo.>'
```

## Clean up

```sh
helm uninstall -n nats-userpass nats
kubectl delete namespace nats-userpass
```
