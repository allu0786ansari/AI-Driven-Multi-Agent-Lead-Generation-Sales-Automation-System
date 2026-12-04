# Running the lead desk for real (Week 11)

This guide takes the lead desk from "works on my PC" to a server your salespeople use every day:
HTTPS, backups that survive a dead disk, someone told when it stops, and updates that undo
themselves when they go wrong. Decisions behind it: D-058 to D-063 in DECISIONS.md.

There are two ways to run it. Pick one before you start.

| | A. Cloud server (recommended) | B. The office PC |
|---|---|---|
| What | A small rented Linux server with its own web address | The Windows PC it runs on today, with Docker Desktop |
| HTTPS | Caddy, automatic free certificate | ngrok static domain (as today) |
| Always on | Yes | Only while the PC is on and awake |
| AI model | A GPU server costs more; or run Ollama on the office PC and point the server at it | On the PC |
| Cost | About ₹800-2,500 a month without GPU | Electricity |
| Setup | `deploy/install.sh` (15 minutes) | `docker compose up -d` (as today) |

Customers write at night too. With B, nobody gets an answer while the PC sleeps; with A they do.

---

## A. Cloud server

### 1. What to rent

- **Ubuntu 24.04 LTS** (22.04 works too), 2 vCPU, 4 GB RAM, 40 GB disk. Without the AI model this is
  plenty for a shop with 10-20 salespeople: in the Week 11 load test, 10 salespeople working
  flat out got every dashboard answer within 38 ms (95th percentile), with no errors (RUNLOG Week 11).
- **The AI model** needs much more. An 8B model on CPU answers in 20-60 s; on a GPU in 2-5 s. Choose
  with `python -m scripts.evaluate` (Week 5). Either rent a GPU server, or keep Ollama on a PC in the
  shop and set `OLLAMA_BASE_URL` to it (through a private tunnel such as Tailscale; never open
  Ollama to the internet).
- **Answering several customers at once:** `WORKER_CONCURRENCY` (default 1) should match how many
  requests the model server runs in parallel (Ollama: `OLLAMA_NUM_PARALLEL`, typically 2-4 on one
  GPU). Measured with a 20-second model and 10 customers writing at once: the last waited 3 minutes
  at 1 and 1 minute at 4 (RUNLOG Week 11, load test).
- Any provider works: DigitalOcean, Hetzner, AWS Lightsail, Linode, Vultr, or an Indian one.
  Choose a region close to your customers (Mumbai, Bangalore or Singapore).

### 2. A web address

Buy a domain (or use one you have) and add an **A record** for a sub-domain, such as
`desk.yourshop.in`, pointing at the server's public IP address. Wait until
`nslookup desk.yourshop.in` shows that address.

### 3. Install

Sign in to the server with SSH, then:
```bash
git clone https://github.com/<you>/<repo>.git lead-desk
cd lead-desk
sudo bash deploy/install.sh
```
It asks for the domain and an email, installs Docker, opens only ports 22, 80 and 443, turns on
automatic security updates, writes `deploy/.env` and `backend/.env` (with new random secrets),
builds and starts everything, and creates the first admin account.

**Copy `BACKUP_ENCRYPTION_KEY` from `backend/.env` into your password manager now.** Without it,
nobody can read the off-site backups, including you.

### 4. Settings

Open `backend/.env` (`nano backend/.env`) and fill in what applies. Settings -> System in the
dashboard lists what is still missing under "Before real customers use it".

| Setting | What | Guide |
|---|---|---|
| `META_API_MODE=live`, Meta tokens | Connect WhatsApp, Instagram, Messenger | docs/meta_setup.md |
| `LLM_PROVIDER=ollama`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | The AI model | Week 5 RUNLOG |
| `ALERTS_MODE=live`, SMTP or Telegram | Alerts reach people | Week 3 RUNLOG |
| `OFFSITE_BACKUP`, `S3_*` | Encrypted backups off the server | below |
| `HEALTHCHECK_PING_URL` | Someone is told when it stops | below |
| `SMTP_*`, `EMAIL_FROM` | Invitations and password-reset codes | below, "Account emails" |

