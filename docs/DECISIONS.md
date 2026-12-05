# Decisions Log

Every change made during development that differs from, or adds detail to,
the proposal (`project_proposal_ai_lead_gen_agent.txt`) or the spec
(`technical_implementation_spec.txt`). Each entry says what changed, why, and
which document section was updated.

Format: `D-NNN` - date - week - title, then Context / Decision / Impact /
Docs updated.

---

## D-000 - 2026-10-14 - Week 0 - Revision 2 of proposal and spec adopted

**Context:** Review of Revision 1 found outdated WhatsApp pricing assumptions,
a missing Instagram DM channel, Google Sheets used as the system of record,
and no webhook security.

**Decision:** Adopt Revision 2 of both documents as the baseline for
development.

**Docs updated:** Both documents, Revision 2 (see their revision notes).

---

## D-001 - 2026-10-14 - Week 1 - One webhook URL per Meta object, not per purpose

**Context:** Spec Rev 2 listed `/webhooks/meta/lead-form`,
`/webhooks/meta/comments`, `/webhooks/meta/messages` and
`/webhooks/whatsapp/messages`. In the Meta App Dashboard a callback URL is set
per webhook *object* (Page, Instagram, WhatsApp Business Account), not per
field. Lead forms (`leadgen`), Facebook comments (`feed`) and Messenger
(`messages`) are all fields of the Page object, so Meta would send all three
to one URL. Facebook comments and Instagram comments also come from
different objects, so a single "comments" URL could not work either.

**Decision:** Three URLs, one per object: `/webhooks/meta/page`,
`/webhooks/meta/instagram`, `/webhooks/whatsapp`. The body is split into
events and each event is classified by its content (`event_type`). Every URL
accepts any Meta payload, so a misconfigured subscription still works.

**Impact:** Meta setup is simpler (three URLs to paste). Agents receive
normalized event types and never depend on which URL was used.

**Docs updated:** Spec Rev 3, Section 3.1.

---

## D-002 - 2026-10-14 - Week 1 - Database table as the work queue (no Redis)

**Context:** Spec Rev 2 left the queue open (BackgroundTasks, Redis-based
arq/RQ, or a DB table). RQ does not run on Windows, and Redis adds a service
to install. FastAPI BackgroundTasks lose work if the server restarts.

**Decision:** `inbound_events` table is both the de-duplication record and
the durable queue. An asyncio worker inside the FastAPI process claims due
events, dispatches them through the router, and retries failures with
exponential backoff (5s, 10s, 20s ...) up to `WORKER_MAX_ATTEMPTS`. The
webhook endpoint wakes the worker immediately, so latency stays in
milliseconds. Events stuck in `processing` for 5 minutes are reclaimed.

**Impact:** Nothing extra to install on Windows; no lost events on restart.
At production scale this becomes a message queue (spec Section 6) without
changing the router or agents.

**Docs updated:** Spec Rev 3, Sections 1, 2 and 4.5 (`processed_events`
renamed and extended to `inbound_events`).

---

## D-003 - 2026-10-14 - Week 1 - Small schema additions

**Decision:**
- `leads.messenger_scoped_id` added: Facebook Messenger and Instagram give the
  same person different scoped IDs, so one column could not hold both.
- `products.sku` added and unique per business: the business's own product
  code, used to update products when the catalog is re-imported instead of
  creating duplicates.
- `users.is_active` added so a login can be disabled without deleting data.
- `inbound_events.user_id` is nullable: events that arrive before the
  business user is created are still stored (and shown by `/api/events`).

**Docs updated:** Spec Rev 3, Sections 4.1, 4.2, 4.5, 4.5a.

---

## D-004 - 2026-10-14 - Week 1 - Added /api/health and /api/events

**Context:** Not in the spec. Without a dashboard (Week 4) there was no way to
see whether Meta deliveries arrive and what happened to them.

**Decision:** `GET /api/health` (database, LLM provider, registered handlers;
`?deep=true` also checks Ollama) and `GET /api/events` (authenticated: recent
webhook events, status, attempts, errors, counts by status).

**Docs updated:** Spec Rev 3, Section 3.2.

---

## D-005 - 2026-10-14 - Week 1 - Fakes and a simulator for services the sandbox cannot reach

**Context:** The development sandbox cannot reach Meta, WhatsApp, Google
Sheets or Ollama's model downloads, and has no GPU.

**Decision:** Every external service sits behind an interface with a real
implementation and a fake (Week 1: `LLMClient` with `OllamaClient` and
`FakeLLMClient`; Meta/WhatsApp/Sheets senders follow the same pattern from
Week 2). `app/dev/payloads.py` builds webhook bodies in Meta's documented
formats; `scripts/simulate.py` signs and sends them to a running server.
`LLM_PROVIDER=fake` in `.env.example` lets the app run before Ollama is
installed.

**Impact:** All flows are tested in the sandbox with fakes. Each week's
RUNLOG lists the steps to verify the real services on the Windows machine.

**Docs updated:** None (implementation detail).

---

## D-006 - 2026-10-14 - Week 1 - Log masking rule tightened after sandbox run

**Context:** The first live run showed the phone-number mask also hiding
timestamps (`2026-10-14 14:04:19`) and digit runs inside trace IDs, which
made logs unreadable.

**Decision:** Mask only stand-alone runs of 10-15 digits (optional `+`,
optional single spaces), and in plain-text logs mask only the message, never
the timestamp or trace ID. Emails are masked to the first character.
Regression tests added for each case seen in the run.

**Docs updated:** None (implementation detail; spec Section 11 already
requires masking).

---

## D-007 - 2026-10-14 - Week 2 - Product vectors in the main database, not ChromaDB

**Context:** The spec allowed ChromaDB or pgvector. ChromaDB adds a heavy
dependency set to install on Windows and a second store to keep in sync with
the catalog. pgvector needs Postgres, and the prototype runs on SQLite.

**Decision:** `product_embeddings` table (vector as JSON, model name, text
hash). Retrieval loads the business's vectors and scores them in Python:
0.65 x cosine + 0.35 x keyword overlap, after price/category/stock filters.
Only new or changed products (or a model switch) are re-embedded.

**Impact:** No extra service; one backup covers everything. Scoring a few
hundred products takes milliseconds. For thousands of products, move scoring
to pgvector behind the same `get_product_context()` function.

**Docs updated:** Spec Rev 4 Sections 1, 2, 4.7; proposal Rev 3 Sections 4, 5, 6, 7.

---

## D-008 - 2026-10-14 - Week 2 - Built-in "hashing" embedder by default; model chosen by measurement

**Context:** The sandbox cannot download embedding models, and the user's
customer languages are not confirmed yet.

**Decision:** `EMBEDDING_PROVIDER=hashing` (word + character-trigram hashing,
no download) is the default so search works on any machine. `scripts/eval_retrieval.py`
measures top-1 / top-3 / MRR per language for any Ollama model on a labelled
query file. A 28-query synthetic starter set ships in `data/eval/`.

First result (hashing, sample catalog): English 100%, Hinglish 100%,
Tanglish 100% top-3; Hindi (Devanagari) 75% and Tamil script 50% top-3.
Native-script messages need a multilingual model (bge-m3 is the first
candidate); switch with `EMBEDDING_PROVIDER=ollama`.

**Docs updated:** Spec Rev 4 Section 1; proposal Rev 3.

---

## D-009 - 2026-10-14 - Week 2 - Transactional outbox for all outgoing messages

**Context:** If an agent called the WhatsApp API directly and a later step in
the same event failed, the worker's retry would send the message again.

**Decision:** The Send Gate writes the message as `queued` in the same
database transaction as the agent's other changes. After the transaction
commits, the worker's outbox step sends it (`sending` -> `sent`). Transient
API errors are retried with backoff (10s, 20s; 3 attempts); permanent errors
mark it `failed`. A message stuck in `sending` (server stopped mid-call) is
never re-sent - it is marked `failed` with "outcome unknown" after 10
minutes for a person to check. Each message has a unique idempotency key
(`reply:<inbound message id>`, `leadform:<leadgen id>`).

**Impact:** A customer never receives the same automatic message twice, and
a crash never silently loses one.

**Docs updated:** Spec Rev 4 Sections 2, 3.3, 4.3.

---

## D-010 - 2026-10-14 - Week 2 - Opt-out keywords and media handoff implemented now (basic)

**Context:** Spec puts opt-out verification in Week 5 and handoff alerts in
Week 3. Without them, Week 2 would answer a "STOP" with a product list, and
answer a voice note it cannot understand.

**Decision:** Basic versions now: STOP / UNSUBSCRIBE / CANCEL / BAND / BAND
KARO / "Stop messages" button -> `opted_out`, consent event, one
confirmation. Voice notes, photos and other media -> holding reply and
`is_human_takeover`. These replies use a new sender value `system`, which is
not silenced by a takeover (a salesperson reply is `salesperson`, an AI reply
is `agent`). Week 3 adds the salesperson alert; Week 5 adds multi-language
opt-out words and the nurture checks.

**Docs updated:** Spec Rev 4 Section 4.3 (sender values).

---

## D-011 - 2026-10-14 - Week 2 - Reply guardrails: placeholders, validation, catalog-only fallback

**Decision:** The LLM sees prices (to compare products) but must write
`{{price:SKU}}`, `{{stock:SKU}}`, `{{name:SKU}}`; code fills them. The final
text is validated (money = catalog price, other numbers and percentages must
appear in product data or the customer's message, no unsupported
offer/discount/EMI/free-delivery claims). Any failure - LLM down, invalid or
empty output, unknown SKU, failed validation - produces a deterministic
catalog-only reply. If no product matches either, a holding message is sent
and the lead is handed to a person. The Send Gate re-runs validation as a
second check.

**Impact:** Customers always get a correct answer quickly. With
`LLM_PROVIDER=fake` (sandbox), every reply is the catalog-only version.

**Docs updated:** Spec Rev 4 Section 10.

---

## D-012 - 2026-10-14 - Week 2 - Delivery receipts correct the cost estimate

**Decision:** WhatsApp status webhooks move a message forward only (sent <
delivered < read; `failed` always applies, with Meta's error code). When the
receipt says the message was not billable (free entry point / free customer
service), its estimated cost becomes 0 and the lead's total is corrected. A
receipt for an unknown message ID is retried up to 3 times (it can arrive a
moment before our "sent" record is saved), then ignored.

**Docs updated:** Spec Rev 4 Section 4.3.

---

## D-013 - 2026-10-14 - Week 2 - Read-only lead API and product search now

**Context:** Without them the Week 2 flows can only be checked by reading
the database.

**Decision:** `GET /api/leads`, `GET /api/leads/{id}` (with conversation)
from spec 3.2 brought forward in read-only form; new
`GET /api/products/search?q=` shows the scores the agents see. Week 4 adds
the write endpoints for the dashboard.

**Docs updated:** Spec Rev 4 Section 3.2.

---

## D-014 - 2026-10-14 - Week 2 - Cost estimates are configuration, not code

**Decision:** Per-message INR rates are settings (`WA_RATE_MARKETING_INR=0.8631`,
`WA_RATE_UTILITY_INR=0.12`, `WA_RATE_SERVICE_INR=0.12`). Service replies are
estimated at the utility rate, as Meta bills them since 1 October 2026. The
monthly free service-message allowance some providers report is not
deducted, so estimates err on the high side. Verify the rates against
Meta's current rate card before budgeting.

**Docs updated:** `backend/.env.example`.

---

## D-015 - 2026-10-14 - Week 3 - How Instagram and Messenger messages are sent and linked

**Decision:**
- Private replies, DMs, public comment replies and hiding comments go through
  the Page's Graph API endpoints with the Page token by default (Instagram via
  Facebook Login). `INSTAGRAM_API_BASE_URL=https://graph.instagram.com` switches
  Instagram to the Instagram-Login API (own token and account ID).
- Facebook comments are answered privately through Messenger. A Facebook
  commenter's ID is not their Messenger ID, so the lead stores it in a new
  column `leads.facebook_user_id`; the private reply's response returns the
  Messenger ID (`recipient_id`), which is saved so their later DMs join the
  same lead. Instagram commenter IDs are already the DM IDs.
- No per-message fee on these channels (`pricing_category = free`). DMs are
  allowed within 24h of the lead's last DM on that channel; a comment does not
  open that window. One private reply per comment within 7 days, enforced by the
  idempotency key `private_reply:<comment id>` and the Send Gate.

**Docs updated:** Spec Rev 5 Sections 2, 3.3, 4.1, 9.

---

## D-016 - 2026-10-14 - Week 3 - Comment intent: LLM plus keyword rules

