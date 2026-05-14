#!/usr/bin/env bash
# Bootstrap a decentralized-auth identity tree (operator -> accounts -> users)
# using `nsc` inside a Docker container, then write everything into a local
# _out/ directory. The deploy step (deploy.sh) turns these into k8s Secrets.
#
# Produces:
#   _out/operator.jwt
#   _out/sys-account.jwt           _out/sys-account-id
#   _out/app-account.jwt           _out/app-account-id
#   _out/users/<name>.creds        (publisher, subscriber, responder, requester)

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${HERE}/_out"

if [[ -d "${OUT}" ]]; then
  echo "_out/ already exists. Delete it to regenerate identities:  rm -rf ${OUT}"
  exit 0
fi

mkdir -p "${OUT}/users"

# nsc image bundles nsc + nats CLI. Run as the current uid so files are owned by the user.
NSC="docker run --rm -u $(id -u):$(id -g) -v ${OUT}:/work -w /work synadia/nats-box:latest"

# Use a self-contained NSC store inside _out so we don't touch the user's ~/.nsc
export NSC_HOME="/work/.nsc"

${NSC} sh -lc "
  set -euo pipefail
  export NSC_HOME=/work/.nsc
  export NKEYS_PATH=/work/.nkeys
  mkdir -p \$NSC_HOME \$NKEYS_PATH

  nsc add operator --generate-signing-key --sys --name DemoOp
  nsc edit operator --require-signing-keys --account-jwt-server-url nats://nats:4222

  # SYS account is created by --sys; capture its id and JWT.
  SYS_ID=\$(nsc describe account SYS --field sub | tr -d '\"')
  nsc describe account SYS --raw > sys-account.jwt
  echo -n \$SYS_ID > sys-account-id

  # Application account
  nsc add account --name APP
  APP_ID=\$(nsc describe account APP --field sub | tr -d '\"')
  nsc describe account APP --raw > app-account.jwt
  echo -n \$APP_ID > app-account-id

  # Users under APP, each with subject-scoped permissions
  nsc add user --account APP --name publisher  --allow-pub demo.events                   --deny-sub '>'
  nsc add user --account APP --name subscriber --allow-sub demo.events                    --deny-pub '>'
  nsc add user --account APP --name responder  --allow-sub demo.greet  --allow-pub '_INBOX.>'
  nsc add user --account APP --name requester  --allow-pub demo.greet  --allow-sub '_INBOX.>'

  for u in publisher subscriber responder requester; do
    nsc generate creds --account APP --name \$u > users/\$u.creds
  done

  nsc describe operator --raw > operator.jwt
"

echo
echo "Identities written to ${OUT}/"
ls -la "${OUT}"
echo
echo "Next: ./deploy.sh"
