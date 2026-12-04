# Security review (Week 11)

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
| **V4 API** | JSON only, content types set by FastAPI. Request bodies over 5 MB are refused (413) before being read, also when no length is declared; Caddy limits them too. Unknown routes answer 404. The interactive API docs are off in production. | `test_oversized_requests_are_refused_before_reading`, `test_production_hides_api_docs_and_dev_origins` |
| **Server-side requests** (SSRF) | The server calls only configured addresses (Meta, Telegram, SMTP, the uptime URL) and, for push notifications, only the browsers' push services over https: a device subscription pointing anywhere else is refused (Week 12). | `test_turning_notifications_on_and_off` |
| **V5 Files** | Catalog import: .csv or .json, 2 MB, 5,000 rows, previewed and validated before anything is saved. Nothing uploaded is stored as a file or served back. | `tests/test_week9_admin.py` (import) |
| **V6 Authentication** | Passwords: bcrypt; 8 to 72 characters; not one of ~47,000 common or breached passwords (UK NCSC list); not your email. Temporary passwords must be changed at first sign-in. Changing a password needs the current one. **Lockout**: 5 wrong passwords lock that email for 15 minutes (longer if it goes on), unknown emails alike; 30 failures from one address are refused (D-052). Sign-in answers are the same for unknown emails and wrong passwords. | `tests/test_week9_admin.py` (lockout), `test_common_passwords_and_your_email_are_refused` |
| **V7 Session management** | Signed tokens (HS256, a secret of at least 32 characters, checked at start-up) that expire after 12 hours. **Sign out ends the session on the server** (the token is revoked, not just forgotten). **Sign out everywhere** for a lost phone. A password change or reset, or deactivating someone, revokes all their tokens at once. | `test_sign_out_ends_that_session_on_the_server`, `tests/test_team.py` |
| **V8 Authorization** | Deny by default: every route names a permission, and a new route is refused to salespeople until it is listed on purpose. Salespeople see only the leads they own (in the data layer, not only the screen). Two businesses on one installation see only their own data (404 otherwise). | `test_every_route_needs_sign_in_and_the_right_role` (every route, three roles), `test_two_businesses_never_see_each_others_data` |
| **V9 Self-contained tokens** | The algorithm is fixed by the server (no "none", no switching); expiry is required; a token version and a token ID allow revocation. | `tests/test_auth.py` |
| **V10 OAuth** | Not applicable (no "sign in with ..."). | - |
| **V11 Cryptography** | Push notifications: RFC 8291 (ECDH P-256 + AES-128-GCM) and RFC 8292 VAPID (ES256), checked against the RFC's test vector (Week 12). bcrypt for passwords. HMAC-SHA256 with a constant-time compare for Meta's webhook signatures. SHA-256 hash chain for the audit log. **AES-256-GCM** (authenticated, chunked, truncation-proof) for off-site backups, with a 256-bit random key. All from the `cryptography` package or the standard library; nothing home-made. | `test_changed_cut_short_or_wrong_key_never_decrypts`, `tests/test_webhooks.py`, `tests/test_audit_log.py` |
| **V12 Secure communication** | HTTPS by Caddy with Let's Encrypt (TLS 1.2+ only, modern ciphers, HTTP/2 and HTTP/3), http redirected to https. The app has no port open to the internet; only Caddy reaches it. The address Caddy reports for the visitor cannot be forged by the visitor. | CI "deploy": HTTPS, redirect, headers, app port closed, forged X-Forwarded-For ignored |
| **V13 Configuration** | Secrets only in `backend/.env` (never in the repository, `chmod 600`). The server refuses to start in production with a default or short JWT secret, unsigned webhooks, a weak Meta verify token in live mode, or an off-site backup without its key; the rest is listed on the System page. Dependencies: exact versions in `requirements.lock` for the image, checked for known vulnerabilities on every push (pip-audit, npm audit, Trivy for the image). The container runs as an ordinary user. | `test_unsafe_production_configuration_refuses_to_start`; CI "security" and "docker" |
| **V14 Data protection** | Personal data is masked in logs (numbers, emails). Erase on request (D-032); automatic erasure after a chosen period of inactivity (Settings -> Customer data, D-061); raw webhook copies deleted after 90 days. Off-site backups are encrypted before they leave. The browser stores only the sign-in token. | `tests/test_erase_analytics.py`, `test_retention_erases_inactive_customers_but_keeps_buyers`, `test_log_file_is_json_and_rotates` |
| **V15 Secure coding and architecture** | Layers: domain, repositories (which always filter by business), services, thin routes (docs/architecture.md). Concurrency rules written down and drilled (D-055). Lint on every push. | `ruff`; architecture.md |
| **V16 Security logging** | Tamper-evident audit log of sign-ins (failed ones too), sign-outs everywhere, team, settings, catalog, lead ownership and erasures; hash-chained and checked daily, with an alert if changed (D-054). Errors kept for the System page and alerted when they pile up. JSON logs with a trace ID per request, rotated. | `tests/test_audit_log.py`, `test_a_changed_audit_log_alerts_at_once_and_fingerprints_go_weekly` |
| **V17 WebRTC** | Not applicable. | - |

## Known gaps and why

| Gap | Risk | Decision |
|---|---|---|
| **No second factor (MFA)** for admins | A stolen admin password gives full access (lockout and alerts limit guessing; the audit log shows what was done). | ASVS Level 2. Recommended next for admins (an authenticator app, TOTP). |
| **Sign-in token in browser storage**, not an HttpOnly cookie | A script injected into the dashboard could read it. | The strict CSP blocks injected and inline scripts, React escapes all text, and ASVS 5.0 allows session tokens in browser storage (14.3.3). Moving to cookies would add CSRF handling and is not needed at this size. |
| **No idle timeout** (12-hour absolute expiry only) | A PC left signed in can be used by someone else in the shop. | ASVS Level 2. Shops keep the dashboard open all day; "Sign out" and "Sign out everywhere" exist. Reconsider if PCs are shared. |
| **Password reset by an admin only** (no "forgot password" email) | Someone locked out waits for an admin. | Fewer moving parts and no reset-link phishing; fine for a team of this size. |
| **Rate limits** apply to sign-in, not to every route | A signed-in person could send very many requests. | Every user is a known employee and audited. Caddy and the 5 MB limit stop large bodies. |
| **The Meta tokens sit in `backend/.env`** | Anyone with the server can send messages as the business. | Server access is limited (SSH keys); the tokens can be rotated in Meta Business Settings. A secret manager is for the multi-business phase (spec 8.4). |
| **Not pen-tested by an outside party** | Unknown unknowns. | Recommended before handling payments or several businesses. |

## How to keep it this way

- Keep CI green: the security job fails when a dependency gets a known high or critical vulnerability.
  Run `python3 deploy/update.py` at least monthly.
- Add every new route with `allow(Permission...)`; the drill refuses anything else.
- Review the Audit log weekly, and keep the weekly fingerprint emails.
- Rotate `JWT_SECRET` if the server or `backend/.env` may have been exposed. That signs everyone out.