**Decision:** The LLM classifies comments (purchase interest, product question,
complaint, spam, other). Keyword rules (English/Hinglish/Tanglish, incl. "pp",
"evlo", "kitna") are used when no model is configured or the model fails, and
override the model when they clearly see spam links or a complaint. Spam is
hidden best-effort (a failure to hide is logged, not retried). "Other"
(compliments, emojis, tags) creates no lead.

**Docs updated:** Spec Rev 5 Section 10.

---

## D-017 - 2026-10-14 - Week 3 - Qualification in the same LLM call as the reply

**Context:** A separate extraction call per message would double the wait
for a local model.

**Decision:** The reply call also returns `extracted` details (product,
quantity, budget, timeline, city, intent, sentiment, wants_human). Keyword
rules run on every message as well, so qualification works without an LLM;
the product comes from the product search (category when the message names it,
exact product only when it clearly beats the next match). Newer values replace
older ones. Score = configurable points (defaults: product 20, budget 10 +10 if
it covers the product, now/this week 25, this month 15, later 5, quantity 10,
bulk 5, city 10, ready to buy 15, asking about price 8, 2+ messages 5,
unhappy -10), capped at 100; hot >= 70, warm >= 40. The agent never overwrites
a status the salesperson set (contacted/converted/lost). Rules and questions
are stored per business (`business_settings`) and editable through
`GET/PUT /api/settings/qualification` now; the Week 4 dashboard adds a form.

