#!/usr/bin/env bash
# Continuous delivery: deploy one commit to a server over SSH, then check it (Week 14, D-083).
# Used by .github/workflows/cd.yml for staging and production; CI runs it against itself.
#
#   DEPLOY_HOST=staging.example.in DEPLOY_USER=deploy DEPLOY_DIR=lead-desk \
#   DEPLOY_REF=<commit> DEPLOY_URL=https://staging.example.in SSH_KEY_FILE=~/.ssh/deploy \
#   bash deploy/cd_deploy.sh
#
# Optional: DEPLOY_PORT (22), DEPLOY_FETCH=0 (the commit is already on the server),
# SMOKE_INSECURE=1 (a self-signed test certificate), SMOKE_EMAIL + SMOKE_PASSWORD (also sign in).
#
# 1. On the server: deploy/update.py --ref <commit> (backup, build, swap, health check, and an
#    automatic rollback when the new version does not become healthy - exit code 2).
# 2. From here: deploy/smoke.py against the public address, which must run that commit.
# 3. If the smoke test fails: deploy/update.py --rollback on the server, and fail.
set -euo pipefail

: "${DEPLOY_HOST:?}" "${DEPLOY_USER:?}" "${DEPLOY_REF:?}" "${DEPLOY_URL:?}" "${SSH_KEY_FILE:?}"
DIR=${DEPLOY_DIR:-lead-desk}
PORT=${DEPLOY_PORT:-22}
SSH=(ssh -i "$SSH_KEY_FILE" -p "$PORT" -o BatchMode=yes -o StrictHostKeyChecking=yes "${DEPLOY_USER}@${DEPLOY_HOST}")

case "$DEPLOY_REF" in
  *[!A-Za-z0-9._/-]*) echo "DEPLOY_REF has unexpected characters: $DEPLOY_REF" >&2; exit 2 ;;
esac
case "$DIR" in
  *[!A-Za-z0-9._/~-]*) echo "DEPLOY_DIR has unexpected characters: $DIR" >&2; exit 2 ;;
esac

fetch="--no-fetch"
if [ "${DEPLOY_FETCH:-1}" = "1" ]; then fetch=""; fi

echo "==> Deploying ${DEPLOY_REF} to ${DEPLOY_USER}@${DEPLOY_HOST}:${DIR}"
set +e
"${SSH[@]}" "cd ${DIR} && git fetch --quiet --tags origin 2>/dev/null; python3 deploy/update.py --ref ${DEPLOY_REF} ${fetch} --timeout 300"
code=$?
set -e
case $code in
  0) echo "==> Updated" ;;
  2) echo "==> The new version was not healthy; the server rolled itself back." >&2; exit 1 ;;
  *) echo "==> deploy/update.py stopped (exit code $code)." >&2; exit 1 ;;
esac

smoke=(python3 "$(dirname "$0")/smoke.py" "$DEPLOY_URL" --commit "$DEPLOY_REF")
if [ -n "${SMOKE_INSECURE:-}" ]; then smoke+=(--insecure); fi
if [ -n "${SMOKE_EMAIL:-}" ] && [ -n "${SMOKE_PASSWORD:-}" ]; then smoke+=(--sign-in); fi

echo "==> Checking ${DEPLOY_URL}"
if "${smoke[@]}"; then
  echo "==> ${DEPLOY_REF} is live on ${DEPLOY_URL}"
  exit 0
fi

echo "==> The smoke test failed: rolling back" >&2
"${SSH[@]}" "cd ${DIR} && python3 deploy/update.py --rollback" || echo "==> ROLLBACK FAILED: see the server" >&2
exit 1
