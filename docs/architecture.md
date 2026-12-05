# Architecture: how the backend code is organised (Phase 2, Weeks 7-10)

Weeks 1-6 grew one module per feature (`app/leads/service.py`, `app/nurture/agent.py`, ...),
mostly as functions. Phase 2 moves the backend, week by week, to a layered design with
classes. Each layer has one job and may only call the layers below it. Behaviour does not
change while code moves: the full test suite must pass after every step (decision D-043).

```
  HTTP (FastAPI routes)     app/api/*, app/auth/routes.py       thin: parse, call a service, shape the response
  webhooks / worker / scripts                                    call services too, as Principal.system(...)
          │
          ▼
  Services                  app/services/*                      the rules of one area; check permissions; audit
          │
          ▼
  Repositories              app/repositories/*                  the only place that builds queries for a table
          │
          ▼
  Database tables           app/db/models.py                    SQLAlchemy models; Alembic migrations

  Domain (used by all)      app/domain/*                        pure rules: roles, permissions, Principal, errors
```

## The layers

**Domain** (`app/domain/`): no database, no HTTP, no I/O. Everything here can be tested on its own.

| Class | What it is |
|---|---|
| `Permission` (enum) | Everything a person may be allowed to do: `leads.view`, `catalog.manage`, `team.manage`, ... |
| `ROLE_PERMISSIONS` | The permissions of each `Role` (Admin: all; Salesperson: leads, reading products and settings, alerts). Changing what a role may do is a change here only. |
| `Principal` | Who is acting: user, business, role, permissions. Frozen, so a service cannot widen what the caller may do. `Principal.system(business_id)` is the worker, webhooks and scripts. |
| `DomainError` and subclasses | `NotFound` (404), `PermissionDenied` (403), `Conflict` (409), `RuleViolation` (422), `AuthenticationFailed` (401). Services raise these; `app/api/errors.py` turns them into HTTP responses in one place. |
| `AuditAction` (enum) | Every action the audit log records. |
| `CreditRule` (abstract) and `OwnLeadQualifiedRule`, `FastFirstReplyRule`, `SaleRule` (Week 8) | Each credit rule is a class with one method, `awards(event)`, which returns nothing for events it does not handle. `CreditPolicy` holds the rules and turns an event (`LeadQualified`, `OwnerFirstReply`, `LeadWon`) into `Award`s. Adding a rule is a new class; nothing else changes. Points and wording are in `POINTS` and `RULE_BOOK` (docs/credit_policy.md). |
| `AssignmentConfig`, `CapacityRule`, `SuggestionStrategy` / `LeastLoaded` (Week 8) | Settings for giving out leads (limit, working hours); the capacity check; the "suggested" salesperson as a swappable strategy. `working_clock_start` moves a night-time assignment to the next working hour. |
| `referral` functions (Week 8) | Own-link codes: make one, find it in a message, remove it, build the `wa.me` link. |
| `BusinessProfile`, `MessagingSettings`, `RateCard`, `TemplateList`, `AlertRouting` (Week 9) | What a valid business setting is, with defaults taken from `.env` (`from_env`). |
| `LockoutPolicy` (Week 9) | When failed sign-ins lock an email or an address, and for how long. |
| `audit.describe`, `CATEGORIES`, `LABELS` (Week 10) | Each audit entry in plain words ("Meena gave Kiran's lead to Ravi"), and the groups the Audit log page filters by. |

**Repositories** (`app/repositories/`): data access, one class per table.

| Class | What it is |
|---|---|
| `Repository[T]` | Generic base: `get`, `get_or_raise`, `find`, `first`, `count`, `add`. |
| `BusinessScopedRepository[T]` | Fixed to one business when made. Every query gets the business filter, `get` returns nothing for another business's row (it looks missing, not forbidden), and `add` refuses a row of another business. A service cannot leak data by forgetting a `where`. |
| `UserRepository`, `AuditRepository`, `BusinessRepository` | Their tables' finders (e.g. `active_admin_count`, `latest` with filters). `AuditRepository` has no update or delete: the log is append-only. |
| `LeadRepository` (Week 8) | Built from the `Principal`, not just the business: for someone without `leads.view_all` (a salesperson) every query and `get` also filters to the leads they own. A lead they may not see looks like one that does not exist. Every lead route uses it. |
| `CreditRepository` (Week 8) | Reads the credit ledger: `exists` (idempotency), `for_lead`, `statement`, `totals`. Like the audit log, it has no update or delete. |

**Services** (`app/services/`): one class per area. Each one:
- takes the `Principal` in its constructor;
- checks permissions itself (defence in depth: the route checks too);
- uses repositories, never raw queries;
- records audit entries;
- raises `DomainError`s, never `HTTPException`. The worker and the scripts call the same services.