`conversation_summary` is built from the extracted details ("Wants: X · Qty 2
· Budget ₹15,000 · City: Chennai") instead of being LLM-written, so it never
contains invented facts.

**Docs updated:** Spec Rev 5 Sections 3.2, 3.3, 4; proposal Rev 4.

---

## D-018 - 2026-10-14 - Week 3 - Link posts and ads to products (found in the sandbox run)

**Context:** The most common ad comment, "How much is this?", names no
product. In the live run it got only a generic reply.

**Decision:** `PUT /api/settings/content-products` maps a content ID
(Instagram media ID, Facebook post ID, or Click-to-WhatsApp ad ID) to a SKU.
Comments on a linked post, and CTWA chats from a linked ad, are answered about
that product. Unlinked posts are named in the event note so the business can
add them.

**Docs updated:** Spec Rev 5 Section 3.2; proposal Rev 4.

---

## D-019 - 2026-10-14 - Week 3 - Alerts through a notifications outbox; log mode by default

**Decision:** Alerts are rows in `notifications` (idempotent key), written in
the agent's transaction and delivered by the worker afterwards, like
messages. Kinds: hot lead (once when a lead turns hot), handoff (complaint,
voice note/photo, asked for a person, assistant could not answer), and
customer replied (a lead under human takeover wrote again). `ALERTS_MODE=log`
(default) writes them to the log and `GET /api/notifications`; `live` sends
email (SMTP) and/or Telegram, retrying a failed channel without repeating a
successful one. A message asking for a person ("call me", "talk to someone",
"baat karni hai") now hands off immediately with a short reply.

**Docs updated:** Spec Rev 5 Sections 1, 2, 3.2, 4.

---

## D-020 - 2026-10-14 - Week 3 - Sheets mirror: CSV by default, Google via service account

**Context:** Spec Section 8 describes per-user Google OAuth, which belongs to
the later multi-business phase.

**Decision:** `SHEETS_MODE=csv` writes `data/leads_mirror.csv` (UTF-8 with
BOM so Excel shows ₹ and Indian-language names). `SHEETS_MODE=google` writes a
Google Sheet with a service-account key (share the sheet with the service
account's email). The whole table is rewritten at most every
`SHEETS_SYNC_SECONDS`, only when something changed: one API call, no rate-limit
concerns. On Windows a CSV open in Excel is locked; the write is retried on the
next cycle. Per-user OAuth stays in the multi-business phase.

**Docs updated:** Spec Rev 5 Sections 1, 4.6.

---

## D-021 - 2026-10-14 - Week 3 - Messages without a product use the lead's earlier interest

**Context:** In testing, "ok thanks" from a hot lead found no product, so the
assistant handed the lead to a person unnecessarily.

**Decision:** When a message names no product, the search uses what the lead
asked about before. The "nothing within your budget" note is only added when
the budget really excluded matching products (it was shown wrongly in the run).

**Docs updated:** Spec Rev 5 Section 10.

---

## D-022 - 2026-10-15 - Week 4 - Dashboard stack, and FastAPI serves it

**Context:** Spec Section 1 named React (Vite) + Tailwind with shadcn/ui or Ant
Design, and did not say how the dashboard is hosted.

**Decision:** React 19 + Vite + TypeScript + Tailwind CSS 4, TanStack Query,
React Router, lucide icons and one font (Archivo, self-hosted through
fontsource). A small set of components of our own (button, field, select,
toast) instead of shadcn/ui or Ant Design: fewer dependencies, and the
screens look like this product rather than like a component library.
`npm run build` writes `frontend/dist`, and FastAPI serves it at `/`, so
the dashboard, the API and the webhooks share one address and one process
(no CORS settings, one ngrok tunnel). Unknown paths fall back to
`index.html`; `/api`, `/webhooks`, `/ws` and `/docs` are never shadowed;
files outside `dist` cannot be read. Before the first build, `/` shows a page
explaining `npm ci && npm run build`. `npm run dev` (port 5173) proxies `/api`
and `/ws` to the backend for front-end work. Node 22.12 or newer (24 LTS
recommended); package versions are pinned.

**Docs updated:** Spec Rev 6 Sections 1, 2, 3.2, 5; proposal Rev 5.

---

## D-023 - 2026-10-15 - Week 4 - Inbox views, lead activity and read alerts

**Decision:** The inbox opens on **Needs you**: leads a person is handling
(not yet bought/lost) and hot leads. Other views: Open, Closed (Bought or
Lost), All, with counts from `GET /api/leads/counts`. Each row shows the last
message, its channel, unread alerts and who is handling it. "Converted" is
shown as **Bought** in the dashboard (the API value stays `converted`).
A new `lead_activity` table records status changes, assignment, take
over / hand back and manual messages, with who did it; the conversation
shows these between the messages. Opening a lead marks its alerts as read
(`POST /api/notifications/read`). Marking a lead Bought or Lost stops its
nurture schedule. `PATCH /api/leads/{id}` also sets `assigned_to` and the name.

**Docs updated:** Spec Rev 6 Sections 3.2, 4.10.

---

## D-024 - 2026-10-15 - Week 4 - Manual messages: the backend says what is allowed

**Decision:** `GET /api/leads/{id}` returns `reply_options` per channel:
free text while the window is open (WhatsApp 24h, Instagram/Messenger 24h
from the customer's last DM; a comment alone does not open it), an approved
template on WhatsApp otherwise, and nothing if the customer opted out. The
composer only offers what is allowed and shows when the window closes.
`POST /api/leads/{id}/message` goes through the Send Gate like the
assistant's messages (sender `salesperson`); the response is the gate's
decision (`sent`, `needs_template`, `blocked`) with a reason. Sending a
message takes the conversation over automatically, so the assistant does not
answer in parallel. The browser sends a `client_message_id`, so a double
click or a retry never sends twice.

**Docs updated:** Spec Rev 6 Section 3.2.

---

## D-025 - 2026-10-15 - Week 4 - Live updates: a WebSocket that reads the database

**Decision:** `WS /ws/notifications?token=<JWT>` (browsers cannot set headers
on WebSockets, so the token travels in the query string; an invalid token
closes with code 4401). Every 1.5 seconds the socket reads new notifications
and recently changed leads for that business, and sends `notification` and
`leads_changed` messages; the dashboard refreshes the affected lists and
shows a toast. Reading the database instead of an in-memory event bus keeps
it correct whichever process wrote the change, and costs one small query per
open tab. The dashboard reconnects with backoff, shows Live / Connecting /
Offline, and while offline still refreshes every 30 seconds.

**Docs updated:** Spec Rev 6 Section 3.2.

---

## D-026 - 2026-10-15 - Week 4 - Template list: from Meta when live, from settings otherwise

**Decision:** `GET /api/templates` reads the business's approved templates
from Meta (`/{WABA ID}/message_templates`) when `META_API_MODE=live` and the
new `WHATSAPP_BUSINESS_ACCOUNT_ID` is set; otherwise it lists the templates
named in `.env` with known body text and the number of `{{n}}` values to fill
in. The composer shows the body with the values filled in before sending.

**Docs updated:** Spec Rev 6 Section 3.2; `.env.example`.

---

## D-027 - 2026-10-15 - Week 4 - Product editing; two endpoints move to Week 5

**Decision:** `POST/PATCH/DELETE /api/products` added (duplicate SKU → 409;
an edit is validated like an import; only that product is re-embedded, on
the next search). The Products page has "Check what the assistant finds",
which runs the agents' product search for a typed customer message.
`DELETE /api/leads/{id}/personal-data` moves to Week 5 with the opt-out
work, and the analytics endpoints stay in Week 5 as planned. Settings and
notification endpoints moved into their own modules; their URLs did not
change.

**Docs updated:** Spec Rev 6 Sections 3.2, 5.

---

## D-028 - 2026-10-15 - Week 4 - Fixes from the browser run

**Context:** The dashboard was tested in a real browser (Chromium, desktop
and phone sizes) against the demo conversations
(`python -m scripts.simulate demo`). Reading the screens showed problems
the API tests had not.

**Decision / fixes** (each has a regression test):
1. A budget message ("Budget 15000, Coimbatore delivery this week?") was
   answered with a kettle: weak letter matches beat the earlier interest.
   A message now counts as naming a product only if its words match a
   product's name or category (refines D-021).
2. "Need 2, one for my mother" was not read as a quantity, so the assistant
   kept asking "How many would you need?". "need / want / order / buy / take /
   book N" now counts, but not sizes or money ("need 6L", "want 2 litre",
   "need 5000 rs").
3. Messages are now ordered by time in the conversation view, not by
   timestamp text (a reply appeared above the voice note it answered).
4. Instagram and Messenger customers without a name are shown as
   "Instagram customer" / "Messenger customer", not "Unnamed customer".
5. A lead the assistant handed over says "Waiting for a person" instead of
   "You're handling this".
6. Alert emails/Telegram messages now link to the lead's page
   (`DASHBOARD_URL` default changed to `http://127.0.0.1:8000`).
7. `GET /api/events` now returns `result_note`, which the Week 2-3 run log
   already referred to.
8. The demo script waits for the assistant's reply before a customer's next
   message, as a person would, so the demo conversations read in order.

**Docs updated:** Spec Rev 6 Section 10.

---

## D-029 - 2026-10-18 - Week 5 - Follow-ups run in the worker; rules are business settings

**Context:** Spec Section 1 named APScheduler and Section 3.3 a daily
`run_daily_check()`.

**Decision:** No APScheduler. The worker that already handles webhooks and the
outbox runs a follow-up pass every `NURTURE_CHECK_MINUTES` (default 10), so
there is still one process and no second scheduler to keep alive on Windows.
The rules are per business (Settings page, `GET/PUT /api/settings/nurture`):
- **Sequence:** up to 5 steps, each "N days after the customer's last message
  (or after the lead arrived) send template T". Default: day 2
  `nurture_followup_1`, day 5 `nurture_offer` (skipped while no offer text is
  set), day 10 `nurture_last_check`.
- **Who:** WhatsApp number, recorded opt-in, not opted out, no person handling
  the conversation, not Contacted / Bought / Lost, data not erased.
  Contacted is excluded too: a salesperson is already following the lead up.
- **Stops on reply:** any customer message (any channel, comments included)
  ends the sequence; it starts again from step 1 if they go quiet again.
- **Cap:** at most 6 follow-ups per lead, ever. No new sequence starts for
  a customer quiet for more than 30 days. This was found when upgrading the
  Week 4 database: old leads would otherwise get a sudden "just checking in".
- **Business hours:** only between 10:00 and 19:00 in `BUSINESS_TIMEZONE`
  (Asia/Kolkata); a follow-up due at night waits for the morning. The
  `tzdata` package is now required, because Windows has no time zone database.
- **Never twice:** each follow-up has a key (lead + quiet period + step), so
  two passes at once cannot send it twice. Follow-ups go through the Send Gate
  as marketing templates with sender `nurture`; a takeover pauses them like
  the assistant.
`python -m scripts.nurture` shows what is planned; `run --days-ahead 3` sends
what would be due in 3 days (for demos). The Settings page lists what is
planned next, worked out live.

**Docs updated:** Spec Rev 7 Sections 1, 2, 3.2, 3.3, 5; proposal Rev 6.

---

## D-030 - 2026-10-18 - Week 5 - What opting out means

**Context:** The opt-out confirmation said "If you change your mind, just send
us a message here", but a customer who opted out and wrote again was never
answered. Only 8 English/Hindi words were recognised.

**Decision:** Opting out stops everything the business starts: follow-ups and
templates, at once and for good. If the customer writes to us later, that
conversation is answered normally, because they started it. Follow-ups stay
off until they send **START** (recorded as a new opt-in, source `keyword`).
Recognised: whole-message opt-out words in English, Hindi, Hinglish, Tamil and
Tanglish ("STOP", "band karo", "बंद करो", "मत भेजो", "நிறுத்து", "anupa vendam"),
the template buttons "Stop messages" and "Stop promotions", and short
messages starting with stop / unsubscribe / don't send / no more that are
about messages or offers ("stop sending these offers", "Unsubscribe me").
Messages about an order or a product never opt out ("cancel my order", "stop
the order", "don't send me the 4L, send the 6L"). Matching ignores
punctuation and emoji, and keeps Hindi/Tamil vowel signs (Python's usual
word-character rule would drop them and never match "बंद"). The dashboard offers free-text
replies to such a customer only after they write again, never templates.

**Docs updated:** Spec Rev 7 Sections 9, 10; meta_setup section 5; proposal Rev 6.

---

## D-031 - 2026-10-18 - Week 5 - Asking for WhatsApp opt-in in the chat

**Context:** Follow-ups need recorded opt-in. Only lead forms collected it, so
customers from WhatsApp ads and DMs (the main entry point) could never get a
follow-up. `meta_setup.md` already promised a one-time question.

**Decision:** On WhatsApp, once the customer has answered all qualifying
questions, the assistant's reply ends with "Can we send you offers and
reminders on WhatsApp? Reply YES or NO." The question is added by code word
for word (with the built-in catalog reply it replaces the usual closing
question, so the message asks one question). It is asked once per customer,
and only while follow-ups are switched on. A YES-type answer (yes, ok, haan,
हाँ, சரி, ...) to that message is recorded as opt-in with the exact wording
and source `ctwa_message` or `dm`; a NO is recorded on the lead's history and
never asked again.

**Docs updated:** Spec Rev 7 Sections 3.3, 4.1, 10; meta_setup section 5.

---

## D-032 - 2026-10-18 - Week 5 - Erasing personal data

**Decision:** `DELETE /api/leads/{id}/personal-data` (button on the lead page,
with a confirmation step). Removed: name, phone, email, every platform ID,
the conversation summary and details given (city, budget), the text and raw
payload of every message, the raw webhook events that contain the customer's
number or IDs, and alert texts. Messages still waiting to be sent are
cancelled, and the lead is marked opted out. Kept, without anything
identifying: source, channel, product interest, score, status, dates, message
counts and costs, consent records. Analytics and cost totals stay correct. The
same number writing again later becomes a new lead. The Sheets mirror drops
the data at its next refresh; logs never held it (personal data is masked).

**Docs updated:** Spec Rev 7 Sections 3.2, 4.1, 11; proposal Rev 6.

---

## D-033 - 2026-10-18 - Week 5 - Analytics definitions; hot-label agreement measured in the dashboard

**Decision:** `GET /api/analytics/summary` and `/costs?days=7|30|90` (and any
1-365), shown on a new Analytics page. Periods use the business time zone.
- **First response:** from the customer's first message, or from the lead
  form, to our first reply.
- **Wrote back:** the customer wrote after our first message.
- **Qualified / hot:** score at or above the Settings thresholds.
- **Re-engaged:** the customer wrote within 7 days after a follow-up.
- **Costs:** estimates from the rate card, per day, channel and kind of
  message, per lead, per qualified lead and per sale, plus what the free
  72-hour ad window saved.
The third target in proposal Section 9 (the salesperson agrees with "hot" for
at least 80% of hot leads) is measured with a one-tap "Is this lead really
hot?" on hot leads.

**Docs updated:** Spec Rev 7 Section 3.2; proposal Rev 6 Section 9.

---

## D-034 - 2026-10-18 - Week 5 - Evaluation harness and how its results are reported

**Decision:** `python -m scripts.evaluate` replays labelled comments and
messages through the real agents with the model configured in `.env`. It
builds a throwaway database from the catalog and sends nothing. It writes a
report to `data/eval/reports/`. Comments are scored on the action taken
(reply, complaint, hide, ignore), because "purchase interest" and "product
question" lead to the same action; exact intent is reported too. Bundled sets
are synthetic: 82 cases used to find problems, and 24 held-out cases written
afterwards and run once. With keyword rules only, the held-out first run
scored: comment action 75%, product answers 92.9%, opt-out 1 of 3 recognised,
no wrong prices, no false opt-outs. These are the honest generalisation
figures for the rules (Week 5 run log). The real test is the business's own
50-100 messages with the chosen Ollama model (`data/eval/README.md`).
Messages in Hindi or Tamil script are handed to a person by the built-in
search; the multilingual embedding model is the fix (D-008).

**Docs updated:** Spec Rev 7 Sections 5, 10; proposal Rev 6 Section 9.

---

## D-035 - 2026-10-18 - Week 5 - Fixes from the evaluation and the browser run

Each has a regression test.
1. **Complaints and order problems in a DM got a product list** ("the mixer
   stopped working", "my order hasn't arrived", "do you repair mixers?"). They
   are a handoff trigger in spec Section 10 but only comments had it. Now the
   assistant apologises, hands over and alerts.
2. "2 mixer" was not read as a quantity: a small number right before a word
   naming a found product now counts.
3. Comments: "Beautiful colour" was read as a question ("colour" and "size"
   alone no longer count). Added "visit my page" to spam, and "leaks",
   "overheats" and "order innum varala" / "abhi tak nahi aaya" to complaints.
4. Opt-out rule widened (D-030), with tests for false opt-outs.
5. Analytics: a lead-form customer who wrote back later was counted as
   "never answered".
6. The Settings list of planned follow-ups showed the worker's last schedule,
   up to 10 minutes old (empty right after the demo); it is now worked out
   live.
7. The opt-in message asked two questions at once (D-031).
8. The inbox showed a follow-up as "[template nurture_followup_1] Arjun |
   PowerChef..."; it now says "Follow-up: Check-in template", and the
   conversation shows the template text the customer received.
9. Erased leads still offered "Take over"; the phone Analytics page left an
   empty cell; "0 s" now reads "under 1 s".

**Docs updated:** Spec Rev 7 Section 10.

---

## D-036 - 2026-10-22 - Week 6 - Docker packaging

**Decision:** One image holds the API, the background worker and the
built dashboard. It is built in two stages: Node builds the dashboard,
then `python:3.12-slim` runs it from a virtual environment as the non-root
user `leadgen` (uid 10001). Data lives in the `/data` volume: database,
backups and search index. The start-up script (`scripts/bootstrap.py`)
does the following:
- refuses to start with the default or a short `JWT_SECRET` (exit code 2);
- runs the migrations;
- creates the first account from `INITIAL_USER_EMAIL` /
  `INITIAL_USER_PASSWORD`;
- loads the catalog once if the business has no products;
- warns when a mounted folder is not writable (Linux bind mounts);
- starts uvicorn.

`docker-compose.yml` reads `backend/.env` and publishes port 8000 on
127.0.0.1 only. ngrok on the host forwards to it. It reaches Ollama on the
host through `host.docker.internal`. `docker-compose.ollama.yml` adds
Ollama as a second container, with an optional GPU block. Base images can
be swapped with the build arguments `NODE_IMAGE` / `PYTHON_IMAGE`, for
registry mirrors.

**Why:**
- One command to install and update, the same on Windows and on a Linux
  server.
- Running without Docker still works unchanged; the image adds nothing
  the code depends on.
- A weak secret in a container that may be exposed is refused rather than
  warned about.

**Verified:** On every push, CI builds the image from the official base
images and then:
- checks that a weak secret is refused;
- starts the container and waits for it to be healthy;
- loads the demo and runs the 10 browser tests against the container;
- restarts it and signs in again.

The sandbox itself cannot pull from Docker Hub (blocked by policy). There,
the same Dockerfile was built from stand-in base images and passed the
same checks. Docker Desktop on Windows has not been run by the developer.

**Docs updated:** Spec Rev 8 Sections 1, 11; proposal Rev 7 Section 5;
docs/docker.md.

---

## D-037 - 2026-10-22 - Week 6 - Daily backups inside the server

**Decision:** The worker checks every hour and makes one backup per day
(business time zone). It uses SQLite's online backup API, which is safe
while the server writes, and runs `PRAGMA integrity_check` on the copy. It
keeps the newest `BACKUP_KEEP` (14) in `BACKUP_DIR`.
`python -m scripts.backup` offers:
- `now`: back up immediately;
- `list`: show the backups;
- `restore <file> --yes`: restore one. The server must be stopped first,
  and the current database is kept as `*.before-restore-*`.

`/api/health` and Settings -> System show the time of the last backup.

**Why:** The spec asked for a daily backup with a tested restore. A
separate scheduler or cron job would be one more thing to install on
Windows.

**Limits:**
- Backups sit next to the database, so the business must copy them off the
  machine.
- Erasing a customer's personal data (D-032) cleans the live database.
  Older backups keep it until they are pruned.

Both are in docs/limitations_and_next_phase.md.

**Docs updated:** Spec Rev 8 Sections 1, 3.2, 11; proposal Rev 7 notes.

---

## D-038 - 2026-10-22 - Week 6 - Lead stages back to Meta (Conversions API)

**Decision:** Built the Phase 6 stretch goal. It is off unless
`META_FEEDBACK_ENABLED=true`. The proposal named only the "Conversions API
for CRM". Meta's lead ID exists only for lead-form leads, so
Click-to-WhatsApp leads (the main WhatsApp entry point, proposal Section 7) use the "Conversions
API for business messaging" instead.

| Lead from | API flavour | Identifies the lead by | Events |
|---|---|---|---|
| Lead form | CRM: `action_source` `system_generated`, `custom_data.event_source` `crm` | `user_data.lead_id` (15-17 digits) | `Lead`, `Qualified` (hot), `Contacted`, `Bought`, `Lost` |
| Click-to-WhatsApp ad | business messaging: `action_source` `business_messaging`, `messaging_channel` `whatsapp` | `user_data.ctwa_clid` + `whatsapp_business_account_id` | `QualifiedLead` (hot), `Purchase` (Bought) |

How it works:
- **Queueing:** events are written to `meta_events` in the same
  transaction as the stage change. The worker sends them like the outbox,
  retrying temporary errors up to 5 times.
- **Once per stage:** each stage is sent at most once per lead (the
  idempotency key).
- **Purchase value:** a `Purchase` carries `currency` INR and `value` =
  catalog price x the quantity the customer gave. When either is unknown
  it is not sent, because a wrong value would teach Meta the wrong thing.
- **Missing IDs:** messaging events are not queued without
  `WHATSAPP_BUSINESS_ACCOUNT_ID`.
- **Test mode:** with `META_API_MODE=fake` events are only recorded, with
  status `logged`.
- **Erasure:** erasing a lead cancels its queued events and empties every
  payload.
- **Visibility:** `GET /api/meta-events`, and a line in Settings -> System.

Comment and DM leads have no Meta ad identifier and are not reported.

**Why:** It closes the loop the proposal calls "the most direct link
between the system and more sales per rupee of ad spend". Built off by
default because it needs a dataset and stage names set up in Events
Manager first (meta_setup.md section 10).

**Not verified against Meta:** the field names follow Meta's current
documentation, but no real dataset was available. The first live events
should be checked in Events Manager -> Test events.

**Docs updated:** Spec Rev 8 Sections 2, 3.2, 3.3, 4.11; proposal Rev 7
Sections 3, 8; meta_setup.md section 10; .env.example.

---

## D-039 - 2026-10-22 - Week 6 - Fixes and additions from the failure drills and Docker

Each has a test.
1. **"Not delivered" alert.** A message that WhatsApp/Instagram refuses,
   that Meta later reports as failed, or that was being sent when the
   server died (outcome unknown, never re-sent) now alerts the salesperson
   once, as a new alert kind `message_failed`. Before, it showed only on
   the lead page, so a hot lead could wait unseen.
2. **Google Sheets signing needed `cryptography`.** The first Week 6 CI run
   failed in a fresh environment. In live use, the Sheets mirror would have
   failed to sign its token, which the local environment had hidden. The
   requirement is now `PyJWT[crypto]`, and the tests run in a fresh
   environment before every release.
3. **Lead mirror permission errors.** In Docker on Linux, the bind-mounted
   `exports` folder belongs to root, so the CSV mirror could not write. It
   now retries with the reason in the log, and the start-up script warns
   with the `chown` fix (docs/docker.md).
4. **Follow-up reason for closed leads.** The lead page showed "a person
   has taken over" for a lead marked Bought or Lost. Now it shows "Marked
   as Bought." / "Marked as Lost.".
5. **Demo lead form ID.** The demo's lead-form lead had a 9-digit ID. Meta's
   are 15-17 digits, so it could never show feedback to Meta. It now has
   a 16-digit ID with the same name and number.
6. **Backups left two extra files beside each copy.** The copy inherited
   the database's WAL mode, so the integrity check left `-wal` / `-shm`
   files next to it. Backups are now single self-contained files, and
   pruning removes such leftovers.
7. **Moving existing data into Docker** was not described. docs/docker.md
   now has the steps; they were tested with a database made without Docker.

**Docs updated:** Spec Rev 8 Sections 4.9, 11; docs/docker.md.

---

## D-040 - 2026-10-22 - Week 6 - Final model choice deferred to the business's own evaluation

**Decision:** Week 6 does not pick the Ollama model. This sandbox cannot
run Ollama, and the evaluation that decides it needs the business's PC
(speed) and 50-100 of its real messages (accuracy, languages). The
defaults stay:
- `LLM_PROVIDER=fake` until Ollama is installed;
- the built-in hashing search until `bge-m3` is measured with
  `scripts/eval_retrieval.py`.

When the report from `python -m scripts.evaluate` arrives, the model, the
embedding model and any prompt changes are chosen from it and recorded
here.

**Why:** The Week 5 held-out results with keyword rules alone were below
target (D-034). A model picked without the real messages and hardware
would be a guess.

**Docs updated:** Spec Rev 8 Section 5; proposal Rev 7 notes;
docs/limitations_and_next_phase.md.

---

# Phase 2 - team, admin, layered design (Weeks 7-10)

Agreed on 2026-12-02:
- **Who:** one business with a team (not several businesses per installation).
- **Roles:** Admin and Salesperson.
- **Code:** a class-based layered design, introduced as each week's features touch the code.
- **Features:** admin panel, lead assignment with a team inbox, audit log with team analytics.
- **Database:** Postgres stays out for now.

Plan: Week 7 team accounts and roles; Week 8 lead assignment and team inbox; Week 9 admin
panel; Week 10 audit log page and team analytics.

---

## D-041 - 2026-12-02 - Week 7 - Team accounts: the business is separated from the people

**Decision:** Until Week 6, the `users` table was both the business (the tenant) and its one
login, and every table had `user_id`. Migration 0007 splits it:
- **`businesses`** holds the shop. It keeps the old ID, so `DEFAULT_USER_ID` and any IDs in logs
  still match. `DEFAULT_BUSINESS_ID` is the new name; the old one is still read.
- **`users`** holds the people: email (unique in the installation), name, `role` (`admin` |
  `salesperson`), `is_active`, `must_change_password`, `token_version`, `last_login_at`.
- **Every table**: `user_id` becomes `business_id`.
- **The existing login** becomes the first admin, with the same ID, email and password.
  Tokens issued before the upgrade keep working.
- **Lead activity**: gains `actor_user_id`, so it records who did it, not just an email. Old
  rows recorded by the owner's email are linked to the admin.

Rules (all in `TeamService`):
- **Adding someone:** an admin adds a person and gets a **temporary password** (like
  `k7mq-x2fa-9hte`, shown once) to hand over. The person must choose their own password at the
  first sign-in: the server refuses every other request until then. A reset works the same way.
- **Signing out at once:** each token carries the user's `token_version`. Deactivating someone,
  resetting their password, or them changing their own password raises it, so old tokens stop
  working on the next request. Before, a token stayed valid for 12 hours.
- **Admins and yourself:** at least one active admin always remains. Nobody can change their own
  role, deactivate themselves or reset their own password from the Team page.
- **Scripts:** `scripts.create_user` creates the business and its admin the first time. After
  that it adds a person (`--role`), which is also the way back in if every admin is locked out.

**Why temporary passwords and not email invitations:** email sending is optional in this
installation (alerts can be Telegram-only). A shop owner usually adds staff in person or by
phone. Invitations can be added later on top of the same `must_change_password` flag.

**Why not several businesses:** you chose one business with a team. `business_id` is still on
every table and `BusinessScopedRepository` filters by it, so a later move to several
businesses does not need a data migration.

**Docs updated:** Spec Rev 9 Sections 3.2, 4, 4.12, 8.3; proposal Rev 8; .env.example; README.

---

## D-042 - 2026-12-02 - Week 7 - An audit log, separate from lead activity

**Decision:** New table `audit_log`. Each entry has: business, actor (user ID and email, or
"system"), action, target, details (JSON) and IP address. It records:
- sign-ins, including failed ones with the reason ("wrong password" / "deactivated"), never the
  password;
- password changes and resets;
- people added, changed, deactivated or reactivated;
- settings saved;
- products added, changed or deleted, with the fields that changed;
- customer data erased;
- follow-up runs.

Rules:
- **Append-only:** the repository has no update or delete.
- **Admins only:** `GET /api/audit` (filters: action prefix, person, paging with `before`). The
  page for it comes in Week 10.
- **Separate from lead work:** status changes, takeovers and messages stay in `lead_activity`,
  shown on the lead page. The audit log answers "who changed the team, the settings or the
  catalog".
- **Failed sign-ins** are kept even though the request fails.

**Why:** with several people signing in, an admin needs to see who changed what. Week 9 needs
the failed sign-ins for the login lockout.

**Docs updated:** Spec Rev 9 Sections 3.2, 4.12, 11.

---

## D-043 - 2026-12-02 - Week 7 - Layered, class-based backend, introduced as we build

**Decision:** New packages, one job each. docs/architecture.md describes them in full.
- **`app/domain`:** roles and permissions, the `Principal` (who is acting) and the errors. No
  database, no HTTP.
- **`app/repositories`:** a generic `Repository[T]` and `BusinessScopedRepository[T]`, which
  applies the business filter to every query.
- **`app/services`:** `AuthService`, `TeamService`, `BusinessService`, `AuditService`. Each one
  checks permissions, writes the audit and raises domain errors.

Routes are thin and every `/api` route declares a `Permission`. A behavioural test gives a role
no permissions and calls every API operation, expecting 403 everywhere.

Week 7 moved accounts, sign-in, the team, the audit log and permissions. Leads move in Week 8,
the messaging channels and settings in Week 9, analytics in Week 10. Older modules keep
working until a week's feature touches them; the full suite passes after every step.

**Why:**
- **Gradual:** a full rewrite first would mean a week with no new features, and a large change
  that is hard to check. Moving code when it is touched keeps every week shippable.
- **Testable:** the rules become testable on their own, for example the last-admin rule without
  HTTP.
- **Safe:** forgetting a business filter or a permission becomes hard to do by accident.

**Docs updated:** docs/architecture.md; Spec Rev 9 Section 2.

---

## D-044 - 2026-12-02 - Week 7 - Fixes found while building

Each has a test.

1. **Database upgrades could fail on real data.** Changing a table in SQLite means copying it
   and dropping the old one. With rows in other tables pointing at it, SQLite refused the drop.
   The migration tests used an empty database, so they never saw it; the Week 6 → 7 upgrade
   would have stopped on your PC. Migrations now switch foreign-key checks off while they run,
   then check every reference with `PRAGMA foreign_key_check` and stop with a clear error if
   anything is broken.
   - Tested on a database made by the real Week 6 code with the demo loaded: all 8 leads,
     products, analytics and the old sign-in survived.
   - A first attempt opened a transaction that Alembic then never committed, so part of an
     upgrade was silently rolled back. That was caught by the same tests.
2. **Phones had no way to sign out or reach some pages.** The bottom bar showed 5 of 6 pages
   and no account link. It now shows four pages and **You**, which links to the rest, the
   password change and Sign out.
3. **A test that could not fail.** The first "every route declares a permission" test read the
   app's route list. This FastAPI version (0.165) mounts routers lazily, so the list held no
   API routes and the test passed while checking nothing. A mutation check (removing a guard)
   showed it. The test is now behavioural (D-043) and does fail when a guard is removed.

**Docs updated:** RUNLOG Week 7.

---

## D-045 - 2026-12-03 - Week 8 - Lead ownership: admins assign, own links attribute, capacity limits

**Decision (agreed with the stakeholder on 2026-12-02):**
- **Only admins give out leads.** New leads from ads, forms, comments and DMs wait in an
  "Unassigned" queue. There is no automatic round-robin; the dashboard suggests the salesperson
  with the most room, but the admin decides.
- **Capacity limit:** an admin can't give a lead to someone at their open-lead limit (default 15;
  per-person override). The stakeholder's "if the salesperson has no active lead" was asked about
  and settled as this capacity limit.
- **Salespeople bring their own leads through a personal WhatsApp link / QR code** (`wa.me` with
  "(Ref: CODE)"). A new customer who comes through it is theirs at once, and the source is locked
  for good (`leads.sourced_by_user_id`).
- **Only salespeople own leads.** An admin can't be an owner.
- **Leads go back to the queue** when a salesperson is deactivated or made an admin. Their closed
  leads stay theirs.
- **Salespeople see only their own leads,** their alerts and live updates. Business analytics,
  settings, the team and other people's leads become admin-only (Permission changes:
  `leads.view_all`, `leads.assign`, `performance.own`, `performance.team`; salespeople lose
  `analytics.view`, `settings.view`, `nurture.view`).
- **The free-text "assigned to" is replaced** by `assigned_user_id`. Migration 0008 maps old values
  that name an active salesperson (email or name); the rest go to the queue.
- **Every ownership change is recorded:**
  - `lead_assignments` (append-only history with reason and note);
  - lead activity;
  - the audit log (`lead.assigned`);
  - the new owner gets a dashboard alert ("lead_assigned", not emailed).
- **Taking over a chat no longer assigns it.**
- **Alerts are read per person** (`notification_reads`), so an admin reading an alert doesn't hide
  it from the owner.

**Why:**
- It is what the stakeholder asked for.
- One owner per lead is what makes per-person results and credits meaningful.
- A link that needs no action from the customer is the most reliable way to know who brought them
  in, and it can't claim existing customers.

**Docs updated:** docs/credit_policy.md; Spec Rev 10 Sections 3.2, 4.1, 4.13-4.15, 11; proposal Rev 9.

---

## D-046 - 2026-12-03 - Week 8 - Performance credits: a rule-made, append-only ledger

**Decision:** Credits as researched in docs/credit_policy.md (policy version 1):
- own lead qualified +10;
- fast first reply +3 (≤ 5 min) or +1 (≤ 60 min, working hours);
- sale +20, own-lead bonus +4;
- sale of a colleague's lead 15 + 5;
- sale reversals within 30 days.

Each rule is a class behind one `CreditRule` interface, and `CreditPolicy` applies them. Entries
go in `credit_entries` with a unique key per award, in the same transaction as the event.

There is no route or method that adds points. Admins cannot change credits, and the API test
checks that every credit/performance route is read-only. A manual "hot" earns nothing, admins
earn nothing, and reassigning back and forth earns nothing more.

**Why:** the stakeholder asked for credits that admins cannot interfere with, based on rules, and
for research on how to assign them. The rules follow common sales-crediting practice (sources in
the policy doc).

---

## D-047 - 2026-12-03 - Week 8 - Separate performance pages; scoring continues during a takeover

**Decision:**
- **My performance** (each salesperson): their credits, rank, sales, win rate, first-reply speed,
  leads received (given vs own link), credit statement, the rules, and their own link with QR code.
- **Performance** (admins): everyone ranked, the Unassigned queue (count, oldest waiting, median
  time to assign), totals, and one page per salesperson.
- The business-wide Analytics page stays admin-only.
- While a person handles a chat, the assistant still reads each customer message and updates the
  score (silently: no reply, no hot alert). Before, scoring stopped on takeover. A salesperson who
  handled their own-link lead personally would then never get the "qualified" credit, and the
  lead page showed an out-of-date score.

---

## D-048 - 2026-12-03 - Week 8 - Fixes found while building

Each has a test.
1. **The Alerts page would have crashed** on the first "New lead for you" alert: unknown alert kinds
   had no label. It now has one, and any future unknown kind is shown as a plain alert.
2. **Erased leads sat in the Unassigned queue** but can't be assigned; they are now left out of it.
3. **Stale numbers.** The performance pages and the admin's "Give to" list could show numbers
   cached from before a sale or before a person was added. They now reload when opened, and live
   updates refresh them.
4. **Inbox tabs.** With five tabs, "Closed" was cut off on desktop. The tabs now stay on one line
   and scroll.
5. **Two tests could not fail**, found by deliberately breaking the rules:
   - The reply-credit test depended on the time of day.
   - No test covered a salesperson who becomes admin owning a closed lead.

   Both tests are fixed; all ten rule mutations are now caught.
6. **Found by upgrading a real Week 7 database:**
   - **The old "assigned to" text was lost** when it named nobody (e.g. "Sunita (old staff)").
     Migration 0008 now keeps every old value on the lead's record: "The old 'Assigned to' field
     said …". A downgrade restores the column from there.
   - **Owners carried over by the upgrade** (reason `migrated`) would have counted as leads
     "received" in the period and "waiting for a first reply". Replies sent before Week 8 have no
     author recorded, so every salesperson would have looked slow from day one, and a reply could
     have earned a fast-reply credit timed from a guessed start. Carried-over ownership is now left
     out of both; a later assignment by an admin counts as usual.

---

## D-049 - 2026-12-04 - Week 9 - Business settings as typed sections, edited by admins in the dashboard

**Decision:**
- **One typed store.** Every business setting is a `SettingsSection`: a key, a pydantic model and a
  default. Reading always returns a valid value. Saving does the following, all in one transaction:
  - checks admin permission (in the store itself, not only at the API);
  - validates the whole section;
  - runs the section's own database checks;
  - runs what the change sets off (e.g. new follow-up rules re-plan follow-ups);
  - records in the audit log which fields changed, from what to what.
- **One set of routes.** GET/PUT `/api/settings/<section>` are built for every registered section,
  and `GET /api/settings` lists them. This replaces four copies of the same read/validate/write code.
- **Moved from `.env` to the dashboard (Settings, admins only):**
  - business name and category;
  - reply length and template language;
  - the lead-form template, field names and opt-in wording;
  - comment public reply and spam hiding;
  - WhatsApp message prices;
  - the WhatsApp template list;
  - who gets alerts (D-050).
- **`.env` still provides the defaults** until an admin saves a section, so an upgrade changes nothing.
  Secrets (tokens, SMTP password, bot token) stay in `.env`.
- **A stored value that no longer validates** (saved by an older version with looser rules) is logged
  and the default used, so no lead gets stuck on it.
- **The assistant introduces itself with the business's own name** (the `businesses` row). Before,
  it used `.env`'s BUSINESS_NAME, which defaulted to "our store".
- **Templates page** (`/api/templates`): shows where each template is used (lead form, each
  follow-up). It lists what would make a send fail:
  - a template that is used but missing (from the list, or at Meta in live mode);
  - one Meta has not approved;
  - one with a different number of {{n}} values than the send gives.
- **The business time zone stays in `.env`:** many calculations depend on it, and it is set once.

**Why:** an industrial installation needs the shop's owner, not whoever edits the server's files,
to change prices, wording and routing, with a record of who changed what.

---

## D-050 - 2026-12-04 - Week 9 - Alerts routed to the right person, each delivery tracked

**Decision:**
- **Who gets an alert by email or Telegram.** The dashboard shows alerts as in Week 8.
  - A lead someone owns: its owner.
  - A lead nobody owns, or whose owner was deactivated: every active admin.
  - Settings can copy the admins on chosen kinds for owned leads.
  - The shop's address in `.env` gets all alerts (the default, as before), only those about unowned
    leads, or none. It never gets "new lead for you".
- **Each person chooses on their own page (You):**
  - email on/off;
  - a Telegram chat ID;
  - which kinds;
  - a "send me a test" button (at most every 30 seconds).
- **Email always goes to the person's sign-in address**, which only an admin changes. A customer's
  details can't be routed to an outside inbox by a salesperson.
- **"New lead for you" is now emailed too**, to the new owner only (it was dashboard-only in Week 8).
- **One delivery row per recipient** (`notification_deliveries`), retried on its own. The same
  address never gets an alert twice, even if it is both a person's and the shop's.
- **Recipients are planned when the worker first picks the alert up**, so alerts queued at the
  upgrade are delivered the same way.
- **The Alerts page shows who got each alert:** names and channels, never the addresses.
- In ALERTS_MODE=log, recipients are still planned and written to the log, so the routing can be
  checked before going live.

**Why:** with a team, one shared inbox either floods everyone or reaches nobody in particular. The
owner of a lead must hear about it first.

---

## D-051 - 2026-12-04 - Week 9 - Messaging channels behind one interface

**Decision:** `MessagingChannel` (app/messaging/channels.py), with `WhatsAppChannel` and
`InstagramChannel`/`MessengerChannel` (sharing `MetaDirectChannel`). Each channel knows:
- `plan()`: window rules, templates, comment replies, price category and cost;
- `deliver()`: the platform call;
- `reply_option()`: what a salesperson may send now;
- `link_recipient()`.

How the rest of the system uses them:
- **The Send Gate** keeps the shared rules (idempotency, opt-out, takeover, guardrails) and asks the
  channel for the rest.
- **The outbox** asks it to deliver.
- **The lead page** lists the channels the customer can be reached on.
- **A message on a channel this version can't send on** fails visibly instead of going to the wrong
  API.
- **WhatsApp prices** come from Settings (D-049).

A test plugs in an SMS channel without touching the Send Gate or the outbox. The behaviour of the
three channels is unchanged: every earlier test passes as before.

---

## D-052 - 2026-12-04 - Week 9 - Sign-in lockout

**Decision** (rules in app/domain/sign_in.py; every attempt in `sign_in_attempts`, kept 30 days):
- **Per email:**
  - 5 wrong passwords in a row lock it for 15 minutes;
  - from 10, for an hour; from 15, for a day;
  - a successful sign-in, an admin's unlock or a password reset starts the count again;
  - failures older than 24 hours are forgotten.
- **Per address:** 30 failures from one IP in 15 minutes refuse every sign-in from it for 15 minutes.
- **While locked, the password is not checked**, so guessing gets nowhere. The answer is HTTP 429
  with Retry-After and "Try again in N minutes, or ask an admin to unlock your account".
- **Unknown emails lock the same way**, so the answer never shows whether an account exists.
- **The Team page** shows "Locked until ..." with an Unlock button. The audit log records when a lock
  starts (`auth.login_locked`) and every unlock (`team.login_unlocked`).

**Why:**
- Locks grow with repeated failures rather than being permanent, as OWASP's guidance on brute force
  recommends. A permanent lock would let anyone lock a colleague out for good.
- The address limit stops one machine trying many emails.
- Limitation: behind Docker the server trusts X-Forwarded-For (only the local ngrok can reach it),
  and a client can send a false one. The per-email lock does not depend on it.

---

## D-053 - 2026-12-04 - Week 9 - Catalog import and export in the dashboard

**Decision:**
- **Export:** Products -> Export gives the catalog as CSV for Excel (UTF-8 with BOM, one `attr:<name>`
  column per product detail) or JSON (the `scripts.load_catalog` format).
- **Import:** a CSV or JSON file is checked row by row with the same rules as adding a product.
  - The preview shows new / changed (which fields) / same / error with row number.
  - Nothing is saved unless the whole file is valid.
  - Products missing from the file are never deleted.
  - A column the file leaves out keeps each product's current value (a sheet without a stock
    column must not mark everything "in stock").
- **Excel habits are accepted:** semicolons, "₹ 4,199". An .xlsx is refused with "save as CSV".
- **Limits:** 2 MB and 5,000 rows per file.
- **Audited:** `catalog.imported` with counts.

**Why:** the catalog lives in spreadsheets at most shops. Editing in Excel and importing back is the
natural round trip, and an all-or-nothing preview stops half an import.

---

## D-054 - 2026-12-04 - Week 10 - Audit log page, and a tamper-evident chain

**Decision:**
- **Audit log page** (admins, `/audit`):
  - Filters: what (sign-ins, team, settings, products, leads, alerts, follow-ups), who, a date range,
    and "everything about" one lead or person (also linked from each Team row as **History**).
  - Each entry in plain words, worked out from what was recorded: "Meena gave Kiran's lead to Ravi
    - note: call today", "Meena changed WhatsApp message prices: marketing 0.8631 → 0.95".
  - Details (IP address, the recorded data) open on a click.
  - **Export CSV** of the filtered log (up to 10,000 entries), with each entry's number and hash.
- **Tamper-evident chain:**
  - The worker numbers every new entry within seconds (1, 2, 3 ... per business) and stores a
    SHA-256 hash of the entry together with the previous entry's hash. Existing entries are numbered
    the same way after the upgrade, oldest first.
  - The page checks the chain on every visit. It shows "Intact: N entries checked" and a fingerprint
    (the latest hash), or which entry was changed, deleted or relinked.
  - SQLite triggers refuse to delete any entry, or to change one once it is numbered.
  - One sealer, plus a unique (business, number) constraint, so the chain can't fork.

**Why:** an audit trail an owner can trust has to be readable, searchable and exportable. It must
also show when someone with access to the server changed it, as log-integrity guidance such as
NIST SP 800-92 asks.

**Limits (stated on the page and in the docs):** someone who rewrites the whole chain from a point
on, or removes the newest entries, isn't caught by the chain alone. Against that, compare the
fingerprint with one noted earlier, or with the one in a backup or the server log.

---

## D-055 - 2026-12-04 - Week 10 - Problems found by the team drills, fixed

The drills force the worst timing on purpose: both requests read before either writes. They found
four real problems.

1. **The worker held the database while the model was thinking.**
   - **Problem:** it had already written the customer's message, so SQLite's single write lock was
     held for the whole model call (10-60 s with a local model). Every sign-in, reply or assignment
     in the dashboard meanwhile waited 5 s and then failed with a server error. With the test model
     (instant) this never showed.
   - **Fix:** the worker now saves the message first (a checkpoint) and calls the model holding no
     lock. The reply is then decided in a new transaction. A retried event finds its message already
     stored (capture is now idempotent by the platform's message ID), so nothing is saved or sent
     twice.
2. **A takeover while the model was writing was ignored.** The reply went out after a salesperson had
   taken the chat over.
   - The lead is now read again after the model answers.
   - The outbox drops an automatic message if a person took over after it was decided. The
     assistant's own hand-off message still goes.
3. **Two admins giving out the same lead at once.** Both succeeded, and the owner history no longer
   matched the lead.
   - The owner now changes only if it is still the one the admin saw; otherwise the answer is 409
     "Someone else changed this lead's owner just now".
   - Similarly, **two leads given at once to someone with one place left** no longer go over the
     limit: the limit is counted again inside the same transaction.
4. **Two people marking the same sale at once** could record (and credit) it twice. The status now
   changes only if it is still the one they saw.

Also: if SQLite is briefly busy anyway, the answer is 503 "The server is busy for a moment. Please
try again" instead of a server error.

---

## D-056 - 2026-12-04 - Week 10 - Analytics as query classes; what stays function-style

**Decision:**
- The Analytics page's numbers come from query classes in app/analytics/queries.py:
  - `Period` (the last N days in the business time zone);
  - `LeadsInPeriod` (the period's leads and their messages, loaded once);
  - one `Section` subclass per part of the page: `LeadVolume`, `DailyLeads`, `Funnel`,
    `FirstResponse`, `Handoffs`, `FollowUps`, `HotLabelFeedback`, `MessagingCosts`;
  - `SummaryReport` and `CostReport` put them together.
- The API and its answers are unchanged. On three real databases (the Week 8, Week 9 and Week 10
  browser-test data) the new classes give the same numbers as the old functions for every period
  (1/7/30/90 days). The one exception is the cost note, which now says the prices come from Settings
  (Week 9 moved them).

**What stays function-style, and why:**
- The agents (capture, engage, comments, qualify, nurture) are pipelines: one customer message in,
  one decision out, with no state of their own between calls.
- Their collaborators are already objects behind interfaces:
  - the channels (D-051);
  - the model client;
  - the settings sections;
  - the alert router;
  - the credit rules.

  Wrapping the pipelines in classes would add names, not structure. docs/architecture.md lists them.

---

## D-057 - 2026-12-04 - Week 10 - Permission and isolation drills over every route

**Decision:**
- **Every route, as three people.** A test calls every route in the API description as signed-out
  (must be 401), as a salesperson and as an admin (never 401/403, never a server error).
  - **Deny by default:** a salesperson must get 403 everywhere except an explicit list of 23
    routes. A new route is refused to salespeople until someone adds it to that list on purpose.
  - The live-updates socket refuses a missing or wrong token.
- **Two businesses** on one installation can't see or change each other's leads, products, team,
  audit log, alerts, settings or performance. Every attempt answers 404, as if the item didn't
  exist. This prepares for several shops later (spec Section 8).

---

## D-058 - 2026-12-05 - Week 11 - Production hardening: headers, size limits, start-up checks

**Decision:**
- **Security headers on every answer** (app/security.py, one pure-ASGI middleware):
  - A strict Content-Security-Policy. The dashboard may run only its own scripts and styles,
    nothing inline, may not be framed, and may talk only to its own server. Checked in Chromium
    on every page: no violations, so `style-src` needs no `'unsafe-inline'`.
  - HSTS over HTTPS.
  - `nosniff`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, COOP/CORP.
  - Caching: `no-store` for the API, a year for the hashed dashboard files, `no-cache` for
    index.html (so an update shows at once).
- **Request size:** bodies over `MAX_REQUEST_MB` (5) are refused with 413 as they stream in, with
  or without a Content-Length.
- **Production mode:** the API docs are off (`API_DOCS` to turn them on), and so is the dev-server
  CORS origin.
- **Start-up check** (app/ops/config_check.py):
  - In production the server refuses to start if:
    - the JWT secret is weak;
    - webhook signatures are off;
    - the Meta verify token is weak in live mode;
    - an off-site backup is configured without its key or bucket.
  - Everything that is safe but not ready (test mode, no off-site copy, no uptime monitor, alerts
    only logged, http address) is listed on Settings -> System under "Before real customers use
    it".

**Why:** the dashboard keeps its token in the browser (D-022), so the CSP is the main defence
against injected script. The rest is what OWASP ASVS 5.0 Level 1 asks of any web application
(docs/security_review.md).

---

## D-059 - 2026-12-05 - Week 11 - Monitoring: System page, system alerts, uptime heartbeat

**Decision:**
- **Settings -> System** shows each check in plain words, plus the setup list (D-058) and the
  newest errors (masked). The checks are:
  - database;
  - background work (stuck if it has made no progress for 3 minutes);
  - waiting work and failures in the last 24 hours;
  - the daily backup and the off-site copy;
  - the uptime monitor;
  - disk space;
  - errors in the last 15 minutes;
  - the AI model (on request, timed).
- **`/api/health` answers 503** when the server cannot do its job (no database, stuck worker), so
  Docker and outside monitors see it. It shows no details without signing in.
- **System alerts:** a new alert kind, to every active admin through the usual channels. It cannot
  be switched off per person and is sent at most once per topic per day (hourly for errors). The
  topics:
  - an off-site backup failed;
  - 5 errors in 15 minutes;
  - the audit chain is broken (checked every 6 hours);
  - the weekly audit fingerprint.
- **Heartbeat to an uptime service** (`HEALTHCHECK_PING_URL`, e.g. healthchecks.io) every 5 minutes
  while healthy. When the machine, the server or the worker stops, the pings stop and that service
  alerts you. This is the only way to hear about a dead machine, since it cannot report itself.
- **Logs:** an optional `LOG_FILE` (JSON, 10 MB x 5). Docker logs rotate the same way.

**Why:** until now a failure was visible only to someone who happened to look at the server.

---

## D-060 - 2026-12-05 - Week 11 - Encrypted off-site backups

**Decision:**
- **What and when:** once a day the worker encrypts the newest daily backup and copies it to S3-compatible storage
  (Amazon S3, Backblaze B2, Cloudflare R2, Wasabi, MinIO; boto3) or to a folder (a network drive,
  or one Google Drive or OneDrive syncs).
- **Checks and retention:** after the upload it checks that the copy arrived whole, and keeps the
  newest 30.
- **Fingerprints:** a small JSON with each business's audit-log head goes alongside, and is never
  pruned.
- **Encryption:**
  - AES-256-GCM in 1 MiB chunks (the STREAM construction): any size without loading it into memory.
  - Changing, reordering, cutting short or appending to a copy is detected.
  - The key is `BACKUP_ENCRYPTION_KEY` (`scripts.backup keygen`). The installer creates one and
    says to keep a copy in a password manager.
- **Restore drill:** `offsite-list`, then `offsite-fetch NAME` (download, decrypt, integrity
  check), then the usual `restore`. `decrypt` handles a copy downloaded by hand.
- **Failures:** retried hourly; the admins are alerted once a day until it works.

**Why:** the Week 6 backups sit on the same disk as the database. The storage company should not
be able to read customers' data, and a damaged copy must not restore silently.

---

## D-061 - 2026-12-05 - Week 11 - How long customer data is kept

**Decision:** a new settings section, **Customer data**:
- **Erase inactive customers:** customers with no activity for N months (3 to 120; **off by
  default**) are erased by the worker once a day.
  - It works exactly like "Erase personal data". Each erasure is an audit entry by "system" with
    the reason ("no activity for 24 months").
  - Customers marked Bought are kept unless the admin chooses otherwise.
  - At most 200 a day, each in its own transaction.
- **Raw webhook copies** (the Activity page) are deleted after 90 days once handled; waiting or
  retrying ones are never deleted.
- **Preview:** the page shows what the next run would erase before anything is saved.

**Why:** "storage limitation" (DPDP Act and most privacy laws), and the spec's open item
"retention period to be agreed". The period is the business's decision, so it ships switched off,
with the preview to make it a safe one.

---

## D-062 - 2026-12-05 - Week 11 - Deployment kit and updates that roll back

**Decision:**
- **`deploy/docker-compose.prod.yml`:** the app plus Caddy 2.10.
  - Caddy serves HTTPS with automatic Let's Encrypt certificates and redirects HTTP. It limits
    bodies to 6 MB and replaces any client-sent X-Forwarded-For.
  - The app has no published port, and its logs rotate. Ollama is an optional profile.
- **`deploy/install.sh` (Ubuntu 22.04/24.04):**
  - installs Docker from Docker's repository, a firewall (SSH, 80, 443 only) and automatic
    security updates;
  - writes both .env files with new random secrets (`chmod 600`);
  - starts everything and creates the first admin. Safe to run again.
- **`deploy/update.py`** (Python standard library; Linux server or Windows PC):
  1. refuses hand-edited files;
  2. backs up inside the running app;
  3. builds the new version while the old one serves, then swaps it;
  4. waits for Docker's health check;
  5. if the new version is unhealthy or restarting, it puts back the previous code, the previous
     image and **the database from just before the update** (the new version may have migrated
     it), and checks the old version is healthy again.

  Exit codes say what happened.
- **CI job "deploy"** runs the production stack for real:
  - HTTPS, redirect and headers through Caddy;
  - the app port closed, and a forged X-Forwarded-For ignored;
  - an encrypted off-site copy and a restore drill;
  - a good update;
  - a broken update (a new migration that runs, then a start-up that fails), which must roll back
    with the database restored (the new table gone, earlier data present).

**Why:** the user chose to run it on a server for salespeople. Updates are when production systems
break, and a failed migration without a database rollback is the classic way to lose a day.

---

## D-063 - 2026-12-05 - Week 11 - Sign-out on the server, and no common passwords

**Decision:**
- **Sign-out:**
  - Tokens carry an ID. **Sign out** revokes that one token on the server (`revoked_tokens`,
    forgotten once it would have expired). Before, the token stayed valid for up to 12 hours.
  - **Sign out everywhere** (You page: "Lost a phone?") revokes every token of that person, and
    is audited.
- **Passwords:** new passwords must not be one of ~47,000 common or breached passwords (the UK
  NCSC's 100,000 most used from Have I Been Pwned, plus SecLists' top 10,000; those of 8+
  characters), nor the person's email.

**Why:** two OWASP ASVS 5.0 Level 1 gaps found by the security review (7.4.1 server-side logout,
6.2.4 breached passwords). Existing passwords keep working; the rule applies when one is chosen.

---

## D-064 - 2026-12-05 - Week 11 - Exact dependency versions and vulnerability scanning

**Decision:**
- **The image installs `backend/requirements.lock`:** exact versions resolved from
  requirements.txt on Python 3.12, the image's version. Running without Docker keeps
  requirements.txt.
- **CI checks** on every push:
  - the lock covers requirements.txt;
  - pip-audit finds no known vulnerability in either file;
  - `npm audit` (shipped code, high and above);
  - Trivy (v0.76.2, through trivy-action pinned to its v0.36.0 commit) finds no critical fixable
    vulnerability in the image.
- **Fixed now:** react-router-dom 7.18.4 -> 7.18.7 for two advisories. Both concern server-side
  rendering, which the dashboard doesn't use, but a patch release costs nothing.

**Why:** an image built twice from version ranges can differ, and the second build is untested.
Known vulnerabilities should stop a release, not be found by someone else.

---

## D-065 - 2026-12-05 - Week 11 - Replies go out at once, and several customers are answered in parallel

**Found by the load test:**
- **Batch sending:** the worker sent the replies only after the whole claimed batch (up to 50
  incoming events) had been handled. With an instant test model nobody noticed. With a 20-second
  model and 10 customers writing at once, the first customer's reply waited until the tenth was
  done.
- **One at a time:** customers were answered strictly one after another.

**Decision:**
- **Each event's reply and alerts are sent as soon as that event is handled.** The totals the
  worker reports are unchanged.
- **`WORKER_CONCURRENCY`** (default 1, up to 16): different customers are handled at the same
  time.
  - One customer's own messages are still handled one after another, in the order they arrived.
    The key is their WhatsApp number or Instagram / Messenger ID (`ordering_key`); for our own
    echoed messages, the recipient.
  - This is safe since D-055: nothing holds the database while the model writes, and owner and
    status changes are conditional.
  - Set it to how many requests the model server runs at once (Ollama: `OLLAMA_NUM_PARALLEL`). On
    one GPU, 2-4 is typical. More than the model can run in parallel only makes each answer slower.

**Why:** the proposal's target is a first answer within a minute. With a slow local model, the
model's speed is the limit, and the worker must not add to it. Measured before and after in
RUNLOG Week 11.

---

## D-066 - 2026-12-06 - Week 12 - The dashboard as a phone app, with push notifications

**Decision:**
- **Installable:** the dashboard can be installed on a phone or computer (a web app manifest,
  icons, a service worker). It opens full-screen like an app, from the home screen. There is no
  app store and nothing to update separately.
- **Push alerts:** a new alert channel, **push**. Each person turns notifications on per device
  (You page -> Turn on for this device), and can switch push off for all their devices. Alerts
  then pop up even when the dashboard is closed; tapping one opens the lead (system alerts open
  Settings -> System).
- **Standards, without a new library** (pywebpush 2 pulls in an async HTTP stack):
  - RFC 8291 message encryption (aes128gcm) and RFC 8292 VAPID, with the `cryptography` package
    and PyJWT already in use.
  - Checked byte for byte against RFC 8291's published test vector, and decrypted by the
    reference `http_ece` library in tests.
- **Keys and safety:**
  - The VAPID key pair is made on first use and kept in the database, so it is in every backup and
    phones keep working after a restore.
  - Subscriptions may only point at the browsers' push services (Google, Mozilla, Apple,
    Microsoft) over https. A signed-in user can't make the server send requests elsewhere.
  - A device that unsubscribed (410/404) is forgotten.
- **Test mode:** push is sent even with ALERTS_MODE=log, since it reaches only the team's own
  devices that asked for it.

**Why:** salespeople are away from the desk. Email is slow to notice, and not everyone uses
Telegram. A native app would mean two app stores and a release process; a web app does the same
job here (iPhone: from iOS 16.4, once added to the Home Screen).

---

## D-067 - 2026-12-06 - Week 12 - Go-live checklist and guides

**Decision:**
- **Settings -> Go-live checklist** (and `python -m scripts.golive`) checks the real things, each
  with how to fix it:
  - **Server:** the public https address from outside (it must answer as THIS server), Meta's
    webhook handshake through it, the certificate's remaining days, unsafe settings.
  - **Meta:** the WhatsApp number (verified name, quality rating), the app's subscription to the
    WhatsApp account and the Page (leadgen, feed, messages), Instagram, and every template the
    system sends is approved with the right number of values.
  - **AI model:** reachable and timed, with what that means when 10 customers write at once at the
    current `WORKER_CONCURRENCY`.
  - **Alerts:** live; SMTP accepts the sign-in; the Telegram token works; any salesperson no alert
    would reach is named.
  - **Backups and monitoring:** the off-site copy and the uptime monitor worked recently; the
    retention period is decided.
  - **The business:** products, the name, salespeople, a second admin, the own-link number, the
    "before" figures.

  "Ready" means no red line.
- **Guides:**
  - docs/go_live.md: the business's own steps in the order that wastes least time (Meta approvals
    first), ending with a 2-week pilot;
  - docs/guide_salesperson.md and docs/guide_admin.md: daily use.

**Why:** the remaining work needs the business's accounts and decisions. A checker that tests the
real connections turns "is it set up right?" into a list of red lines with fixes. The browser tests
showed that settings-only checks miss things: a template can be "approved" but with the wrong
number of values.

---

## D-068 - 2026-12-06 - Week 12 - Before and now

**Decision:**
- **Settings -> Before automation:** the business enters what it measured before. Every field is
  optional. The fields are:
  - the dates measured;
  - the median first reply;
  - the reply rate;
  - leads who bought;
  - the cost per qualified lead;
  - leads per month;
  - notes.
- **Analytics -> Before and now** shows each figure next to the same one for the chosen period,
  marked better, worse or the same (a shorter reply and a lower cost are better). It is a `Section`
  in the analytics query classes (D-056).

**Why:** the proposal's business success criteria (Section 9) are measured "against the Phase 0
baseline". Until now there was nowhere to put the baseline.

---

## D-069 - 2026-12-04 - After Week 12 - Install the exact tested versions; Windows in CI

**Decision:**
- **New tester installs use a lock file.** `Setup_Command.md` installs `requirements-dev.lock`
  instead of `requirements.txt` plus `requirements-dev.txt`.
  - The lock holds the exact versions that were tested, for every platform (Windows, Linux,
    macOS) and Python 3.11 and newer.
  - Platform-only packages carry markers. `uvloop` is skipped on Windows.
  - `requirements.lock` (the Docker image) became the same kind of universal lock, with the same
    versions as before.
  - Both are generated with `uv pip compile --universal`. CI fails if either is not exactly what
    the requirements files resolve to.
- **`requirements.txt` and `requirements-dev.txt` keep the allowed version ranges.**
- **A new CI job, "windows,"** runs `Setup_Command.md` steps 2-9 on a real Windows machine, in
  Windows PowerShell 5.1, on Python 3.13, 3.14 and 3.15. The Linux backend tests now also run on
  Python 3.14.
- **Supported Python:** 3.11 to 3.15. 3.13 is still the recommendation.
- **Log output is UTF-8.** `configure_logging` switches stdout and stderr to UTF-8, with escapes
  for anything that still can't be written.

**Why:**
- **The reported install failures.** The requirement files themselves resolve on every platform
  and Python 3.11-3.15; this was checked with uv for Windows x64, x86 and ARM64, and with real pip
  installs on Linux. The failures come from what is around them:
  - a Python of 3.10 or older in the environment;
  - packages installed outside `.venv` that clash with another project's;
  - `requirements.lock` on Windows, where it demanded `uvloop`, which has no Windows build;
  - version ranges picking up a release that was never tested.

  A universal lock removes the last two causes. `Setup_Command.md` now checks `python --version`
  and lists the exact pip messages for the first two.
- **Windows had never been tested automatically,** though it is the business's platform. The
  first Windows run found a real bug: on Windows, output that goes to a file or a pipe uses code
  page 1252. Alert log lines containing emoji ("🔥 Hot lead", "🙋") then failed with "Logging
  error" and were lost.
- **Python 3.15.0 is out,** so it is what python.org offers first.

**Docs updated:** Setup_Command.md (steps 0 and 2, macOS/Linux, troubleshooting); README; the
requirements file headers; RUNLOG.

---

## D-070 - 2026-12-07 - Week 13 - One email rule; account emails through a queue; a test mailbox

**Decision:**
- **One rule for email addresses,** `app/domain/email.py`, mirrored in the dashboard's
  `src/lib/email.ts`:
  - RFC 5321 limits: 64 characters before @, 254 in all;
  - dot-atom local parts only;
  - a domain with at least two labels and an alphabetic top-level part;
  - international domains, checked in their IDNA form;
  - no IP addresses or quoted local parts;
  - stored trimmed, NFC and lower case;
  - typo hints for 17 common domains (Damerau-Levenshtein distance up to 2).

  Used for: adding people, the first account, admins correcting an email, changing your own,
  forgot password, the privacy contact, and the EMAIL_FROM check.
- **Account emails go through a queue.** Invitations, codes and notices are queued in
  `outbound_emails` inside the request's transaction, and the worker sends them:
  - by SMTP, text plus HTML, `Auto-Submitted: auto-generated`, ASCII envelope for international
    domains;
  - retries after 1, 5, 15 and 60 minutes, then "failed".
- **Removed after sending:** the bodies of emails holding a link or a code.
- **Independent of alerts:** account emails go whenever `SMTP_HOST` is set, whatever
  `ALERTS_MODE` says. People must be able to reset a password even while alerts are still in
  test mode.
- **Without SMTP:** emails are kept as "logged" for a day, for the **test mailbox** (`/mailbox`).
  - It is on by default outside production, and only there.
  - TEST_MAILBOX=true in production refuses to start, and it is never on with live Meta.
  - It is open without signing in, because the person reading a reset code is signed out.

**Why:**
- Sending inside the request would make "forgot password" answer faster for unknown emails
  (account enumeration by timing) and make the request wait for the mail server.
- The test mailbox lets testers (Setup_Command.md) and the browser tests use the real flows without
  an email account.

**Docs updated:** spec Rev 15 Sections 1, 3.2 and 4.23, proposal Rev 14, deployment.md, Setup_Command.md.

---

## D-071 - 2026-12-07 - Week 13 - Passwords: NIST SP 800-63B-4 (2025)

**Decision:**
- **The rules:**
  - new passwords need **at least 15 characters**;
  - up to 128;
  - each Unicode character counts as one, after NFC normalization;
  - no composition rules and no forced changes;
  - refused: the ~47,000 breached and common passwords, runs and repeats ("123456...",
    "aaaa..."), and the person's own email, name or business name (or mostly that word);
  - every refusal says why.
- **Existing passwords keep working.** The rules apply when a password is next set.
- **Hashing:** `v2:` + bcrypt (cost 12) over base64(SHA-256(NFC(password))).
  - Plain bcrypt reads only 72 bytes, which cuts a long Hindi passphrase. Pre-hashing keeps every
    character.
  - Old plain-bcrypt hashes still verify and are rehashed at the next successful sign-in.
  - There is deliberately no pepper: rotating JWT_SECRET (security_review.md) must not invalidate
    every password.
- **Temporary passwords:** 16 characters (19 with the dashes).
- **In the dashboard:**
  - Show/Hide, a Caps Lock warning and a confirm box;
  - the server's own rules while typing (`POST /api/auth/password-check`, rate-limited, nothing
    stored);
  - a strength meter: zxcvbn-ts, as the OWASP Authentication cheat sheet suggests.
