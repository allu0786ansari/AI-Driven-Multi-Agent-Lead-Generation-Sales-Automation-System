# Known limitations, measured figures and the next phase (Week 6; Phase 2 close-out, Week 10)

Where the prototype stood at the end of the six-week build, and (next section) where it stands at
the end of Phase 2. Decisions behind each point are in
docs/DECISIONS.md. Weekly test results are in docs/RUNLOG.md.

## Phase 2 close-out (Weeks 7-10)

Phase 2 made the prototype a tool for one business with a sales team. All of it is built and tested.

| Phase 2 plan | Status |
|---|---|
| Team accounts: Admin and Salesperson, temporary passwords, instant sign-out, audit | Done, Week 7 (D-041 - D-044) |
| One owner per lead, admins give out leads within each salesperson's limit, personal WhatsApp link / QR | Done, Week 8 (D-045) |
| Credits by fixed rules, per-salesperson performance and the team view | Done, Week 8 (D-046 - D-048, credit_policy.md) |
| Admin panel: business, replies, templates, prices, alert routing, catalog files, sign-in lockout | Done, Week 9 (D-049 - D-053) |
| Audit log page (filters, plain words, export) and a tamper-evident chain | Done, Week 10 (D-054) |
| Drills with several people at once; permission and isolation over every route | Done, Week 10 (D-055, D-057) |
| Code organised in layers and classes as features moved | Done, Weeks 7-10 (architecture.md; D-056 lists what stays function-style and why) |

**Measured at the end of Phase 2 (sandbox, test mode):**

| What | Figure |
|---|---|
| Automated tests | backend 514 (Python 3.11 and 3.13), dashboard 62 unit + 14 browser |
| Rules broken on purpose to check the tests (Weeks 8-10) | every one caught (20 in Week 9, 17 in Week 10) |
| Database upgrades | each week's real database upgraded to the next week's code, integrity checks clean (Weeks 7-10, migrations 0007 to 0010) |
| Dashboard JavaScript | 462 kB (138 kB gzipped) |
| Load test, Week 11 (model taking 20 s per reply) | 10 salespeople: dashboard p95 at most 38 ms, 0 errors. 10 customers at once: slowest reply 3 min at `WORKER_CONCURRENCY=1`, 1 min at 4 |

**Phase 2 limits, in addition to those below:**

- **Simultaneous changes are refused, not merged.** If two people change the same lead's owner or
  status at once, the second is told to reload. That is deliberate (D-055); there is no live
  "someone is editing" indicator.
- **The audit chain proves changes, not the newest entries.** Deleting the most recent entries, or
  rewriting the chain from some point on, is caught only by comparing the fingerprint with one kept
  elsewhere (RUNLOG Week 10, Try it). Sending the fingerprint off the machine automatically (by email
  each week, say) is a small next step.
- **The model's speed sets how fast customers are answered.** A burst of customers waits for the
  model: with a 20-second CPU model, 10 at once wait up to 3 minutes one at a time, about 1 minute
  with `WORKER_CONCURRENCY=4` (if the model server can run 4 at once). A GPU model avoids this.
- **SQLite keeps one writer at a time.** With the Week 10 fixes, the model no longer blocks the
  dashboard, and a busy moment answers "try again" rather than an error. A team of about 10 people
  on one shop is comfortable; beyond that, or with several shops, move to Postgres (below).
- **Credits are points, not money.** Turning them into pay or commission is a business decision
  outside the system. The statement per salesperson is on their performance page; there is no
  payroll export yet.
- **Not tried with a real team yet.** The drills simulate people acting at once; the first weeks
  with your salespeople are the real check. Watch the Audit log and Performance pages.

## Production readiness (Weeks 11-12)

Everything on the build side for running it every day on a server:

| Week | Built |
|---|---|
| 11 | Server kit (Caddy HTTPS, `install.sh`, `update.py` with rollback of code and database), security headers and checks, server-side sign-out, encrypted off-site backups, System page and system alerts, uptime heartbeat, customer-data retention, dependency scanning, load test with a slow model, parallel replies |
| 12 | The dashboard as a phone app with push notifications, the go-live checklist, Before and now on Analytics, guides (go_live.md, guide_salesperson.md, guide_admin.md) |
| 13 | Baseline release requirements (release_checklist.md): invitations by email, forgot password with an emailed code, change of email, NIST password rules, email validation, rate limits on every route, one answer for unexpected errors, a privacy notice and a customer's copy of their data, every page tested at 8 screen sizes and for WCAG 2.2 AA |
| 14 | Reliable, manageable, user-friendly (product_checklist.md): signed-in devices, profiles and theme, your data and deleting accounts, the business's data as a ZIP, an admin Overview, centralized error tracking, performance monitoring with alerts and /metrics, a staging environment from anonymised data, CD (staging, then production with approval), a manual rollback that keeps the data, weekly vulnerability scans and Dependabot |

