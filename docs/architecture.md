# Architecture: how the backend code is organised (Phase 2, from Week 7; Week 8 leads; Week 9 settings and channels)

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

**API** (`app/api/`, `app/auth/`): routes stay thin. Every `/api` route declares a permission:

```python
@router.post("/products", dependencies=[allow(Permission.CATALOG_MANAGE)])
def create_product(body: ProductIn, me: CurrentPrincipal, db: Db) -> ProductOut: ...
```

`tests/test_team.py::test_every_dashboard_route_checks_a_permission` gives the salesperson
role no permissions at all and calls every operation in the API schema. Anything that does
not answer 403 fails the test, so a new route cannot be left open by accident.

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

## What moves when

| Week | Moved to the layered design |
|---|---|
| 7 | Accounts, sign-in, team, audit, permissions on every route |
| 8 (done) | Lead access through `LeadRepository`; ownership (`AssignmentService`), credits (`CreditRule` classes, `CreditService`), performance and alerts as services; lead activity takes the `Principal`. `app/leads/service.py` keeps the lead's own actions (status, notes, replies) and calls these services |
| 9 (done) | Messaging channels behind `MessagingChannel`; business settings as typed `SettingsSection`s with one API; alert routing and sign-in lockout as services |
| 10 | Analytics as query classes; review of what is still function-style |

Older modules keep working while this happens; they move when a week's feature touches them.