- **The meter's download is kept small.** zxcvbn-ts loads only on the password pages, with the
  keyboard patterns, common English words and first names. Leaving out the surname, Wikipedia and
  breached-password lists keeps it at ~250 kB gzipped instead of ~850 kB; the server already
  enforces the breached list.

**Why:** NIST SP 800-63B-4 (final, 2025) requires 15 characters for a password used without a
second factor, and 8 with one. Lead desk has no second factor yet, so 15 it is. A short phrase makes
it easy. Two-factor sign-in for admins is the recommended next step, and it can lower the minimum
for those accounts.

**Docs updated:** security_review.md V6, guide_salesperson.md, guide_admin.md, Setup_Command.md.

---

## D-072 - 2026-12-07 - Week 13 - Accounts by email: invitations, forgot password, change of email

**Decision:**
- **Adding a person sends an invitation by default.** It is an email with a link to choose their
  own password.
  - The link is a 256-bit token in the URL fragment (`/invite#...`), so it never reaches the
    server with the page or a Referer header.
  - The dashboard posts it in the body to `/api/auth/invite/check` and `/accept`.
  - It works once, for 72 hours. "Send again" ends the old link; "Cancel invitation" ends it too.
  - Until accepted, the account has no password and nothing signs in.

  A temporary password stays as the explicit alternative, and the only one while email is not set
  up.
