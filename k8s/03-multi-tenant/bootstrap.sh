#!/usr/bin/env bash
# Bootstrap the platform-level identity tree:
#
#   Operator (DemoPlatform, account signing key enabled)
#   └─ Account: SYS               (system account)
#         └─ User: sys-admin      (creds natsync uses to push tenant JWTs)
#
# Tenant accounts are NOT created here -- run `natsync apply` (or
# `natsync onboard <tenant>`) per team.
#
# Outputs into _out/:
#   operator.jwt          operator JWT
#   sys-account.jwt       SYS account JWT (preloaded into the resolver)
#   sys-account-id        SYS public key (used as `system_account` in nats.conf)
#   sys-admin.creds       SYS user creds (consumed by natsync)
#   nsc-home/             nsc store; treat as platform-owned secret material
#
# Requires: nsc on PATH (`brew install nats-io/nats-tools/nsc`).

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${HERE}/_out"

if [[ -d "${OUT}" ]]; then
  echo "_out/ already exists. Delete it to regenerate platform identities:  rm -rf ${OUT}"
  exit 0
fi

if ! command -v nsc >/dev/null 2>&1; then
  echo "nsc not found on PATH. Install with: brew install nats-io/nats-tools/nsc" >&2
  exit 1
fi

mkdir -p "${OUT}/nsc-home/.config" "${OUT}/nsc-home/.local"

export HOME="${OUT}/nsc-home"
export XDG_CONFIG_HOME="${OUT}/nsc-home/.config"
export XDG_DATA_HOME="${OUT}/nsc-home/.local"
export NKEYS_PATH="${OUT}/nsc-home/.local/nats/nsc/keys"

cd "${OUT}"

# Operator with a signing key (so the root operator key can stay offline)
# and account-jwt-server-url pointed at the in-cluster nats service so
# `nsc push` knows where to publish tenant JWTs.
nsc add operator --generate-signing-key --sys --name DemoPlatform
nsc edit operator --require-signing-keys --account-jwt-server-url nats://nats:4222

# SYS is auto-created by --sys. Capture id + JWT.
SYS_ID=$(nsc describe account SYS --field sub | tr -d '"')
nsc describe account SYS --raw > sys-account.jwt
echo -n "${SYS_ID}" > sys-account-id

# sys-admin: identity natsync uses to push tenant account JWTs.
nsc add user --account SYS --name sys-admin
nsc generate creds --account SYS --name sys-admin > sys-admin.creds

nsc describe operator --raw > operator.jwt

cd "${HERE}"

echo
echo "Platform identities written to ${OUT}/"
ls -la "${OUT}"
echo
echo "Next: ./deploy.sh"
echo "Then: cd tool && poetry run natsync apply ../tenants/manifests"
