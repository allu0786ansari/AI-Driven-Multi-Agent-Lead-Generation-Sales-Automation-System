# Security review (Week 11, updated Weeks 13 and 14)

A review of the lead desk against **OWASP ASVS 5.0, Level 1** (the baseline for any web
application), plus the parts of Level 2 that matter for a system holding customers' phone numbers
and conversations. Each line says what is in place and how it is checked (a test name, or a check
in CI). Gaps are listed honestly at the end.

Scope: the API and dashboard (backend/, frontend/), the production deployment (deploy/), and the
data it holds. Out of scope: Meta's platform, the server provider, the people's own devices.

## What is protected

- **Customers' personal data:** names, phone numbers, Instagram and Messenger IDs, messages, and
  what they told the assistant (budget, city).
- **The business's data:** leads, sales, credits, prices, catalog.
- **Access:** admin rights (giving out leads, settings, the team), and the Meta tokens that can
  send messages in the business's name.

## Checklist

| ASVS 5.0 area | What is in place | Checked by |
|---|---|---|
| **V1 Encoding and injection** | Database access only through SQLAlchemy with bound parameters (no SQL built from text). The dashboard is React: text is escaped, there is no `dangerouslySetInnerHTML`. Customer text reaches the AI model only as delimited user content; the model cannot trigger actions (spec 10). | Code review; `tests/test_guardrails.py` |
| **V2 Validation and business logic** | Every request body is a pydantic model with limits (lengths, ranges, allowed values). Settings sections are validated as a whole. Business rules (credits, assignment limits, status changes) are enforced in services, and are conditional against concurrent changes (D-055). | `tests/test_week9_admin.py`, `tests/test_drills_team.py` |
| **V3 Web frontend** | Strict **Content-Security-Policy**: only the dashboard's own scripts and styles, no inline code, no framing (`frame-ancestors 'none'`). **HSTS** over HTTPS. `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`. API answers are `Cache-Control: no-store`. | `test_security_headers_on_every_answer`; browser test "week 11" fails on any CSP violation; CI "deploy" checks them through Caddy |
| **V4 API** | JSON only, content types set by FastAPI. Request bodies over 5 MB are refused (413) before being read, also when no length is declared; Caddy limits them too. Unknown routes answer 404. The interactive API docs are off in production. **Rate limits on every route** (Week 13, D-073): 600 requests a minute per session or address, 2,400 for Meta's webhooks, 429 with Retry-After; the account endpoints have much lower limits of their own. **Unexpected errors** answer one plain sentence and a trace ID, never a traceback. | `test_oversized_requests_are_refused_before_reading`, `test_production_hides_api_docs_and_dev_origins`, `test_every_api_route_is_rate_limited`, `test_unexpected_errors_answer_json_with_a_trace_id` |
| **Server-side requests** (SSRF) | The server calls only configured addresses (Meta, Telegram, SMTP, the uptime URL) and, for push notifications, only the browsers' push services over https: a device subscription pointing anywhere else is refused (Week 12). | `test_turning_notifications_on_and_off` |
| **V5 Files** | Catalog import: .csv or .json, 2 MB, 5,000 rows, previewed and validated before anything is saved. Nothing uploaded is stored as a file or served back. | `tests/test_week9_admin.py` (import) |
| **V6 Authentication** | **Passwords (Week 13, D-071, NIST SP 800-63B-4):** at least 15 characters, up to 128, any characters (NFC); no composition rules or forced changes; not one of ~47,000 common or breached passwords, not a run or repeat, not your email, name or business. Stored as bcrypt (cost 12) over SHA-256, so long passphrases keep every character; old hashes are upgraded at sign-in. **New people choose their own password** from an invitation link (256-bit, once, 72 hours). **Forgot password**: a 6-digit code by email, 15 minutes, 5 tries, the same answer for any email, rate-limited (OWASP Forgot Password cheat sheet); every session ends afterwards. **Change of email** needs the password and codes from both addresses. Notices on every password or email change. Codes and links are stored only as HMAC hashes. Temporary passwords (the alternative) must be changed at first sign-in. **Lockout**: 5 wrong passwords lock that email for 15 minutes (longer if it goes on), unknown emails alike; 30 failures from one address are refused (D-052). Sign-in answers are the same for unknown emails and wrong passwords. | `tests/test_week9_admin.py` (lockout), `tests/test_week13.py` (54 tests: policy, invitations, reset codes, email change, enumeration, limits) |
| **V7 Session management** | Signed tokens (HS256, a secret of at least 32 characters, checked at start-up) that expire after 12 hours. **Sign out ends the session on the server** (the token is revoked, not just forgotten). **Sign out everywhere** for a lost phone. A password change or reset (also by code), a change of email, or deactivating someone, revokes all their tokens at once. When a session ends the dashboard says so and returns to the same page after signing in. **Week 14 (D-078): every sign-in is a listed device** (browser, address, last use); sign out any one or all the others; admins can sign a person out of one device or all. | `test_sign_out_ends_that_session_on_the_server`, `tests/test_team.py`, the session tests in `tests/test_week14.py` |
| **V8 Authorization** | Deny by default: every route names a permission, and a new route is refused to salespeople until it is listed on purpose. Salespeople see only the leads they own (in the data layer, not only the screen). Two businesses on one installation see only their own data (404 otherwise). | `test_every_route_needs_sign_in_and_the_right_role` (every route, three roles), `test_two_businesses_never_see_each_others_data` |
| **V9 Self-contained tokens** | The algorithm is fixed by the server (no "none", no switching); expiry is required; a token version and a token ID allow revocation. | `tests/test_auth.py` |
| **V10 OAuth** | Not applicable (no "sign in with ..."). | - |
| **V11 Cryptography** | Push notifications: RFC 8291 (ECDH P-256 + AES-128-GCM) and RFC 8292 VAPID (ES256), checked against the RFC's test vector (Week 12). bcrypt for passwords. HMAC-SHA256 with a constant-time compare for Meta's webhook signatures. SHA-256 hash chain for the audit log. **AES-256-GCM** (authenticated, chunked, truncation-proof) for off-site backups, with a 256-bit random key. All from the `cryptography` package or the standard library; nothing home-made. | `test_changed_cut_short_or_wrong_key_never_decrypts`, `tests/test_webhooks.py`, `tests/test_audit_log.py` |
| **V12 Secure communication** | HTTPS by Caddy with Let's Encrypt (TLS 1.2+ only, modern ciphers, HTTP/2 and HTTP/3), http redirected to https. The app has no port open to the internet; only Caddy reaches it. The address Caddy reports for the visitor cannot be forged by the visitor. | CI "deploy": HTTPS, redirect, headers, app port closed, forged X-Forwarded-For ignored |
| **V13 Configuration** | Secrets only in `backend/.env` (never in the repository, `chmod 600`). The server refuses to start in production with a default or short JWT secret, unsigned webhooks, a weak Meta verify token in live mode, or an off-site backup without its key; the rest is listed on the System page. Dependencies: exact versions in `requirements.lock` for the image, checked for known vulnerabilities on every push (pip-audit, npm audit, Trivy for the image). The container runs as an ordinary user. | `test_unsafe_production_configuration_refuses_to_start`; CI "security" and "docker" |
| **V14 Data protection** | **Privacy notice** at `/privacy`, written from the settings (Week 13, D-074). **A customer's copy of their data** (admin, audited). Emails holding a code or link have their text removed once sent. Personal data is masked in logs (numbers, emails). Erase on request (D-032); automatic erasure after a chosen period of inactivity (Settings -> Customer data, D-061); raw webhook copies deleted after 90 days. Off-site backups are encrypted before they leave. The browser stores only the sign-in token (and the chosen theme). **Week 14 (D-077):** everyone can download the data held about them and delete their account (anonymised); admins can export all the business's data (audited, no secrets in it). A staging copy is made only from an anonymised backup (D-082). | `tests/test_erase_analytics.py`, `test_retention_erases_inactive_customers_but_keeps_buyers`, `test_log_file_is_json_and_rotates` |
| **V15 Secure coding and architecture** | Layers: domain, repositories (which always filter by business), services, thin routes (docs/architecture.md). Concurrency rules written down and drilled (D-055). Lint on every push. | `ruff`; architecture.md |
| **V16 Security logging** | Tamper-evident audit log of sign-ins (failed ones too), sign-outs everywhere, team, settings, catalog, lead ownership and erasures; hash-chained and checked daily, with an alert if changed (D-054). Errors kept for the System page and alerted when they pile up. JSON logs with a trace ID per request, rotated. **Week 14:** errors from the server, worker and browsers tracked and grouped, with personal data masked, and an alert for every new kind (D-079); response times and the queue watched, with alerts (D-080). | `tests/test_audit_log.py`, `test_a_changed_audit_log_alerts_at_once_and_fingerprints_go_weekly` |
| **V17 WebRTC** | Not applicable. | - |