- **Forgot password,** following the OWASP Forgot Password cheat sheet:
  - a 6-digit code, typed on the reset page with the email (the code is not in a link);
  - valid 15 minutes, at most 5 wrong tries;
  - the same answer for any email, with sending in the background;
  - limits of 5 an hour per email (silently) and 10 an hour per address (429);
  - not blocked by a sign-in lockout, and ends it;
  - every session ends, the person is emailed, and they sign in normally.
- **Admins** can email a reset code instead of reading out a password. An invited person gets the
  invitation again instead.
- **Changing your own email** needs your current password and a code from **both** the old and the
  new address. That is OWASP's rule when there is no second factor. The old address is told
  afterwards, and other sessions end.
- **Admins can correct someone's email.** Both addresses are told, and the person's sessions end.
- **Confirming an email:** accounts from before Week 13 can confirm theirs by code from the You
  page. `users.email_verified_at` records when an address was proven.
- **Notices:** "your password was changed" (any way it changes) and "your email was changed" (to
  the old address). Neither contains a secret.
- **Stored secrets:** only HMAC-SHA256 hashes, in `user_tokens`, keyed from JWT_SECRET. A new one
  of the same purpose ends the older ones. Expired ones are pruned after 30 days.
- **Audit:** every step is in the audit log in plain words (10 new actions).