| Class | What it does |
|---|---|
| `AuthService` | Sign in (with audit of failures), tokens with a version (revocation), own password change. |
| `TeamService` | Add people with a temporary password, change name/role, deactivate/reactivate, reset passwords. The rules: last active admin, never yourself, unique emails. |
| `BusinessService` | Set up a business with its first admin (first start, scripts, tests). |
| `AuditService` | Record and read the audit log. |
| `AssignmentService` (Week 8) | Who can receive leads and how many open leads they have, the suggestion, and `assign` (admins only, capacity checked). `apply_assignment` is the only code that changes a lead's owner: history row, activity, audit, alert. `release_open_leads` returns a leaver's leads to the queue. |
| `CreditService` (Week 8) | Turns lead events into ledger entries through `CreditPolicy`, in the same transaction as the event, with a unique key per award so nothing is credited twice. Reverses sale credit by rule. There is no method to add points by hand. |
| `PerformanceService` (Week 8) | One salesperson's numbers (credits, rank, sales, win rate, reply speed, leads received) and the team view (ranking, the unassigned queue). Read-only. |
| `NotificationService` (Week 8) | Which alerts a person sees (a salesperson: only their leads') and which they have read, per person. Week 9: who each alert went to. |
| `SettingsSection[T]` / `SettingsRegistry` (Week 9) | Every business setting: load (always valid), save (permission, validation, the section's own `check()`, `after_save()`, audit of changed fields). Subclasses add rules (`ContentLinksSection`, `NurtureSection`) or store elsewhere (`BusinessProfileSection` on the `businesses` row). The API builds GET/PUT for each registered section. |
| `AlertRouter` / `AlertPreferenceService` (Week 9) | Who gets each alert by email / Telegram (owner, admins, shop address, each person's choices, no duplicates); a person's own alert settings and test button. |
| `SignInGuard` (Week 9) | Applies `LockoutPolicy` to the sign-in attempts; used by `AuthService` and `TeamService` (unlock, reset). |
| `AuditChain` (Week 10) | Numbers and hashes new audit entries in order (`seal`, run by the worker) and checks the whole chain (`verify`): a missing, changed or relinked entry is reported by number (D-054). |

**API** (`app/api/`, `app/auth/`): routes stay thin. Every `/api` route declares a permission:

```python
@router.post("/products", dependencies=[allow(Permission.CATALOG_MANAGE)])
def create_product(body: ProductIn, me: CurrentPrincipal, db: Db) -> ProductOut: ...
```

`tests/test_team.py::test_every_dashboard_route_checks_a_permission` gives the salesperson
role no permissions at all and calls every operation in the API schema. Anything that does
not answer 403 fails the test, so a new route cannot be left open by accident.

Week 10 adds `tests/test_drills_team.py` (D-057): every route as signed-out (401), as a real
salesperson (403 except an explicit list) and as an admin (no 401/403/500), and a second business
that must see 404 for everything of the first one.

## The four OOP ideas, where to see them

| Idea | Where |
|---|---|
| **Abstraction**: callers use an interface, not the details | Services hide how data is stored; `Repository[T]` hides query building; the LLM (`app/llm/base.py`) and senders (`app/integrations/`) are already behind interfaces, and Week 9 puts every messaging channel behind one `Channel` interface. |
| **Encapsulation**: data changed only through methods that keep it valid | The team rules live only in `TeamService`; the business filter only in `BusinessScopedRepository`; `Principal` is immutable; the audit log has no update or delete. |
| **Inheritance**: shared behaviour written once | `UserRepository → BusinessScopedRepository → Repository`; the `DomainError` hierarchy, each with its HTTP status. |
| **Polymorphism**: one call, behaviour by type | `WhatsAppSender` is implemented by `CloudAPIWhatsAppSender` (live) and `FakeWhatsAppSender` (tests, demo); `LLMClient` by the Ollama and test clients; `EmbeddingClient` by hashing and Ollama embeddings - the calling code is the same. The error handler uses `exc.status_code` of whichever `DomainError` was raised. Week 8: every credit rule implements `CreditRule`, and the policy calls them the same way; the suggestion behind `SuggestionStrategy`. Week 9: the Send Gate and outbox call `plan()`/`deliver()` on whichever `MessagingChannel` the message uses; every settings section is saved by the same `SettingsSection.save()`. |

## Messaging channels (Week 9)

`app/messaging/channels.py`: `MessagingChannel` (abstract) with `plan()`, `deliver()`,
`reply_option()`, `link_recipient()`. `WhatsAppChannel`; `MetaDirectChannel` shared by
`InstagramChannel` and `MessengerChannel`. `CHANNELS` registers them. The Send Gate applies the
rules every channel shares and calls `channel.plan()`; the outbox calls `channel.deliver()`; the lead
page lists `channel.reply_option()` for each channel the customer can be reached on. A new channel is
one subclass and one registry entry.

## Analytics (Week 10)

`app/analytics/queries.py`: `Period` (the last N days in the business time zone) and `LeadsInPeriod`
(the period's leads and messages, loaded once and shared). Each part of the Analytics page is a
`Section` subclass with one `run()`: `LeadVolume`, `DailyLeads`, `Funnel`, `FirstResponse`, `Handoffs`,
`FollowUps`, `HotLabelFeedback`, `MessagingCosts`. `SummaryReport` and `CostReport` put the sections
together; `app/analytics/service.py` keeps the two functions the API calls. A new number on the page is
a new `Section` (D-056).

## Transactions and concurrency (Week 10)

SQLite allows one writer at a time. The rules that keep the dashboard responsive and correct when
people and the worker act at once (D-055):

- **No write lock during slow work.** The worker saves an incoming message, then calls
  `checkpoint(session)` (`app/db/checkpoint.py`) before the model call, so no lock is held while the
  model thinks. Checkpoints only commit inside the worker (`checkpoints_allowed()`); elsewhere they do
  nothing, so a request stays one transaction.
- **Idempotent capture.** A retried event finds its message by the platform's message ID and goes on
  from there; nothing is stored or sent twice.
- **Read again after waiting.** After the model answers, the lead is read again; if a person took over
  meanwhile, nothing is sent. The outbox drops automatic messages decided before a takeover.
- **Conditional updates.** A lead's owner and status change only if they are still what the person
  saw (`UPDATE ... WHERE owner = :seen`); otherwise 409 Conflict. A salesperson's limit is counted
  again inside the transaction that gives them the lead.
- **Busy is not an error.** "database is locked" after the 5 s wait becomes 503 with `Retry-After`.

## Running in production (Week 11)

`app/ops/` holds what keeps the installation healthy; the worker drives it.

| Piece | What it does |
|---|---|
| `SecurityMiddleware` (`app/security.py`) | Security headers and caching on every answer; refuses bodies over `MAX_REQUEST_MB` as they stream in (D-058). |
| `config_check.findings()` | Unsafe settings (refuse to start in production) and not-yet-ready ones (System page) (D-058). |
| `SystemHealth` (`ops/health.py`) | One `Check` per part (database, worker, waiting work, failures, backups, disk, errors, uptime); `/api/health` and Settings -> System (D-059). |
| `RecentErrors` (`ops/errors.py`) | A logging handler keeping the newest errors in memory, masked. |
| `system_alert()` (`ops/alerts.py`) | Alerts to every admin about the installation, throttled per topic. |
| `OffsiteTarget` -> `FolderTarget`, `S3Target` (`ops/offsite.py`) | Where encrypted copies go; `run()` copies the newest backup and its audit fingerprint (D-060). |
| `ops/crypto.py` | AES-256-GCM in chunks (STREAM) for off-site copies. |
| `RetentionPolicy` + `retention.run()` | The Customer data settings section and the daily erasure pass (D-061). |
| `OpsJobs` (`ops/jobs.py`) | The periodic jobs (off-site, error alerts, uptime ping, retention, audit check, weekly fingerprint), each with its interval; called by the worker after every round. |
| `worker/heartbeat.py` | When the worker last made progress (each event, each round). |
| `deploy/` | Caddy + compose for a server, `install.sh`, `update.py` with rollback (D-062). |
| `GoLiveCheck` (`ops/golive.py`, Week 12) | The go-live checklist: one method per area (server, Meta, model, alerts, operations, business), each adding `Item`s; HTTP, certificate, SMTP and model are injectable for tests (D-067). |
| `PushAlertSender`, `PushDevices`, `alerts/webpush.py` (Week 12) | Push as a fourth alert channel next to email and Telegram; the devices per person; RFC 8291/8292 (D-066). |
| `BaselineComparison` (`analytics/queries.py`, Week 12) | A `Section` putting the "before" figures next to the period's (D-068). |

## Accounts by email (Week 13)

| Piece | What it does |
|---|---|
| `domain/email.py` | The one rule for email addresses (`validate_email`, `EmailAddress` for request models) and typo hints (D-070). |
| `auth/security.py` | The password rules (`password_problems`, NIST SP 800-63B-4) and `v2:` hashing with upgrade at sign-in (D-071). |
| `AccountService` (`services/accounts.py`) | Invitations, reset codes, change and confirmation of email; secrets stored as HMAC hashes in `user_tokens`; `RateLimiter` over `rate_limit_hits` (D-072). |
| `mail/templates.py` -> `Email`; `mail/outbox.py` | Account emails, queued in the request's transaction (`outbound_emails`) and sent by the worker over SMTP, or kept for the test mailbox (D-070). |
| `RateLimitMiddleware` (`ratelimit.py`) | A token bucket per session or address on every API route (D-073). |
| `privacy.py` | The privacy notice built from settings, and a customer's copy of their data (D-074). |

```
request ──> AccountService ──> user_tokens (hash)  ┐ one transaction
                         └───> outbound_emails     ┘
worker  ──> deliver_queued() ──> SMTP  (or "logged" for /mailbox)
```

## Operating it (Week 14)

| Piece | What it does |
|---|---|
| `SessionService` (`services/sessions.py`) | One row per signed-in device; the token's `jti` is the session; checked on every request, "last used" at most once a minute (D-078). |
| `ProfileService`, `erase_account`, `business_export` (`services/profile.py`) | Profile fields, your data as JSON, deleting an account (anonymised), the business as a ZIP (D-076, D-077). |
| `Tracker` + `TrackingHandler` (`ops/tracking.py`) | Errors from requests, logs and browsers, queued in memory, grouped by fingerprint into `error_groups` / `error_events` by the worker (D-079). |
| `Recorder`, `PerfMiddleware`, `timed` (`ops/perf.py`, `api/monitoring.py`) | Histograms per minute for requests, worker steps, model calls and page loads; `perf_buckets`, rolled up hourly; `/metrics` (D-080). |
| `/api/overview` (`api/overview.py`) | The admin's Overview in one request (D-081). |
| `deploy/update.py`, `deploy/cd_deploy.sh`, `deploy/smoke.py`, `scripts/schema.py`, `scripts/staging_refresh.py` | Deploy, check, roll back with the schema stepped back, and the anonymised staging copy (D-082, D-083). |

```
request ─> PerfMiddleware ─> route ─(500)─> TRACKER.capture_exception
                │                             │
                └─> RECORDER.observe          │   log.error(...) ─> TrackingHandler ─┘
worker (every 15 s): record_monitoring() ─> perf_buckets, error_groups/events ─> system_alert()
browser: window.onerror / ErrorBoundary ─> /api/client-errors;  PerformanceObserver ─> /api/client-metrics
```

## Still function-style, on purpose (review, Week 10)

| Module | Why it stays as functions |
|---|---|
| `app/agents/*` (capture, engage, comments, responder, consent, guardrails) | Pipelines: one incoming event in, one decision out, no state between calls. Their collaborators (channels, model client, settings, alert router) are already objects. |
| `app/handlers/*` and `app/router/dispatcher.py` | A registry from event type to handler function (`@register`): already the shape a strategy table would have, without the classes. |
| `app/qualify/*` | Pure scoring and slot extraction from text; tested as functions with tables of examples. |
| `app/nurture/agent.py` | A scheduled pipeline over due leads; the rules it applies are settings sections. |
| `app/rag/*` | Index and retrieve steps; the embedding model is behind `EmbeddingClient`. |
| `app/messaging/outbox.py` | One worker step: claim, send through the message's `MessagingChannel`, record. |
| `app/alerts/*`, `app/sheets/mirror.py`, `app/backup.py`, `app/meta_feedback.py` | Small jobs run by the worker or by hand, each with one entry point. |
| `app/leads/service.py` | The lead's own actions (status, notes, replies). They are thin and call the services that hold the rules (assignment, credit, notifications); a `LeadService` class would wrap them without adding a rule. |

Turning these into classes would add names, not structure. They move if a feature needs several
interchangeable versions of one of them (for example a second nurture strategy).

## What moves when

| Week | Moved to the layered design |
|---|---|
| 7 | Accounts, sign-in, team, audit, permissions on every route |
| 8 (done) | Lead access through `LeadRepository`; ownership (`AssignmentService`), credits (`CreditRule` classes, `CreditService`), performance and alerts as services; lead activity takes the `Principal`. `app/leads/service.py` keeps the lead's own actions (status, notes, replies) and calls these services |
| 9 (done) | Messaging channels behind `MessagingChannel`; business settings as typed `SettingsSection`s with one API; alert routing and sign-in lockout as services |
| 10 (done) | Analytics as query classes; audit chain as `AuditChain`; concurrency rules; review of what is still function-style (above) |
| 11 (done) | Operations as classes: `SystemHealth`, `OffsiteTarget`, `OpsJobs`, `RetentionPolicy` (above) |
| 12 (done) | `GoLiveCheck`, push as an `AlertSender` with `PushDevices`, `BaselineComparison` as an analytics `Section` |
| 13 (done) | `AccountService`, `RateLimiter`, `RateLimitMiddleware`, account emails as `Email` templates through a queue; email and password rules in one place each (above) |
| 14 (done) | `SessionService`, `ProfileService`, `Tracker`, `Recorder`; deployment as small scripts with one job each (above) |

Older modules keep working while this happens; they move when a week's feature touches them.