## Known gaps and why

| Gap | Risk | Decision |
|---|---|---|
| **No second factor (MFA)** for admins | A stolen admin password gives full access (lockout and alerts limit guessing; the audit log shows what was done). An email account taken over could reset a password (the person is notified). | ASVS Level 2. Recommended next for admins (an authenticator app, TOTP); with it, NIST allows an 8-character minimum for those accounts. |
| **Rate limits are kept in memory** (per server process) | With several server processes each counts on its own. | One process is the deployment (D-007). Several would need Redis. |
| **Sign-in token in browser storage**, not an HttpOnly cookie | A script injected into the dashboard could read it. | The strict CSP blocks injected and inline scripts, React escapes all text, and ASVS 5.0 allows session tokens in browser storage (14.3.3). Moving to cookies would add CSRF handling and is not needed at this size. |
| ~~Password reset by an admin only~~ | Fixed in Week 13: forgot password by emailed code (D-072). | - |
| ~~Rate limits on sign-in only~~ | Fixed in Week 13: every route (D-073). | - |
| **No idle timeout** (12-hour absolute expiry only) | A PC left signed in can be used by someone else in the shop. | ASVS Level 2. Shops keep the dashboard open all day. Since Week 14 a forgotten device can be signed out from any other one (or by an admin). Reconsider if PCs are shared. |
| **The Meta tokens sit in `backend/.env`** | Anyone with the server can send messages as the business. | Server access is limited (SSH keys); the tokens can be rotated in Meta Business Settings. A secret manager is for the multi-business phase (spec 8.4). |
| **Not pen-tested by an outside party** | Unknown unknowns. | Recommended before handling payments or several businesses. |