**Why:**
- Reading a temporary password out to a salesperson puts a secret through the admin.
- An admin-only reset (the Week 11 security review's gap) leaves someone who forgets their
  password waiting.
- Email is the channel every account already has.

**Docs updated:** spec Rev 15 Section 3.2, guide_admin.md, guide_salesperson.md, security_review.md.

---

## D-073 - 2026-12-07 - Week 13 - Rate limits on every route; one answer for unexpected errors

**Decision:**
- **Rate limits on every route.** `RateLimitMiddleware` is pure ASGI, with an in-memory token
  bucket.
  - 600 requests a minute per signed-in session, or per address when signed out.
  - 2,400 a minute per address for Meta's webhooks.
  - `/api/health` and the dashboard's files are not limited.
  - Over the limit: 429 with Retry-After. 0 switches a limit off.
- **Account endpoints** have their own, much lower limits on top (`rate_limit_hits`, kept in the
  database).
- **Unexpected errors** answer 500 with one plain sentence and the trace ID. The traceback is logged
  under that ID, and nothing internal reaches the browser. It is caught in the trace-ID middleware
  so the ID is still known; a 413 from the body-size limit passes through untouched.
- **The dashboard:**
  - an error boundary (a crash shows a "Reload" screen, not a blank page);
  - a 404 page;
  - an offline banner;
  - an ended session says so and returns to the page after signing in.

**Why:**
- The Week 11 review listed "rate limits on sign-in only" as a gap.
- Uncaught errors answered plain-text "Internal Server Error", with no way to find the log line.
  The first run of the catch-all found a real bug (an admin changing someone's email failed with
  500), fixed the same day.
- Memory is right for one server process (D-007). Several servers would need Redis.

**Docs updated:** security_review.md V4 and V16, architecture.md.

---

## D-074 - 2026-12-07 - Week 13 - A privacy notice, and the customer's copy of their data

**Decision:**
- **A public privacy notice at `/privacy`** (`GET /api/privacy`), written from the business's
  settings:
  - whether follow-ups are on;
  - the retention period;
  - whether off-site backups or lead feedback to Meta are on;
  - the privacy contact from **Settings → Privacy notice** (name, email, phone, address, extra
    text).

  It covers what is kept and why, who sees it, how long, the assistant, rights, grievances within
  90 days, and the Data Protection Board of India. Its address is the privacy link Meta's lead
  forms need. It is linked from the sign-in pages. The go-live checklist warns while there is no
  contact.
- **Download their data:** the lead page's admin-only button gives everything held about one
  customer as JSON: the record, the messages, consent and history. It is audited.

**Why:**
- India's DPDP Act 2023 and its Rules (notified 13 November 2025; most duties from 13 May 2027)
  require a notice in plain words, a way to exercise rights (including access), and grievance
  handling.
- Erasure (Week 5) and retention (Week 11) existed; the notice and the copy were missing.
- The notice is a starting point written from what the system does. The business has it reviewed,
  and keeps a breach plan (security_review.md).

**Docs updated:** go_live.md (step 5), guide_admin.md, release_checklist.md, security_review.md V14.

---

## D-075 - 2026-12-07 - Week 13 - Every page at 8 screen sizes, and WCAG 2.2 AA, as tests

**Decision:** `frontend/e2e/quality.spec.ts` checks every page, signed in and signed out:
- **8 screen sizes**, from 320 px to 1920 px. The page must not scroll sideways, and no element may
  stick out past the edge unless it is inside a scrolling box.
- **axe-core** (`@axe-core/playwright`) with WCAG 2.0, 2.1 and 2.2 A and AA rules, at phone and
  desktop size. There must be 0 violations.

The first run found these, all fixed:
- tertiary text at 3.0-3.5:1 contrast (`--ink-3` is now #586c7a, and #97a7b2 in dark mode: 4.6:1 or
  more everywhere);
- coloured labels (new `--hot-text`, `--warm-text`, `--cold-text` and `--ok-text` for small text);
- touch targets under 24 px;
- sideways-scrolling tables and the message list, which a keyboard couldn't reach (`ScrollX`
  regions with `tabIndex=0`).

