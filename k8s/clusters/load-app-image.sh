#!/usr/bin/env bash
# Build the demo Node.js app image and load it into the active cluster.
# Detects whether the active kubectl context is k3d-* or kind-* and dispatches
# the appropriate image-import command.
#
# Usage: ./load-app-image.sh [image-tag]
#   image-tag defaults to nats-demo-app:latest

set -euo pipefail

IMAGE="${1:-nats-demo-app:latest}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${HERE}/../../app"

echo "Building ${IMAGE} from ${APP_DIR}..."
docker build -t "${IMAGE}" "${APP_DIR}"

CTX="$(kubectl config current-context)"
case "${CTX}" in
  k3d-*)
    CLUSTER="${CTX#k3d-}"
    echo "Importing into k3d cluster '${CLUSTER}'..."
    k3d image import "${IMAGE}" -c "${CLUSTER}"
    ;;
  kind-*)
    CLUSTER="${CTX#kind-}"
    echo "Loading into kind cluster '${CLUSTER}'..."
    kind load docker-image "${IMAGE}" --name "${CLUSTER}"
    ;;
  *)
    echo "Unknown context '${CTX}'. Expected k3d-* or kind-*." >&2
    exit 1
    ;;
esac

echo "Done. Image '${IMAGE}' is available inside the cluster."