**What is left is the business's part** (docs/go_live.md):
- Meta approvals and tokens;
- the server;
- the model choice on real messages;
- alert accounts;
- the products, team and settings;
- a 2-week pilot.

The go-live checklist shows exactly what is missing.

## What was built against the proposal (six-week prototype)

| Proposal phase | Status |
|---|---|
| 0. Platform approvals (Meta verification, number, templates) | **Your side**, in progress (docs/meta_setup.md) |
| 1. Capture: lead forms, comments, DMs, Click-to-WhatsApp | Done, Weeks 1-3 |
| 2. Answers from the product list (RAG), price guard | Done, Week 2 |
| 3. Qualification, scoring, hot alerts, takeover | Done, Week 3 |
| 4. Dashboard | Done, Week 4 |
| 5. Follow-ups, consent, erasure, analytics, evaluation | Done, Week 5 |
| 6. Lifecycle tests, failure drills, Docker, backups, demo | Done, Week 6 |
| Stretch: report stages back to Meta (Conversions API) | Done, Week 6, off by default |
| Final model choice | **Waiting for your evaluation report** (see below) |

## Known limitations

**Not yet tried against the real Meta platform.**
Every Meta and WhatsApp call follows Meta's documented formats and is tested against built-in
stand-ins (`META_API_MODE=fake`). This build environment has no Meta app or phone number. The
first real lead form, comment and WhatsApp message happen on your side (demo_script.md, part B).
Expect small fixes there, for example a permission that is missing from a token.

**The model is not chosen yet.**
The sandbox cannot run Ollama, so every measured figure here comes from test mode: catalog
answers and keyword rules, with no model. Test-mode replies are correct but read like a list, and
two customers asking the same thing get the same words. The choice of model, and how fast it
answers on your PC, depend on the report from `python -m scripts.evaluate` on your machine,
ideally on 50-100 of your own customers' messages. Until then, the figures to compare against are
the Week 5 held-out results (D-034).

**Hindi- and Tamil-script product questions go to a person.**
The built-in product search reads Latin script only, which covers English, Hinglish and Tanglish.
"मिक्सर कितने का है" is handed to the salesperson, which is safe but not automatic. The fix is
the multilingual embedding model (D-008, `EMBEDDING_PROVIDER=ollama` with `bge-m3`). Choose it
with `scripts/eval_retrieval.py` once Ollama is installed.

**Voice notes and photos are not understood.**
The customer gets a holding reply, the conversation is handed to a person, and an alert is sent.

**One business, one server process.**
The webhooks, worker, follow-ups, mirror and backups all run inside one process with a SQLite
file. This is plenty for one shop: in the demo, replies went out within 1.1 s at the 95th
percentile. But it cannot run on two servers at once, and it serves one business per
installation. A second shop means a second installation (its own `.env`, database and Meta app
settings). Phase 2 put a business on every row and tested that two businesses can't see each
other's data (D-057), so this is now a hosting and Meta-connection question, not a rewrite.

**Backups are on the same machine** unless off-site copies are switched on.
The daily backups (14 kept) sit next to the database, so a dead disk takes both. Week 11 adds
encrypted off-site copies to S3-compatible storage or a synced folder (`OFFSITE_BACKUP`,
docs/deployment.md); until they are set up, Settings -> System says so.

**Erased customers remain in older backups for up to 14 days.**
"Erase personal data" cleans the live database at once. Backups made before the erasure still
contain the data until they are pruned, after `BACKUP_KEEP` days. If a customer needs proof of
complete deletion sooner, delete the backups older than the erasure date by hand
(`scripts.backup list` shows the dates).

**Costs are estimates.**
The dashboard multiplies each message by the rate card in `.env` (marketing ₹0.8631, service and
utility ₹0.12, free inside the ad and reply windows). Meta's invoice is the real figure. Update
the rates when Meta changes them, and check the invoice against Analytics -> Costs in the first
month.

