# Run Log

Week-by-week record of what was built, how to run it on Windows, and the
test results at the time the week was published. Newest week at the bottom.

---

## Week 0 - Documents (2026-10-14)

- Proposal and technical spec, Revision 2, added under `docs/`.
- No code yet. Development starts in Week 1 on branch `week-1`.

---

## Week 1 - Foundations (2026-10-14) - branch `week-1`

### What was built

| Area | Files | Notes |
|---|---|---|
| App + settings | `backend/app/main.py`, `app/config.py`, `.env.example` | FastAPI app, settings from `backend/.env`, CORS for the Week 4 dashboard |
| Logging | `app/logging_config.py` | JSON or plain logs, trace ID per request and per event, phone/email masking |
| Database | `app/db/models.py`, `alembic/versions/0001_initial_schema.py` | All spec Section 4 tables + `users`; `user_id` on every table; SQLite now, Postgres later |
| Login | `app/auth/*` | bcrypt passwords, JWT; `POST /api/auth/login`, `GET /api/auth/me` |
| Webhooks | `app/webhooks/*` | Signature check, verification handshake, split body into events, store, de-duplicate, wake worker |
| Worker + router | `app/worker/processor.py`, `app/router/dispatcher.py` | DB-backed queue, retries with backoff, deterministic routing (no handlers yet - agents arrive in Week 2) |
| LLM | `app/llm/*` | `LLMClient` interface, Ollama client (JSON-schema output), fake client, structured output with one retry |
| Catalog | `app/catalog/loader.py`, `data/catalog.sample.json` | Validates and imports the catalog; re-import updates by `sku` |
| Tools | `scripts/create_user.py`, `load_catalog.py`, `simulate.py`, `llm_smoke.py` | Create login, import catalog, send signed fake Meta events, check the LLM |
| API | `app/api/system.py` | `GET /api/health`, `GET /api/events` |
| Docs | `docs/meta_setup.md`, `DECISIONS.md` D-001..D-006, spec Rev 3 | Template and opt-in drafts, Meta webhook settings |

### Test results (sandbox, before publishing)

- `pytest`: **100 passed** on Python 3.13.16 and on Python 3.11.17 (Linux).
  - test_webhooks 35, test_system 25, test_worker 11, test_auth 10, test_llm 10, test_catalog 9
- `ruff check` and `ruff format --check`: clean.
- Live run: migrations, user creation, catalog import (8 products), server
  started, handshake returned the challenge, wrong verify token gave 403.
  `python -m scripts.simulate all`:

```
whatsapp message     -> 200 stored 1        status sent/delivered/read -> 200 stored 1 each
ctwa ad message      -> 200 stored 1        lead form            -> 200 stored 1
whatsapp voice note  -> 200 stored 1        facebook comment     -> 200 stored 1
instagram comment    -> 200 stored 1        messenger message    -> 200 stored 1
instagram DM         -> 200 stored 1        instagram echo       -> 200 stored 1
facebook reaction    -> 200 skipped 1       duplicate (2nd)      -> 200 duplicates 1
bad signature        -> 401 Invalid signature
```
  `/api/events` then showed all 13 stored events processed by the live
  worker as `ignored` (expected: no agent handlers until Week 2).
- Bug found and fixed in the live run: log masking hid timestamps and parts
  of trace IDs (D-006); regression tests added.
- Not verifiable in the sandbox: real Meta/WhatsApp delivery, real Ollama,
  Windows itself. Steps 6-7 below verify these on your machine.

### Run it on Windows

