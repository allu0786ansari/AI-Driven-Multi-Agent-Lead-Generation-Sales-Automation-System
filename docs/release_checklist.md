# Release checklist: the baseline requirements (Week 13)

These are the requirements every user-facing application needs before release. For each one:
- what Lead desk has, and the week it was built;
- how it is tested;
- what is still open.

Decisions are in [DECISIONS.md](DECISIONS.md) (D-070 to D-075 for Week 13). Security detail is in
[security_review.md](security_review.md). The next list (profiles, sessions, error tracking,
monitoring, CI/CD, staging ...) is [product_checklist.md](product_checklist.md) (Week 14).

**Summary:**
- **All 18 are in place.**
- **Week 13 added or completed nine:**
  - login;
  - email validation and verification;
  - forgot password;
  - password storage;
  - one-time codes;
  - input validation;
  - API rate limiting;
  - global error handling;
  - the privacy notice.
- **Still open:** an idle timeout and two-factor sign-in (both are ASVS Level 2), an outside
  penetration test, and a lawyer's review of the privacy notice.

| # | Requirement | Status | Since |
|---|---|---|---|
| 1 | Login | Done | Week 7; Week 13 |
| 2 | Email validation and verification | Done | Week 13 |
| 3 | Forgot password and password reset | Done | Week 13 |
| 4 | Password hashing and secure storage | Done | Week 7; Week 13 |
| 5 | Logout and session expiration | Done (idle timeout: next) | Weeks 7, 11, 13 |
| 6 | One-time codes: verification and expiry | Done | Week 13 |
| 7 | Input validation, dashboard and server | Done | Week 1 on; Week 13 |
| 8 | Authentication and authorization | Done | Weeks 7-10 |
| 9 | HTTPS enforcement | Done | Week 11 |
| 10 | SQL injection and XSS protection | Done | Week 1 on; Week 11 |
| 11 | API rate limiting | Done | Week 9; Week 13 |
| 12 | Secure environment variables and secrets | Done | Week 11; Week 13 |
| 13 | Global error handling | Done | Week 7; Week 13 |
| 14 | Application logging | Done | Weeks 1, 10, 11 |
| 15 | Database backup and recovery | Done | Weeks 6, 11 |
| 16 | Automated tests | Done | Every week |
| 17 | Production health checks | Done | Weeks 11, 12 |
| 18 | Privacy policy and legal requirements | Done (legal review: the business) | Week 13 |

---

## 1. Login

- **Credentials:** email and password.
- **One answer for every failure.** It is the same whether the email doesn't exist, the password is
  wrong or the account is switched off, and the timing is the same too (a dummy hash check).
- **Lockout:** 5 wrong passwords lock that email for 15 minutes, longer if it goes on. 30 failures
  from one address are refused (D-052).
- **Week 13:**
  - Show/Hide password, and a Caps Lock warning.
  - A "Forgot your password?" link.
  - Fields set up so password managers and phones fill them in.
  - After signing in, you return to the page you asked for.
- **Tests:** `tests/test_auth.py`, `tests/test_week9_admin.py` (lockout); browser test "sign-in
  rejects a wrong password".

## 2. Email validation and verification

