#!/usr/bin/env bash
# Prepare a fresh Ubuntu 22.04 / 24.04 server and start the lead desk with HTTPS (Week 11).
#
#   git clone https://github.com/<you>/<repo>.git lead-desk && cd lead-desk
#   sudo bash deploy/install.sh
#
# Safe to run again: it only adds what is missing. What it does:
#   1. Installs Docker (from Docker's own repository), git, the firewall and automatic
#      security updates.
#   2. Firewall: only SSH, HTTP (80, for certificates and the redirect) and HTTPS (443).
#   3. Writes deploy/.env (your domain) and backend/.env (production values and new random
#      secrets) if they do not exist yet. Your Meta, alert and backup settings go in
#      backend/.env afterwards (docs/deployment.md).
#   4. Builds and starts the app behind Caddy, which gets the HTTPS certificate.
#   5. Creates the first admin account if there is none.
#
# DRY_RUN=1 prints the commands that change the system instead of running them.
# STAGING=1 sets up a staging copy instead (Week 14, D-082): APP_ENV=staging, test mode for
# Meta, a "Staging" banner, hidden from search engines. Use its own server and domain
# (e.g. staging.desk.yourshop.in), then fill it with: python -m scripts.staging_refresh
set -euo pipefail

cd "$(dirname "$0")/.."
REPO=$(pwd)
COMPOSE=(docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env)

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
run() {
  if [ -n "${DRY_RUN:-}" ]; then echo "  (dry run) $*"; else "$@"; fi
}
random() { python3 -c 'import secrets; print(secrets.token_urlsafe(48))'; }

# set_env FILE KEY VALUE: replace "KEY=..." or append it.
set_env() {
  local file=$1 key=$2 value=$3
  if grep -q "^${key}=" "$file"; then
    local tmp
    tmp=$(mktemp)
    awk -v k="$key" -v v="$value" 'BEGIN{FS=OFS="="} $1==k {print k "=" v; next} {print}' "$file" >"$tmp"
    cat "$tmp" >"$file" && rm -f "$tmp"
  else
    printf '%s=%s\n' "$key" "$value" >>"$file"
  fi
}

if [ "$(id -u)" -ne 0 ] && [ -z "${DRY_RUN:-}" ]; then
  echo "Run it with sudo: sudo bash deploy/install.sh" >&2
  exit 1
fi
if ! grep -qi ubuntu /etc/os-release 2>/dev/null; then
  echo "This script is for Ubuntu 22.04 or 24.04. On another system follow docs/deployment.md by hand." >&2
  [ -n "${DRY_RUN:-}" ] || exit 1
fi

say "1/5 Packages: Docker, git, firewall, automatic security updates"
if ! command -v docker >/dev/null 2>&1; then
  run apt-get update -q
  run apt-get install -y -q ca-certificates curl git ufw unattended-upgrades python3
  run install -m 0755 -d /etc/apt/keyrings
  run curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  run chmod a+r /etc/apt/keyrings/docker.asc
  # shellcheck source=/dev/null
  codename=$(. /etc/os-release && echo "${VERSION_CODENAME:-noble}")
  line="deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${codename} stable"
  if [ -n "${DRY_RUN:-}" ]; then echo "  (dry run) echo '$line' > /etc/apt/sources.list.d/docker.list"; else echo "$line" >/etc/apt/sources.list.d/docker.list; fi
  run apt-get update -q
  run apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
else
  echo "  Docker is already installed: $(docker --version)"
  run apt-get install -y -q git ufw unattended-upgrades python3
fi
# Security updates install themselves every day.
if [ -n "${DRY_RUN:-}" ]; then
  echo "  (dry run) write /etc/apt/apt.conf.d/20auto-upgrades"
else
  printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' \
    >/etc/apt/apt.conf.d/20auto-upgrades
fi

say "2/5 Firewall: SSH, 80 and 443 only"
run ufw allow OpenSSH
run ufw allow 80/tcp
run ufw allow 443/tcp
run ufw allow 443/udp
run ufw --force enable

say "3/5 Settings"
if [ ! -f deploy/.env ]; then
  read -r -p "  Domain for the dashboard (e.g. desk.yourshop.in): " domain
  read -r -p "  Your email (Let's Encrypt writes here about the certificate): " email
  cp deploy/.env.example deploy/.env
  set_env deploy/.env DOMAIN "$domain"
  set_env deploy/.env ACME_EMAIL "$email"
  if [ -n "${STAGING:-}" ]; then set_env deploy/.env APP_ENV staging; fi
  echo "  wrote deploy/.env"
else
  echo "  deploy/.env exists - kept"
fi
domain=$(grep '^DOMAIN=' deploy/.env | cut -d= -f2-)
if [ ! -f backend/.env ]; then
  cp backend/.env.example backend/.env
  if [ -n "${STAGING:-}" ]; then
    set_env backend/.env APP_ENV staging
    set_env backend/.env META_API_MODE fake  # a staging copy never messages anyone
  else
    set_env backend/.env APP_ENV production
  fi
  set_env backend/.env JWT_SECRET "$(random)"
  set_env backend/.env META_VERIFY_TOKEN "$(random)"
  set_env backend/.env DASHBOARD_URL "https://${domain}"
  set_env backend/.env BACKUP_ENCRYPTION_KEY "$(python3 -c 'import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
  chmod 600 backend/.env
  echo "  wrote backend/.env with new random secrets (JWT_SECRET, META_VERIFY_TOKEN, BACKUP_ENCRYPTION_KEY)"
  echo "  IMPORTANT: copy BACKUP_ENCRYPTION_KEY from backend/.env into your password manager now."
else
  echo "  backend/.env exists - kept"
fi
mkdir -p backend/secrets deploy/offsite
# The app runs as user 10001 inside the container.
run chown -R 10001:10001 deploy/offsite

ip=$(getent ahostsv4 "$domain" 2>/dev/null | awk 'NR==1{print $1}' || true)
echo "  ${domain} points at ${ip:-nothing yet}. It must be this server's public address for HTTPS to work."

say "4/5 Building and starting (the first build takes a few minutes)"
run "${COMPOSE[@]}" up -d --build

if [ -z "${DRY_RUN:-}" ]; then
  echo "  waiting for https://${domain}/api/health ..."
  ok=""
  for _ in $(seq 1 60); do
    if curl -fsS --max-time 5 "https://${domain}/api/health" >/dev/null 2>&1; then ok=1; break; fi
    sleep 5
  done
  if [ -z "$ok" ]; then
    echo "  Not reachable over HTTPS yet. Check: DNS (above), ports 80/443 open at your provider,"
    echo "  and the logs: ${COMPOSE[*]} logs caddy app"
  else
    echo "  https://${domain} is up"
  fi
fi

say "5/5 First admin account"
if [ -z "${DRY_RUN:-}" ]; then
  has_user=$("${COMPOSE[@]}" exec -T app python -m scripts.create_user --count 2>/dev/null || echo "?")
  if [ "$has_user" = "0" ]; then
    read -r -p "  Admin email: " admin
    read -r -p "  Business name: " business
    "${COMPOSE[@]}" exec app python -m scripts.create_user --email "$admin" --business-name "$business"
  else
    echo "  accounts exist (${has_user}) - skipped"
  fi
fi

say "Done."
cat <<EOF
  Dashboard:   https://${domain}
  Next:        docs/deployment.md - Meta, alerts, off-site backups, uptime monitor
  Health:      https://${domain}/api/health  (Settings -> System when signed in)
  Update:      python3 deploy/update.py
  Logs:        ${COMPOSE[*]} logs -f app
  Folder:      ${REPO}
EOF
