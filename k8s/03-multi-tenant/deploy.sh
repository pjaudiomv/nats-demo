#!/usr/bin/env bash
# Deploy the multi-tenant platform NATS server (built-in resolver, no
# account-server). Run ./bootstrap.sh first to generate the operator/SYS
# identities, then onboard tenants with tenants/onboard.sh.
#
# Usage:
#   ./deploy.sh        install / upgrade
#   ./deploy.sh -d     uninstall and delete the namespace
#                      (does NOT touch _out/; rm -rf _out to wipe ids)

set -euo pipefail

NAMESPACE="${NAMESPACE:-nats-platform}"
NATS_RELEASE="${NATS_RELEASE:-nats}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${HERE}/_out"

if [[ "${1:-}" == "-d" || "${1:-}" == "--down" ]]; then
  helm uninstall -n "${NAMESPACE}" "${NATS_RELEASE}" 2>/dev/null || true
  kubectl delete namespace "${NAMESPACE}" --ignore-not-found
  exit 0
fi

if [[ ! -d "${OUT}" ]]; then
  echo "Missing ${OUT}. Run ./bootstrap.sh first." >&2
  exit 1
fi

helm repo add nats https://nats-io.github.io/k8s/helm/charts/ >/dev/null
helm repo update >/dev/null

kubectl get namespace "${NAMESPACE}" >/dev/null 2>&1 || kubectl create namespace "${NAMESPACE}"

# Platform-owned Secret: operator JWT for the nats container to mount.
kubectl create secret generic nats-platform-jwts \
  --namespace "${NAMESPACE}" \
  --from-file=operator.jwt="${OUT}/operator.jwt" \
  --dry-run=client -o yaml | kubectl apply -f -

SYS_ID="$(cat "${OUT}/sys-account-id")"
SYS_JWT="$(cat "${OUT}/sys-account.jwt")"

helm upgrade --install "${NATS_RELEASE}" nats/nats \
  --namespace "${NAMESPACE}" \
  --version "${CHART_VERSION:-2.14.0}" \
  -f "${HERE}/nats-values.yaml" \
  --set-string "config.merge.system_account=${SYS_ID}" \
  --set-string "config.merge.resolver_preload.${SYS_ID}=${SYS_JWT}"

kubectl rollout status -n "${NAMESPACE}" statefulset/"${NATS_RELEASE}" --timeout=120s

echo
echo "Platform NATS is up. Onboard a tenant:"
echo "  ./tenants/onboard.sh team-alpha"
echo
echo "Then deploy demo apps as that tenant:"
echo "  TENANT=team-alpha kubectl apply -n ${NAMESPACE} -f apps/"
