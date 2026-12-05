<div align="center">

# Lead desk

### AI-Driven Multi-Agent Lead Generation & Sales Automation System

**Every enquiry from WhatsApp, Instagram and Facebook is answered within seconds, qualified, scored,
and handed to the right salesperson, with a full audit trail.**

[![CI](https://github.com/allu0786ansari/AI-Driven-Multi-Agent-Lead-Generation-Sales-Automation-System/actions/workflows/ci.yml/badge.svg)](https://github.com/allu0786ansari/AI-Driven-Multi-Agent-Lead-Generation-Sales-Automation-System/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-0.14.0-1f3a5f)
![Python](https://img.shields.io/badge/Python-3.11%E2%80%933.15-3776AB?logo=python&logoColor=white)
![Platforms](https://img.shields.io/badge/tested%20on-Windows%20%7C%20Linux-555)
![FastAPI](https://img.shields.io/badge/FastAPI-0.143-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![Tests](https://img.shields.io/badge/tests-683%20%2B%20102%20%2B%2028%20e2e-2e7d32)
![Security](https://img.shields.io/badge/OWASP%20ASVS%205.0-Level%201-5b2c83)

[Quick start](#9-getting-started) · [Screenshots](#6-screenshots) · [Architecture](#4-system-architecture) ·
[Results](#7-evaluation-and-results) · [Go-live guide](docs/go_live.md) ·
[Setup guide](Setup_Command.md)

<img src="docs/screenshots/01_leads_inbox.png" alt="Lead desk: the leads inbox with a WhatsApp conversation, the assistant's catalog-grounded replies, and an explainable lead score of 88 (Hot)" width="100%">

<sub>The leads inbox: the conversation with the assistant's catalog-grounded replies, and the
lead's explainable score (88, Hot) with every point justified. All screenshots show simulated demo
data.</sub>

</div>

---

## Contents

1. [Abstract](#1-abstract)
2. [Problem statement and motivation](#2-problem-statement-and-motivation)
3. [Objectives and contributions](#3-objectives-and-contributions)
4. [System architecture](#4-system-architecture)
5. [Methodology: the agents and key techniques](#5-methodology-the-agents-and-key-techniques)
6. [Screenshots](#6-screenshots)
7. [Evaluation and results](#7-evaluation-and-results)
8. [Security, privacy and compliance](#8-security-privacy-and-compliance)
9. [Getting started](#9-getting-started)
10. [Deployment and operations](#10-deployment-and-operations)
11. [Technology stack](#11-technology-stack)
12. [Repository structure](#12-repository-structure)
13. [Development process](#13-development-process)
14. [Limitations and future work](#14-limitations-and-future-work)
15. [Documentation](#15-documentation)
16. [References](#16-references)

---

## 1. Abstract

Small and mid-sized retailers increasingly acquire customers through social advertising: Click-to-WhatsApp
ads, Instagram and Facebook posts, and Lead Ads forms. The enquiries this produces are scattered
across channels, arrive at all hours, and often wait hours for a reply, while a lead's value decays
within minutes.

**Lead desk** is an end-to-end, production-grade system that automates the first stretch of the
sales funnel while keeping humans in charge of the sale:
- It receives every enquiry from WhatsApp, Instagram and Facebook through Meta's signed webhooks.
- A **pipeline of specialised agents** captures the lead, answers product questions from the
  business's real catalog, asks qualifying questions, scores the lead with an **explainable
  rubric**, respects consent and messaging-window rules, and follows up with leads that went quiet.
- Hot leads are routed to a salesperson within the team's capacity rules, and they are alerted
  on the dashboard, by email, Telegram or phone push notification.

Two design principles run through the system:
- **Grounded generation:** the language model never states a price or stock level. It writes typed
  placeholders that are filled from the catalog and then validated.
- **Reliability and accountability:**
  - a durable event queue;
  - exactly-once delivery through a transactional outbox;
  - role-based access on every API route;
  - a tamper-evident, hash-chained audit log.

**Results.** These figures come from the sandbox, in test mode.
- **Speed:** first replies arrive in a median of **0.7 s** (95th percentile **1.1 s**), against a
  60-second target.
- **Dashboard under load:** with 10 concurrent salespeople it stays responsive (**p95 ≤ 38 ms**,
  0 errors).
- **Held-out evaluation:** with no language model at all, product answers were correct in 92.9% of
  cases and no reply contained a wrong price.
- **Tests:** the system ships with 813 automated tests, including every page at 8 screen sizes and
  a WCAG 2.2 AA accessibility audit, and is reviewed against OWASP ASVS 5.0 Level 1.
- **Accounts:** invitations by email, forgot password with an emailed one-time code, and password
  rules from NIST SP 800-63B-4; all 18 baseline release requirements are mapped in
  [docs/release_checklist.md](docs/release_checklist.md).
- **Deployment:** one command gives HTTPS, encrypted off-site backups, monitoring and self-rolling-back
  updates; continuous delivery goes to a staging copy (anonymised data) first, then to production
  after approval, and a later rollback keeps the data written since.
- **Operations:** an admin Overview, signed-in devices, errors from server and browsers tracked and
  grouped, response times and Core Web Vitals monitored with alerts and a Prometheus feed; the 17
  items of the product checklist are mapped in [docs/product_checklist.md](docs/product_checklist.md).

---

## 2. Problem statement and motivation

| Observation | Consequence for the business |
|---|---|
| Enquiries arrive on **four channels at once**: WhatsApp, Instagram DMs, comments under posts and ads, and Lead Ads forms | Messages are missed, or answered twice by different people |
| Customers write **in the evening and at night**, often in Hinglish or Tanglish | The shop answers the next morning, when the customer has already bought elsewhere |
| Most first questions are the same: *price, stock, delivery, "which one is better?"* | Salespeople spend their time copying prices instead of closing sales |
| Ad spend is measured by clicks, not by **which leads became sales** | Budget can't be steered toward what actually sells |
| A team shares one phone or one inbox | Nobody knows who owns a customer; work and credit are disputed |
| WhatsApp marketing is regulated: **opt-in, the 24-hour window, approved templates** | Breaking the rules gets the number restricted |

Response speed matters disproportionately. A widely cited audit of 2,241 US companies found:
- the average response to a web lead took **42 hours**;
- 23% of companies never responded at all.

In the same study, firms that tried to contact a lead within an hour were nearly **seven times** as
likely to qualify it as firms that tried even an hour later [1].

The question this project answers: *how can a small team give every enquiry an immediate,
accurate answer, and spend its own time only on the customers most likely to buy, without losing
control, breaking platform rules or compromising customers' data?*

---

## 3. Objectives and contributions

### Objectives

| # | Objective | How it is met |
|---|---|---|
| O1 | Answer every enquiry on every channel **within 60 seconds**, day and night | Webhook pipeline with a durable queue; median first reply 0.7 s (test mode) |
| O2 | **Never state a wrong price** or invent an offer | Placeholder-based grounding plus a reply validator (§5.3) |
| O3 | **Qualify and prioritise** leads in a way salespeople trust | Slot filling plus an explainable, configurable scoring rubric (§5.4) |
| O4 | Give a **team** clear ownership, fair credit and accountability | Lead assignment with capacity limits; a rule-based credit ledger; hash-chained audit log |
| O5 | Respect **platform rules and customer consent** | Consent state machine, the Send Gate (24-hour window, templates), erasure and retention |
| O6 | Be **operable by a non-technical business** | One-command install, self-checking go-live checklist, plain-language System page, PWA |

### Contributions

1. **A multi-agent architecture with a deterministic core.**
   - Routing, consent, the messaging rules and scoring are deterministic and testable.
   - The language model is used only where language is needed (answers, comment classification),
     behind one interface.
   - Every model failure falls back safely to a person.
2. **Grounded product answers.** The model writes `{{price:SKU}}` and `{{stock:SKU}}`
   placeholders, the system fills them from the catalog, and a validator rejects any number,
   discount or promise that is not backed by data.
3. **Explainable lead scoring.** Every point is shown to the salesperson ("budget covers the
   product +10"). Thresholds and weights are business settings, and a *"Is this lead really
   hot?"* feedback loop measures the label's precision.
4. **Exactly-once, channel-agnostic messaging.**
   - A transactional outbox with idempotent capture.
   - One `MessagingChannel` abstraction over WhatsApp, Instagram and Messenger.
   - A Send Gate that encodes Meta's 24-hour and template rules once for all channels.
5. **Team governance.**
   - Role-based access, checked on every route by an automated drill.
   - Per-salesperson data isolation enforced in the repository layer.
   - An append-only credit ledger.
   - A SHA-256 hash-chained audit log with weekly off-site fingerprints.
6. **Production readiness for small businesses.**
   - A one-command install with HTTPS.
   - AES-256-GCM encrypted off-site backups.
   - Updates that roll back code *and* database.
   - Health monitoring.
   - Web Push notifications implemented from the RFCs.
   - A go-live checklist that tests the real external connections.
7. **Standard account security for a small team.**
   - Invitations instead of shared passwords; forgot password by a one-time emailed code; change
     of email confirmed at both addresses (OWASP Forgot Password cheat sheet).
   - NIST SP 800-63B-4 password rules (15+ characters, breached-password blocklist, no
     composition rules) with SHA-256 pre-hashed bcrypt so long passphrases keep every character.
   - Rate limits on every route, and the same answer for known and unknown emails.

---

## 4. System architecture

### 4.1 Event flow

```mermaid
flowchart LR
    subgraph IN["Inbound: Meta webhooks"]
        WA["WhatsApp<br/>Cloud API"]
        IG["Instagram<br/>DMs and comments"]
        FB["Facebook comments<br/>and Messenger"]
        LA["Lead Ads forms and<br/>Click-to-WhatsApp ads"]
    end

    WA --> WH
    IG --> WH
    FB --> WH
    LA --> WH
    WH["Webhook receiver<br/>HMAC-SHA256 check,<br/>de-duplication"] --> Q[("inbound_events<br/>durable work queue")]
    Q --> WK["Worker<br/>per-customer ordering,<br/>N in parallel"]
    WK --> RT{"Deterministic<br/>router (no LLM)"}

    subgraph AG["Agents"]
        CAP["Capture"]
        CMT["Comment"]
        ENG["Engage"]
        CNS["Consent"]
        RSP["Responder<br/>hybrid RAG + LLM<br/>+ guardrails"]
        QLF["Qualify<br/>slots + explainable score"]
        NUR["Nurture<br/>scheduled follow-ups"]
    end

    RT --> CAP
    RT --> CMT
    RT --> ENG
    ENG --> CNS
    ENG --> RSP
    ENG --> QLF

    CMT --> SG
    CNS --> SG
    RSP --> SG
    NUR --> SG
    SG["Send Gate<br/>consent, 24-h window,<br/>templates, takeover"] --> OB[("Transactional<br/>outbox")]
    OB --> OUT["Outbound: Meta send APIs<br/>WhatsApp, Instagram, Messenger"]

    QLF --> AR["Alert router<br/>dashboard, email,<br/>Telegram, Web Push"]
    CAP --> DB[("SQLite, WAL<br/>leads, messages,<br/>ledger, audit chain")]
    DB --> API["FastAPI REST API<br/>permission on every route"]
    API --> UI["React PWA dashboard<br/>admins and salespeople"]
```

**One customer message, end to end:**
1. **Receive.** Meta signs the webhook. It is verified, de-duplicated by the platform's message
   ID, and stored before the request returns.
2. **Pick up.** The worker claims the event. Events from the *same* customer are processed in
   order; different customers run in parallel (`WORKER_CONCURRENCY`).
3. **Route and answer.** The router dispatches by event type. The Engage agent runs:
   - the consent rules (STOP, START, YES/NO to offers);
   - the human-takeover check;
   - the responder for product questions;
   - the Qualify agent, which updates the score.
4. **Decide whether to send.** The reply passes the Send Gate (opt-in, messaging window,
   templates, whether a person has taken over). It is written to the outbox **in the same database
   transaction** as the lead's other changes.
5. **Send.** The outbox sends it exactly once. Meta's delivery and read statuses update the
   message later.
6. **Alert.** If the lead turned hot, the alert router notifies its owner (or the admins) on their
   chosen channels.

### 4.2 Layered backend

```
HTTP routes, webhooks, worker, scripts       thin: parse → call a service → shape the response
        │
Services            app/services/*            the rules of one area; permission checks; audit
        │
Repositories        app/repositories/*        the only place queries are built; scoped to a
        │                                     business, and to a salesperson's own leads
Database            app/db/models.py          SQLAlchemy 2 models, 12 Alembic migrations

Domain (pure)       app/domain/*              roles, permissions, Principal, credit rules, policies
```

Key abstractions:
- **Messaging:** `MessagingChannel` (WhatsApp, Instagram, Messenger).
- **Models:** `LLMClient` (Ollama, test client) and `EmbeddingClient` (hashing, Ollama).
- **Business logic:** `CreditRule`, `SettingsSection[T]`, the analytics `Section`s.
- **Data access:** `BusinessScopedRepository[T]`.
- **Alerts:** `AlertSender` (email, Telegram, Web Push).
- **Operations:** `OffsiteTarget` (S3, folder) and `SystemHealth`.

Full description: [docs/architecture.md](docs/architecture.md).

---

## 5. Methodology: the agents and key techniques

### 5.1 The agents

| Agent | Input | Method | Output |
|---|---|---|---|
| **Capture** | Any inbound event | Normalises phone numbers to E.164; matches or creates the lead; records ad and campaign attribution (CTWA click ID, Meta lead ID) and form consent | One lead record per customer, with source |
| **Comment** | A comment on a post or ad | Classifies intent: purchase interest, product question, complaint, spam, or other. Uses the LLM with JSON output, and keyword rules as a fallback | A private reply, hidden spam, or a hand-off with an alert |
| **Engage** | A DM or WhatsApp message | An ordered chain of rules: opt-out → opt-in → takeover → asks for a person → product answer → next question | The decision for this message |
| **Responder** | A product question | Hybrid retrieval → the LLM writes a reply with placeholders → placeholders filled from the catalog → the reply is validated | A grounded answer, or a safe fallback |
| **Qualify** | Each customer message | Slot extraction (product, quantity, budget, timeline, city) → rubric score → the next unanswered question | Score 0-100, label, rationale |
| **Consent** | Opt-in and opt-out signals | A state machine over STOP/START, YES/NO and template buttons, with an event log | Consent state; follow-ups allowed or not |
| **Nurture** | Scheduled | Selects eligible quiet leads (opted in, not handled, not closed) and schedules approved templates in business hours | Follow-up messages |
| **Router** | Event type | A deterministic registry; no LLM | The handler to run |

### 5.2 Hybrid product retrieval

Each product's score combines a vector match and a keyword match, after structured filters:

`score = 0.65 · cosine(query, product) + 0.35 · keyword_overlap(query, product)`

- **Filters first:** budget filters ("under 5000") are applied before scoring.
- **Default embedding:** a deterministic 512-dimension hashing embedding. It runs anywhere and
  needs no model.
- **Optional embedding:** for Hindi and Tamil script, `bge-m3` through Ollama [6].
- **Choosing an embedding:** `scripts/eval_retrieval.py` compares the candidates on a labelled
  set.

The catalog lives in the main database. The same function signature moves to pgvector at larger
scale.

### 5.3 Grounded generation and guardrails

Retrieval-augmented generation [4] reduces hallucination but does not eliminate it, so prices are
never generated at all:
1. The model writes `{{price:SKU}}`, `{{stock:SKU}}` and `{{name:SKU}}`, and the system substitutes
   catalog values.
2. `validate_reply` rejects the reply if:
   - any money amount is not a real price of a product in context;
   - any other number is not in the product data or the customer's message;
   - it contains an offer, discount or delivery promise.
3. Structured outputs are validated against Pydantic schemas, with one retry. On failure (the
   model is down, the output is invalid, or a guardrail trips), the customer gets a holding reply
   and the lead is **handed to a person**.

The result: in the held-out evaluation, **0 replies with a wrong price** (§7.1).

### 5.4 Explainable lead scoring

Each fact the customer gives adds points; the total is capped at 100. The defaults are below, and
every value is a business setting:

| Fact | Points | | Fact | Points |
|---|---|---|---|---|
| Names a product | +20 | | Buying today or this week | +25 |
| Gives a budget | +10 | | Buying this month (later: +5) | +15 |
| Budget covers the product | +10 | | Gives a quantity (bulk, 3 or more: another +5) | +10 |
| Ready to buy (high intent) | +15 | | Gives a delivery city | +10 |
| Asks about price or availability | +8 | | Sent 2 or more messages | +5 |
| Negative sentiment | −10 | | | |

The thresholds are **Hot ≥ 70** and **Warm ≥ 40**. Every contribution is listed on the lead page,
so a salesperson sees *why* a lead is hot. The "Is this lead really hot?" buttons record agreement,
which is reported as the label's precision in Analytics (target 80%).

### 5.5 Reliability and consistency

| Technique | Where | Guarantees |
|---|---|---|
| Durable inbound queue | `inbound_events` | No webhook lost; retries with back-off; failures visible on the Activity page |
| Idempotent capture | Platform message ID | A retried event never stores or answers twice |
| Transactional outbox [5] | `app/messaging/outbox.py` | A message is sent **exactly once**, and only if the decision committed |
| Per-customer ordering keys | `worker/processor.py` | One customer's messages in order; many customers in parallel |
| Re-read after the model | Engage agent | A takeover that happens while the model is writing cancels the reply |
| Conditional updates | Lead owner and status | Concurrent edits answer 409 Conflict, never silently overwrite |
| Checkpointing | `app/db/checkpoint.py` | No write lock is held during model calls, so the dashboard stays responsive |

### 5.6 Team governance

- **Ownership.** Every lead has one owner. Admins assign leads within a capacity limit, and a
  "least loaded" strategy suggests who should get the next one. Salespeople also bring their own
  customers through a personal WhatsApp link and QR code.
- **Credits.** Credits are an **append-only ledger** produced by `CreditRule` classes, for example
  qualified own lead +10, fast reply +3, sale +20. Nobody can add points by hand.
- **Isolation.** `LeadRepository` filters by owner for salespeople, so a lead they may not see
  looks like one that doesn't exist. Two businesses on one installation see only their own data.
- **Audit.** Every sign-in, assignment, setting change and erasure is recorded:
  - in plain words ("Meena gave Kiran's lead to Ravi");
  - numbered and **SHA-256 hash-chained** [9];
  - verified daily, with a weekly fingerprint emailed to the admins and stored off-site.

---

## 6. Screenshots

All data below is **simulated**. It was produced by `python -m scripts.simulate demo` in test
mode, so the figures cover a single day.

### Leads and conversations

| Instagram comment → private reply → qualified sale | Alerts: new leads, hot leads, people who need a person |
|---|---|
| <img src="docs/screenshots/02_instagram_comment_lead.png" alt="An Instagram lead: comment, catalog answers, score 100 and marked Bought"> | <img src="docs/screenshots/03_alerts.png" alt="Alerts page"> |

### Analytics and team performance

| Analytics: funnel, sources, speed, costs, before vs now | Team performance and the credit rules |
|---|---|
| <img src="docs/screenshots/04_analytics.png" alt="Analytics page"> | <img src="docs/screenshots/05_performance.png" alt="Team performance ranking"> |

### Administration

| Product catalog (the assistant's only source of prices) | Team, roles and personal WhatsApp link codes |
|---|---|
| <img src="docs/screenshots/06_products.png" alt="Products page"> | <img src="docs/screenshots/07_team.png" alt="Team page"> |

| Settings: qualifying questions and scoring rubric | Go-live checklist, testing the real connections |
|---|---|
| <img src="docs/screenshots/08_settings_scoring.png" alt="Scoring settings"> | <img src="docs/screenshots/09_go_live_checklist.png" alt="Go-live checklist"> |

### Operations and accountability

| System health, in plain words | Audit log: hash chain verified ("Intact") |
|---|---|
| <img src="docs/screenshots/10_system_health.png" alt="System page"> | <img src="docs/screenshots/11_audit_log.png" alt="Audit log page"> |

| Activity: every webhook and what the system did with it |
|---|
| <img src="docs/screenshots/12_activity.png" alt="Activity page"> |

### Running it day to day (Week 14)

| Overview: what needs an admin now | Errors from server, worker and browsers, grouped |
|---|---|
| <img src="docs/screenshots/14_overview.png" alt="Overview page"> | <img src="docs/screenshots/15_errors.png" alt="Errors page"> |

| Performance: response times, slowest routes, page loads | Your signed-in devices, your data, deleting your account |
|---|---|
| <img src="docs/screenshots/16_performance_monitoring.png" alt="Performance monitoring page"> | <img src="docs/screenshots/17_devices.png" alt="Signed-in devices on the You page"> |

### On the phone (installable PWA with push notifications)

<img src="docs/screenshots/13_phone.png" alt="The dashboard on a phone: leads list, a conversation, analytics" width="100%">

---

## 7. Evaluation and results

All figures come from the sandbox in **test mode**: catalog answers and keyword rules, with no
language model. With a real model, reply time is dominated by the model's speed (§7.3). Detailed
logs are in [docs/RUNLOG.md](docs/RUNLOG.md).

### 7.1 Agent quality (Week 5, held-out set)

| Metric | Result | Notes |
|---|---|---|
| Comment action accuracy (reply, complaint, hide, ignore) | **75%** | Keyword rules only |
| Product answers correct | **92.9%** | |
| Replies with a wrong price | **0** | Guaranteed by construction (§5.3) |
| False opt-outs | **0** | |
| Opt-outs recognised | 1 of 3 | Rules miss indirect phrasings; the LLM path covers these |

The held-out cases (24) were written *after* the rules were tuned on a development set of 82 cases
(English, Hinglish, Tanglish, Hindi and Tamil script), and run once. The definitive test is the
business's own 50-100 real messages with the chosen model (`python -m scripts.evaluate`).

### 7.2 Performance

| Measurement | Result |
|---|---|
| First reply after a customer writes (demo, 8 leads) | median **0.7 s**, p95 **1.1 s** (target < 60 s) |
| Dashboard with 10 salespeople working concurrently | p95 **≤ 38 ms**, **0 errors** |
| Server memory, without the model | about 100 MB |
| Container start to healthy | about 9 s |
| Dashboard JavaScript | 511 kB (151 kB gzipped), plus the password-strength word lists (250 kB gzipped) loaded only on password pages |

### 7.3 Throughput with a slow model (load test, Week 11)

The test used a burst of 10 customers writing at once, with a model taking 20 s per reply:

| `WORKER_CONCURRENCY` | Slowest customer waited |
|---|---|
| 1 | 181 s |
| 4 | 61 s |

The load test also found a batching defect: replies were held back until the whole batch finished.
It was fixed, so each reply now goes out as soon as it is ready (D-065).

### 7.4 Cost model

The system estimates WhatsApp charges per message category:
- Instagram and Messenger: free;
- replies inside Meta's 72-hour free ad window: free;
- marketing templates: ≈ ₹0.86;
- service replies outside the free window: ≈ ₹0.12.

It reports the estimate per lead, per qualified lead and per sale. In the demo, 16 messages cost
**₹1.97**, and ₹0.60 was saved by the free ad window.

### 7.5 Software quality

| Check | Result |
|---|---|
| Backend tests (pytest): Linux on Python 3.11, 3.13 and 3.14; Windows on 3.13, 3.14 and 3.15 | **683 passed** |
| Dashboard unit tests (Vitest) | **102 passed** |
| End-to-end browser tests (Playwright, through the production container) | **28 passed**, including every page at 8 screen sizes (320-1920 px) and axe-core WCAG 2.2 AA with 0 violations |
| Deliberate rule-breaking (mutations) to prove the tests catch it | every one caught (20 in Week 9, 17 in Week 10, 16 in Week 12, 12 in Week 13) |
| Permission drill: every route × signed-out, salesperson and admin, and cross-business | no route open by accident |
| CI on every push (11 jobs) | tests, lint, `pip-audit`, `npm audit`, Trivy image scan, a production deploy with a forced failed update that must roll back, a deployment over SSH exactly as CD does it with a smoke test, a manual rollback that steps the schema back and keeps the data, the anonymised staging copy, dependency review on pull requests, and `Setup_Command.md` run on a real Windows machine (Windows PowerShell 5.1) |
| Between pushes | a weekly vulnerability scan and Dependabot pull requests |

---

## 8. Security, privacy and compliance

The system was reviewed against **OWASP ASVS 5.0 Level 1** [7], plus the Level 2 items relevant to
personal data. The review, with tests for each line and the known gaps, is in
[docs/security_review.md](docs/security_review.md).

| Area | Controls |
|---|---|
| **Authentication** | NIST SP 800-63B-4 passwords [11]: 15-128 characters, ~47,000 common or breached passwords refused, no composition rules; bcrypt over SHA-256; account lockout (5 failures → 15 minutes); invitations by email; forgot password by a 6-digit emailed code (15 minutes, 5 tries, same answer for unknown emails) [12]; change of email confirmed at both addresses |
| **Sessions** | JWT HS256 with a 12-hour expiry; every sign-in a listed device (`jti` = session, browser, address, last use); sign out one device, all others or everywhere; admins can end anyone's |
| **Authorisation** | Deny by default: every route declares a permission, and an automated drill calls every route as every role. Data is isolated per business and per salesperson in the repository layer |
| **Web** | Strict Content-Security-Policy (no `unsafe-inline`), HSTS, no-store API caching, streamed request-size limit (413), rate limits on every route (429), unexpected errors answered with a trace ID only |
| **Integrations** | HMAC-SHA256 webhook signatures with constant-time comparison. Outbound calls only to configured hosts; push subscriptions are allowlisted to the browsers' push services (SSRF protection) |
| **Cryptography** | AES-256-GCM (chunked, truncation-proof) for off-site backups; Web Push per RFC 8291 and 8292 [2, 3], verified against the RFC test vector |
| **Supply chain** | Locked dependencies; `pip-audit`, `npm audit` and a Trivy image scan on every push; runs as a non-root container user |
| **Privacy** | A public privacy notice generated from the settings; a customer's copy of their data; everyone's own data as a download and account deletion (anonymised); the whole business as a ZIP; staging only from anonymised copies; personal data masked in logs; erasure on request; automatic erasure after a chosen period of inactivity; raw webhooks deleted after 90 days; a breach plan |
| **Meta policy** | Explicit WhatsApp opt-in, STOP honoured at once, the 24-hour customer-service window, templates only when approved |

These features support privacy-law obligations such as India's Digital Personal Data Protection
Act, 2023 and the DPDP Rules, 2025 [13]. The business remains responsible for its own legal review (retention period, the notice's wording).

---

## 9. Getting started

**Testing on a new computer?** Follow **[Setup_Command.md](Setup_Command.md)**: every command from
unzipping to a fully tested installation, on Windows, macOS, Linux or Docker. It runs in test mode,
so it needs no Meta account and no AI model.

The short version, for Windows PowerShell with Python 3.11-3.15 and Node.js 22.12+. On macOS or
Linux the differences are listed in that guide.

```powershell
cd backend
py -3.13 -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.lock    # the exact tested versions, every platform
Copy-Item .env.example .env          # then set JWT_SECRET (see Setup_Command.md, step 3)
python -m alembic upgrade head
python -m scripts.create_user --email owner@store.test --name Owner --business-name "Demo Store" --password sandbox-pass-123
python -m scripts.load_catalog
cd ..\frontend; npm ci; npm run build; cd ..\backend
python -m uvicorn app.main:app       # http://127.0.0.1:8000
```

In a second terminal (`backend` folder, with the environment activated), run
`python -m scripts.simulate demo` to fill the dashboard with demo customers.

**With Docker:** `docker compose up -d --build` (see [docs/docker.md](docs/docker.md)).

### Useful commands (`backend` folder)

| Command | Purpose |
|---|---|
| `python -m scripts.simulate --list` | Send test webhooks signed like Meta's; `demo` fills the dashboard |
| `python -m scripts.evaluate` | Evaluate the agents against the quality targets ([data/eval](backend/data/eval/README.md)) |
| `python -m scripts.eval_retrieval` | Compare embedding models for product search |
| `python -m scripts.nurture` | Who gets a follow-up next, and why the others don't |
| `python -m scripts.load_catalog` | Import or update the product catalog |
| `python -m scripts.golive` | The go-live checklist from the command line |
| `python -m scripts.backup` | Back up now; `list`; `restore`; `offsite`; `offsite-fetch` |
| `python -m scripts.loadtest` | The load test (salespeople and bursts of customers) |
| `python -m scripts.create_user` | First run: the business and its admin. Later: add a person (normally on the Team page) |

In Docker, put `docker compose exec app` in front of each command.

---

## 10. Deployment and operations

| | Cloud server (recommended) | Office PC |
|---|---|---|
| Install | `sudo bash deploy/install.sh`: Docker, firewall, automatic security updates, secrets, first admin | `docker compose up -d` |
| HTTPS | Caddy 2 with an automatic Let's Encrypt certificate (TLS 1.2+, HTTP/3) | ngrok static domain |
| Updates | `python3 deploy/update.py`: backs up, builds, swaps, health-checks, and **rolls back code and database** on failure; `--rollback` later steps the schema back and keeps the data | Same |
| Delivery | GitHub Actions CD: main → staging automatically, production by hand after approval; each smoke-tested (`deploy/smoke.py`) and rolled back if it fails | - |
| Staging | `STAGING=1 deploy/install.sh`; filled from an anonymised production backup (`scripts.staging_refresh`); banner, no search indexing, never messages anyone | - |
| Backups | Daily local backups, plus encrypted off-site copies to S3, Backblaze B2, Cloudflare R2 or Wasabi, or a synced folder | Same |
| Monitoring | `/api/health` (503 when down, with the running commit), a heartbeat to an uptime service, alerts to admins on new kinds of error, slow answers, waiting messages, failed backups or audit-chain changes; **Settings → Errors** and **→ Performance**; `/metrics` for Prometheus | Same |
| Readiness | **Settings → Go-live checklist** tests the https address, Meta (number, templates, webhook subscriptions), model latency, alerts, backups and business setup | Same |

Guides: [docs/deployment.md](docs/deployment.md) for the server, and
[docs/go_live.md](docs/go_live.md) for the business's own steps (Meta approvals, model choice,
pilot).

---

## 11. Technology stack

| Layer | Technology |
|---|---|
| API and worker | Python 3.11-3.15, **FastAPI**, Pydantic 2, Uvicorn |
| Data | **SQLAlchemy 2.1**, Alembic (12 migrations), SQLite in WAL mode; designed for a later move to PostgreSQL with pgvector |
| AI | Provider-agnostic `LLMClient`; **Ollama** (default `llama3.1:8b` [8]), with a deterministic test client; hashing or `bge-m3` embeddings |
| Messaging | Meta Graph API v25.0: WhatsApp Cloud API, Instagram Messaging, Messenger Platform, Lead Ads, Conversions API (lead stages back to Meta) |
| Alerts | Dashboard, SMTP email, Telegram bot, **Web Push** (VAPID) |
| Dashboard | **React 19**, TypeScript 5.9, Vite 8, Tailwind CSS 4, TanStack Query 5, React Router 7; installable PWA |
| Testing | pytest, Vitest and Testing Library, **Playwright** |
| Delivery | Docker (multi-stage, non-root), Caddy 2, GitHub Actions, pip-audit, npm audit, Trivy |
| Integrations | Google Sheets or CSV lead mirror, S3-compatible storage (boto3), QR codes (segno) |

---

## 12. Repository structure

```
.
├── backend/
│   ├── app/
│   │   ├── agents/          capture, comments, engage, responder, consent, guardrails
│   │   ├── qualify/         slot extraction and the scoring rubric
│   │   ├── nurture/         scheduled follow-ups
│   │   ├── rag/             embeddings, index, hybrid retrieval
│   │   ├── llm/             LLMClient interface; Ollama and test clients
│   │   ├── messaging/       MessagingChannel classes, Send Gate, transactional outbox
│   │   ├── webhooks/        Meta webhook parsing and signature verification
│   │   ├── router/          deterministic event dispatcher
│   │   ├── worker/          the event processor, heartbeat, periodic jobs
│   │   ├── domain/          roles, permissions, Principal, credit rules, policies (pure)
│   │   ├── repositories/    business- and owner-scoped data access
│   │   ├── services/        auth, team, assignment, credits, settings, alerts, audit chain
│   │   ├── analytics/       report sections (funnel, speed, costs, before and now)
│   │   ├── alerts/          email, Telegram, Web Push (RFC 8291/8292)
│   │   ├── ops/             health, config checks, off-site backups, retention, go-live check
│   │   ├── api/  auth/      REST routes (thin), JWT, passwords, lockout
│   │   └── db/              SQLAlchemy models
│   ├── alembic/             14 migrations
│   ├── scripts/             simulate, evaluate, load test, backup, go-live, create_user ...
│   ├── data/                sample catalog, evaluation sets
│   └── tests/               683 tests
├── frontend/                React dashboard (src/), Vitest unit tests, Playwright e2e/
├── deploy/                  Caddyfile, production compose, install.sh, update.py, cd_deploy.sh, smoke.py
├── docs/                    proposal, spec, architecture, decisions, run log, guides, screenshots
├── Dockerfile, docker-compose*.yml
├── Setup_Command.md         install and test from the zip, beginning to end
└── .github/                 workflows: ci.yml, cd.yml, security.yml (weekly); dependabot.yml
```

In size: about 22,600 lines of application Python, 10,400 lines of backend tests, and 11,600 lines
of TypeScript.

---

## 13. Development process

The system was built in **14 weekly increments** across three phases. Each week was built on its
own branch and merged by pull request only when the full test suite of all previous weeks passed
in CI.

| Phase | Week | Delivered |
|---|---|---|
| **1. Prototype** | 1 | Foundations: webhooks, signature checks, event queue, data model, simulator |
| | 2 | RAG product answers, the Send Gate, instant replies |
| | 3 | Comments and DMs, qualification and scoring, alerts, Sheets mirror |
| | 4 | The dashboard |
| | 5 | Follow-ups, consent, erasure, analytics, the evaluation harness |
| | 6 | Docker, lifecycle tests, failure drills, feedback to Meta, stakeholder demo |
| **2. Sales team** | 7 | Team accounts and roles, audit log, layered architecture |
| | 8 | Lead ownership and assignment, own WhatsApp links, credits, performance |
| | 9 | Admin panel: settings, templates, prices, alert routing, sign-in lockout |
| | 10 | Audit log page, tamper-evident chain, multi-user concurrency drills |
| **3. Production** | 11 | Deployment with HTTPS, hardening, encrypted off-site backups, monitoring, retention, load test |
| | 12 | Phone app with push notifications, go-live checklist, before-and-now comparison, user guides |
| | 13 | Baseline release requirements: accounts by email, NIST passwords, rate limits, error handling, privacy notice, screen-size and accessibility tests |
| | 14 | Reliable and manageable: signed-in devices, profiles, your data and account deletion, admin Overview, error tracking, performance monitoring, staging, CD, rollback that keeps data, scheduled scans |

The engineering record:
- **[docs/DECISIONS.md](docs/DECISIONS.md):** 84 recorded design decisions, each with its
  rationale and the documents it changed.
- **[docs/RUNLOG.md](docs/RUNLOG.md):** what was built each week, how to run it, test results and
  problems found.
- **Specification and proposal:** revised alongside the code (spec Rev 16, proposal Rev 15).

To continue the project in a new Claude conversation, point it at this repository and ask it to
read `docs/RUNLOG.md` and `docs/DECISIONS.md` first.

---

## 14. Limitations and future work

| Limitation | Planned direction |
|---|---|
| Measured in test mode; real-model quality depends on the chosen model and hardware | Evaluate 2-3 Ollama models on 50-100 of the business's real messages (`scripts.evaluate`) |
| Hindi and Tamil script go to a person with the default embedding | `bge-m3` multilingual embeddings via Ollama |
| Voice notes and images are not understood | Speech-to-text and vision models behind the same `LLMClient` interface |
| One business per installation; SQLite allows one writer | PostgreSQL with pgvector; multi-tenant deployment with a secrets manager |
| No MFA for admins; no idle session timeout | TOTP for admins (ASVS Level 2), which also allows NIST's 8-character minimum for them |
| Not yet tried with a real team or externally penetration-tested | A 2-week pilot ([docs/go_live.md](docs/go_live.md)); an external test before payments |

Details: [docs/limitations_and_next_phase.md](docs/limitations_and_next_phase.md).

---

## 15. Documentation

| Document | Contents |
|---|---|
| [Setup_Command.md](Setup_Command.md) | Install and test on a new computer from the zip, every command from beginning to end |
| [docs/project_proposal_ai_lead_gen_agent.txt](docs/project_proposal_ai_lead_gen_agent.txt) | Business proposal: goals, scope, architecture, costs, phases |
| [docs/technical_implementation_spec.txt](docs/technical_implementation_spec.txt) | Technical specification: API contract, data schema, build plan |
| [docs/architecture.md](docs/architecture.md) | Backend design: domain, repositories, services, permissions, concurrency |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Every deviation from the proposal or spec, and why |
| [docs/RUNLOG.md](docs/RUNLOG.md) | Week-by-week build log with run instructions and test results |
| [docs/security_review.md](docs/security_review.md) | OWASP ASVS 5.0 review: controls, tests, known gaps, breach plan |
| [docs/release_checklist.md](docs/release_checklist.md) | The 18 baseline release requirements: status, evidence, what is open |
| [docs/product_checklist.md](docs/product_checklist.md) | The 17 product items (profiles, sessions, error tracking, monitoring, CI/CD, staging ...): status, evidence |
| [docs/deployment.md](docs/deployment.md) | Server with HTTPS, off-site backups, monitoring, updates with rollback |
| [docs/go_live.md](docs/go_live.md) | Going live: the business's own steps, in order |
| [docs/meta_setup.md](docs/meta_setup.md) | Meta and WhatsApp setup, webhooks, templates, opt-in |
| [docs/docker.md](docs/docker.md) | Running in Docker; Ollama; ngrok; troubleshooting |
| [docs/guide_salesperson.md](docs/guide_salesperson.md), [docs/guide_admin.md](docs/guide_admin.md) | Daily use for salespeople and admins |
| [docs/credit_policy.md](docs/credit_policy.md) | Lead ownership and credit rules, with the research behind them |
| [docs/demo_script.md](docs/demo_script.md) | Stakeholder demo: rehearsal and live version |
| [docs/limitations_and_next_phase.md](docs/limitations_and_next_phase.md) | Limitations, measured figures, costs, next phase |

---

## 16. References

1. J. B. Oldroyd, K. McElheran, D. Elkington. "The Short Life of Online Sales Leads." *Harvard
   Business Review*, March 2011.
2. M. Thomson. "Message Encryption for Web Push." RFC 8291, IETF, 2017.
3. M. Thomson, P. Beverloo. "Voluntary Application Server Identification (VAPID) for Web Push."
   RFC 8292, IETF, 2017.
4. P. Lewis et al. "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks." *NeurIPS*,
   2020.
5. C. Richardson. "Pattern: Transactional outbox." *Microservices Patterns*, Manning, 2018.
6. J. Chen et al. "BGE M3-Embedding: Multi-Lingual, Multi-Functionality, Multi-Granularity Text
   Embeddings Through Self-Knowledge Distillation." arXiv:2402.03216, 2024.
7. OWASP Foundation. *Application Security Verification Standard (ASVS) 5.0*, 2025.
8. A. Grattafiori et al. (Llama Team, Meta AI). "The Llama 3 Herd of Models." arXiv:2407.21783,
   2024.
9. S. A. Crosby, D. S. Wallach. "Efficient Data Structures for Tamper-Evident Logging." *USENIX
   Security Symposium*, 2009.
10. Meta. *WhatsApp Cloud API*, *Messenger Platform*, *Instagram Messaging* and *Lead Ads*
    developer documentation. https://developers.facebook.com/docs/
11. NIST. *Digital Identity Guidelines: Authentication and Authenticator Management.* SP 800-63B-4,
    2025.
12. OWASP Foundation. *Forgot Password Cheat Sheet* and *Authentication Cheat Sheet*, OWASP Cheat
    Sheet Series.
13. Government of India. *Digital Personal Data Protection Act, 2023* and *Digital Personal Data
    Protection Rules, 2025*.