Form errors show on the field (`aria-invalid`, `aria-describedby`).

**Why:** "Check the pages at every display size" was asked for. A test keeps it true on every change,
where a one-off look wouldn't.

**Docs updated:** release_checklist.md, RUNLOG Week 13.

---

## D-076 - 2026-12-08 - Week 14 - A profile of your own: phone, job title, theme

**Decision:**
- **On the You page, everyone can change:**
  - name;
  - phone (optional, stored in international form, e.g. "+919876543210");
  - job title (optional, letters, digits and common punctuation only);
  - theme: like this device, light or dark.
- **The theme is saved on the account,** so it follows the person to every phone and computer.
  It is also remembered in the browser, so the page never flashes the wrong colours while
  loading. Dark and light are the same token sets as before; `data-theme` on `<html>` overrides
  the device's setting.
- **Admins see** phone and job title on the Team page.
- **Every change is audited** with the old and new values.
- **Unchanged on purpose:** the email still changes only through two codes (D-072), and the
  role only by an admin.

**Why:** the request listed user profile management. Name and email existed (Week 13). The
person's own contact details and display preference were missing.

---

## D-077 - 2026-12-08 - Week 14 - Your data, deleting an account, the business's data as a ZIP

**Decision:**
- **Download my data** (everyone, You page) is one JSON file with:
  - the account and alert settings;
  - devices and sessions, and sign-in attempts;
  - everything the person did (from the audit log), and what admins did to their account;
  - the messages they sent, the leads they own (IDs and status) and their credits.

  Customers' details are the business's records and are left out. It is audited and limited to
  5 an hour.
