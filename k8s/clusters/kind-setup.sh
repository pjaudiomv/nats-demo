#!/usr/bin/env bash
# Create a kind cluster suitable for the NATS examples.
#
# Exposes:
#   - NATS client port via host:4222  -> nodeport 30422
#   - NATS monitoring port via host:8222 -> nodeport 30822
#   - nats-account-server via host:9090 -> nodeport 30909
#
# Requires: kind (https://kind.sigs.k8s.io), docker, kubectl, helm.

set -euo pipefail

CLUSTER_NAME="${CLUSTER_NAME:-nats-demo}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if kind get clusters | grep -qx "${CLUSTER_NAME}"; then
  echo "kind cluster '${CLUSTER_NAME}' already exists. Delete with: kind delete cluster --name ${CLUSTER_NAME}"
  exit 0
fi

kind create cluster --config "${HERE}/kind-config.yaml" --name "${CLUSTER_NAME}" --wait 60s

kubectl config use-context "kind-${CLUSTER_NAME}"
kubectl get nodes