- **One rule, on the server and in the browser** (`app/domain/email.py`, `src/lib/email.ts`):
  - the RFC 5321 length limits;
  - one @, and a sensible part before it;
  - a real domain name, with international domains allowed;
  - no IP addresses.

  It is stored trimmed and in lower case. Typing slips get a hint ("gmial.com → did you mean
  gmail.com?").
- **Verification:** an address counts as proven when a link or code sent to it comes back. That
  happens with an invitation, a reset code, a change of email, or "Confirm your email" on the You
  page for accounts made before Week 13. The Team page and the You page show "Confirmed".
- **Checked at start-up:** EMAIL_FROM. Contact emails in Settings are checked too.
- **Tests:** `test_good_addresses_are_accepted_and_normalized`, `test_bad_addresses_say_what_is_wrong`
  (16 cases), `test_confirm_an_email_that_was_never_verified`; dashboard "email rules in the browser".

## 3. Forgot password and password reset

The OWASP Forgot Password cheat sheet, point by point:
- The same answer whether or not the email has an account. The email goes out in the background,
  so the timing is the same too.
- A 6-digit code, random, valid 15 minutes, single use. It ends after 5 wrong tries.
- Limits: 5 codes an hour per email (more are silently not sent), 10 requests an hour per address
  (429), and 20 code tries per 15 minutes per address.
- It works while the account is locked out, and a reset ends the lockout.
- After a reset:
  - every session ends;
  - the person is emailed "your password was changed";
  - they sign in normally (no automatic sign-in).
- **Admins:** they can email someone a reset code. A temporary password remains the fallback when
  email isn't set up.
- **Tests:**
  - `test_forgot_password_end_to_end`, `test_five_wrong_codes_end_the_code`;
  - `test_reset_works_while_locked_out_and_ends_the_lock`, `test_forgot_password_limits`;
  - browser test "forgot password: a code by email, a new password, signed in".

## 4. Password hashing and secure storage

- **bcrypt (cost 12) over SHA-256** of the NFC-normalized password. Every character counts, whatever
  the length; plain bcrypt silently ignores everything after 72 bytes.
- **Old hashes:** pre-Week 13 hashes still work and are upgraded the next time their owner signs in.
- **The rules (NIST SP 800-63B-4, 2025):**
  - at least **15 characters** for a new password (NIST's rule without a second factor);
  - up to 128;
  - any language;
  - no "must contain a digit" rules and no forced changes;
  - refused: about 47,000 breached passwords, runs like 123456..., and the person's own email,
    name or business name.
- **In the dashboard:** a strength meter (zxcvbn-ts) and a confirm box.
- **Secrets:** invitation links and codes are stored only as an HMAC.
- **Tests:**
  - `test_password_rules_follow_nist_2025`;
  - `test_long_unicode_passwords_are_kept_whole_and_normalized`;
  - `test_old_hashes_still_work_and_are_upgraded_at_sign_in`.

## 5. Logout and session expiration

- **Expiry:** a session lasts 12 hours. "Sign out" ends it on the server too (Week 11).
- **Sign out everywhere,** for a lost phone.
- **Revoked automatically:** a password change, a reset, a change of email or a deactivation ends
  every session of that person at once.
- **Week 13:** when a session ends, the dashboard says so and returns to the same page after signing
  in again.
- **Open:** an idle timeout (signing out after N minutes without use). ASVS puts it at Level 2;
  shops keep the dashboard open all day. Recommended if PCs are shared.
- **Tests:** `test_sign_out_ends_that_session_on_the_server`; browser test "a session that ends says
  so and comes back to the same page".

## 6. One-time codes: verification and expiry

- **Codes:**
  - 6 digits from `secrets`;
  - reset and email codes valid 15 minutes, `RESET_CODE_MINUTES`;
  - single use, at most 5 wrong tries;
  - a new code ends the older ones;
  - compared in constant time, stored as an HMAC.
- **Invitation links:**
  - a 256-bit token in the URL fragment, so it never reaches server logs or Referer headers;
  - valid 72 hours, `INVITE_VALID_HOURS`, and single use;
  - resending ends the old link.
- **Tests:**
  - `test_an_expired_code_is_refused`, `test_an_expired_invitation_is_refused`;
  - `test_resend_ends_the_old_link_and_cancel_ends_the_new`;
  - `test_a_used_invitation_link_stays_dead_on_its_own`.

## 7. Input validation (dashboard and server)

- **Server:** every request body is a Pydantic model with limits (lengths, ranges, allowed
  values). Business rules are checked in the services. A single email rule is used everywhere.
- **Dashboard:**
  - fields check as you type: email, password rules, the confirm box, code length;
  - the problem shows on the field itself and is announced to screen readers
    (`aria-invalid`, `aria-describedby`);
  - submit stays off until the form is valid.

  The server checks again, always.
- **Tests:** `tests/test_week9_admin.py` (settings validation), `tests/test_week13.py`, dashboard
  tests "a bad email can't be sent and says why" and "the two password boxes must match".

## 8. Authentication and authorization

- **Sign-in tokens:** JWT HS256 with a server-fixed algorithm. They expire and can be revoked.
- **Permissions:** every API route names one. A drill calls every route as signed-out, salesperson
  and admin, so a new route can't be left open.
- **What people see:** salespeople see only their own leads, enforced in the data layer. Two
  businesses on one installation see only their own data.
- **Tests:** `test_every_route_needs_sign_in_and_the_right_role`,
  `test_every_dashboard_route_checks_a_permission`, `test_two_businesses_never_see_each_others_data`.

## 9. HTTPS enforcement

- **On a server:** Caddy, with an automatic Let's Encrypt certificate:
  - TLS 1.2 and newer;
  - http redirected to https;
  - HSTS.

  The app's own port isn't reachable from outside.
- **On the office PC:** the ngrok https address.
- **Checks:** the System page and the go-live checklist flag a non-https DASHBOARD_URL. Browser
  notifications only work over https.
- **Tests:** CI "deploy" job (HTTPS, redirect, headers, app port closed).

## 10. SQL injection and XSS protection

- **SQL injection:** all database access goes through SQLAlchemy with bound parameters.
- **XSS:**
  - React escapes all text, and there is no `dangerouslySetInnerHTML`;
  - a strict Content-Security-Policy with no inline scripts;
  - email templates escape every value.
- **Tests:** `test_no_sql_injection_or_html_in_emails`, `test_security_headers_on_every_answer`; the
  browser tests fail on any CSP violation.

## 11. API rate limiting

- **Every API route, Week 13:**
  - 600 requests a minute per signed-in session, or per address when signed out;
  - Meta's webhooks: 2,400 a minute per address;
  - over the limit: 429 with Retry-After;
  - the health check is never limited.
- **Stricter limits** on sign-in (Week 9), forgot password, codes, invitations and the password
  check.
- **Note:** limits are kept in memory, which is right for one server process (D-007). Several
  servers would need a shared store.
- **Tests:** `test_every_api_route_is_rate_limited`, `test_forgot_password_limits`.

## 12. Secure environment variables and secrets

- **Where secrets live:** only in `backend/.env`. It is never in the repository, and the installer
  sets `chmod 600`.
- **Production refuses to start** with:
  - a weak or default JWT_SECRET;
  - unsigned webhooks;
  - a weak Meta verify token in live mode;
  - an off-site backup without its key;
  - SMTP without a sender (EMAIL_FROM);
  - the test mailbox switched on.
- **Exact dependency versions** (lock files), checked for known vulnerabilities on every push
  (pip-audit, npm audit, Trivy).
- **Open:** a secret manager, for the multi-business phase.
- **Tests:** `test_unsafe_production_configuration_refuses_to_start`,
  `test_unsafe_email_settings_refuse_production`.

## 13. Global error handling

- **Expected errors** (not found, not allowed, a broken rule, too many tries) answer one plain
  sentence each.
- **Week 13: anything unexpected answers 500** with "Something went wrong on the server. Try again."
  and a trace ID. The traceback goes to the log under the same ID, and nothing internal reaches the
  browser.
- **The dashboard, Week 13:**
  - a crash in one screen shows a "Reload" screen instead of a blank page;
  - a proper 404 page;
  - an "offline" banner.
- **Tests:** `test_unexpected_errors_answer_json_with_a_trace_id`; dashboard tests "a crash shows a
  reload screen" and "an unknown page says so".

## 14. Application logging

- **Format:** JSON logs with a trace ID per request, rotated at 10 MB with 5 kept. Phone numbers and
  emails are masked.
- **Errors:** the newest are kept for the System page, and admins are alerted when 5 or more come
  within 15 minutes.
- **Audit log:** a tamper-evident log of every sign-in, team, settings and data action, checked
  daily, with a weekly fingerprint.
- **Week 13:** log output is UTF-8 on Windows too; alert lines with emoji were being lost (found by
  the Windows CI job).
- **Tests:** `test_log_file_is_json_and_rotates`, `test_log_lines_with_emoji_survive_a_windows_code_page`,
  `tests/test_audit_log.py`.

## 15. Database backup and recovery

- **Backups:**
  - every day on the machine;
  - encrypted off-site copies (AES-256-GCM) to S3-compatible storage or a folder;
  - a 5-minute monthly restore drill.
- **Updates** back up first, and put back the code and the database if the new version fails.
- **Tests:** `tests/test_week11_ops.py` (encryption, off-site, restore); CI "deploy" job (a broken
  update must roll back).

## 16. Automated tests

| Suite | Count | Where |
|---|---|---|
| Backend (pytest) | 631 | Linux: Python 3.11, 3.13, 3.14. Windows: 3.13, 3.14, 3.15 |
| Dashboard (Vitest) | 90 | Every push |
| Browser (Playwright) | 24, including the screen-size and accessibility audits | Through the production container, and on Windows |

Rules are broken on purpose to prove the tests catch them: 12 of 12 in Week 13.

CI runs 10 jobs on every push:
- tests;
- lint;
- dependency and image scans;
- a production deploy with a rollback;
- the setup guide on real Windows.

## 17. Production health checks

- **`/api/health`** answers 503 when the database or the background work is down. It is watched by
  an uptime service (heartbeat).
- **Settings → System** shows every check in plain words.
- **Settings → Go-live checklist** tests the real connections. Week 13 added two items: account
  emails, and the privacy contact.
- **Tests:** `tests/test_week11_ops.py` (health), `tests/test_week12.py` (go-live).

## 18. Privacy policy and legal requirements

- **The privacy notice (Week 13):** a public page at **/privacy**, written from the business's own
  settings. It follows India's DPDP Act 2023 and its Rules (notified 13 November 2025; most duties
  from 13 May 2027). It covers:
  - what is kept and why;
  - who sees it;
  - how long it is kept;
  - rights (copy, correction, deletion, withdrawing consent, a nominee);
  - grievances answered within 90 days;
  - the Data Protection Board of India.

  Its address is the privacy link Meta's lead forms require.
- **Consent:**
  - WhatsApp offers only after a YES (or the form's tick box);
  - STOP works at once;
  - every consent change is recorded (Week 5).
- **Rights in the dashboard:**
  - **Download their data**, a copy for the customer (Week 13);
  - **Erase personal data** (Week 5);
  - automatic erasure after a chosen period (Week 11).
- **Open, for the business:**
  - have the notice reviewed by a lawyer;
  - decide the retention period;
  - keep a breach plan: tell the Board and the affected customers (security_review.md, "If data
    leaks").

  There are no tracking cookies; the dashboard stores only the sign-in token. So no cookie banner
  is needed.
- **Tests:** `test_privacy_notice_is_public_and_follows_the_settings`,
  `test_admins_download_a_customers_data`; browser test "the privacy notice is public".

---

## Also checked in Week 13 (not on the list)

- **Every page at 8 screen sizes,** from a 320 px phone to a 1920 px monitor: no sideways
  scrolling, nothing cut off. This is an automated browser test.
- **Accessibility:** axe-core's WCAG 2.2 AA rules on every page, at phone and desktop size, with 0
  violations. The audit found and fixed:
  - text contrast (the grey and the coloured labels, now 4.6:1 or more);
  - touch targets that were too small;
  - wide tables and the message list, which weren't reachable by keyboard.
