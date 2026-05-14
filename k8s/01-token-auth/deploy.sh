#!/usr/bin/env bash
# Deploy the token-auth example: nats Helm chart + 4 demo apps.
# Run after the cluster is up and the demo app image has been imported via
#   ../clusters/load-app-image.sh
#
# Usage:
#   ./deploy.sh        install / upgrade
#   ./deploy.sh -d     uninstall and delete the namespace

set -euo pipefail

NAMESPACE="${NAMESPACE:-nats-token}"
RELEASE="${RELEASE:-nats}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ "${1:-}" == "-d" || "${1:-}" == "--down" ]]; then
  helm uninstall -n "${NAMESPACE}" "${RELEASE}" 2>/dev/null || true
  kubectl delete namespace "${NAMESPACE}" --ignore-not-found
  exit 0
fi

helm repo add nats https://nats-io.github.io/k8s/helm/charts/ >/dev/null
helm repo update >/dev/null

kubectl get namespace "${NAMESPACE}" >/dev/null 2>&1 || kubectl create namespace "${NAMESPACE}"
kubectl apply -n "${NAMESPACE}" -f "${HERE}/secret.yaml"

helm upgrade --install "${RELEASE}" nats/nats \
  --namespace "${NAMESPACE}" \
  --version "${CHART_VERSION:-2.14.0}" \
  -f "${HERE}/values.yaml"

kubectl rollout status -n "${NAMESPACE}" statefulset/"${RELEASE}" --timeout=120s

kubectl apply -n "${NAMESPACE}" -f "${HERE}/apps/"

echo
echo "Deployed. Tail logs with:"
echo "  kubectl logs -n ${NAMESPACE} -l app=subscriber -f"
echo "  kubectl logs -n ${NAMESPACE} -l app=requester -f"
echo
echo "Test from host (nats CLI):"
echo "  nats --server nats://localhost:4222 --token s3cret-demo-token sub 'demo.>'"
