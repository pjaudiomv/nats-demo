#!/usr/bin/env bash
# Delete any nats-demo cluster created by k3d-setup.sh or kind-setup.sh.

set -euo pipefail

CLUSTER_NAME="${CLUSTER_NAME:-nats-demo}"

if command -v k3d >/dev/null 2>&1; then
  if k3d cluster list -o json | grep -q "\"name\": \"${CLUSTER_NAME}\""; then
    echo "Deleting k3d cluster '${CLUSTER_NAME}'..."
    k3d cluster delete "${CLUSTER_NAME}"
  fi
fi

if command -v kind >/dev/null 2>&1; then
  if kind get clusters | grep -qx "${CLUSTER_NAME}"; then
    echo "Deleting kind cluster '${CLUSTER_NAME}'..."
    kind delete cluster --name "${CLUSTER_NAME}"
  fi
fi
