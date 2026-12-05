#!/usr/bin/env bash
# The CD workflow's one step (.github/workflows/cd.yml): write the SSH key from the
# environment's secrets, then deploy/cd_deploy.sh. "Not set up" passes, so a repository
# without a staging or production server stays green.
set -euo pipefail

if [ -z "${SSH_KEY:-}" ] || [ -z "${DEPLOY_HOST:-}" ] || [ -z "${DEPLOY_USER:-}" ] || [ -z "${DEPLOY_URL:-}" ]; then
  echo "::notice::This environment is not set up (DEPLOY_SSH_KEY, DEPLOY_HOST, DEPLOY_USER, DEPLOY_URL)."
  echo "Nothing deployed. docs/deployment.md, \"CI/CD\", says how to set it up."
  exit 0
fi
if [ -z "${KNOWN_HOSTS:-}" ]; then
  echo "::error::Set DEPLOY_KNOWN_HOSTS (ssh-keyscan -H ${DEPLOY_HOST}) so the server's identity is checked."
  exit 1
fi

mkdir -p ~/.ssh && chmod 700 ~/.ssh
key=$(mktemp)
trap 'rm -f "$key"' EXIT
printf '%s\n' "$SSH_KEY" >"$key"
chmod 600 "$key"
printf '%s\n' "$KNOWN_HOSTS" >>~/.ssh/known_hosts

SSH_KEY_FILE="$key" bash "$(dirname "$0")/cd_deploy.sh"