**Prerequisites:** Python 3.11, 3.12 or 3.13 from python.org (tick "Add
python.exe to PATH" in the installer) and Git for Windows. All commands are
for PowerShell.

**1. Get the code**
```powershell
git clone https://github.com/allu0786ansari/AI-Driven-Multi-Agent-Lead-Generation-Sales-Automation-System.git
cd AI-Driven-Multi-Agent-Lead-Generation-Sales-Automation-System
git checkout week-1          # or stay on main once the Week 1 PR is merged
cd backend
```

**2. Create the virtual environment and install**
```powershell
py -3.12 -m venv .venv        # use -3.11 or -3.13 if that is what you installed
.\.venv\Scripts\Activate.ps1
# If PowerShell blocks the script:  Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

**3. Configure**
```powershell
copy .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"   # copy the output
notepad .env
```
In `.env` set `JWT_SECRET` to the generated value. For now set
`META_APP_SECRET` and `META_VERIFY_TOKEN` to any values you like (replace
them with the real Meta values in step 7). Keep `LLM_PROVIDER=fake` until
Ollama is installed.

**4. Database, login, catalog**
```powershell
python -m alembic upgrade head
python -m scripts.create_user --email you@example.com --business-name "Your Store" --product-category "Kitchen appliances"
python -m scripts.load_catalog
```
Expected: `Running upgrade -> 0001, initial schema`, `Created user ...`,
`Imported: 8 created, 0 updated, 0 unchanged.`

**5. Run the tests**
```powershell
python -m pytest
```
Expected: `100 passed`.

**6. Start the server and send simulated Meta events**
```powershell
python -m uvicorn app.main:app --reload
```
Open a second PowerShell window:
```powershell
cd <repo>\backend
.\.venv\Scripts\Activate.ps1
python -m scripts.simulate all
```
Expected: the same lines as in "Test results" above, ending with
`bad signature -> 401`. Then open http://127.0.0.1:8000/docs, click
**Authorize**, log in with your email and password, and run `GET /api/events`:
13 events, all `ignored`.

**7. (When ready) Ollama and real Meta webhooks**
- Ollama: see `docs/meta_setup.md` section 6, then
  `python -m scripts.llm_smoke` and `GET /api/health?deep=true` (`"llm": "ok"`).
- Public HTTPS for Meta: install ngrok, run `ngrok config add-authtoken <token>`,
  claim your free static domain in the ngrok dashboard, then
  `ngrok http --url=<your-domain>.ngrok-free.app 8000`.
  Put the real `META_APP_SECRET` and your `META_VERIFY_TOKEN` in `.env`,
  restart the server, and configure the three callback URLs from
  `docs/meta_setup.md` section 3. Meta's "Verify and save" must succeed, and
  test events from the App Dashboard must appear in `GET /api/events`.

### Troubleshooting

| Symptom | Fix |
|---|---|
| `Database tables not found` | Run `python -m alembic upgrade head` from the `backend` folder |
| Simulator gets `401 Invalid signature` | Server and simulator read the same `.env`; restart the server after editing `.env` |
| `Cannot reach http://127.0.0.1:8000` | Start the server first (step 6), or use `--url` if you changed the port |
| Port 8000 already in use | `python -m uvicorn app.main:app --port 8001` and `simulate --url http://127.0.0.1:8001` |
| Meta "Verify and save" fails | `META_VERIFY_TOKEN` in `.env` must match the dashboard exactly; ngrok must be running |

### Your actions this week (Day-1 track)
See `docs/meta_setup.md`: business verification, WhatsApp number and display
name, template submission, lead-form opt-in wording. Tell me which customer
languages to support and your real catalog format before Week 2.

### Next: Week 2
RAG over the catalog (embedding model chosen on an evaluation slice),
price/stock guardrails, Send Gate, CTWA instant reply, lead form -> Graph API
fetch -> template send, WhatsApp status handling.

---

## Week 2 - RAG, Send Gate, instant replies (2026-10-14) - branch `week-2`

### What was built

| Area | Files | Notes |
|---|---|---|
| Product search (RAG) | `app/rag/*` | Embeddings (built-in hashing or Ollama), vectors stored in the database, auto re-embed of changed products, hybrid ranking, budget filters ("under 5000", "5k tak") |
| Search quality check | `scripts/eval_retrieval.py`, `data/eval/retrieval_eval.sample.jsonl` | Top-1 / top-3 / MRR per language for any embedding model |
| Guardrails | `app/agents/guardrails.py` | Price/stock/name placeholders filled from the catalog; checks every number and claim in a reply |
| Replies | `app/agents/responder.py`, `app/agents/engage.py` | Grounded product answers; catalog-only fallback; opt-out words; voice-note/photo handoff |
| Capture Agent | `app/agents/capture.py` | Phone normalization, lead matching, CTWA ad attribution, lead-form fields and opt-in with consent record |
| Send Gate + outbox | `app/messaging/*` | All window/consent/takeover/cost rules; messages sent after the agent's transaction commits; retries; never double-sends |
| Meta clients | `app/integrations/*` | WhatsApp Cloud API sender and lead fetch, each with a fake for testing (`META_API_MODE`) |
| Handlers | `app/handlers/*` | WhatsApp message, WhatsApp delivery status, lead form |
| API | `app/api/leads.py` | `GET /api/leads`, `GET /api/leads/{id}`, `GET /api/products/search` |
| Database | `alembic/versions/0002_*` | Outbox fields, `ctwa_message_at`, `result_note`, `product_embeddings` |
| Docs | spec Rev 4, proposal Rev 3, DECISIONS D-007..D-014 | |

### What now happens, end to end

- **Customer taps a Click-to-WhatsApp ad and asks about a product** → lead created with the ad ID → product search → reply with real prices → sent free (72h free entry window opened).
- **Lead form with the WhatsApp box ticked** → form answers fetched from Meta → lead + consent record → `lead_form_welcome` template sent (marketing, ~₹0.86).
- **Lead form without the box ticked** → lead saved, nothing sent.
- **Any WhatsApp question** → grounded reply inside the 24h window (service rate ~₹0.12).
- **"STOP"** → opted out, one confirmation, silence afterwards.
- **Voice note / photo** → "a team member will reply" + handed to a person; the AI stays silent for that lead.
- **Delivery receipts** → message moves to delivered/read/failed; free messages get cost 0.

Instagram/Facebook comments and DMs are still stored but not answered (Week 3).

### Test results (sandbox, before publishing)

- `pytest`: **186 passed** on Python 3.13.16 and 3.11.17 (100 from Week 1 + 86 new).
  - test_webhooks 35, test_system 25, test_rag 23, test_send_gate 18, test_capture 15, test_flows 15, test_guardrails 15, test_worker 11, test_auth 10, test_llm 10, test_catalog 9
  - 5 Week 1 tests were updated because they assumed no event handlers existed (now WhatsApp messages are handled); their checks are otherwise unchanged.
- `ruff check` / `ruff format --check`: clean.
- **Migration on real data**: the Week 1 sandbox database (1 user, 8 products, 14 events) upgraded `0001 -> 0002` without loss.
- **Search quality** (`python -m scripts.eval_retrieval`, built-in hashing embedder):

```
language   queries   top-1   top-3    MRR
en              10    100%    100%   1.00
hi               4     25%     75%   0.48
hinglish         6    100%    100%   1.00
ta               4     25%     50%   0.46
tanglish         4    100%    100%   1.00
ALL             28     79%     89%   0.85
```
  Devanagari and Tamil script need a multilingual model - see step 5 below.
- **Live run** (`simulate all`): every scenario returned the expected status; conversations checked in the database:
  - CTWA lead `+919876543211`: source `ctwa_ad`, ad ID recorded, reply listed both air fryers with ₹6,799 / ₹4,999, billed `free_entry` ₹0, free window open 72h.
  - Hinglish "induction chulha 3000 tak milega?": budget filter applied, reply offered the ₹2,699 cooktop only.
  - Lead form: welcome template sent with `Form | Air Fryers`, ₹0.8631; no-opt-in form: nothing sent.
  - STOP: opted out + confirmation; voice note: holding reply + handoff; duplicate delivery: one reply.
- **Bugs found in the live run and fixed:**
  1. Simulator sent the CTWA test from the same number as the plain WhatsApp test, hiding the ad attribution - now uses its own number.
  2. Simulated delivery receipts claimed every message was billed as "service", which relabelled the marketing template - receipts no longer include billing info unless asked; regression test added.

### Run it on Windows

Start from your Week 1 setup (`backend` folder, virtual environment active).

**1. Get Week 2**
```powershell
git checkout main
git pull                      # after merging the Week 2 PR; or: git checkout week-2
pip install -r requirements-dev.txt
```

**2. Add the new settings**
Open `.env.example`, copy the block under `# ---- Week 2 ----` to the end of
your `.env`, and set `BUSINESS_NAME`. Keep `META_API_MODE=fake` for now:
messages are recorded in the database, nothing goes to WhatsApp.

**3. Upgrade the database and build the search index**
```powershell
python -m alembic upgrade head          # Running upgrade 0001 -> 0002
python -m scripts.load_catalog          # ... Search index (hashing-v1-512): 8 embedded
python -m pytest                        # 186 passed
```

**4. Try the flows**
```powershell
python -m uvicorn app.main:app --reload
# second window:
python -m scripts.simulate all
python -m scripts.simulate whatsapp --phone 919811112222 --text "induction chulha 3000 tak milega?"
```
Then in http://127.0.0.1:8000/docs (Authorize first): `GET /api/leads`, open a
lead with `GET /api/leads/{lead_id}` to see the conversation, and try
`GET /api/products/search` with `q = air fryer under 6000`.

**5. Choose the embedding model (needs Ollama, about 1.2 GB download)**
```powershell
ollama pull bge-m3
python -m scripts.eval_retrieval --provider ollama --model bge-m3 --show-misses
ollama pull nomic-embed-text
python -m scripts.eval_retrieval --provider ollama --model nomic-embed-text
```
Pick the model with the best `ALL` and per-language top-3, then in `.env`:
`EMBEDDING_PROVIDER=ollama`, `EMBEDDING_MODEL=<model>`, and run
`python -m scripts.load_catalog` again. Send me the two result tables.
Better still: replace the queries in `data/eval/retrieval_eval.sample.jsonl`
with 30-50 real customer messages first.

**6. Real AI replies (needs Ollama chat model from Week 1)**
`LLM_PROVIDER=ollama` in `.env`, restart the server, run
`python -m scripts.simulate whatsapp --text "6 litre air fryer kitne ka hai?"`.
The reply should now be written by the model (still with catalog prices). If
the model's reply fails the checks, you will see the catalog-only reply and
the reason in `GET /api/events` (`result_note`).

**7. Real WhatsApp (when your Meta app and number are ready)**
In `.env`: `META_API_MODE=live`, `WHATSAPP_ACCESS_TOKEN`,
`WHATSAPP_PHONE_NUMBER_ID`, `META_PAGE_ACCESS_TOKEN`, and your real
`META_APP_SECRET`. With ngrok running (Week 1 step 7), message your business
number from your own phone: you should get the reply within seconds. Lead
forms need the `lead_form_welcome` template approved first.

### Troubleshooting

| Symptom | Fix |
|---|---|
| Every reply is "Here are the options that match: ..." | Expected with `LLM_PROVIDER=fake`. With Ollama, check `result_note` in `GET /api/events` for the reason |
| Reply says "A member of our team will reply" and the AI then stays silent | No product matched and the LLM failed, or the customer sent media / asked for a person. The lead has `is_human_takeover = true`; Week 4 adds the "release" button |
| `eval_retrieval` says "Embedding failed" | Start Ollama and `ollama pull <model>` |
| Live mode: message `failed` with code 131047 | More than 24h since the customer's last message - free-form not allowed; a template is needed |
| Live mode: lead form event `failed` | Check `META_PAGE_ACCESS_TOKEN` has `leads_retrieval`; see the error in `GET /api/events` |

### Your actions this week
- Run steps 1-4, and step 5 if Ollama is installed; send me the eval tables.
- Confirm customer languages and, if possible, 30-50 real past customer messages (they make step 5 meaningful).
- Template approval and business verification from `docs/meta_setup.md` (still pending on Meta's side).

### Next: Week 3
Comment-to-lead (one private reply per comment), Instagram/Messenger DM
conversations, Qualify Agent (slot extraction + scoring rubric), hot-lead
alerts by email/Telegram, Google Sheets mirror.

---

## Week 3 - Comments, DMs, qualification, alerts, Sheets mirror (2026-10-14) - branch `week-3`

### What was built

| Area | Files | Notes |
|---|---|---|
| Comment-to-lead | `app/agents/comments.py` | Intent (LLM + rules), one private reply ending with a question, public reply, spam hidden, complaints handed off |
| Instagram / Messenger | `app/agents/capture.py`, `app/handlers/meta.py`, `app/integrations/meta_messaging.py` | DM leads, private replies, Messenger ID linked from the private reply, 24h DM window, 7-day private-reply window |
| One flow for all channels | `app/agents/engage.py` | Opt-out, takeover, "call me" handoff, media handoff, product reply + next question |
| Qualify Agent | `app/qualify/*` | Details from LLM + rules, scoring rubric, hot/warm/cold, next question, summary; rules editable per business |
| Post/ad -> product links | `app/catalog/links.py` | "How much is this?" under a linked post/ad gets that product's price |
| Alerts | `app/alerts/*` | Hot lead / handoff / customer replied; log mode, email, Telegram; never sent twice |
| Lead mirror | `app/sheets/mirror.py` | CSV (opens in Excel) or Google Sheet via service account; rewritten only on change |
| API | `app/api/leads.py` | `GET/PUT /api/settings/qualification`, `GET/PUT /api/settings/content-products`, `GET /api/notifications`; lead detail shows score, rationale, details |
| Database | `alembic/versions/0003_*` | `business_settings`, `notifications`, `leads.facebook_user_id` |
| Docs | spec Rev 5, proposal Rev 4, DECISIONS D-015..D-021, meta_setup sections 7-9 | |

### What now happens

- **Instagram comment "price?"** → lead (Instagram ID = their DM ID) → one private DM with prices, ending with a question → public reply "We've sent you a message" → when they answer in DMs the same lead continues.
- **Facebook comment** → same, through Messenger; their Messenger ID is learned from the private reply so the conversation stays one lead.
- **Spam comment** → hidden. **Compliment/emoji** → ignored. **Complaint** → "sorry, a person will message you" + handed off + alert.
- **Every message** updates product, quantity, budget, timeline, city, intent → score 0-100 → hot (>= 70) / warm (>= 40) / cold. Each reply ends with the next unanswered question.
- **Lead turns hot** → alert once. **"Call me" / voice note / complaint** → handed to a person + alert. **Customer writes during a takeover** → alert, AI stays quiet.
- **Lead mirror** → `backend/data/leads_mirror.csv` refreshed every 60 s when something changed.

### Test results (sandbox, before publishing)

- `pytest`: **245 passed** on Python 3.13.16 and 3.11.17 (186 from Weeks 1-2 + 59 new).
  - test_webhooks 35, test_comments_dms 29, test_system 25, test_rag 23, test_send_gate 18, test_qualify 17, test_capture 15, test_flows 15, test_guardrails 15, test_worker 11, test_auth 10, test_llm 10, test_alerts_sheets 9, test_catalog 9, test_flows_week3 4
  - 4 earlier tests were updated because their expectation changed by design: Instagram is now supported (send gate reason), every event type now has a handler (2 worker tests), the Instagram comment in the events API test is now processed.
- `ruff check` / `ruff format --check`: clean.
- **Migration on real data**: Week 2 sandbox database (7 leads, 14 messages, 32 events, 8 vectors) upgraded `0002 -> 0003` without loss.
- **Live run** (`simulate all` with the new scenarios), checked in the database:
  - IG hot conversation (`priya_k`): comment → private + public reply → 2 DMs → score 100, **hot**, alert logged. Summary: "Wants: Air Fryers · Qty 2 · Budget ₹15,000 · Timeline: now · City: Chennai".
  - WhatsApp hot conversation: score 100, hot, alert; summary with the exact 6L model.
  - Spam comment hidden; Facebook complaint: apology private reply + handoff alert; "Can someone call me please?": short reply + handoff alert; Messenger ID linked from the private reply.
  - CSV mirror: 17 leads, 22 columns, UTF-8 BOM present.
- **Found in the live run and fixed** (regression tests added for each):
  1. "How much is this?" under an ad got only a generic reply → post/ad → product links (D-018).
  2. A "nothing within the stated budget" note appeared when the message named no product at all.
  3. Instagram comments were time-stamped when processed, not when Meta delivered them, so they sorted after later DMs.
  4. (Found by the tests before the run) the reply asked "Which product are you interested in?" right after the customer named one, and "ok thanks" from a hot lead caused an unnecessary handoff → next question now considers the product search, and product-less messages use the earlier interest (D-021).

### Run it on Windows

**1. Get Week 3** (after merging the Week 3 PR, or `git checkout week-3`)
```powershell
git checkout main
git pull
pip install -r requirements-dev.txt     # adds the cryptography package (Google Sheets signing)
```

**2. Settings** - copy the `# ---- Week 3 ----` block from `.env.example` to the end
of your `.env`. Defaults are safe: alerts only logged, mirror written as CSV.

**3. Upgrade and test**
```powershell
python -m alembic upgrade head      # Running upgrade 0002 -> 0003
python -m pytest                    # 245 passed
```

**4. Try it**
```powershell
python -m uvicorn app.main:app --reload
# second window:
python -m scripts.simulate ig-hot
python -m scripts.simulate wa-hot
python -m scripts.simulate fb-complaint
python -m scripts.simulate ig-spam
python -m scripts.simulate human
```
Then in http://127.0.0.1:8000/docs (Authorize first):
- `GET /api/leads` - the hot leads show `status: hot` and a summary
- `GET /api/notifications` - hot-lead and handoff alerts
- `GET /api/settings/qualification` - change questions/weights with `PUT`
- open `backend\data\leads_mirror.csv` in Excel (close it again before the next refresh)

**5. Link a post or ad to a product** - in `/docs`, `PUT /api/settings/content-products`
with `{"links": {"17900000000000042": "AF-6L-WIN"}}`, then
```powershell
python -m scripts.simulate ig-comment --media 17900000000000042
```
`GET /api/leads` shows the commenter interested in the 6L air fryer, and the
private reply (in the lead detail) lists its price. With real Instagram, use the
media ID shown in the lead's source detail.

**6. Real alerts** - follow `docs/meta_setup.md` section 8 (Telegram takes 2
minutes), set `ALERTS_MODE=live`, restart the server, then
```powershell
python -m scripts.simulate human --lead-phone 919811199999
```
A "Needs a person" alert arrives in Telegram/email. Use a new `--lead-phone`
each time (a lead already handed to a person does not alert again for the
same reason).

**7. Real Instagram/Messenger** (Meta app ready) - `docs/meta_setup.md` section 7,
`META_API_MODE=live`, comment "price?" on your own post from another account.

**8. Google Sheet instead of CSV** - `docs/meta_setup.md` section 9.

### Troubleshooting

| Symptom | Fix |
|---|---|
| Comment got the generic "What would you like to know" reply | Post not linked to a product (see step 5), or no product words in the comment |
| Lead stays cold although the customer gave details | Check `GET /api/leads/{id}` → `qualify_slots` and `score_rationale`; adjust weights with `PUT /api/settings/qualification` |
| `leads_mirror.csv` not updating | It is open in Excel (Windows locks it); close it, it refreshes within a minute |
| No Telegram alert | `ALERTS_MODE=live`, `ALERT_CHANNELS` includes `telegram`, you messaged the bot once; errors appear in `GET /api/notifications` |
| Live Instagram send fails with a permissions error | Check `instagram_manage_messages` / comment permissions and "Connected tools" in the Instagram app |

### Your actions this week
- Steps 1-4 on your PC; tell me if anything fails.
- Decide what makes a lead "hot" for your business; I can set the defaults for you if you tell me (e.g. "budget above ₹5,000 and buying this week").
- Set up Telegram alerts (section 8) - it is the quickest way to see the system working for you.

### Next: Week 4
React dashboard: lead inbox and detail, take over / release, manual messages
through the Send Gate, live notifications, settings pages (qualification,
post/ad links).

---

## Week 4 - Dashboard (2026-10-15) - branch `week-4`

### What was built

| Area | Files | Notes |
|---|---|---|
| Dashboard | `frontend/` | React 19 + Vite + TypeScript + Tailwind 4; sign-in, Leads, Alerts, Products, Settings, Activity; works on a phone |
| Lead inbox | `frontend/src/pages/Inbox.tsx`, `app/api/leads.py` | Views Needs you / Open / All / Closed with counts, search, channel filter, last message, unread alerts, who is handling it |
| Lead page | `frontend/src/pages/lead/*` | Conversation across channels with the assistant's, your and automatic messages told apart; score and why; what the customer told us; take over / hand back; mark as Contacted / Bought / Lost; assign |
| Replying | `app/leads/service.py`, `app/api/leads.py`, `Composer.tsx` | Free text while the window is open, approved template otherwise, nothing if opted out; through the Send Gate; replying takes over automatically; never sent twice |
| Live updates | `app/api/ws.py`, `frontend/src/lib/live.ts` | `WS /ws/notifications`; new alerts appear as toasts, lists refresh without reloading |
| Alerts page | `app/api/notifications.py` | All alerts, unread first; opening a lead marks its alerts read |
| Products | `app/api/products.py`, `Products.tsx` | Add, edit, delete; "Check what the assistant finds" |
| Settings | `app/api/settings_api.py`, `Settings.tsx` | Questions, score weights, hot/warm thresholds, post/ad links, system health |
| Templates | `app/api/templates.py` | From Meta when live (needs `WHATSAPP_BUSINESS_ACCOUNT_ID`), from `.env` otherwise |
| Serving | `app/web.py` | FastAPI serves the built dashboard at `/` (one address for dashboard, API and webhooks) |
| Database | `alembic/versions/0004_lead_activity.py` | `lead_activity` (status, assign, take over, hand back, manual message) |
| Demo data | `scripts/simulate.py demo` | 8 customers on all channels: hot Instagram lead, WhatsApp ad lead, voice note, Facebook complaint, Messenger, spam |
| Docs | spec Rev 6, proposal Rev 5, DECISIONS D-022..D-028 | |

### Test results (sandbox, before publishing)

- `pytest`: **274 passed** on Python 3.13.16 and 3.11.17 (245 from Weeks 1-3 + 29 new).
  - test_webhooks 35, test_comments_dms 30, test_system 25, test_qualify 24, test_rag 23, test_dashboard_api 21, test_send_gate 18, test_capture 15, test_flows 15, test_guardrails 15, test_worker 11, test_auth 10, test_llm 10, test_alerts_sheets 9, test_catalog 9, test_flows_week3 4
  - `test_dashboard_api` covers the inbox views and counts, reply options, manual WhatsApp and Instagram messages, template rules, take over / hand back, another business's lead (404), alerts read, product editing, templates from Meta, the WebSocket (including a bad token), and dashboard serving (including attempts to read files outside it).
- `ruff check` / `ruff format --check`: clean.
- Dashboard: `npm run typecheck` clean, **30 unit tests passed** (Vitest), production build 367 kB JavaScript (113 kB gzipped).
- **Browser test** (Playwright, Chromium, 1440x900 and a 390x844 phone), **7 passed** against a server loaded with the demo:
  wrong password message; inbox puts hot and handed-over leads first; hot Instagram lead: read, take over, reply, hand back, mark as Bought; a WhatsApp "call me" arrives while the inbox is open and appears live with a toast; add a product and the assistant finds it; change the hot threshold and see it saved; phone: inbox, conversation, details, no sideways scrolling.
- **Migration on real data**: the Week 3 sandbox database (18 leads, 55 messages, 9 alerts, 57 events) upgraded `0003 -> 0004` without loss.
- **Found by reading the browser screenshots and fixed** (regression tests for each, D-028):
  1. Meena's budget message ("Budget 15000. Coimbatore delivery this week?") was answered with a kettle.
  2. "Need 2, one for my mother" was not read as a quantity, so the assistant kept asking how many.
  3. A reply showed above the voice note it answered (sorting by timestamp text).
  4. Instagram DM customers showed as "Unnamed customer".
  5. A lead the assistant handed over said "You're handling this" to everyone.
  6. Narrow-width layout: the "Mark as" menu stretched to full width and cut the customer's name; toasts covered the Send button.
  7. `GET /api/events` did not return `result_note`, which earlier run logs refer to.

### Run it on Windows

**1. Get Week 4** (after merging the Week 4 PR, or `git checkout week-4`)
```powershell
git checkout main
git pull
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt     # no new Python packages this week
```

**2. Install Node.js** (once) - the 24 LTS installer from https://nodejs.org, or
```powershell
winget install OpenJS.NodeJS.LTS
```
Close and reopen PowerShell, then `node --version` should show v22.12 or newer.

**3. Settings** - copy the `# ---- Week 4 ----` block from `.env.example` to the
end of your `.env`, and change `DASHBOARD_URL` to `http://127.0.0.1:8000`
(remove the `/docs` from Week 3) so alert messages link to the lead's page.

**4. Upgrade and test the backend**
```powershell
python -m alembic upgrade head      # Running upgrade 0003 -> 0004, lead activity
python -m pytest                    # 274 passed
```

**5. Build the dashboard** (again after every update)
```powershell
cd ..\frontend
npm ci                              # first time ~1 minute
npm test                            # 30 passed
npm run build                       # writes frontend\dist
cd ..\backend
```

**6. Use it**
```powershell
python -m uvicorn app.main:app --reload
# second window (backend folder, venv active):
python -m scripts.simulate demo
```
Open http://127.0.0.1:8000 and sign in with the account you created in Week 1
(`scripts.create_user`). Try:
- **Leads → Needs you**: meena.cooks (hot, 100), Rahul Sharma (complaint), Lakshmi R (voice note).
- Open **meena.cooks**: the score and why on the right; **Take over**, write a reply, **Send**; then **Hand back to assistant**; **Mark as… → Bought** moves her to Closed.
- Open **Arjun Mehta** (WhatsApp ad): free text is allowed and the window countdown shows; **Send an approved template instead** shows the template form.
- Keep the inbox open and run `python -m scripts.simulate human --lead-phone 919811155555` in the second window: a "Needs a person" toast appears without reloading (use a new number each time).
- **Products**: add or edit a product, then type a customer message under "Check what the assistant finds".
- **Settings**: change the questions, weights or "Hot from", link a post to a product.
- **Activity**: every webhook event and what happened to it.
- On your phone (same Wi-Fi): start the server with `--host 0.0.0.0`, allow it in the Windows firewall prompt, open `http://<your PC's IP>:8000`. Through your ngrok domain the dashboard works from anywhere (sign-in required).

**7. Optional: work on the dashboard with instant reload**
```powershell
cd ..\frontend
npm run dev                          # http://127.0.0.1:5173, uses the backend on :8000
```

**8. Optional: run the browser tests** - they change data, so use a separate
test database:
```powershell
# window 1 (backend folder)
$env:DATABASE_URL = "sqlite:///data/e2e.db"
python -m alembic upgrade head
python -m scripts.create_user --email owner@store.test --business-name "Sharma Kitchen Store" --password sandbox-pass-123
python -m scripts.load_catalog
python -m uvicorn app.main:app
# window 2 (backend folder)
$env:DATABASE_URL = "sqlite:///data/e2e.db"
python -m scripts.simulate demo
# window 3 (frontend folder)
npx playwright install chromium      # once
$env:E2E_META_APP_SECRET = "<META_APP_SECRET from your backend\.env>"
npm run e2e                          # 7 passed; screenshots in frontend\e2e\screenshots
```
Delete `backend\data\e2e.db` afterwards. Open a new window (or
`Remove-Item Env:DATABASE_URL`) before using your real database again.

### Troubleshooting

| Symptom | Fix |
|---|---|
| http://127.0.0.1:8000 says "The dashboard is not built yet" | Step 5 (`npm ci`, `npm run build` in `frontend`) |
| `npm ci` warns about an unsupported engine, or the build fails on Node | Install Node 24 LTS (step 2) and reopen PowerShell |
| `npm` is not recognized | Reopen PowerShell after installing Node; check "Add to PATH" in the installer |
| Bottom-left says "Offline - refreshing every 30 s" | The server restarted or the connection dropped; it reconnects by itself. Through ngrok, WebSockets work on the same domain |
| Send button replaced by "Needs a template" | The WhatsApp 24-hour window is closed; use "Send an approved template instead" |
| No templates to choose | Template names come from `TEMPLATE_*` in `.env`; with `META_API_MODE=live` set `WHATSAPP_BUSINESS_ACCOUNT_ID` to list the approved ones from Meta |
| Alert links open the API docs | `DASHBOARD_URL` still ends with `/docs` (step 3) |
| Dashboard looks old after an update | Run `npm run build` again, then Ctrl+F5 |
| Sign-in fails with the right password | Is it the account from `scripts.create_user` in the database the server uses? (`DATABASE_URL` left set from step 8?) |

### Your actions this week
- Steps 1-6 on your PC; tell me if anything fails or looks wrong (a screenshot helps).
- Use the dashboard as the salesperson would for a day of demo messages: what is missing, what is confusing, what should be first?
- Look up your WhatsApp Business Account ID (Meta Business Settings) for the template list.

### Next: Week 5
Nurture follow-ups (opted-in leads only, capped), opt-out across channels and
languages, erase a lead's personal data, analytics and costs page, and the
full evaluation run.

---

## Week 5 - Follow-ups, consent, erasure, analytics, evaluation (2026-10-18) - branch `week-5`

### What was built

| Area | Files | Notes |
|---|---|---|
| Follow-ups (Nurture Agent) | `app/nurture/*`, `app/worker/processor.py` | Approved templates for customers who agreed to offers and went quiet: day 2 / 5 / 10, business hours only, stop when the customer writes, at most 6 per customer, never twice |
| Consent | `app/agents/consent.py`, `app/agents/engage.py`, `app/messaging/send_gate.py` | Opt-out in English, Hindi, Hinglish, Tamil, Tanglish and the template's stop button; START opts back in; the assistant asks once for WhatsApp opt-in; customers who opted out are still answered when they write |
| Complaints in DMs | `app/qualify/slots.py`, `app/agents/engage.py` | "It stopped working", "my order hasn't arrived": apology, a person takes over, alert |
| Erase personal data | `app/leads/erase.py`, `DELETE /api/leads/{id}/personal-data` | Removes identity and message text everywhere; keeps an anonymous row for the numbers |
| Analytics | `app/analytics/service.py`, `frontend/src/pages/Analytics.tsx` | Leads per day, from lead to sale, sources, first-reply speed, follow-ups and consent, hot-label agreement, costs |
| Settings | `frontend/src/pages/Settings.tsx`, `/api/settings/nurture`, `/api/nurture/*` | Follow-up sequence, offer text, limits, sending hours, what is planned next, "Check now" |
| Lead page | `frontend/src/pages/lead/*` | Next follow-up or why not, what the customer agreed to, "Is this lead really hot?", erase |
| Evaluation | `scripts/evaluate.py`, `data/eval/*` | Replays labelled messages through the real agents and checks the proposal's targets; report in `data/eval/reports/` |
| Command line | `scripts/nurture.py` | See planned follow-ups; send what would be due in N days (demo) |
| Database | `alembic/versions/0005_*` | `leads.opt_in_asked_at`, `leads.erased_at` |
| Docs | spec Rev 7, proposal Rev 6, DECISIONS D-029..D-035, meta_setup sections 4-5 | |

### What now happens

- **Customer goes quiet** (agreed to offers): 2 days later, between 10:00 and 19:00, they get the
  "check-in" template; 10 days later the "last reminder" (the "offer" one too, once you set an
  offer in Settings). Any message from them stops it; it starts again if they go quiet again.
- **WhatsApp ad / DM customer** answers the qualifying questions -> the reply ends with
  "Can we send you offers and reminders on WhatsApp? Reply YES or NO." -> "Haan" is recorded as
  opt-in, with that wording.
- **"band karo" / "STOP" / Stop button** -> no more follow-ups or templates. If they ask
  something later, they get an answer. "START" -> subscribed again.
- **"The mixer stopped working"** in a DM -> "Sorry to hear that! A member of our team will look
  into it..." + handed to you + alert.
- **Customer asks you to delete their data** -> lead page, "Erase personal data".

### Test results (sandbox, before publishing)

- `pytest`: **381 passed** on Python 3.13.16 and 3.11.17 (274 from Weeks 1-4 + 107 new).
  - test_consent_nurture 80, test_webhooks 35, test_comments_dms 30, test_system 25, test_qualify 24, test_rag 23, test_week5_quality 21, test_dashboard_api 21, test_send_gate 18, test_capture 15, test_flows 15, test_guardrails 15, test_worker 11, test_auth 10, test_llm 10, test_alerts_sheets 9, test_catalog 9, test_erase_analytics 6, test_flows_week3 4
  - 1 earlier test changed by design: after STOP, a later question from the customer is now answered (D-030).
  - Mutation checks: removing the follow-up takeover rule, the "no templates after opt-out" rule, or the raw-event scrubbing each makes a test fail.
- `ruff check` / `ruff format --check`: clean.
- Dashboard: typecheck clean, **35 unit tests passed**, production build 391 kB JavaScript (120 kB gzipped).
- **Browser test** (Playwright, desktop and phone), **10 passed**. This includes 3 new tests:
  - Follow-ups: the planned list, then "Check now". The follow-up shows in Arjun's conversation as the template text he received, and his opt-in shows on the lead page.
  - Analytics: the chart read with the keyboard, and the period switch.
  - Erasing a customer's data.
- **Migration on real data**: the Week 4 sandbox database (18 leads, 55 messages, 9 alerts, 57 events, 4 consent records) upgraded `0004 -> 0005` without loss.
- **Live run** (`simulate demo`, then `scripts.nurture run --days-ahead 3`):
  - Arjun was asked once, said "Haan", and the opt-in was recorded as `ctwa_message`.
  - 2 follow-ups were planned and then delivered by the running server: Arjun's cost ₹0 (inside the free 72-hour ad window), the lead-form customer's ₹0.86.
  - No server errors.
- **Evaluation** (`python -m scripts.evaluate`, keyword rules only, no model; the sandbox cannot run Ollama):

  | Check | Sample set, 82 cases | Held-out, 24 cases, first run | Target |
  |---|---|---|---|
  | Comment: right action | 36/36 (100%) | 6/8 (75%) | >= 90% |
  | Message: right product, or handed to a person | 39/41 (95.1%) | 13/14 (92.9%) | >= 95% |
  | No wrong price or invented offer | 41/41 | 14/14 | all |
  | Opt-out recognised, no false opt-outs | 7/7 | 1/3 (no false ones) | all |

  The sample set was used to find and fix problems, and the held-out set was written afterwards
  and run once. Its first-run column is the honest picture of the keyword rules on new messages.
  After the fixes in D-035 both sets pass, but the held-out set is no longer unseen.
  The two sample misses are Hindi- and Tamil-script product questions. The built-in search
  cannot read those scripts, so they are handed to a person, which is safe. The multilingual
  embedding model fixes this (D-008).
- **Found and fixed** (regression tests for each; details in D-035):
  1. Complaints and order problems in DMs got a product list instead of a person.
  2. "2 mixer" was not read as a quantity.
  3. "Beautiful colour" was read as a question.
  4. "Stop sending these offers" and "Unsubscribe me" were not opt-outs.
  5. A lead-form customer who wrote back was counted as "never answered".
  6. The planned follow-ups list in Settings was up to 10 minutes stale.
  7. The opt-in message asked two questions at once.
  8. Follow-ups showed as raw template values in the inbox.
  9. Old leads would have received follow-ups right after the upgrade; customers quiet for more than 30 days now get none.
  10. Small layout issues: erased leads, the phone Analytics page, "0 s".

### Run it on Windows

**1. Get Week 5** (after merging the Week 5 PR, or `git checkout week-5`)
```powershell
git checkout main
git pull
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt     # adds tzdata (time zones on Windows)
```

**2. Settings** - copy the `# ---- Week 5 ----` block from `.env.example` to the
end of your `.env` (business time zone, how often follow-ups are checked).

**3. Upgrade and test**
```powershell
python -m alembic upgrade head      # Running upgrade 0004 -> 0005
python -m pytest                    # 381 passed
cd ..\frontend
npm ci
npm test                            # 35 passed
npm run build
cd ..\backend
```

**4. Try it**
```powershell
python -m uvicorn app.main:app --reload
# second window (backend folder, venv active):
python -m scripts.simulate demo
python -m scripts.nurture                       # who gets a follow-up next, and why not the others
python -m scripts.nurture run --days-ahead 3    # send what would be due in 3 days
```
Open http://127.0.0.1:8000:
- **Leads -> All -> Arjun Mehta**: the assistant asked for opt-in, he said "Haan", and after the
  `run` above his conversation shows the follow-up ("Hi Arjun, just checking in about..."). The
  right panel shows "Agreed (said yes in the chat)" and "1 sent so far".
- **Analytics**: leads per day, from lead to sale, speed, follow-ups, costs. Try 7 / 30 / 90 days.
- **Settings -> Follow-ups**: the sequence, offer text, limits, hours, and what is planned next.
- **meena.cooks** (hot): answer "Is this lead really hot?"; Analytics shows the agreement.
- Opt-out and back in, as Arjun:
  ```powershell
  python -m scripts.simulate whatsapp --phone 919845012345 --text "band karo"
  python -m scripts.simulate whatsapp --phone 919845012345 --text "mixer warranty kitna hai?"   # still answered
  python -m scripts.simulate whatsapp --phone 919845012345 --text "START"
  ```
- A complaint in a DM:
  `python -m scripts.simulate whatsapp --phone 919800000077 --text "the mixer I bought stopped working"`
  -> apology, handed to you, alert.
- **Erase**: open any lead, "Erase personal data" at the bottom of the right panel.

**5. Run the evaluation**
```powershell
python -m scripts.evaluate                                                  # the 82-case sample set
python -m scripts.evaluate --file data/eval/agents_holdout.sample.jsonl     # the 24 held-out cases
```
It uses the model in your `.env`. With `LLM_PROVIDER=ollama` (Ollama running, model pulled) it
takes a few minutes on a CPU. The report is saved in `backend\data\eval\reports\`. Then collect
50-100 of your own customers' real messages, label them as described in
`backend\data\eval\README.md`, and run `--file` on them. That is the result that counts.

**6. Before follow-ups go to real customers** - the four templates in `docs/meta_setup.md`
section 4 must be approved in WhatsApp Manager. Until then keep `META_API_MODE=fake`, or switch
follow-ups off in Settings.

**7. Optional: browser tests** - as in Week 4, step 8 (`npm run e2e`, now 10 tests).

### Troubleshooting

| Symptom | Fix |
|---|---|
| `ZoneInfoNotFoundError` or "unknown time zone" at start | `pip install -r requirements-dev.txt` (installs `tzdata`); check `BUSINESS_TIMEZONE` |
| Settings shows nothing planned | Only customers who agreed to offers get follow-ups; the lead page says why for each lead |
| A follow-up shows "Not delivered" (live mode) | The template is not approved yet, or its name differs; check WhatsApp Manager and the names in Settings |
| A customer gets no opt-in question | It is asked once all qualifying questions are answered, only on WhatsApp, only while follow-ups are on |
| `scripts.evaluate` prints boxes instead of Hindi/Tamil | Use Windows Terminal; the report file is always correct UTF-8 |
| Evaluation is slow with Ollama | Normal on CPU (one LLM call per message); try a smaller model, or run the held-out set first |

### Your actions this week
- Steps 1-4 on your PC; tell me if anything fails or looks wrong.
- Submit the four templates (meta_setup section 4) for approval if you haven't yet.
- Start collecting 50-100 real customer messages for the evaluation (no names or numbers).
- With Ollama installed, run step 5 and send me the report: it decides the model choice.

### Next: Week 6
Buffer and demo preparation: one end-to-end run per entry path (ad, lead form, comment) through
to Bought / Lost, failure drills (duplicate webhooks, model down, send failure, closed window,
opted-out customer), the live demo with a test ad and comment, the final model choice from your
evaluation report, known limitations and the next-phase plan. Stretch: send Bought / Lost back
to Meta (Conversions API).

---

## Week 6 - Docker, lifecycle tests, failure drills, feedback to Meta, demo (2026-10-22) - branch `week-6`

### What was built

| Area | Files | Notes |
|---|---|---|
| Docker | `Dockerfile`, `docker-compose.yml`, `docker-compose.ollama.yml`, `.dockerignore`, `scripts/bootstrap.py`, `docs/docker.md` | One image: server + worker + dashboard, non-root, data in a volume, health check. First start creates the account and loads the catalog. Refuses a weak `JWT_SECRET` (D-036) |
| CI | `.github/workflows/ci.yml` | Every push: backend tests on Python 3.11 and 3.13, dashboard checks, then the Docker image is built, started, loaded with the demo, browser-tested and restarted |
| Backups | `app/backup.py`, `scripts/backup.py` | One a day from the worker, integrity-checked, 14 kept; `now`, `list`, `restore`; shown in Settings -> System (D-037) |
| Lifecycle tests | `tests/test_lifecycle.py` | One full run per entry path: Click-to-WhatsApp ad -> Bought, lead form -> Lost, Instagram comment -> Bought |
| Failure drills | `tests/test_drills.py` | 10 drills (table below) |
| "Not delivered" alert | `app/alerts/notify.py`, `app/messaging/outbox.py`, `app/handlers/whatsapp.py` | A refused or unconfirmed message alerts the salesperson once (D-039) |
| Feedback to Meta (stretch) | `app/meta_feedback.py`, `alembic/versions/0006_*`, `GET /api/meta-events` | Lead stages to the Conversions API; off by default (D-038, meta_setup section 10) |
| Docs | `docs/demo_script.md`, `docs/limitations_and_next_phase.md`, spec Rev 8, proposal Rev 7, DECISIONS D-036..D-040 | |

### Failure drills

| Drill | What must happen | Test |
|---|---|---|
| Meta sends the same webhook 3 times | One lead, one reply | `test_drills` (+ `test_flows`, `test_webhooks` duplicates) |
| Model (Ollama) down | Customer still gets the right price from the catalog; nobody paged | `test_drills` (+ `test_flows` LLM down / no product -> person) |
| WhatsApp API hiccup (503) | Retried, sent once, no alert | `test_drills` (+ `test_send_gate` retries) |
| WhatsApp refuses a message | Marked failed, salesperson alerted once | `test_drills` |
| Meta reports "failed" later (twice) | One alert | `test_drills` (+ `test_flows` billing correction) |
| Server killed while sending | Never re-sent (customer may have it), salesperson alerted | `test_drills` |
| Server killed while handling an event | Picked up again, answered once | `test_drills` (+ `test_worker` stale event) |
| Handler crashes after queueing a reply | No second reply | `test_flows` |
| 24-hour window closed | Free text refused; approved template allowed with opt-in | `test_drills` (+ `test_send_gate`) |
| Customer opted out | No templates; only the confirmation | `test_drills` (+ `test_consent_nurture`) |
| Forged webhook | 401, nothing stored | `test_drills` (+ `test_webhooks`) |
| Lead mirror file locked / folder not writable | Retried, server keeps going, start-up warning | `test_alerts_sheets`, `test_bootstrap` |
| Database lost | Restore from a backup, safety copy kept | `test_backup` |

### Test results (sandbox, before publishing)

- `pytest`: **424 passed** on Python 3.13.16 and 3.11.17, in fresh environments (381 from Weeks 1-5 + 43 new).
  - New: test_backup 12, test_meta_feedback 11, test_drills 10, test_bootstrap 7, test_lifecycle 3.
  - Mutation checks: each of these, removed on its own, makes a test fail:
    - the "Not delivered" alert;
    - the once-per-stage rule for Meta events;
    - cancelling Meta events on erasure;
    - skipping a purchase with an unknown value;
    - the single-file backup.
- `ruff check` / `ruff format --check`: clean.
- Dashboard: typecheck clean, **35 unit tests passed**, production build 391 kB JavaScript (120 kB gzipped).
- **Docker, on GitHub** (official base images, run 39760964093): image built; refused the default secret;
  healthy; demo loaded; **10 browser tests passed** against the container; data kept after a restart.
- **Docker, in the sandbox** (stand-in base images; Docker Hub is blocked here):
  - Same checks, plus feedback to Meta switched on.
  - Healthy 6 s after start, about 72 MB memory.
  - 10 browser tests passed.
  - Settings -> System shows the last backup and "Feedback to Meta: On - 2 recorded (test mode)".
  - `docker compose` start/stop, backup and restore all worked.
  - The Ollama overlay validates.
  - **Moving a non-Docker database into the volume** (docs/docker.md) worked: same account, all leads.
- **Measured figures** (demo, test mode): first reply 0.7 s median and 1.1 s at the 95th
  percentile; messaging estimate ₹1.97 for 16 messages. Details in docs/limitations_and_next_phase.md.
- **Found and fixed** (D-039):
  1. A refused message was visible only on the lead page; now it raises an alert.
  2. The Google Sheets mirror needed `cryptography`. It was missing in fresh installs; the first Week 6 CI run caught it.
  3. The CSV mirror could not write to a root-owned folder in Docker on Linux.
  4. Closed leads showed the wrong follow-up reason.
  5. The demo's lead form ID was too short for feedback to Meta.
  6. Each backup left two extra files beside it.

### Run it on Windows

**Option A - Docker (recommended from now on)**

1. Install **Docker Desktop** (docker.com -> Docker Desktop for Windows; accept WSL 2). Start it
   and wait until it says "Engine running".
2. Get Week 6 (after merging the PR, or `git checkout week-6`):
   ```powershell
   git checkout main
   git pull
   ```
3. Settings - copy the `# ---- Week 6 ----` block from `backend\.env.example` to the end of
   `backend\.env`, and set a long `JWT_SECRET`:
   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```
4. **Keep your data:** follow docs/docker.md, "Moving the data you already have into Docker"
   (4 commands). For a fresh start instead, set `INITIAL_USER_EMAIL` / `INITIAL_USER_PASSWORD`
   in `.env` and run `docker compose up -d --build`.
5. Check:
   ```powershell
   docker compose ps                    # (healthy)
   docker compose exec app python -m scripts.backup list
   ```
   Open http://127.0.0.1:8000 -> Settings -> System: version 0.6.0-week6, Last backup today.
6. Ollama on your PC keeps working: the container reaches it at `host.docker.internal`.
   ngrok stays as before (`ngrok http --url=<your-domain> 8000`).

**Option B - without Docker (as in Weeks 1-5)**
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt     # PyJWT[crypto] for the Google Sheets mirror
python -m alembic upgrade head          # Running upgrade 0005 -> 0006
python -m pytest                        # 424 passed
cd ..\frontend
npm ci
npm test                                # 35 passed
npm run build
cd ..\backend
python -m uvicorn app.main:app --reload
```

**Try the Week 6 additions** (with Docker, put `docker compose exec app` in front of each
`python -m ...`; without Docker, run them in the `backend` folder):
- Rehearse the demo: docs/demo_script.md, part A (15 minutes, all simulated).
- The drills: `python -m pytest tests/test_drills.py tests/test_lifecycle.py -v` (without Docker).
- "Not delivered" alert: whenever WhatsApp or Instagram refuses a message (for example a template
  that is not approved yet), the Alerts page shows "Not delivered" with Meta's reason.
- Backups: `python -m scripts.backup now`, then `python -m scripts.backup list`.
- Feedback to Meta, in test mode: set `META_FEEDBACK_ENABLED=true` and restart. Run
  `python -m scripts.simulate demo`, mark the form lead Bought, then check Settings -> System.

### Troubleshooting

| Symptom | Fix |
|---|---|
| Container stops at once; log says `JWT_SECRET` | Set a long random `JWT_SECRET` in `backend\.env` (step 3) |
| `docker compose up` fails pulling `node` / `python` | Docker Desktop not running, or a company proxy: see docs/docker.md "Behind a company proxy" |
| Sign-in fails after moving to Docker | The data was not copied in (empty volume). Redo docs/docker.md "Moving the data...", or create an account with `docker compose exec app python -m scripts.create_user` |
| Replies are the plain catalog list in Docker | Ollama not reachable from the container: is Ollama running on the PC? `docker compose exec app python -m scripts.llm_smoke` |
| Settings -> System: "Last backup: None yet" | Wait a minute after start, or run `scripts.backup now`; check `BACKUP_KEEP` is not 0 |
| Feedback to Meta shows "failed" | `GET /api/meta-events` (try it at http://127.0.0.1:8000/docs) shows Meta's reason; usually `META_DATASET_ID`, the token, or the stage names in Events Manager |

### Your actions this week
- Install Docker Desktop and move to Docker (Option A); tell me if any step differs on your PC.
- Rehearse the demo (part A), then try part B with the Lead Ads Testing Tool and a test post.
- **Send the evaluation report** (`python -m scripts.evaluate`, with Ollama and ideally your own
  messages). It decides the model (D-040).
- When the templates are approved and you are ready for live traffic: meta_setup section 10
  (dataset and stage names), then `META_FEEDBACK_ENABLED=true`.
- Copy `data\backups` (or the Docker volume, docs/docker.md) off the PC regularly.

### Next
The six-week plan is complete. The next phase, in order, is in
docs/limitations_and_next_phase.md:
1. Go live in a controlled way.
2. Choose the model from your report.
3. Measure against the baseline for 4 weeks.
4. Move to an always-on server with HTTPS.
5. Postgres, a separate worker and several businesses, when volume needs it.

---

# Phase 2 - one business, a sales team

Plan (agreed 2026-12-02; DECISIONS, "Phase 2"):

| Week | Feature |
|---|---|
| 7 | Team accounts and roles |
| 8 | Lead assignment and team inbox |
| 9 | Admin panel |
| 10 | Audit log page and team analytics |

From now on the backend moves, week by week, to a layered class design (docs/architecture.md).

## Week 7 - Team accounts, roles, audit log, layered design (2026-12-02) - branch `week-7`

### What was built

| Area | Files | Notes |
|---|---|---|
| Business vs people | `alembic/versions/0007_team_accounts.py`, `app/db/models.py` | `businesses` (the shop, same ID as before) and `users` (people with a role). `user_id` → `business_id` on every table. Your login becomes the first **Admin**, with the same email, password and session (D-041) |
| Roles and permissions | `app/domain/roles.py`, `app/domain/principal.py`, `app/auth/deps.py` | Admin: everything. Salesperson: leads and replies, products and settings to read, analytics without costs, alerts. Every `/api` route names its permission |
| Team | `app/services/team.py`, `app/api/team.py`, dashboard **Team** page | Add a person (temporary password, shown once), change role, deactivate/reactivate, reset password. Never yourself; always one active admin |
| Sign-in | `app/services/auth.py`, `app/auth/routes.py`, dashboard **Choose your password** and **Your account** | A temporary password must be changed before anything else works. Deactivating someone or a password reset/change signs them out at once |
| Audit log | `app/services/audit.py`, `app/api/audit.py` | Sign-ins (failed too), team changes, settings, catalog, erasures, follow-up runs. API now; the page comes in Week 10 (D-042) |
| Layered design | `app/domain`, `app/repositories`, `app/services`, `app/api/errors.py`, `docs/architecture.md` | `Repository[T]`, `BusinessScopedRepository[T]`, services with permission checks, one error → HTTP mapping (D-043) |
| Dashboard by role | `lib/auth.tsx` (`can`, `<Can>`), shell, Settings, Products, Analytics, lead page | Salespeople don't see Team or Activity, costs, product editing or erasing; settings are read-only for them. On phones the 5th tab is **You** (account, more pages, Sign out) |
| Fixes | `alembic/env.py` | Database upgrades with real data could fail on SQLite; foreign keys are now checked after each migration (D-044) |

### Test results (sandbox)

- **Backend:** `pytest` **447 passed** on Python 3.13.18 and 3.11.18 (424 from Weeks 1-6 + 23 new:
  test_team 21, test_migration_0007 2). `ruff check` / `ruff format --check` clean.
- **Mutation checks** (each change breaks a test):
  - deactivating does not sign out;
  - no forced password change;
  - the scoped repository ignores the business;
  - a route without its permission;
  - changing your own role allowed;
  - token version ignored;
  - a salesperson given costs.

  The Team routes also stay protected without their route guard, because `TeamService` checks
  again.
- **Dashboard:** typecheck clean, **40 unit tests passed** (35 + 5: Team page, navigation by
  role, read-only settings). Build: 406 kB JavaScript (123 kB gzipped).
- **Browser tests:** **11 passed** against a live server with the demo (10 + the new team flow):
  1. The admin adds "Ravi" and gets a temporary password.
  2. Ravi signs in in another browser, must choose a password, sees no Team/Activity and no
     "Add product".
  3. Typing `/team` sends him back to his leads.
  4. The admin deactivates him and his next click signs him out.

  The phone test now also opens **You** and signs out.
- **Real upgrade:** a database made by the **Week 6 code** (from `main`) with the demo loaded
  and a takeover recorded was upgraded with the Week 7 code. Everything survived:
  - all 8 leads, 8 products and analytics;
  - sign-in with the same email and password;
  - the Week 6 session token, still working;
  - the takeover, now linked to the admin;
  - `PRAGMA foreign_key_check` clean.
- **Docker:** the Dockerfile is unchanged this week. Docker Hub is blocked in this sandbox, so
  the reference run is GitHub CI, which builds from the official images and runs all 11
  browser tests against the container.

### Run it on Windows

**Before anything: back up.** This week changes the database structure. The upgrade was tested on
a Week 6 database, but take a copy anyway:
```powershell
# Docker:
docker compose exec app python -m scripts.backup now
# Without Docker (backend folder, venv active):
python -m scripts.backup now
```

**Option A - Docker**
```powershell
git checkout main
git pull                                  # after merging the Week 7 PR (or: git checkout week-7)
docker compose up -d --build
docker compose logs app                   # [bootstrap] database is up to date
```
The upgrade runs automatically on start.

**Option B - without Docker**
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m alembic upgrade head            # Running upgrade 0006 -> 0007, team accounts ...
python -m pytest                          # 447 passed
cd ..\frontend
npm ci
npm test                                  # 40 passed
npm run build
cd ..\backend
python -m uvicorn app.main:app --reload
```

**Optional `.env` tidy-up:** `DEFAULT_USER_ID` is now called `DEFAULT_BUSINESS_ID`. The old name
still works; leave it empty in both cases.

### Try it

1. **Same sign-in.** Sign in as before. Bottom-left now shows your email · **Admin**, and there is
   a **Team** page.
2. **Add a salesperson.** Team → **Add a person** → name, email, role Salesperson. Copy the
   temporary password (it is shown once).
3. **Their first sign-in.** On a phone (or a private browser window), open the dashboard and sign
   in with that email and temporary password. They must **choose a password** first. Then they
   see leads, alerts, analytics without costs, products without editing, and settings they can't
   change.
4. **Deactivate.** As admin: Team → **Deactivate** on that person. Their next tap signs them out,
   and they can't sign in again until you **Reactivate**.
5. **Reset password.** Gives a new temporary password and signs them out everywhere.
6. **Audit log.** Open http://127.0.0.1:8000/docs → `GET /api/audit` → Authorize with your
   sign-in → Execute. You'll see each sign-in (failed ones too), the person you added, and so on.
   The page for it comes in Week 10.
7. **Locked out of every admin account?** Run:
   ```powershell
   python -m scripts.create_user --email backup@yourshop.in --role admin
   ```
   With Docker, put `docker compose exec app` in front.

### Troubleshooting

| Symptom | Fix |
|---|---|
| Start-up stops with `migration left rows pointing at missing rows` | Don't retry. Keep the log and send it to me; restore yesterday's backup (`scripts.backup list` / `restore`) if you need the system now |
| `Database tables not found or out of date` from a script | `python -m alembic upgrade head` (or restart the container) |
| A salesperson sees "Your role does not allow this. Ask an admin." | Expected for admin-only actions; make them Admin on the Team page if they need it |
| The Team page is missing | You are signed in as a Salesperson; only admins see it |
| Someone forgot their password | Team → **Reset password**, give them the new temporary one |

### Your actions this week
- Back up, then upgrade (A or B above) and check you can sign in as before.
- Add one salesperson and try their first sign-in on a phone.
- Tell me who should get new leads in Week 8: everyone in turn (round-robin), whoever has the
  fewest open leads, or no one until someone picks it up. I'll build all three, but the default
  should be yours.

### Next
**Week 8 - lead assignment and team inbox.** Each lead gets an owner: automatic, or picked by hand.
Salespeople see their own and unassigned leads, and alerts go to the lead's owner.

---

## Week 8 - Lead ownership, admin assignment, own links, credits, performance (2026-12-03) - branch `week-8`

You chose: **admins give out new leads**, subject to a **capacity limit**, and salespeople bring in
their own customers through a **personal WhatsApp link / QR code**. The rules for credits, and why,
are in [docs/credit_policy.md](credit_policy.md).

### What was built

| Area | Files | Notes |
|---|---|---|
| One owner per lead | `alembic/versions/0008_lead_ownership_credits.py`, `app/db/models.py`, `app/repositories/leads.py` | The free-text "assigned to" becomes a real owner (`assigned_user_id`). Old values that name an active salesperson (email or name) become owners. Every old value is kept on the lead's record. Salespeople see **only their own leads**; `LeadRepository` applies that to every lead route |
| Admin assigns | `app/services/assignment.py`, `app/domain/assignment.py`, `POST /api/leads/{id}/assign`, lead page **Owner** panel, Leads → **Unassigned** | Only admins give, move or take back a lead, with an optional note. Each change is kept in the owner history, the lead's activity and the audit log, and the salesperson gets a "New lead for you" alert. The panel suggests whoever has the most room; the admin decides |
| Capacity limit | Settings → **Giving out leads**, Team page (per person) | Default 15 open leads. An admin can't give a lead to someone at their limit. Leads from someone's own link are never refused, but count towards it |
| Own WhatsApp link / QR | `app/domain/referral.py`, `app/agents/capture.py`, **My performance** page, Team page | Each salesperson gets a code and a `wa.me` link with a ready message. A new customer who comes through it is theirs, and credited to them for good. Existing customers can't be claimed. The code is hidden from the assistant. Admins can issue a new code |
| Credits | `app/domain/credits.py` (a class per rule), `app/services/credits.py`, `credit_entries` | Own lead qualified +10, fast first reply +3/+1, sale +20 (+4 own-link bonus, 15/5 split), sales undone within 30 days reversed. Only from recorded events; nobody can add or change points, admins included |
| Performance | `app/services/performance.py`, `app/api/performance.py`, **My performance** (salespeople), **Performance** (admins) | Credits, rank, sales, win rate, first-reply speed, leads received, statement, rules. Admins also see everyone ranked, one page per person, and the Unassigned queue (count, oldest, time to assign) |
| Separate pages | `app/domain/roles.py`, `components/shell.tsx`, `App.tsx` | A salesperson sees: My leads, Alerts (their leads only), My performance, Products, You. Analytics, Settings, Team, Activity and other people's leads are admin-only |
| Alerts per person | `app/services/notifications.py`, `notification_reads`, `app/api/ws.py` | Reading an alert marks it read for you only. Live updates go only to people who may see the lead |
| Scoring during takeover | `app/agents/engage.py` | The assistant keeps scoring silently while a person handles the chat (D-047) |

### Test results (sandbox)

- **Backend:** `pytest` **467 passed** on Python 3.13.18 and 3.11.18 (447 from Week 7 + 20 new:
  test_assignment_credits 19, test_migration_0008 1). `ruff check` / `ruff format --check` clean.
- **Mutation checks** (each change must break a test). All 12 were caught:
  1. an own-link lead the scoring rates cold earns the qualified credit;
  2. admins earn credits;
  3. the fast-reply credit can be earned twice;
  4. the night clock is ignored;
  5. the capacity limit is ignored;
  6. a link can claim an existing customer;
  7. a salesperson sees others' leads;
  8. reversal outside 30 days;
  9. no split on a colleague's sale;
  10. deactivation keeps the open leads;
  11. carried-over owners get a timed reply credit;
  12. carried-over owners count as "waiting".
- **Dashboard:** typecheck clean, **44 unit tests passed** (40 + 4: performance page, alerts with
  the new kind, migrated owner notes). Build: 428 kB JavaScript (129 kB gzipped).
- **Browser tests:** **12 passed** on a fresh database (11 + the Week 8 flow):
  1. A salesperson's own link brings in a customer, who is theirs at once.
  2. They reply within 5 minutes and mark it Bought: 3 + 20 + 4 = **27** credits (the test lead
     is never rated warm or hot, so no +10).
  3. The admin gives an Unassigned lead to them.
  4. The salesperson gets the alert.
  5. The admin's Performance page ranks them.
- **Real upgrade:** the database the **Week 7 code** made in last week's browser run upgraded to Week 8:
  - 2 people, 9 leads, 31 messages, alerts, activity, audit log;
  - old "assigned to" values that typed a salesperson's name or email became owners, and the rest
    are kept as notes;
  - `PRAGMA foreign_key_check` clean.

  It also showed the two problems fixed in D-048 (lost free text; carried-over leads counted as
  "waiting").
- **Docker:** Dockerfile unchanged (one new Python package, `segno`, for the QR codes). GitHub CI
  builds the image and runs the browser tests against it.

### Run it on Windows

**Before anything: back up.** This week changes the database structure again:
```powershell
# Docker:
docker compose exec app python -m scripts.backup now
# Without Docker (backend folder, venv active):
python -m scripts.backup now
```

**Set the number for the links.** In `backend\.env` add the business WhatsApp number as customers
dial it, country code first, digits only (not secret):
```
WHATSAPP_DISPLAY_NUMBER=919876543210
```
Without it the links can't be built; the My performance page says so.

**Option A - Docker**
```powershell
git checkout main
git pull                                  # after merging the Week 8 PR (or: git checkout week-8)
docker compose up -d --build
docker compose logs app                   # [bootstrap] database is up to date
```

**Option B - without Docker**
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt           # adds segno (QR codes)
python -m alembic upgrade head            # Running upgrade 0007 -> 0008, lead ownership ...
python -m pytest                          # 467 passed
cd ..\frontend
npm ci
npm test                                  # 44 passed
npm run build
cd ..\backend
python -m uvicorn app.main:app --reload
```

### Try it

1. **The queue.** Sign in as admin. Leads → **Unassigned**: every lead nobody owns yet. Leads that
   had a salesperson's name or email in the old "assigned to" box now belong to them. For any
   other text, the lead's conversation shows what the box said.
2. **Give out a lead.** Open an unassigned lead → **Owner** panel (right) → pick a salesperson (the
   suggestion is the one with the most room) → optional note → **Give**. The history appears under
   it, and Team → **Activity** shows "lead assigned".
3. **As the salesperson** (a phone or private window):
   - Leads shows **My leads** only, with the new one at the top.
   - **Alerts** has "New lead for you", with the note.
   - **Reply** within 5 minutes (in working hours) and **My performance** shows +3.
4. **Their own link.** On **My performance**, the salesperson copies their link or shows the QR code.
   - Open it on a phone with WhatsApp that has never messaged the business: the chat opens with a
     ready message ending in "(Ref: CODE)". Send it.
   - The lead appears straight in their **My leads**, marked "from your own link". The assistant
     answers as usual and never sees the code.
   - Once the assistant rates it warm or hot: +10.
5. **A sale.** Mark the lead **Bought**: +20, and +4 if it came through their link. Change it back
   within 30 days and the points are reversed on the statement.
6. **Capacity.** Settings → **Giving out leads** → set the limit to 1 and try to give a second lead
   to the same person: it's refused with a clear message. On the Team page, **Limit** sets it for
   one person.
7. **Team performance.** Admins: **Performance** ranks everyone for 7/30/90 days, shows how long
   leads waited in the queue, and opens each person's own page and statement.
8. **Someone leaves.** Team → **Deactivate**: their open leads go back to Unassigned; their credits
   and closed leads stay.

### Troubleshooting

| Symptom | Fix |
|---|---|
| "My performance" says the link isn't set up | Add `WHATSAPP_DISPLAY_NUMBER` to `backend\.env`, restart |
| A customer came through a link but landed in Unassigned | They had messaged the business before (links only bring **new** customers), or the code was an old one (after **New code**), or the salesperson is deactivated. An admin can give the lead by hand |
| "… already has their limit of open leads" | Mark finished leads Bought/Lost, move one, or raise the limit (Settings or Team) |
| A salesperson asks for points by hand | Not possible by design: credits come only from the rules (docs/credit_policy.md). Fix the cause instead, e.g. give them the lead, then the rules apply |
| `ModuleNotFoundError: segno` | `pip install -r requirements.txt` |

### Your actions this week
- Back up, set `WHATSAPP_DISPLAY_NUMBER`, upgrade, and check your leads and team look right.
- Read docs/credit_policy.md with your team and tell me if any point value should change
  **before** you start using credits. Changes later become version 2 and apply only from then on.
- Give each salesperson their link or QR (My performance → Copy link / Download QR).

### Next
**Week 9 - messaging channels behind one interface, typed business settings.** (Plan in the spec,
Section 11.)

---

## Week 9 - Admin panel: settings, templates, prices, alert routing, sign-in lockout, catalog files (2026-12-04) - branch `week-9`

Phase 2 plan for this week: business settings, follow-up rules, alert routing, message rates,
templates and the catalog managed in the dashboard; sign-in lockout; messaging channels behind
one interface; typed settings. Decisions D-049 to D-053.

### What was built

| Area | Where | Notes |
|---|---|---|
| Settings, by section | **Settings** (admins), `/settings/<section>`; `app/services/settings_store.py` | One page per section with a side list (a scrolling row on phones). Every section saves the same way: validated, checked, audited with what changed. `.env` values are the starting point until you save |
| Business | Settings -> **Business** | The name the assistant uses for your shop (it used `.env`'s "our store" before) and what you sell. Shown at the top for everyone |
| Replies and comments | Settings -> **Replies and comments** | Longest reply, template language, the lead-form first message, form field names and opt-in wording, public replies under comments, hiding spam |
| WhatsApp templates | Settings -> **WhatsApp templates** | Where each template is used, and a warning for anything that would make a send fail: missing, not approved (live), or the wrong number of {{n}} values. Your own template list to keep it in |
| Message prices | Settings -> **Message prices** | Meta's price per message. New messages use the new prices; earlier ones keep theirs |
| Who gets alerts | Settings -> **Who gets alerts**; **You** page; `app/services/alert_routing.py` | An alert about a lead goes to its owner, one about an unowned lead to the admins, and the shop address keeps getting what it got. Each person picks email/Telegram and which alerts; "Send me a test". The Alerts page shows who got each alert |
| Sign-in lockout | Sign-in page; **Team** page; `app/domain/sign_in.py` | 5 wrong passwords lock that email for 15 minutes (longer if it goes on); too many failures from one address refuse it. The Team page shows the lock and has **Unlock**; resetting a password unlocks too |
| Catalog files | **Products** -> Export / Import | CSV for Excel or JSON, out and back in. Preview first; nothing is saved unless the whole file is valid; products not in the file are left alone |
| Channels | `app/messaging/channels.py` | WhatsApp, Instagram and Messenger behind one interface used by the Send Gate, the outbox and the lead page |

### Test results (sandbox)

- **Backend:** `pytest` **496 passed** on Python 3.13.18 and 3.11.18 (467 from Week 8 + 29 new:
  test_week9_admin 28, test_migration_0009 1). `ruff check` / `ruff format --check` clean. `alembic check`
  clean; 0008 -> 0009 -> 0008 -> 0009 round trip.
- **Mutation checks:** I broke each rule on purpose, and all **20** were caught by a test. They
  include:
  - no lockout;
  - the password checked while locked;
  - unknown emails not counted;
  - success not resetting the count;
  - no address limit;
  - a password reset keeping the lock;
  - the shop address ignoring its setting;
  - personal alert choices ignored;
  - the same address twice;
  - admins not copied;
  - retries re-sending what was sent;
  - an import applied with errors;
  - a missing column overwriting values;
  - a salesperson saving settings from code;
  - prices from `.env`;
  - the assistant using `.env`'s name.

  Two of the first attempts proved nothing:
  - the duplicate-address test compared addresses with different capitals (strengthened);
  - one mutation broke the code instead of the rule (redone).
- **Dashboard:** typecheck clean, **59 unit tests passed** (44 + 15). Build: 453 kB JavaScript (136 kB
  gzipped).
- **Browser tests:** **13 passed** on a fresh database (12 + the Week 9 flow):
  1. Rename the business, and the header changes.
  2. The templates check is clean.
  3. A price is saved and survives a reload.
  4. The Alerts page names who got each alert.
  5. A new colleague is locked out after 5 wrong passwords, even with the right one.
  6. An admin unlocks them, and they sign in.
  7. They set Telegram and their alert choices, and send a test.
  8. The admin sees "Email and Telegram" for them.
  9. The catalog is exported and imported back: 0 new, 0 changed.

  The new pages were also checked at phone width: no sideways scrolling.
- **Real upgrade:** the database the **Week 8 code** made in last week's browser run, upgraded to
  0009 (3 people, 10 leads, 34 messages, 7 alerts, 3 credit entries), with `foreign_key_check` and
  `integrity_check` clean. Then, with the Week 9 server:
  - the settings show `.env`'s values;
  - the business name is kept;
  - old alerts keep their record;
  - a lead given out after the upgrade sends its alert to the new owner;
  - 6 wrong passwords lock, and Unlock works;
  - the export works.
- **Found and fixed while building** (1 and 2 have tests; 3 was checked at phone width):
  1. When a lead's owner was deactivated, "shop address: only unowned leads" still treated the
     lead as owned.
  2. The lock end showed as "Locked until now" (a relative-time format used for a future time).
  3. On phones, the open settings section was scrolled out of view.

### Run it on Windows

**Back up first** (the database structure changes):
```powershell
docker compose exec app python -m scripts.backup now     # Docker
python -m scripts.backup now                             # without Docker (backend folder, venv active)
```

**Option A - Docker**
```powershell
git checkout main
git pull                                  # after merging the Week 9 PR (or: git checkout week-9)
docker compose up -d --build
docker compose logs app                   # [bootstrap] database is up to date
```

**Option B - without Docker**
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m alembic upgrade head            # Running upgrade 0008 -> 0009, alert routing per person ...
python -m pytest                          # 496 passed
cd ..\frontend
npm ci
npm test                                  # 59 passed
npm run build
cd ..\backend
python -m uvicorn app.main:app --reload
```
Nothing new is needed in `.env`. The values that moved to the dashboard keep working from `.env`
until you save them in Settings. `backend\.env.example` says which ones.

### Try it

1. **Settings -> Business.** Check the name: it is what the assistant now calls your shop. Fix it if
   it says "our store" or is out of date.
2. **Settings -> WhatsApp templates.** If a red box appears, a lead-form or follow-up message would
   fail. Usually a template name or the number of {{1}}, {{2}} values differs from what Meta
   approved.
   - **With `META_API_MODE=live`:** the list and statuses come from WhatsApp Manager.
   - **Otherwise:** copy your templates into "Your template list".
3. **Settings -> Message prices.** Enter Meta's current rate card for India. The note field is for
   where the prices came from.
4. **Alerts.**
   - Each person opens **You** and chooses email and/or Telegram and which alerts.
   - They press **Send me a test**.
   - With `ALERTS_MODE=log` it says "written to the server log (test mode)". For real messages, set
     `ALERTS_MODE=live` and SMTP or the Telegram bot in `.env`.
   - **Settings -> Who gets alerts** decides what the admins and the shop address also get.
5. **Lockout.**
   - In a private window, type a colleague's email with a wrong password 5 times: the 6th attempt
     says "Too many failed sign-ins".
   - **Team** shows "Locked until ..." for them. Press **Unlock**.
6. **Catalog.**
   - Products -> **Export** opens in Excel. Change a price, add a row, then save as **CSV UTF-8**.
   - Products -> **Import**: check the preview, then press **Import**.

### Troubleshooting

| Symptom | Fix |
|---|---|
| "Too many failed sign-ins" for someone who knows their password | Team -> **Unlock** (or Reset password). It also clears by itself after 15 minutes |
| Everyone is refused at once (after many wrong tries from one place) | The address limit: wait 15 minutes. Behind ngrok without Docker, start uvicorn as in the steps so it sees each visitor's real address |
| "Save the sheet as CSV first" | Excel: File -> Save As -> **CSV UTF-8 (Comma delimited)** |
| Import says "column ... also on row N" | The same SKU appears twice in the file |
| Test alert: "email alerts are not set up in .env" | `ALERTS_MODE=live` with `SMTP_HOST` (and username/password) in `backend\.env`, then restart |
| Telegram test fails with 400 "chat not found" | The person must first send any message to the bot; check the chat ID |

### Your actions this week
- After upgrading: check Business, Templates and Message prices in Settings.
- Ask each salesperson to set their alerts on **You** and press **Send me a test**.

### Next
**Week 10 - audit log page and team checks.** The Activity page gets filters (who, what, when).
Lifecycle tests run with several people working at once, plus permission drills. Analytics moves
to query classes.

---

## Week 10 - Audit log page, tamper-evident chain, team drills; Phase 2 complete (2026-12-04) - branch `week-10`

Phase 2 plan for this week: an Audit log page with filters, the audit log made tamper-evident,
lifecycle and permission drills with several people acting at once, analytics as query classes, and
the Phase 2 close-out. Decisions D-054 to D-057.

### What was built

| Area | Where | Notes |
|---|---|---|
| Audit log page | **Audit log** (admins), `/audit`; `app/api/audit.py`, `app/domain/audit.py` | Every entry in plain words ("owner@store.test gave Kiran's lead to Ravi - note: call today"), grouped by day. Filters: what (sign-ins, team, settings, products, leads, alerts, follow-ups), who, from/to dates, and everything about one lead or person. Click an entry for the IP address and the recorded details. **Show older** loads more |
| History from Team | **Team** -> **History** on each person | Opens the Audit log about that person |
| Export | Audit log -> **Export CSV** | The filtered entries (up to 10,000) for Excel, with each entry's number and hash |
| Tamper-evident chain | `app/services/audit_chain.py`, migration `0010` | The worker numbers each new entry within seconds and links it to the previous one by a SHA-256 hash. The page checks the whole chain on every visit: "Intact: N entries checked" and a **fingerprint**, or which entry was deleted, changed or relinked. The database refuses to delete entries, or to change a numbered one |
| Drills | `tests/test_drills_team.py` | Every route as signed-out, salesperson and admin; two businesses; two admins giving out one lead; simultaneous assignments at the limit; two people marking one sale; a takeover while the assistant writes; a failure after the checkpoint; a busy database |
| Fixes the drills found | `app/worker/processor.py`, `app/db/checkpoint.py`, `app/services/assignment.py`, `app/leads/service.py`, `app/messaging/outbox.py` | See D-055. The important one: while the model was writing a reply, the dashboard could fail for everyone else (the database stayed locked) |
| Analytics | `app/analytics/queries.py` | One class per part of the page; same numbers as before (D-056) |

### Test results (sandbox)

- **Backend:** `pytest` **514 passed** on Python 3.13 and 3.11 (496 from Week 9 + 18 new:
  test_drills_team 10, test_audit_log 7, test_migration_0010 1). `ruff check` / `ruff format --check`
  clean. `alembic check` clean; 0009 -> 0010 -> 0009 -> 0010 round trip.
- **The drills, before the fixes:** four failed for real reasons:
  - two admins giving out one lead both succeeded, and the owner history disagreed with the lead;
  - two simultaneous assignments took a salesperson over their limit;
  - one sale could be recorded twice;
  - with the model holding the database, a dashboard request failed after 5 s with a server error.

  After the fixes all pass.
- **Mutation checks:** I broke each rule on purpose, and all **17** were caught by a test.
  - **Drills (8):**
    - the owner overwritten without checking;
    - the limit not counted again;
    - the status overwritten without checking;
    - the model called holding the lock;
    - the lead not read again after the model;
    - the outbox sending into a takeover;
    - capture not idempotent;
    - a busy database as a server error.
  - **Audit (9):**
    - the hash ignoring the details;
    - missing entries not noticed;
    - the previous hash not compared;
    - entries sealed out of order;
    - no delete trigger;
    - the category filter ignored;
    - the date filter off by a day;
    - an assignment described wrongly;
    - the export ignoring the filters.

  "Previous hash not compared" survived at first. I added a test that relinks one entry, and now
  it is caught.
- **Analytics refactor:** the new classes return the same numbers as the old functions on three real
  databases for 1, 7, 30 and 90 days. Only the cost note's wording changed, on purpose.
- **Dashboard:** typecheck clean, **62 unit tests passed** (59 + 3). Build: 462 kB JavaScript (138 kB
  gzipped).
- **Browser tests:** **14 passed** on a fresh database (13 + the Week 10 flow):
  1. Open the Audit log: "Intact".
  2. Filter to team changes, then lead changes.
  3. Open "gave ... lead to ...", then "Everything about" that lead.
  4. Export the CSV.
  5. From Team, open a salesperson's History.

  The Audit log and Team pages were checked at phone width: no sideways scrolling.
- **Real upgrade:** the database the **Week 9 code** made in last week's browser run, upgraded to
  0010 with `foreign_key_check` and `integrity_check` clean. Then, with the Week 10 server:
  - the worker numbered the 46 older entries;
  - the chain is intact (47 checked);
  - the entries read in plain words ("owner@store.test unlocked Dev");
  - Analytics works.
- **Found and fixed while building:** the first version of the outbox rule would also have dropped
  the assistant's own "a colleague will reply" message. It now drops only messages decided before a
  person took over. A test covers it.

### Run it on Windows

**Back up first** (the database structure changes):
```powershell
docker compose exec app python -m scripts.backup now     # Docker
python -m scripts.backup now                             # without Docker (backend folder, venv active)
```

**Option A - Docker**
```powershell
git checkout main
git pull                                  # after merging the Week 10 PR (or: git checkout week-10)
docker compose up -d --build
docker compose logs app                   # [bootstrap] database is up to date
```

**Option B - without Docker**
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m alembic upgrade head            # Running upgrade 0009 -> 0010, tamper-evident audit log ...
python -m pytest                          # 514 passed
cd ..\frontend
npm ci
npm test                                  # 62 passed
npm run build
cd ..\backend
python -m uvicorn app.main:app --reload
```
Nothing new is needed in `.env`.

### Try it

1. **Audit log** (left menu, admins). Within a few seconds of starting, the top says **Intact** with
   the number of entries checked. Older entries were numbered when the server first started after the
   upgrade.
2. **Note the fingerprint.** Write down the latest entry number and the fingerprint shown at the top
   (point at it to see it in full) and keep them outside the server, for example in an email to
   yourself, once a month. To check later, export the CSV: that entry number's "entry hash" must
   still be the fingerprint you wrote down. If not, the log was rewritten.
3. **Filters.** What -> **Leads**, then click an entry and **Everything about** that lead. Try a date
   range.
4. **Team -> History** on a salesperson: everything done to their account.
5. **Export CSV** opens in Excel with the filtered entries.
6. **Two people at once** (optional). Open the same unassigned lead in two browsers as two admins and
   give it to different people. The second one is told "Someone else changed this lead's owner just
   now". Reload to see who has it.

### Troubleshooting

| Symptom | Fix |
|---|---|
| New entries show "new" instead of a number | Normal for a few seconds; the worker numbers them. If it stays, check the server log for the worker |
| Audit log says an entry was changed or is missing | Someone edited the database file directly. Compare with the last backup (`scripts.backup list`) and the fingerprint you noted. The log still shows everything else |
| "The server is busy for a moment" | The database was busy for over 5 s (for example a backup on a slow disk). Try again; if frequent, see the server log |
| "Someone else changed this lead's owner/status just now" | Another person changed it first. Reload the lead |

### Your actions this week
- After upgrading, open the Audit log once and note the fingerprint.
- Decide what comes next from the Phase 2 close-out in docs/limitations_and_next_phase.md.

### Next
**Phase 2 is complete.** The proposed next phase (going live with Meta, the model choice, hosting,
and more than one shop) is in docs/limitations_and_next_phase.md.

---

## Week 11 - Ready for a server: deployment, hardening, off-site backups, monitoring, retention (2026-12-05) - branch `week-11`

Plan, after Phase 2: everything on the build side for salespeople to use the system every day on a
server. Decisions D-058 to D-064. Guides: [docs/deployment.md](deployment.md) and
[docs/security_review.md](security_review.md).

### What was built

| Area | Where | Notes |
|---|---|---|
| Server kit | `deploy/` | Caddy (automatic HTTPS) in front of the app, `install.sh` for Ubuntu (Docker, firewall, security updates, secrets, first admin), `update.py` (backup, build, swap, health check, **rollback of code and database**) |
| Security | `app/security.py`, `app/ops/config_check.py`, `app/auth/` | Strict CSP and other headers; 5 MB request limit; API docs off in production; refuses to start on unsafe settings; **sign-out ends the session on the server**; **Sign out everywhere** (You page); common and breached passwords refused |
| Off-site backups | `app/ops/offsite.py`, `app/ops/crypto.py`, `scripts/backup.py` | Daily encrypted copy (AES-256-GCM) to S3-compatible storage or a folder; `offsite-list`, `offsite-fetch`, `decrypt`, `keygen` |
| Monitoring | Settings -> **System**, `app/ops/health.py`, `app/ops/jobs.py` | Every check in plain words, what is not set up yet, newest errors; system alerts to admins (backup failed, repeated errors, audit log changed, weekly fingerprint); heartbeat to an uptime service; `/api/health` 503 when down; rotating logs |
| Customer data | Settings -> **Customer data**, `app/ops/retention.py` | Erase customers inactive for N months (off by default, buyers kept), raw webhook copies after 90 days, with a preview |
| Dependencies | `backend/requirements.lock`, CI | The image installs exact versions; pip-audit, npm audit and Trivy on every push; react-router-dom 7.18.7 |
| Load test | `scripts/loadtest.py` | A team working while customers write in, with a slow model |

### Test results (sandbox)

- **Backend:** `pytest` **560 passed** on Python 3.13 and 3.11 (514 from Week 10 + 46 new:
  test_week11_ops, test_deploy_update). `ruff check` and `ruff format --check` clean (now also
  deploy/). `alembic check` clean, and the 0010 -> 0011 -> 0010 -> 0011 round trip works.
- **Mutation checks: 20, all caught.**
  - **Headers and limits:**
    - no CSP;
    - HSTS over plain http;
    - streamed bodies not counted.
  - **Configuration:** unsigned webhooks allowed in production.
  - **Off-site backups:**
    - a truncated backup accepted;
    - a copy repeated every hour;
    - copies never pruned.
  - **Alerts and monitoring:**
    - system alerts not throttled;
    - an uptime ping while the worker is stuck;
    - health 200 when down;
    - no heartbeat per event.
  - **Retention:**
    - buyers erased;
    - 1-month retention allowed;
    - waiting webhooks deleted.
  - **Sign-in:**
    - a signed-out token still works;
    - common passwords allowed.
  - **Updates:**
    - a rollback that keeps the new database;
    - a restarting version counted as fine.
  - **Parallel replies:**
    - one customer's messages in parallel;
    - replies waiting for the whole batch.
- **Dashboard:** typecheck clean, **66 unit tests passed** (62 + 4). `npm audit` (shipped code): 0
  vulnerabilities after react-router-dom 7.18.7. `pip-audit` on requirements.txt and
  requirements.lock: none known.
- **Browser tests:** **15 passed** (14 + the Week 11 flow, which fails on any CSP violation). They
  were run **through Caddy 2.10.2 over HTTPS/HTTP2** with its local certificate, live-updates
  socket included.
  - Separately, a Chromium pass over every page with inline styles forbidden found no violations,
    so the CSP has no `'unsafe-inline'` at all.
  - At phone width (390 px) the System, Customer data and You pages have no sideways scrolling.
- **Through Caddy (real binary, checksum verified):**
  - HTTPS with HSTS, CSP and frame denial;
  - http -> https 308;
  - a forged `X-Forwarded-For: 203.0.113.99` was ignored: the sign-in attempt recorded the real
    address.
- **Installer:** `shellcheck` clean.
  - A dry run on Ubuntu 24.04 wrote `deploy/.env` and `backend/.env` (APP_ENV=production, https
    DASHBOARD_URL, three new random secrets, mode 600). On a second run it kept both.
  - The generated settings start with warnings only, no errors.
  - The production compose file is valid: only Caddy publishes ports (80, 443, 443/udp), and the
    app only `expose`s 8000.
- **Updates:** the rollback logic is tested with a scripted host (8 cases). The real thing (Docker,
  Caddy, a good update, a broken update with a migration) runs in CI's new "deploy" job: this
  sandbox cannot pull images from Docker Hub. The broken version was checked here too: its
  migration runs and then the start-up fails with exit code 3, as the CI job expects.
- **Load test** (`scripts/loadtest.py`, test model made to take **20 s** per reply, like an 8B model
  on a CPU):

  | Run | What | Dashboard | Customers |
  |---|---|---|---|
  | A | 10 salespeople working for 6 minutes (inbox refresh, open, reply, status, take over / hand back), admin giving out leads, ~3 customers a minute | 3,809 requests, **p95 at most 38 ms**, 0 errors | Salespeople took most chats over, so few assistant replies to time |
  | B, before the fix | 10 customers at once, then 2 a minute | - | the replies waited for the **whole batch** before being sent (found here, D-065) |
  | B, `WORKER_CONCURRENCY=1` | same | p95 19 ms | median **100 s**, slowest 181 s, 24% within 60 s |
  | B, `WORKER_CONCURRENCY=4` | same | p95 18 ms | median **27 s**, slowest 61 s, **85% within 60 s**; 3 handed to a person on purpose (asked for a call) |

  The model's speed decides how fast customers are answered. A GPU model (2-5 s) meets the
  1-minute target at either setting. With a slow model, set `WORKER_CONCURRENCY` to what the model
  server can run at once.
- **Found and fixed while building:**
  - an empty `API_DOCS=` in .env stopped the server starting (the installer copies the example
    file); now a test loads the example file;
  - the installer stopped early when the domain did not resolve yet;
  - the Trivy action's tags are named `v0.33.1`, not `0.33.1` (now pinned to the commit);
  - "Sign out everywhere" also matched the phone test's "Sign out" button;
  - a Week 3 test (`test_stop_on_instagram`) failed about 1 run in 8 on a busy machine. It only
    passed when the comment arrived in the same clock second as the STOP. The times are now
    pinned, and a new test checks the other half of D-030: a comment written after the STOP is
    answered.

### Run it on Windows (the office PC, as today)

**Back up first** (the database structure changes: migration 0011):
```powershell
docker compose exec app python -m scripts.backup now     # Docker
python -m scripts.backup now                             # without Docker (backend folder, venv active)
```

**Option A - Docker Desktop**
```powershell
git checkout main
git pull                                  # after merging the Week 11 PR (or: git checkout week-11)
docker compose up -d --build
docker compose logs app                   # [bootstrap] database is up to date; warnings list what is not set up
```
From now on, update with: `python deploy\update.py --compose docker-compose.yml --env-file ""`.

**Option B - without Docker**
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt           # adds boto3 (off-site backups)
python -m alembic upgrade head            # Running upgrade 0010 -> 0011, system_status and revoked_tokens
python -m pytest                          # 560 passed
cd ..\frontend
npm ci
npm test                                  # 66 passed
npm run build
cd ..\backend
python -m uvicorn app.main:app --reload
```
Nothing new is required in `.env`. New, optional: `OFFSITE_BACKUP` and friends,
`HEALTHCHECK_PING_URL`, `LOG_FILE`, `API_DOCS`, `MAX_REQUEST_MB` (backend/.env.example lists them).

**Moving to a server** (when you are ready): docs/deployment.md, part A.

### Try it

1. **Settings -> System.** Each line is a check. "Before real customers use it" lists what is still
   to set up; in test mode that is the Meta connection, the model, off-site backups, alerts and the
   uptime monitor. Press **Check the AI model** to time Ollama.
2. **Off-site copy to a folder** (2 minutes):
   - Make a key: `python -m scripts.backup keygen`. Put the printed line in `backend/.env`, plus
     `OFFSITE_BACKUP=folder` and `OFFSITE_BACKUP_DIR=C:\Users\<you>\Google Drive\lead-desk` (or
     any folder).
   - Restart, then run `python -m scripts.backup offsite`.
   - The folder now has `backups\app-....db.enc` (unreadable without the key) and
     `fingerprints\...json`.
   - Then the drill: `python -m scripts.backup offsite-list` and
     `python -m scripts.backup offsite-fetch <name>`, which should say "Downloaded, decrypted and
     checked".
3. **Settings -> Customer data.** Choose "After 24 months": the line below says how many customers
   that would erase now. Nothing happens until you press Save, and then only at the next daily run.
4. **You -> Lost a phone? -> Sign out everywhere.** You are signed out; sign in again. The Audit log
   shows it.
5. **Change password** to `password123`. It is refused as a common password.
6. **Uptime monitor** (optional): make a free check at healthchecks.io (period 5 minutes, grace 10).
   Put its ping URL in `HEALTHCHECK_PING_URL` and restart. Within 5 minutes it shows "up". Stop the
   server, and after the grace period it emails you.

### Troubleshooting

| Symptom | Fix |
|---|---|
| The container keeps restarting; the log says "cannot start: ..." | A setting is unsafe for production (e.g. `META_VERIFY_SIGNATURES=false`, or `OFFSITE_BACKUP` without `BACKUP_ENCRYPTION_KEY`). Fix it in backend/.env |
| "That password is one of the most common ones" | Choose another; a few unrelated words work well. Existing passwords keep working |
| Signed out on every device | Someone pressed Sign out everywhere, or the password was changed or reset. Sign in again |
| "Off-site copy: failing" on the System page | The text says why: the folder is missing (drive not connected), wrong key, or wrong bucket or credentials |
| `/docs` answers 404 | Off in production; set `API_DOCS=true` if you need it |

### Your actions this week
- Decide where it will run (docs/deployment.md: cloud server or the office PC).
- Make the backup key, set up an off-site target, and store the key in a password manager.
- Decide how long to keep inactive customers (Settings -> Customer data).

### Next
**Week 12 - go-live readiness:** a checker for the Meta connection, the server and the model; the
dashboard as an installable phone app with alerts; before/after comparison with the baseline;
guides for salespeople and admins.

---

## Week 12 - Go-live readiness: phone app with notifications, go-live checklist, before and now (2026-12-06) - branch `week-12`

Plan: the last build-side week before the business's own go-live steps. Decisions D-066 to D-068.
**Start here next: [docs/go_live.md](go_live.md).**

### What was built

| Area | Where | Notes |
|---|---|---|
| Phone app | `frontend/public/manifest.webmanifest`, `sw.js`, icons | The dashboard installs on a phone or computer and opens full-screen from the home screen |
| Push notifications | You page -> **Turn on for this device**; `app/alerts/webpush.py`, `app/services/push.py` | Alerts pop up even when the app is closed; tapping one opens the lead. Per device, switchable. Encrypted to the device (RFC 8291) and signed (RFC 8292); only browsers' push services are accepted |
| Go-live checklist | Settings -> **Go-live checklist**; `python -m scripts.golive` | Checks the https address from outside, Meta's webhook handshake, the certificate, the WhatsApp number and templates, Page and WhatsApp subscriptions, Instagram, the model's speed, alerts, backups, monitoring and the business setup; each red line says how to fix it |
| Before and now | Settings -> **Before automation**; Analytics -> **Before and now** | The figures from before next to the period's, marked better or worse |
| Guides | `docs/go_live.md`, `docs/guide_salesperson.md`, `docs/guide_admin.md` | Your steps in order; daily use for salespeople and admins |

### Test results (sandbox)

- **Backend:** `pytest` **576 passed** on Python 3.13 and 3.11 (560 from Week 11 + 16 in
  test_week12). `ruff` and `alembic check` clean; 0011 -> 0012 -> 0011 -> 0012 works.
- **Standards:**
  - the push encryption reproduces **RFC 8291's published test vector byte for byte**, and the
    reference library (`http_ece`) decrypts our messages;
  - the VAPID signature verifies with the public key the browser receives.
- **Mutation checks: 16, all caught.**
  - **Push:**
    - any push address accepted;
    - an unsubscribed phone kept;
    - push sent though switched off;
    - push blocked in test mode;
    - the wrong record delimiter;
    - a tap opening the alerts page instead of the lead;
    - the VAPID key remade each time;
    - someone else's device removable.
  - **Checklist:**
    - templates not checked for approval;
    - a red quality rating passing;
    - the webhook answer not compared;
    - another server's address accepted;
    - missing Page fields ignored;
    - unreachable salespeople not named.
  - **Before and now:**
    - better/worse reversed;
    - dates in any order.
- **The checklist caught a real mistake while I wrote its tests:** my sample templates had the wrong
  number of values for the default follow-ups. That is exactly the "approved but WhatsApp refuses
  it" case it is there for.
- **Dashboard:** typecheck clean, **69 unit tests passed** (66 + 3), `npm audit` 0. Build: 480 kB
  JavaScript (142 kB gzipped).
- **Browser tests: 16 passed** (15 + Week 12). The Week 12 test:
  - the manifest and icons are served and the service worker registers;
  - **Turn on for this device** subscribes and the device is listed (the push service is simulated
    with a real P-256 key, because the test browser can't reach Google);
  - Before automation -> Analytics shows "Better";
  - the go-live checklist says "Not ready yet" in test mode, with the Meta line to fix.

  Phone width (390 px): the Go-live checklist, Before automation, Analytics and You pages have no
  sideways scrolling.
- **Real upgrade:** the database the Week 11 code made upgraded to 0012, with foreign-key and
  integrity checks clean. With the Week 12 server:
  - push, the baseline and the checklist work on the old data;
  - the audit chain is intact (29 entries);
  - existing alert settings get push on.
- **Found while building:**
  - Chromium refuses to register the service worker on a self-signed certificate, even with errors
    ignored. The real Let's Encrypt certificate on the server is fine, so the browser tests use the
    local http address (a secure context too);
  - CI's browser (Playwright's headless shell) has no Push API and reports notifications as
    "denied". The browser test now stands in for both, and passes on the headless shell and on
    full Chromium;
  - two hints in the checklist pointed at the wrong section of meta_setup.md;
  - meta_setup.md now explains subscribing the app to the WhatsApp account, and points to the
    Activity page instead of /docs (off in production).

### Run it on Windows

**Back up first** (migration 0012):
```powershell
docker compose exec app python -m scripts.backup now     # Docker
python -m scripts.backup now                             # without Docker
```
**Docker:** `python deploy\update.py --compose docker-compose.yml --env-file ""` (it backs up,
updates and rolls back if needed), or as before: `git pull` and `docker compose up -d --build`.

**Without Docker:**
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m alembic upgrade head            # Running upgrade 0011 -> 0012, push_subscriptions ...
python -m pytest                          # 576 passed
cd ..\frontend
npm ci
npm test                                  # 69 passed
npm run build
cd ..\backend
python -m uvicorn app.main:app --reload
```
Nothing new is required in `.env` (`WEB_PUSH_SUBJECT` is optional).

### Try it

1. **Settings -> Go-live checklist -> Run the checks.** In test mode it lists what is missing,
   grouped, each with how to fix it. This is your to-do list for going live (docs/go_live.md).
2. **Settings -> Before automation:** enter your old first-reply time and reply rate, then open
   **Analytics**: "Before and now" appears at the top.
3. **Notifications on your phone:**
   - Browsers allow them only on https: use the ngrok address on the office PC, or the server.
   - Open the dashboard on your phone and install it (Android: menu -> Install app; iPhone:
     Share -> Add to Home Screen).
   - Then **You -> Turn on for this device**, and **Send me a test**.
4. **Guides:** give `docs/guide_salesperson.md` to the salespeople.

### Troubleshooting

| Symptom | Fix |
|---|---|
| "This browser can't show notifications" | Use Chrome, Edge, Firefox or Samsung Internet; on iPhone, add to the Home Screen first (iOS 16.4+) |
| No "Turn on" button, or nothing happens | The page must be on https (not http://192.168...); notifications must not be blocked in the site settings |
| The test says push "failed: push service answered 403" | The server's clock may be wrong (the signature has a time); check the server's time |
| A device shows an error | Turn it off and on again on that device |
| The checklist says "not as this server" | DASHBOARD_URL points somewhere else (an old ngrok address?) |

### Your actions
Follow **[docs/go_live.md](go_live.md)**, starting with Meta's approvals.

### Next
The build side is complete. Next is your go-live (docs/go_live.md) and a 2-week pilot; then the
next phase in docs/limitations_and_next_phase.md (the model choice on your messages, several
businesses, voice notes).

---

## After Week 12 - Setup_Command.md: install and test from the zip (2026-12-04) - branch `setup-guide`

**What was added:**
- `Setup_Command.md` in the repository root. It takes a new tester from a downloaded zip to a
  working, tested installation, with every command in order:
  - tools, the Python environment and the settings file;
  - the database, a test account and the sample products;
  - backend tests, then the dashboard's tests and build;
  - start, demo customers, browser tests, a hands-on tour, and stop, restart or reset;
  - the Docker and Ollama options, the macOS/Linux differences, and troubleshooting.
- The README links to it.
- `npm audit fix`: `ws` 8.22.0 -> 8.23.1. It is a test-only dependency, pulled in by jsdom, and had
  a newly published advisory (GHSA-37g9-w4hg-h9qr). A fresh `npm ci` now reports 0
  vulnerabilities. The dashboard's tests still give 69 passed.

**How it was checked:** the guide was followed literally, twice, each time from a fresh zip in an
empty folder.
- **PowerShell 7 run:** the Windows commands as written. The only change was the folder path.
  Notepad, which can't run on Linux, was replaced by the same three edits.
- **bash run:** the macOS/Linux changes.

Both runs gave 576 passed, 69 passed, the build, 8 demo customers, the air-fryer answer, 16 passed
in the browser, and a working start from scratch.

**Docker:** Docker Hub was blocked in the sandbox, so the image could not be built there.
- Instead, its start command was run in production mode with the guide's Docker settings: the
  account was created, the catalog loaded, and the demo gave 8 customers.
- The image itself is built and run by CI's "docker" job.

---

## After Week 12 - README rewritten, with screenshots (2026-12-04) - branch `readme`

The README now describes the project for academic and industry readers:
- **Framing:** abstract, problem statement with the evidence on lead-response speed, objectives
  and contributions;
- **Design:** the event-flow diagram (Mermaid), the agents and techniques (hybrid retrieval,
  grounded generation, explainable scoring, exactly-once messaging, team governance);
- **Evidence:** evaluation results, and security and compliance;
- **Practical sections:** getting started, deployment, technology stack, development process,
  limitations, references.

**Screenshots:** the 13 images in `docs/screenshots/` were taken from a fresh test-mode instance
with simulated data.
- **Data:** `scripts.simulate demo` plus a few scenarios, three salespeople, assigned leads, two
  sales, and "before" figures.
- **Capture:** Playwright at 1440x900, device scale 2; the phone views were taken as an iPhone 14.
- **Compression:** with pngquant, from 7.2 MB to 1.8 MB.

The figures quoted in the README were checked against the code and the run log:
- the scoring weights;
- the credit points;
- the test counts;
- the load test;
- the bundle size: 480 kB, 141 kB gzipped.

---

## After Week 12 - Installation fixed for every platform; Windows in CI (2026-12-04) - branch `install-fix`

**The report:** "version conflicts" made the installation fail.

**What was checked:**
- **Resolution with uv, for each target:** the requirement files resolve for Windows x64, x86 and
  ARM64 on Python 3.11-3.15, and every package has a ready-made Windows wheel. The exceptions are
  `http-ece` (pure Python, builds anywhere) and PyYAML on Windows ARM with Python 3.11.
- **Real pip installs** on Python 3.11, 3.12, 3.13, 3.14 and 3.15, each with the pip that version
  ships with: all succeed.

So the files don't conflict. The causes are around them, listed in D-069, and they are fixed:
- **`requirements-dev.lock` (new) and `requirements.lock`:**
  - exact versions, for every platform;
  - `pip check` is clean on 3.11-3.15;
  - CI fails if a lock goes stale.
- **`Setup_Command.md` installs `requirements-dev.lock`,** checks `python --version`, and names the
  exact pip errors with their fixes.
- **CI "windows":** Setup_Command.md on a real Windows machine (Windows PowerShell 5.1) on Python
  3.13, 3.14 and 3.15. It covers install, database, account, catalog, all backend tests, the
  dashboard tests and build, the server, the demo and the browser tests.

**Found by the first Windows run:**
- **Bug fixed:** alert log lines with emoji were lost when output went to a file (cp1252). Fixed
  in `configure_logging`; the test `test_log_lines_with_emoji_survive_a_windows_code_page` fails
  without the fix and passes with it.
- **CI correction:** the server must start in the same CI step as the browser tests, because
  Windows ends a step's processes when the step finishes.

**Results:**
- **Backend tests:** 577, on Linux with Python 3.11, 3.13 and 3.14.
- **Python 3.15:** 3.15.0 final passes on Windows in CI. The sandbox only has a 3.15 beta, where
  `cryptography` does not load; that is a limitation of the beta.

---

## Week 13 - Baseline release requirements: accounts by email, passwords, limits, privacy (2026-12-07) - branch `week-13`

**The request:** check the dashboard at every screen size; add email validation, password rules,
forgot and reset password, and invitations by email ("industrial product" basics). Then: check the
18 baseline release requirements, list what is missing, and implement it.

**The result:** all 18 are in place. [docs/release_checklist.md](release_checklist.md) maps each
one to its evidence. Decisions D-070 to D-075.

### What was built

| Area | Where | Notes |
|---|---|---|
| Email validation | `app/domain/email.py`, `src/lib/email.ts` | One rule everywhere (RFC 5321 lengths, international domains, no IPs), with "did you mean gmail.com?" |
| Account emails | `app/mail/`, table `outbound_emails` | Queued with the request, sent by the worker over SMTP, retried; codes removed after sending |
| Test mailbox | `/mailbox` (outside production only) | Shows the emails that would have been sent, so everything can be tried without an email account |
| Invitations | Team -> Add person (default) | A link to choose your own password: 256-bit, in the URL fragment, once, 72 hours; Send again / Cancel |
| Forgot password | Sign-in -> **Forgot password?** | A 6-digit code by email: 15 minutes, 5 tries, same answer for any email, rate-limited; every session ends afterwards |
| Admin reset | Team -> **Email a reset code** | Or a temporary password, as before |
| Your details | You page | Change your name; change your email (password plus codes at both addresses); confirm your email |
| Notices | Emails | "Your password was changed", "Your email was changed" (to the old address) |
| Passwords | `app/auth/security.py`, `src/components/password.tsx` | NIST SP 800-63B-4: 15-128 characters, blocklist, runs, your own name; SHA-256 pre-hashed bcrypt, old hashes upgraded at sign-in; Show/Hide, Caps Lock, a strength meter, a confirm box |
| Sign-in | `src/pages/Login.tsx` | Field errors, "your session ended" message, back to the same page afterwards |
| Rate limits | `app/ratelimit.py` | Every API route: 600 a minute per session or address; webhooks 2,400 |
| Errors | `app/main.py`, `src/components/errors.tsx` | Unexpected errors: one sentence plus a trace ID; a crash screen, a 404 page, an offline banner |
| Privacy | `/privacy`, Settings -> **Privacy notice**, lead -> **Download their data** | A public notice from the settings (DPDP Act and Rules 2025); a customer's copy of their data |
| Screen sizes and accessibility | `frontend/e2e/quality.spec.ts` | Every page at 8 sizes (320-1920 px) and axe-core WCAG 2.2 AA; contrast, touch targets and keyboard-reachable scrolling fixed |
| Go-live | Settings -> Go-live checklist | New lines: account emails, privacy contact |
| Database | migration `0013` | `outbound_emails`, `user_tokens`, `rate_limit_hits`; `users.email_verified_at`, `password_changed_at` |

### Test results (sandbox)

- **Backend:** `pytest` **631 passed** on Python 3.13 and 3.11 (577 before Week 13 + 54 in
  `test_week13.py`; older tests updated for the new rules). `ruff` clean.
- **Database upgrade on a copy of a Week 12 database:** 0012 -> 0013 -> 0012 -> 0013 works and the
  integrity check passes. The old password still signs in, and its hash is upgraded to `v2:`.
- **Mutation checks: 12, all caught:**
  - any reset code accepted;
  - "Send again" keeping the old link;
  - a different answer for an unknown email;
  - the minimum back to 8;
  - forgot password not rate-limited;
  - codes kept after sending;
  - the mailbox on in production;
  - a reset not ending sessions;
  - IP-address domains accepted;
  - an invitation working twice (first missed; a test was added);
  - the API not rate-limited;
  - a 500 showing the exception.
- **Dashboard:** typecheck clean, **90 unit tests passed** (69 + 21), `npm audit` 0. The strength
  meter loads only on password pages (~250 kB gzipped). The app itself: 511 kB, 151 kB gzipped
  (480/141 in Week 12); the build's size warning now starts at 600 kB.
- **Browser tests:** **24 passed** (20 dashboard, including invitation, forgot password and change
  of email through the test mailbox, and 4 quality: 8 sizes signed in and out, axe at phone and
  desktop size, 0 violations).
- **CI (Linux 3.11/3.13/3.14, Windows 3.13/3.14/3.15, Docker, deploy):** green after one fix.
  The first Windows run found low-contrast status text on the System page ("Needs attention" in
  the warm colour), a state the sandbox server never reached. Status words, the go-live verdict,
  the Before-and-now column and the inbox tab counts now use the text colours.
  A second Windows run showed a race: the "Your session ended" note was read once and removed,
  so a sign-in page mounted a second time (or a late 401 arriving on /login) lost it. It is now
  kept for the page load until the next sign-in, and a 401 on a signed-out page is ignored; a unit
  test mounts the page twice, and the browser test passed 10 times in a row.
- **Found by the new checks, and fixed:**
  - the catch-all for unexpected errors found an admin changing someone's email failing with a 500
    (two audit fields with the same name);
  - axe found low-contrast grey and coloured text, small touch targets, and tables a keyboard
    couldn't scroll.

### Run it (Windows, PowerShell)

From a fresh copy, follow [Setup_Command.md](../Setup_Command.md). On an existing Week 12 copy:

```powershell
cd C:\lead-desk\backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.lock
python -m alembic upgrade head          # ... 0012 -> 0013, outbound_emails, user_tokens ...
python -m pytest                        # 631 passed
cd ..\frontend
npm ci                                  # 0 vulnerabilities
npm test                                # 90 passed
npm run build
cd ..\backend
python -m uvicorn app.main:app
```

Then, in the browser:
1. **Team -> Add person** with "Send an invitation email". Open http://127.0.0.1:8000/mailbox in a
   private window, type their email, open the link, and choose a password of 15 or more characters.
2. Sign out -> **Forgot password?** -> the same email. The 6-digit code is in the mailbox.
3. **You** page: change your name or email (codes go to both addresses, both in the mailbox).
4. http://127.0.0.1:8000/privacy: fill in **Settings -> Privacy notice** and see it change.

Browser tests (server running, demo loaded): `cd ..\frontend; npm run e2e` -> **24 passed**.

**For a real server:** set `SMTP_*` and `EMAIL_FROM` in `backend/.env` (deployment.md, "Account
emails"). Existing passwords keep working; the 15-character rule applies when a password is next
set.

### Still open

Two-factor sign-in for admins and an idle timeout (ASVS Level 2), an outside penetration test, and
a lawyer's review of the privacy notice (release_checklist.md).

---

## Week 14 - Reliable, manageable, user-friendly: the product checklist (2026-12-08) - branch `week-14`

**The request:** go through the second checklist (profiles, deletion and export, sessions, admin
dashboard, RBAC, email and in-app notifications, error tracking, performance monitoring, CI/CD,
tests, dependency scanning, rollback, responsive UI, accessibility, audit logs, staging) and build
whatever is missing, completely.

**The result:** all 17 are in place.
- 7 were already complete.
- 4 were completed: profiles, CI/CD, scanning, rollback.
- 6 were built: deletion and export, sessions, Overview, error tracking, performance monitoring,
  staging.

[docs/product_checklist.md](product_checklist.md) maps each one to its evidence. Decisions
D-076 to D-084.

### What was built

| Area | Where | Notes |
|---|---|---|
| Signed-in devices | You page; Team -> devices | Every sign-in a session (`user_sessions`, the token's `jti`): browser, address, last use; sign out one, the others, everywhere; admins too |
| Profile | You page | Phone, job title, theme (light / dark / like the device, saved on the account) |
| Your data | You page -> Download my data | One JSON file of everything held about you; audited |
| Delete account | You page; Team -> Delete account | Anonymised ("Deleted user"), signed out, leads back to the queue, an email to the old address; the address is free again |
| Export data | Settings -> Export data | Every table of the business as CSV in a ZIP; no secrets; audited |
| Overview | first page for admins | Needs attention now, today, the team (who is active), the system |
| Errors | Settings -> Errors | Server, worker and browser errors grouped by fingerprint; resolve / ignore; "came back"; alert per new kind |
| Performance | Settings -> Performance; `/metrics` | Request, worker, model and page-load timings (Core Web Vitals) as histograms; slow and queue alerts; Prometheus format with a token |
| Staging | `APP_ENV=staging`, `STAGING=1 install.sh`, `scripts.staging_refresh` | Banner, noindex, never live Meta; filled from an anonymised production backup |
| CD | `.github/workflows/cd.yml`, `deploy/cd_deploy.sh`, `deploy/smoke.py` | main -> staging after CI; production by hand with approval; smoke test; rollback on failure |
| Rollback | `deploy/update.py --rollback`, `--history`, `scripts/schema.py` | Steps the schema back with the newer code, keeps the data written since |
| Scanning | `.github/dependabot.yml`, `.github/workflows/security.yml`, dependency review in CI | Weekly PRs, a Monday scan, PRs can't add a highly vulnerable dependency |
| Database | migration `0014` | `user_sessions`, `error_groups`, `error_events`, `perf_buckets`; users.phone, job_title, theme, deleted_at |

### Test results (sandbox)

- **Backend:** `pytest` **684 passed** (631 before Week 14; 47 in `test_week14.py` and 6 more
  in `test_deploy_update.py`). `ruff` clean. Migration
  0014 checked against the models (`alembic check`), and downgrade then upgrade works.
- **Dashboard:** typecheck clean, **102 unit tests passed** (90 + 12 in `week14.test.tsx`).
  No new npm packages: Web Vitals are measured with the browser's own PerformanceObserver.
- **Browser tests:** **28 passed**.
  - 4 new:
    - the Overview;
    - signing out another real browser from the You page;
    - Download my data;
    - a real dashboard error showing up on Settings -> Errors, then resolved.
  - The Overview and the three new Settings sections are in the 8-size and axe audits: 0
    violations.
- **Found while building:**
  - an admin now starts on Overview, so the browser tests' sign-in step goes to the leads after
    it;
  - the chart slots were aligned to round times;
  - `Python-urllib` and other script clients are named "A script or app";
  - the first Windows CI run showed long Windows paths pushing a stack trace past the
    8,000-character cap, so its start was cut. Long traces now keep their first quarter and their
    end;
  - a second Windows run showed the "Your session ended" note missing after a reload. The page
    had noticed the ended session itself just before the reload and already used the note up. The
    note now stays until the next sign-in, and the browser test reloads twice;
  - dependency review needs GitHub's dependency graph, which is off on this repository. The job
    says so and passes until it is turned on (Settings -> Code security);
  - checking the zip showed an update test writing a made-up entry into the real
    `deploy/.deploy-history.json` (a dataclass default fixed at import). That file could have
    misled a later `--rollback`. The default is now read when an Updater is made, and a test
    makes sure tests never touch the real file.

### Run it (Windows, PowerShell)

From a fresh copy, follow [Setup_Command.md](../Setup_Command.md). On an existing Week 13 copy:

```powershell
cd C:\lead-desk\backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.lock
python -m alembic upgrade head          # ... 0013 -> 0014, user_sessions, error_groups ...
python -m pytest                        # 684 passed
cd ..\frontend
npm ci
npm test                                # 102 passed
npm run build
cd ..\backend
python -m uvicorn app.main:app
```

Then, in the browser:
1. Sign in as the admin: you start on **Overview**.
2. **You page -> Where you're signed in:** sign in from a second browser too, then sign that one
   out from here. Try **Download my data** and the theme.
3. **Settings -> Errors**, **Performance**, **Export data**.
4. **Team:** each person's devices; **Delete account** on a test person.

Browser tests (server running, demo loaded): `cd ..\frontend; npm run e2e` -> **28 passed**.

**For a real server:**
- `python3 deploy/update.py` as before. From now on, `python3 deploy/update.py --rollback` can
  go back later.
- Staging, CD and `METRICS_TOKEN` are optional: deployment.md, "Staging" and "CI/CD".

### Still open

- From Week 13: two-factor sign-in for admins and an idle timeout (ASVS Level 2), an outside
  penetration test, and a lawyer's review of the privacy notice.
- New: a manual check with a screen reader before a public launch.
- The business: the SSH key and addresses for CD, if it wants automatic deployments.