Then apply them:
```bash
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env up -d
```
If a setting would make it unsafe (for example `META_VERIFY_SIGNATURES=false`, or an off-site
backup without its key), the app refuses to start and says why:
`docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env logs app`.

### 5. Meta webhooks

In the Meta app, set the callback URLs to your domain, for example
`https://desk.yourshop.in/webhooks/whatsapp`, with the `META_VERIFY_TOKEN` from `backend/.env`
(docs/meta_setup.md). The certificate is a normal Let's Encrypt one, which Meta accepts.

---

## Off-site backups

The server backs up its database every day. Those backups are on the same disk. Off-site copies
are encrypted on the server (AES-256-GCM) before they leave, so the storage company cannot read
your customers' data.

**S3-compatible storage (recommended).** Any of these works; all have a small free tier or cost a
few rupees a month for a database this size:

| Provider | `S3_ENDPOINT_URL` | `S3_REGION` |
|---|---|---|
| Backblaze B2 | `https://s3.<region>.backblazeb2.com` (shown on the bucket page) | the region, e.g. `us-west-004` |
| Cloudflare R2 | `https://<account id>.r2.cloudflarestorage.com` | `auto` |
| Amazon S3 | (leave empty) | e.g. `ap-south-1` |
| Wasabi | `https://s3.<region>.wasabisys.com` | the region |

1. Create a **private** bucket.
2. Create a key that can only read and write that bucket.
3. In `backend/.env`:
   ```
   OFFSITE_BACKUP=s3
   S3_ENDPOINT_URL=...
   S3_REGION=...
   S3_BUCKET=yourshop-lead-desk
   S3_ACCESS_KEY_ID=...
   S3_SECRET_ACCESS_KEY=...
   ```
   `BACKUP_ENCRYPTION_KEY` was written by the installer; otherwise make one with
   `docker compose ... exec app python -m scripts.backup keygen`.
4. Restart (`up -d` as above). Then test it now:
   `docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env exec app python -m scripts.backup offsite`.

**A folder** (`OFFSITE_BACKUP=folder`): a network drive mounted on the server
(`OFFSITE_HOST_DIR` in `deploy/.env`), or on the office PC, a folder that Google Drive or OneDrive
syncs.

After that, a copy goes off the machine every day. Settings -> System shows when the last one
went. If a copy fails, the admins get an alert (once a day until it works).

**Restore drill (do it once a month, 5 minutes):**
```bash
C="docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env"
$C exec app python -m scripts.backup offsite-list
$C exec app python -m scripts.backup offsite-fetch app-20261205-013000.db   # downloads, decrypts, checks
```
"Downloaded, decrypted and checked" means you could restore it.

**Each copy also stores the audit log's fingerprint** (`fingerprints/` in the bucket). The admins
also get it by email every week. Keep those emails.

---

## Account emails (Week 13)

Invitations, password-reset codes and "your password was changed" notices are sent by email
whenever `SMTP_HOST` is set, also while `ALERTS_MODE=test`. Without SMTP, nobody can reset a
forgotten password themselves.

```
SMTP_HOST=smtp.yourmail.in
SMTP_PORT=587
SMTP_USERNAME=desk@yourshop.in
SMTP_PASSWORD=...
EMAIL_FROM=Lead desk <desk@yourshop.in>
```

- `EMAIL_FROM` is required once SMTP is set. Use an address on your own domain, and add the
  **SPF** and **DKIM** records your mail provider gives you, so the emails don't land in spam.
- Sending is retried after 1, 5, 15 and 60 minutes. Settings -> Go-live checklist -> Account
  emails shows anything stuck.
- `TEST_MAILBOX` (the `/mailbox` page that shows emails instead of sending them) is for testing
  only. The server refuses to start in production with it on.

## Phone notifications (Week 12)

Nothing to set up on the server: each salesperson opens the dashboard on their phone and turns
notifications on (docs/guide_salesperson.md). Two conditions:
- The dashboard must be on **https** (the cloud server, or the ngrok address on the office PC):
  browsers allow notifications only there.
- **iPhone:** iOS 16.4 or later, and the dashboard added to the Home Screen first.

The server sends them to Google's, Apple's, Mozilla's or Microsoft's push service, so the
firewall must allow outgoing https (it does by default).

---