**Feedback to Meta is limited.**
Only lead-form leads (by Meta's lead ID) and Click-to-WhatsApp leads (by the ad click ID) can be
reported. Comment and DM leads have no Meta ad identifier. A purchase value is worked out from
the catalog price and the quantity the customer gave, not from a real invoice.

**Docker on Windows was not run here.**
The image is built and tested on every push to GitHub (official base images): the container
starts, refuses a weak secret, loads the demo and passes the 10 browser tests, and its data
survives a restart. Docker Desktop on Windows itself was not run in this environment, so your
first `docker compose up` is the real check (docs/docker.md, Troubleshooting).

**The sandbox's own Docker Hub access is blocked.**
Here, the image was built from stand-in base images that are equivalent to the official ones,
with the same Dockerfile. That is why the GitHub run above is the reference.

## Measured figures (sandbox, test mode, Week 6)

| What | Figure |
|---|---|
| First reply after a customer writes (demo, 8 leads) | median 0.7 s, 95th percentile 1.1 s; target is under 60 s |
| Server memory (running, after the demo) | about 100 MB, without the model |
| Database after the demo (8 leads, 16 replies) | 0.25 MB; a backup is the same size |
| Docker image | about 300 MB (Python 3.12 slim + built dashboard) |
| Container start to healthy | about 9 s (first start, includes the database setup) |
| Messaging cost of the demo (16 messages) | ₹1.97 estimated: 2 marketing templates ₹1.73, 2 service replies ₹0.24, 12 free (ad window or Instagram/Messenger); ₹0.60 saved by the free ad window |
| Automated tests | backend 424, dashboard 35 unit + 10 browser, on Python 3.11 and 3.13 |

With Ollama, reply time is dominated by the model. On a CPU-only PC, expect several seconds per
reply. Measure it with the evaluation report.

## Costs per month (planning)

The formula from the proposal, Section 7, with the rates above:

```
WhatsApp ≈ lead-form leads × ₹0.86            (welcome template)
         + follow-ups sent × ₹0.86            (marketing templates)
         + assistant replies outside the free ad window × ₹0.12
Instagram and Messenger replies: free
```

An example, to show the scale. **These are assumptions, not measurements.** 200 lead-form leads
(₹172), 300 follow-ups (₹258) and 1,500 replies outside ad windows (₹180) come to about ₹610 a
month before GST and any provider markup. Replace these with your own numbers after the first
month; Analytics -> Costs shows the real counts.

Other costs:
- The PC or server that runs it. It must be on during business hours, or 24/7 to answer at night.
- Electricity or the VM bill if Ollama runs on a GPU machine.
- A static ngrok domain, or another HTTPS address for the webhooks. ngrok's free plan includes one
  static domain; check their current plans.
- Ad spend, which is not part of this system.

## Next phase (proposed order, updated at the end of Phase 2)

Phase 2 did not change this order: going live with Meta and choosing the model are still first,
because both need your accounts and your hardware. Two small items join step 4: send the audit
fingerprint off the machine every week, and keep a copy of the backups off it too.


1. **Go live in a controlled way** (2-3 weeks, your side and mine). Approve the templates, then
   switch `META_API_MODE=live` with a small ad budget. Watch Alerts -> "Not delivered", Analytics
   -> Costs and the Meta invoice. Fix what the real platform shows.
2. **Choose the model** from your evaluation report on real messages: answer accuracy, Hindi/Tamil
   handling and speed on your hardware. Switch the product search to `bge-m3` if Ollama is there.
   Record the choice in DECISIONS.
3. **Measure against the baseline** from Phase 0 for 4 weeks: first-reply time, reply rate, cost
   per qualified lead, from lead to sale. Turn on feedback to Meta once the stage names are set
   up in Events Manager.
4. **Hosting.** Move to a small always-on server with HTTPS (a reverse proxy instead of ngrok),
   off-machine backups and an uptime check that alerts you when the server is down.
   **Built in Week 11** (docs/deployment.md): `deploy/install.sh`, Caddy, encrypted off-site
   backups, the uptime heartbeat, updates that roll back. What is left is renting the server and
   filling in `backend/.env`.
5. **When volume or a second business needs it:**
   - Postgres (with pgvector) instead of SQLite. The code already uses SQLAlchemy and Alembic.
   - The worker as its own process, so the web server and sending can scale apart.
   - Several businesses per installation: per-business Meta tokens and the Connections page (spec
     Section 8). The business ID on every table and the isolation tests are already in place.
   - (Done in Phase 2: roles for owner and salesperson, lead assignment.)
6. **Accounts, after Week 13:** two-factor sign-in (an authenticator app) for admins, an idle
   timeout if PCs are shared, an outside penetration test, and a lawyer's review of the privacy
   notice (release_checklist.md).
7. **Nice to have:** voice-note transcription (Whisper), photos of a product matched to the
   catalog, a payment link in the chat, Google Sheets as a two-way catalog source.
