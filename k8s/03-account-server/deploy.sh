#!/usr/bin/env bash
# Deploy the account-server example.
# Run ./bootstrap.sh first to generate the operator/account/user identities.
#
# Usage:
#   ./deploy.sh        install / upgrade
#   ./deploy.sh -d     uninstall both releases and delete the namespace
#                      (does NOT touch _out/; rm -rf _out to regenerate ids)

set -euo pipefail

NAMESPACE="${NAMESPACE:-nats-accountsrv}"
NATS_RELEASE="${NATS_RELEASE:-nats}"
AS_RELEASE="${AS_RELEASE:-nats-account-server}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${HERE}/_out"

if [[ "${1:-}" == "-d" || "${1:-}" == "--down" ]]; then
  helm uninstall -n "${NAMESPACE}" "${NATS_RELEASE}" 2>/dev/null || true
  helm uninstall -n "${NAMESPACE}" "${AS_RELEASE}" 2>/dev/null || true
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

# Bundle every JWT + the two account IDs into one Secret consumed by both
# nats-account-server (operator + account JWTs) and nats-server (operator JWT +
# system account id).
kubectl create secret generic nats-account-server-jwts \
  --namespace "${NAMESPACE}" \
  --from-file=operator.jwt="${OUT}/operator.jwt" \
  --from-file=sys-account.jwt="${OUT}/sys-account.jwt" \
  --from-file=app-account.jwt="${OUT}/app-account.jwt" \
  --from-file=sys-account-id="${OUT}/sys-account-id" \
  --from-file=app-account-id="${OUT}/app-account-id" \
  --dry-run=client -o yaml | kubectl apply -f -

# Per-user creds secrets (mounted into each app pod)
for u in publisher subscriber responder requester; do
  kubectl create secret generic "nats-user-${u}" \
    --namespace "${NAMESPACE}" \
    --from-file=user.creds="${OUT}/users/${u}.creds" \
    --dry-run=client -o yaml | kubectl apply -f -
done

# 1. Account server
helm upgrade --install "${AS_RELEASE}" nats/nats-account-server \
  --namespace "${NAMESPACE}" \
  --version "${AS_CHART_VERSION:-0.8.4}" \
  -f "${HERE}/account-server-values.yaml"

kubectl rollout status -n "${NAMESPACE}" deployment/"${AS_RELEASE}" --timeout=120s || \
  kubectl rollout status -n "${NAMESPACE}" statefulset/"${AS_RELEASE}" --timeout=120s

# 2. NATS server (pointed at the account server)
# system_account is the SYS account public key from nsc, injected literally
# into the rendered nats.conf because env-var substitution doesn't survive the
# chart's YAML quoting.
SYS_ID="$(cat "${OUT}/sys-account-id")"
helm upgrade --install "${NATS_RELEASE}" nats/nats \
  --namespace "${NAMESPACE}" \
  --version "${CHART_VERSION:-2.14.0}" \
  -f "${HERE}/nats-values.yaml" \
  --set-string "config.merge.system_account=${SYS_ID}"

kubectl rollout status -n "${NAMESPACE}" statefulset/"${NATS_RELEASE}" --timeout=120s

# 3. Apps
kubectl apply -n "${NAMESPACE}" -f "${HERE}/apps/"

echo
echo "Deployed. Tail logs with:"
echo "  kubectl logs -n ${NAMESPACE} -l app=subscriber -f"
echo "  kubectl logs -n ${NAMESPACE} -l app=requester -f"
echo
echo "Test from host (nats CLI):"
echo "  nats --server nats://localhost:4222 --creds ${OUT}/users/subscriber.creds sub 'demo.>'"
