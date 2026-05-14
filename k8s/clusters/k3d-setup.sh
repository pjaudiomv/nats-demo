#!/usr/bin/env bash
# Create a k3d cluster suitable for the NATS examples.
#
# Exposes:
#   - NATS client port via host:4222  -> nodeport 30422
#   - NATS monitoring port via host:8222 -> nodeport 30822
#   - nats-account-server via host:9090 -> nodeport 30909
#
# Requires: k3d (https://k3d.io), docker, kubectl, helm.

set -euo pipefail

CLUSTER_NAME="${CLUSTER_NAME:-nats-demo}"

if k3d cluster list -o json | grep -q "\"name\": \"${CLUSTER_NAME}\""; then
  echo "k3d cluster '${CLUSTER_NAME}' already exists. Delete with: k3d cluster delete ${CLUSTER_NAME}"
  exit 0
fi

k3d cluster create "${CLUSTER_NAME}" \
  --agents 1 \
  --port "4222:30422@server:0" \
  --port "8222:30822@server:0" \
  --port "9090:30909@server:0" \
  --k3s-arg "--disable=traefik@server:0" \
  --wait

kubectl config use-context "k3d-${CLUSTER_NAME}"
kubectl get nodes
