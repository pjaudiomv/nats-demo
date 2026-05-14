# NATS

A minimal Node.js + Docker Compose demo of NATS pub/sub and request/reply.

Docs: <https://docs.nats.io/>

## Services

- `nats` — NATS server (`nats:2.14.0-alpine`)
- `publisher` — emits a JSON event on `demo.events` every 2s
- `subscriber` — logs every message on `demo.events`
- `responder` — replies to requests on `demo.greet`
- `requester` — sends a name to `demo.greet` every 3s and logs the reply

## Run

```sh
docker compose up --build
```

Logs from all services stream in one terminal, prefixed by service name.

## Test it

Server health:

```sh
curl http://localhost:8222/healthz
curl http://localhost:8222/varz | jq .
```

From the host (requires `nats` CLI — `brew install nats-io/nats-tools/nats`):

```sh
nats sub "demo.>"                          # watch all demo traffic
nats pub demo.events '{"hello":"world"}'   # subscriber will log it
nats req demo.greet "splinter"              # responder will reply
```

Resiliency:

```sh
docker compose stop subscriber && docker compose start subscriber
docker compose stop responder  && docker compose start responder
```

## Stop

```sh
docker compose down
```

## Layout

```
.
├── Dockerfile          # NATS server (alpine base)
├── nats.conf           # server config
├── docker-compose.yml  # 5 services
├── app/
│   ├── Dockerfile      # Node 20 alpine
│   ├── package.json
│   └── index.js        # all 4 roles, selected via ROLE env var
└── k8s/                # Helm examples on k3d / kind
    ├── 01-token-auth/
    ├── 02-user-pass-auth/
    └── 03-account-server/
```

## Kubernetes examples

Three Helm-based examples that deploy NATS on a local k3d or kind cluster with
progressively stronger authentication. See [`k8s/README.md`](./k8s/README.md).