- **Delete my account** (You page) needs the password and the word DELETE. An admin can delete
  someone else's account from the Team page. Either way:
  - the row stays, anonymised: name "Deleted user", email `deleted-<id>@deleted.invalid`, no
    password, phone, job title or link code;
  - every session, alert setting, phone for push and pending code is removed;
  - their open leads go back to the queue;
  - the old address gets an email saying so;
  - the email address is free to be used again.

  The only active admin can't be deleted, the same rule as deactivating.
- **What stays:** credits, assignments and the audit log keep the user ID, so reports still add
  up and the history stays complete. The audit log's earlier entries are hash-chained (D-054)
  and are not rewritten: the log is the business's record of who did what.
- **Export data** (Settings, admins, new permission `data.export`):
  - every table of the business as CSV in one ZIP: leads, messages, consent, activity,
    assignments, credits, products, team, settings, audit log, alerts, Meta events, and a
    README;
  - never password hashes, codes or push keys; never another business's rows;
  - audited, 5 an hour.

**Why:**
- The checklist asked for account deletion and data export.
- DPDP gives the person the right to access and erasure of their own data.
- A business must be able to take its data elsewhere (no lock-in).
- Deleting the row would break the credit ledger and the audit chain, so the row is anonymised
  instead.

---

## D-078 - 2026-12-08 - Week 14 - Signed-in devices you can see and end

**Decision:**
- **Every sign-in is a session,** recorded in `user_sessions`:
  - the token's `jti` is the session ID;
  - the row keeps the address, the browser (shown as "Chrome on Windows"), when it started and
    when it was last used.
- **A token works only while its session is live:**
  - not ended;
  - not expired;
  - issued under the current `token_version`, so a password change, reset, change of email or
    "sign out everywhere" ends them all at once, as before.
- **"Last used" is written at most once a minute.**
- **The You page lists your devices** (this one first). You can sign out any one, or all the
  others.
- **Admins see** each person's device count and last activity on the Team page, and can sign
  them out of one device or every device. Each of these is audited.
- **Older tokens:** a token from before Week 14 gets a row the first time it is used ("Unknown
  device"), so it can be listed and ended too.
- **Pruning:** ended and expired sessions are pruned after 30 days.

**Why:**
- Before, the only choices were signing out here or everywhere.
- A lost phone or a shared shop computer needs "sign out that one device", and the person needs
  to see where they are signed in (OWASP ASVS V7.4).

---

## D-079 - 2026-12-08 - Week 14 - Errors tracked in one place, grouped, with alerts

**Decision:**
- **Where errors come from:** the server tracks its own errors, the background worker's and
  people's dashboards'. There is no outside service: customer data stays on the server, and
  nothing more to pay for or sign up to.
- **Server and worker:**
  - every unexpected 500 is captured with its route, the person and the trace ID;
  - so is every error the code logs;
  - stack traces are kept with personal data masked.
- **Dashboard:**
  - uncaught errors, unhandled promise rejections and crashes caught by the error boundary are
    posted to `/api/client-errors` (open without signing in: the sign-in pages can fail too);
  - the page path has IDs replaced;
  - each error is sent once per page load, at most 20;
  - browser-extension noise is dropped.
- **Grouping:** by a fingerprint of source + type + the innermost frame of our own code (no line
  numbers, so an unrelated edit doesn't split a group), or the message with numbers and IDs
  taken out. A group keeps:
  - its count and first and last seen;
  - up to 100 people affected;
  - its first and last version;
  - the newest 50 occurrences, kept 30 days.
- **Settings -> Errors:**
  - open, resolved or ignored;
  - a resolved error that happens again reopens as "Came back";
  - a new kind of error, or one that came back, alerts the admins (once a day per kind);
  - ignored ones never alert.
- **Capture never touches the database.** Occurrences wait in memory (at most 500) and the worker
  writes them every 15 seconds, so errors about the database itself are still recorded once it
  is back.

**Why:**
- The checklist asked for centralized error tracking.
- The Week 11 "newest errors" list was only in memory, ungrouped, lost on restart, and had
  nothing from browsers.

---

## D-080 - 2026-12-08 - Week 14 - Performance monitoring, with alerts and a Prometheus feed

**Decision:**
- **What is timed:**
  - every API and webhook request, by its route pattern;
  - each worker step: each event handled, how long events waited in the queue, delivery rounds
    and ops jobs;
  - each AI model call;
  - page loads in people's browsers (Core Web Vitals: LCP, INP, CLS, FCP and TTFB), measured
    with PerformanceObserver and sent once when the page is hidden. This uses no new library.
- **Storage:** measurements are added up in memory per minute (a histogram with fixed bounds) and
  written by the worker every 15 seconds to `perf_buckets`. Minute rows are kept 2 days, then
  rolled up into hours and kept 30 days.
- **Settings -> Performance shows:**
  - requests, median, p95 and failures, with a chart;
  - the slowest routes;
  - worker steps and model calls;
  - page loads at the 75th percentile with Google's good / needs improvement / poor ratings;
  - the queue.
- **Alerts to the admins:**
  - when the API's p95 over 10 minutes exceeds PERF_SLOW_MS (2 s), with at least 30 requests;
  - when a customer's message waits longer than QUEUE_ALERT_MINUTES (5).

  Each is sent at most once an hour.
- **`/metrics`:** the same figures in Prometheus format, for Grafana or another monitoring
  system. It answers only with `METRICS_TOKEN`, and is off (404) without one.

**Why:**
- The checklist asked for performance monitoring.
- The load test (Week 11) showed the model's speed decides how fast customers are answered;
  this makes it visible every day, not only in a test.
- Percentiles from fixed buckets are exact to the bucket and cost a few rows a minute.

---

## D-081 - 2026-12-08 - Week 14 - An Overview page for admins

**Decision:**
- **Admins now start on Overview,** a new first page in the menu.
- **Top: what needs attention now, in plain sentences, each linking to its page:**
  - leads waiting for an owner for over an hour;
  - hot leads not yet answered by a person;
  - salespeople at their limit;
  - new kinds of error;
  - slow answers;
  - failing system checks.
- **Below:**
  - today's numbers;
  - the team, with who is active now (from the sessions);
  - the system: health, open errors, speed in the last hour, unread alerts.
- **Updates:** every 30 seconds.
- **Salespeople** still start on their leads.

**Why:**
- "Admin dashboard" on the checklist.
- The admin pages existed (Settings, Team, Analytics, Performance, Audit, System), but there was
  no single place answering "is anything wrong right now?"

---

## D-082 - 2026-12-08 - Week 14 - A staging environment

**Decision:**
- **`APP_ENV=staging`:** a copy for trying a version before the team gets it.
  - **Like production:** the same safety checks at start-up, no developer conveniences.
  - **Different:**
    - a yellow "Staging" banner on every screen;
    - `X-Robots-Tag: noindex`;
    - it refuses to start with `META_API_MODE=live`, so it never messages anyone;
    - the test mailbox is off unless asked for (TEST_MAILBOX).
- **Set up:** its own small server and domain, with `sudo STAGING=1 bash deploy/install.sh`. The
  compose file takes APP_ENV from deploy/.env.
- **Real data, anonymised:** `python -m scripts.staging_refresh BACKUP --password X [--restore]`
  turns a production backup (or encrypted off-site copy) into a staging database:
  - customers' names, numbers, emails, platform IDs, summaries and message texts are replaced;
  - raw webhooks, alert texts, emails, sessions, codes, push subscriptions and Telegram IDs are
    removed;
  - the audit log is emptied (it names customers);
  - every account gets the staging password.

  It refuses to run on production.
- **Deployment:** the CD workflow deploys every push to main to staging first.

**Why:** a change tried only on a developer's PC with demo data misses what real data does. A
copy of production must not keep customers' personal data or be able to message them.

---

## D-083 - 2026-12-08 - Week 14 - Continuous delivery, and a manual rollback that keeps the data

**Decision:**
- **`.github/workflows/cd.yml`:**
  - after CI passes on main, the commit is deployed to staging;
  - production is deployed by hand (Run workflow, a commit or tag), after a reviewer of the
    "production" GitHub environment approves;
  - both run `deploy/cd_deploy.sh`.
- **`deploy/cd_deploy.sh`:**
  - SSH to the server (a deploy key, a pinned host key) and run `deploy/update.py --ref <commit>`,
    which backs up, builds, swaps, checks health and rolls back by itself;
  - then, from the runner, `deploy/smoke.py`:
    - health, and the commit really running (the image now records it: `GIT_COMMIT`,
      `/api/health` "commit");
    - the dashboard and its security headers, the sign-in page;
    - optionally a real sign-in;
  - if the smoke test fails, `update.py --rollback` and fail.
- **Without secrets:** the jobs say "not set up" and pass.
- **`update.py --rollback`:** for a problem found hours or days after an update.
  - **Steps:**
    1. back up;
    2. build the previous version while the current one runs;
    3. stop the app and step the database schema back with the newer code
       (`scripts/schema.py downgrade`; only that code knows its own migrations);
    4. start the previous version and wait for healthy.

    If any step fails, the newer version and the backup from step 1 are put back.
  - **Data:** data written since the update is kept, except what only the newer version stored.
  - **History:** each update and rollback is recorded in `deploy/.deploy-history.json`, and each
    rollback goes one update further back. `--history` lists them.
- **CI tests all of it:** the deploy job now plays the server.
  - sshd on the runner, and a deployment through `cd_deploy.sh` of a version with its own
    migration, smoke-tested;
  - then `--rollback`: the migration's table is gone, a product written after the update is
    still there, the old commit runs;
  - then the staging refresh from a real backup.

**Why:**
- The checklist asked for a CI/CD pipeline and deployment rollback.
- Rollback existed only inside an update (Week 11), and restored the pre-update database, which
  loses anything written since. That is right in the first minutes, wrong a day later.

---

## D-084 - 2026-12-08 - Week 14 - Vulnerability scanning between pushes

**Decision:**
- **On every push (since Week 11):** pip-audit, npm audit and Trivy in CI.
- **Added:**
  - **Dependabot** (`.github/dependabot.yml`): weekly pull requests for Python, npm and the
    Docker base images (minor and patch grouped), and monthly for GitHub Actions. Each goes
    through the full CI.
  - **A weekly scan** (`.github/workflows/security.yml`, Mondays): pip-audit on both lock files,
    npm audit (moderate and above for shipped code), and Trivy on a fresh image at HIGH and
    CRITICAL. A failure emails the repository owner.
  - **Dependency review** on pull requests: one that adds a dependency with a known high
    vulnerability fails. It needs GitHub's dependency graph (Settings -> Code security); while
    that is off the job says so and passes.

**Why:** a vulnerability published on a quiet week went unnoticed until the next push. Scanning
on a schedule and proposing the fix closes that gap.