## Knowing when it stops

1. **Uptime monitor (heartbeat).** Make a free check at healthchecks.io (or Uptime Kuma, Better
   Stack ...) that expects a ping every 5 minutes, with a 10-minute grace period. Put its ping URL in
   `HEALTHCHECK_PING_URL`. The server pings it while it is healthy. If the server, the machine or
   the internet connection dies, the pings stop and that service emails or texts you.
2. **Alerts from the server itself** (to every admin, by the alert channels):
   - an off-site backup failed;
   - 5 or more errors in 15 minutes (`ERROR_ALERT_THRESHOLD`);
   - the audit log was changed outside the dashboard;
   - the weekly audit fingerprint.
3. **Settings -> System**: every check in plain words, what is not set up yet, and the newest errors.
4. **`/api/health`** answers 503 when the server cannot work (no database, or background work stuck
   for 3 minutes). An external HTTP monitor can watch it too.

---

## Updating

```bash
cd ~/lead-desk
python3 deploy/update.py
```
It backs up, builds the new version while the old one keeps serving, swaps them, and waits for
the new one to be healthy. If it is not healthy, it puts back the previous code **and the database
from just before the update**, and starts the previous version again.

- **Exit 0:** updated.
- **Exit 1:** nothing changed (for example the build failed).
- **Exit 2:** it failed and was rolled back. Send the printed log to whoever maintains the code.
- **Exit 3:** the rollback failed too. See "Restore by hand".

`--ref v0.12.0` updates to a specific version; `--dry-run` shows the steps without doing them.

**Restore by hand** (exit 3, or to go back to an older backup):
```bash
C="docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env"
$C exec app python -m scripts.backup list
$C stop app
$C run --rm --no-deps app python -m scripts.backup restore app-20261205-101500.db --yes
$C up -d app
```

---

## B. The office PC (Windows, Docker Desktop)

Everything above works on the PC too, with these differences:

- **Start and HTTPS** stay as in docs/docker.md: `docker compose up -d --build` and the ngrok
  static domain.
- **Update:**
  `python deploy\update.py --compose docker-compose.yml --env-file ""` (from the project folder, in
  PowerShell).
- **Off-site backups:** `OFFSITE_BACKUP=folder` with a folder that Google Drive or OneDrive syncs.
  Mount it in docker-compose.yml under `volumes:` as `- C:/Users/you/Google Drive/lead-desk:/offsite`
  and set `OFFSITE_BACKUP_DIR=/offsite`. Or use S3 as above.
- **Keep the PC awake:** Settings -> System -> Power -> Sleep: Never (when plugged in).
  Restart Docker Desktop with Windows (Docker Desktop -> Settings -> General -> Start when you sign in).

---

## Security checklist (once)

- [ ] SSH: sign in with a key, not a password (`PasswordAuthentication no` in
      `/etc/ssh/sshd_config`). Only the person who maintains the server has the key.
- [ ] `backend/.env` is readable only by root (`chmod 600`; the installer does it). It holds every
      secret.
- [ ] A copy of `backend/.env` and `BACKUP_ENCRYPTION_KEY` is in a password manager.
- [ ] Two admin accounts in the dashboard, so one lost password does not lock you out.
- [ ] Salespeople use their own accounts (never shared), so the audit log says who did what.
- [ ] Settings -> Customer data: decide how long to keep customers who stop writing.
- [ ] The restore drill above worked once.

What the system itself does about security is in docs/security_review.md.

---

## Troubleshooting

| Symptom | Check |
|---|---|
| The browser says the certificate is not valid | DNS must point at this server and ports 80 and 443 must be open at the provider's firewall too. Look at `... logs caddy`. Let's Encrypt limits retries; after 5 failures wait an hour |
| "502 Bad Gateway" | The app is starting or stopped: `... ps`, `... logs app` |
| The app keeps restarting | `... logs app` shows "cannot start: ...": fix that setting in backend/.env |
| Settings -> System: "Background work: stuck" | Restart: `... restart app`. If it happens again, send the log |
| "Off-site copy: failing" | The error says why: wrong key or bucket name, or the folder is missing |
| Salespeople are signed out | They were signed out everywhere, or their password was reset. They sign in again |