| **`/metrics` shows route names and counts** (with METRICS_TOKEN) | Someone with the token learns how busy the shop is. | No personal data in it. Off unless a token is set; the token is compared in constant time. |
| **`/api/client-errors` and `/api/client-metrics` are open** | Someone could send made-up errors or timings. | Needed: the sign-in pages can fail too, and `sendBeacon` can't send a token. Sizes are capped, values range-checked, at most 500 waiting reports, the general rate limit applies, and nothing is executed or shown unescaped. |

## If data leaks

What to do if customers' data may have been exposed (a stolen laptop with a backup, a leaked
`backend/.env`, a server broken into). India's DPDP Rules 2025 (Rule 7) require telling the Data
Protection Board and each affected person.

1. **Contain** (first hour): rotate `JWT_SECRET` (signs everyone out), change the Meta tokens in
   Meta Business Settings, the SMTP password and the off-site backup key; take the server off the
   internet if it is still being used.
2. **Find out**: the Audit log (it is hash-chained, so changes show), the System page's errors, the
   server's log files (`backend/logs/`, JSON with trace IDs), and Caddy's access log. Write down
   what was exposed, whose, from when to when.
3. **Tell each affected customer without delay**, in plain words: what happened, what of theirs was
   involved, what it could mean for them, what was done, what they can do, and whom to contact (the
   privacy contact from Settings -> Privacy notice).
4. **Tell the Data Protection Board** without delay, and send the full report **within 72 hours**:
   what happened, the facts found, what was done about it, the people affected and how they were
   told.
5. **Afterwards**: restore from a clean backup if anything was changed (deployment.md), fix the
   cause, and add it to this review.

Keep this plan where the owner can find it without the server.

## How to keep it this way

- Keep CI green: the security job fails when a dependency gets a known high or critical vulnerability.
  Run `python3 deploy/update.py` at least monthly.
- Add every new route with `allow(Permission...)`; the drill refuses anything else.
- Keep SMTP set up in production: invitations, reset codes and change notices need it.
- Review the Audit log weekly, and keep the weekly fingerprint emails.
- Rotate `JWT_SECRET` if the server or `backend/.env` may have been exposed. That signs everyone out.
