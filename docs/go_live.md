# Going live: your part, in order (Week 12)

Everything on the build side is done and tested (Weeks 1-12). What is left needs your accounts,
your money or your decisions. This is the order that wastes the least time: approvals take days,
so they start first.

At any point, **Settings -> Go-live checklist** (or `python -m scripts.golive` on the server) says
what is still missing, in plain words, with how to fix it. When it says **"Ready for real
customers"**, you are done.

Rough time: 1-3 weeks, mostly waiting for Meta.

---

## Step 1 - Start Meta's approvals (day 1, 1-2 hours, then waiting)

Guide: [meta_setup.md](meta_setup.md), sections 1, 4 and 5.

1. **Meta Business verification** (Business Settings -> Security Center). Upload the shop's
   registration documents. Takes 1-10 working days.
2. **A WhatsApp Business number** that is not used in the WhatsApp app (a new SIM, or move the
   existing number to the API). Submit the **display name** ("Sharma Kitchen"). Takes 1-3 days.
3. **Submit the 4 message templates** exactly as in meta_setup.md section 4. Takes minutes to 2 days.
   The values in `{{ }}` must match. The go-live checklist checks this against Meta.
4. **The opt-in tick box** on your lead form (section 5).

While you wait, do steps 2-5.

## Step 2 - The server (an afternoon)

Guide: [deployment.md](deployment.md).

1. Decide: **cloud server** (recommended; customers are answered at night too) or **the office PC**.
2. Cloud: rent Ubuntu 24.04 (2 vCPU, 4 GB), point a sub-domain (`desk.yourshop.in`) at it, then:
   ```bash
   git clone https://github.com/<you>/<repo>.git lead-desk && cd lead-desk
   sudo bash deploy/install.sh
   ```
3. **Copy `BACKUP_ENCRYPTION_KEY` (in `backend/.env`) into a password manager.**
4. Open `https://desk.yourshop.in` and sign in. Settings -> **System** shows the state.

## Step 3 - The AI model (1-2 hours plus a test)

1. Install Ollama where it will run (a GPU machine if you can: replies in 2-5 s instead of 20-60 s).
2. Collect 50-100 real customer messages (from your WhatsApp and Instagram) into
   `backend/data/eval/`. Then run `python -m scripts.evaluate` with 2-3 candidate models (Week 5
   RUNLOG). Choose the one with the best answers that is fast enough.
3. In `backend/.env`:
   - `LLM_PROVIDER=ollama`, `OLLAMA_BASE_URL` and `OLLAMA_MODEL`;
   - for Hindi and Tamil script, `EMBEDDING_PROVIDER=ollama` with `bge-m3`;
   - `WORKER_CONCURRENCY` set to what the model server runs in parallel (`OLLAMA_NUM_PARALLEL`;
     2-4 on one GPU).
4. The checklist times the model and says how long customers would wait in a rush.

## Step 4 - Alerts, backups, monitoring (1 hour)

1. **Alerts:** in `backend/.env` set `ALERTS_MODE=live`, plus SMTP for email (e.g. a Gmail app
   password or your domain's mail) and/or a Telegram bot (meta_setup.md section 8). Then each
   salesperson turns on **notifications on their phone**: You page -> Turn on for this device (on
   iPhone, first Share -> Add to Home Screen). The checklist names anyone no alert would reach.
2. **Off-site backups** to Backblaze B2, Cloudflare R2 or S3 (deployment.md). Then run the restore
   drill once.
3. **Uptime monitor:** a free healthchecks.io check; its URL in `HEALTHCHECK_PING_URL`.
4. **Account emails** (invitations, reset codes): SMTP in `backend/.env` plus `EMAIL_FROM`, an
   address on your own domain (deployment.md, "Account emails"). These are sent even while alerts
   are still in test mode.
5. **Optional, recommended** (Week 14): a staging server and automatic deployments (deployment.md,
   "Staging" and "CI/CD"), so each new version is tried on yesterday's data, anonymised, before the
   team gets it. Settings -> Errors and Settings -> Performance need nothing set up.

## Step 5 - The business in the dashboard (1 hour)

- **Products:** Products -> Import, from your real catalog (an Excel/CSV export works).
- **Settings:**
  - Business: the name the assistant uses.
  - Questions and scoring: what makes a lead hot for you.
  - Follow-ups: the offer text.
  - Who gets alerts.
- **Team:** add each salesperson and **a second admin**. Each gets an invitation email and
  chooses their own password. Set `WHATSAPP_DISPLAY_NUMBER` so their own WhatsApp links and QR codes work.
- **Settings -> Customer data:** decide how long to keep customers who stop writing (ask your
  lawyer).
- **Settings -> Privacy notice:** who customers contact about their data. Then read your notice at
  `https://<your address>/privacy`, have it reviewed, and use that address as the privacy link
  Meta's lead forms ask for.
- **Settings -> Before automation:** enter what you measured before (first-reply time, how many
  reply, how many buy). Analytics will compare.

## Step 6 - Connect Meta (when step 1 is approved, 1 hour)

Guide: meta_setup.md sections 2, 3 and 7.

1. **Tokens:** create a **system user** in Business Settings with a **permanent token** that has
   WhatsApp, Page and Instagram permissions. A token from Graph Explorer expires in hours.
2. **In `backend/.env`:**
   - `META_API_MODE=live`;
   - the tokens and IDs (`WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`,
     `WHATSAPP_BUSINESS_ACCOUNT_ID`, `META_PAGE_ID`, `META_PAGE_ACCESS_TOKEN`,
     `INSTAGRAM_ACCOUNT_ID`, `META_APP_SECRET`).

   Restart the server.
3. **Webhooks:** in the Meta app, set the three callback URLs to `https://desk.yourshop.in/...`
   with `META_VERIFY_TOKEN` (from `backend/.env`). Subscribe the Page and the WhatsApp account
   (section 3).
4. **Run Settings -> Go-live checklist.** Fix every red line.

## Step 7 - A pilot (2 weeks)

1. With **1-2 salespeople** and **a small ad budget** (a Click-to-WhatsApp ad and a lead form),
   test it yourself first: message the number from your own phone, comment on a post, fill in the
   form. Each must get an answer within a minute and show on the dashboard.
2. Every day, look at:
   - **Alerts -> "Not delivered"**;
   - **Settings -> System**;
   - the **Activity** page for anything "Failed";
   - **Analytics -> Costs** against Meta's invoice.
3. Ask the salespeople what is confusing (guide: [guide_salesperson.md](guide_salesperson.md)).
4. Then the whole team, and the full ad budget.

## When something is off

| Seen | Where to look |
|---|---|
| Customers get no answer | Activity page (did Meta's message arrive?), then Settings -> System (background work, AI model) |
| "Not delivered" alerts | The reason is in the alert; usually a template not approved, or the 24-hour window closed (a template is needed) |
| Nobody gets alerts | Go-live checklist -> Alerts |
| The server is down | The uptime monitor tells you; `docker compose ... logs app` says why |
| Anything else | The server log, with the trace ID from Settings -> System |

Guides for the people using it: [guide_salesperson.md](guide_salesperson.md) and
[guide_admin.md](guide_admin.md).
