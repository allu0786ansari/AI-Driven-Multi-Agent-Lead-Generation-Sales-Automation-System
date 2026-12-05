# Product checklist: reliable, manageable, user-friendly (Week 14)

The second checklist: what makes a product reliable to run, manageable for its admins and
pleasant to use. It comes after [release_checklist.md](release_checklist.md), the 18 baseline
requirements. For each item:
- what Lead desk has, and the week it was built;
- how it is tested;
- what is still open.

Decisions are in [DECISIONS.md](DECISIONS.md) (D-076 to D-084 for Week 14).

**Summary:**
- **All 17 are in place.**
- **7 were already complete:** role-based access control, email notifications, in-app
  notifications, integration and end-to-end tests, responsive UI, accessibility testing, audit
  logs.
- **Week 14 completed four that were partly there:**
  - user profiles;
  - the CI/CD pipeline (deployment was not automatic);
  - dependency scanning (only on push);
  - deployment rollback (only during an update).
- **Week 14 built six that were missing:**
  - account deletion and data export;
  - active session management;
  - an admin dashboard (Overview);
  - centralized error tracking;
  - performance monitoring;
  - a staging environment.

## Status

| # | Item | Status | Built |
|---|---|---|---|
| 1 | User profile management | Done | Week 13 (name, email); Week 14 (phone, job title, theme) |
| 2 | Account deletion and data export | Done | Week 5 (a customer's erasure); Week 13 (a customer's copy); Week 14 (people's own, accounts, the whole business) |
| 3 | Active session management | Done | Week 11 (sign out here / everywhere); Week 14 (every device, listed and ended) |
| 4 | Admin dashboard | Done | Weeks 7-12 (admin pages); Week 14 (Overview) |
| 5 | Role-based access control | Done | Weeks 7-10 |
| 6 | Email notification system | Done | Week 3 (alerts); Week 9 (per person); Week 13 (account emails) |
| 7 | In-app notifications | Done | Week 4 (live alerts); Week 12 (phone push) |
| 8 | Centralized error tracking | Done | Week 14 |
| 9 | Performance monitoring | Done | Week 14 |
| 10 | CI/CD pipeline | Done | Week 6 (CI); Week 14 (CD) |
| 11 | Automated integration and E2E tests | Done | Every week |
| 12 | Dependency vulnerability scanning | Done | Week 11 (on push); Week 14 (weekly, Dependabot, PR review) |
| 13 | Deployment rollback | Done | Week 11 (automatic); Week 14 (manual, keeps the data) |
| 14 | Responsive UI | Done | Week 4; Week 13 (8 sizes tested) |
| 15 | Accessibility testing | Done | Week 13 (WCAG 2.2 AA, axe-core) |
| 16 | Audit logs | Done | Week 7; Week 10 (tamper-evident) |
| 17 | Staging environment | Done | Week 14 |

## Each item

### 1. User profile management

- **What there is:** the You page.
  - Name, phone and job title.
  - Email, changed with codes to both addresses (D-072).
  - Password (NIST rules, D-071).
  - Theme (like this device, light, dark), saved on the account.
  - Admins see phone and job title on the Team page. Every change is audited (D-076).
- **Tested:**
  - `test_profile_fields_are_saved_normalised_and_audited`;
  - `test_bad_profile_values_are_refused`;
  - the dashboard test "saves phone and job title, and the theme at once".

### 2. Account deletion and data export

- **What there is:**
  - **Download my data:** a JSON file for anyone, about themselves.
  - **Delete my account:** with the password and the word DELETE.
  - **An admin deletes someone's account** from the Team page. The row is anonymised, the
    sessions end, the leads go back to the queue and the person is emailed (D-077).
  - **Export data:** all the business's data as a ZIP of CSV files.
  - **A customer:** their copy and their erasure on the lead page (Weeks 5 and 13).
- **Tested:**
  - `test_download_my_data`;
  - `test_delete_my_account`;
  - `test_the_only_admin_cant_delete_their_account`;
  - `test_an_admin_deletes_someones_account`;
  - `test_the_business_export_has_every_table_and_no_secrets`;
  - the browser test "download my data".

### 3. Active session management

- **What there is:**
  - every sign-in is a device, with its browser, address and last use;
  - sign out one device, all the others, or everywhere;
  - admins see and end anyone's devices;
  - sessions expire after 12 hours (D-078).
- **Tested:**
  - the session tests in `test_week14.py` (device names, one device, all others, this one, a password change, older
    tokens, last-use writes, admin control, pruning);
  - the browser test "another one signed out from here", where a second browser is really
    signed out.
- **Open:** an idle timeout, carried over from the Week 13 list (ASVS Level 2).

### 4. Admin dashboard

- **What there is:**
  - **Overview:** what needs attention, today, the team with who is active now, and the system
    (D-081);
  - **The admin pages:** Analytics, Performance, Team, Settings (including System, Errors,
    Performance, Export, Go-live checklist), the Audit log and Activity.
- **Tested:**
  - `test_the_overview_says_what_needs_attention`;
  - the dashboard tests for Overview;
  - Overview is in the screen-size and accessibility audits.

### 5. Role-based access control

- **What there is:**
  - Admin and Salesperson, with 21 named permissions;
  - every API route declares one;
  - a salesperson sees only their own leads (Weeks 7-10, D-041, D-045).
- **Tested:** `test_every_route_needs_sign_in_and_the_right_role` calls every route signed out,
  as a salesperson and as an admin (the Week 14 routes included), and two businesses can't see
  each other.

### 6. Email notification system

- **What there is:**
  - **Lead alerts by email** (hot lead, handoff, replies, not delivered, lead given to you), per
    person, with their own choices (Week 9);
  - **System alerts to admins:** backups, errors, slow answers, waiting messages;
  - **Account emails:** invitations, reset codes, change notices, "your account was deleted".
  - All go through an outbox with retries (D-019, D-050, D-070).

### 7. In-app notifications

- **What there is:**
  - the Alerts page, the unread badge and live pop-ups over WebSocket (Week 4);
  - push notifications to installed phones (Week 12).

### 8. Centralized error tracking

- **What there is:**
  - the server's, the worker's and the dashboards' errors in one list, grouped by kind, with
    counts, people affected, versions and stack traces;
  - resolve, ignore, and "came back" when a resolved error returns;
  - an alert for every new kind (D-079).
- **Tested:**
  - 6 tests (server errors with route and person, resolve and regression, worker errors,
    browser errors and noise, the caps, grouping without numbers);
  - the browser test "a dashboard error shows up grouped on Settings -> Errors".

### 9. Performance monitoring

- **What there is:**
  - response times by route, worker steps, AI model calls and page loads (Core Web Vitals);
  - charts and the slowest routes;
  - alerts when slow or when messages wait;
  - `/metrics` for Prometheus / Grafana (D-080).
- **Tested:** 6 tests (percentiles, routes, page loads, roll-up, alerts, `/metrics`), and the
  browser test "performance".

### 10. CI/CD pipeline

- **CI:** every push and pull request runs 11 jobs:
  - backend on Python 3.11, 3.13 and 3.14;
  - Windows on 3.13, 3.14 and 3.15, following Setup_Command.md;
  - the dashboard;
  - security;
  - Docker with browser tests;
  - the production deploy drill;
  - dependency review on pull requests.
- **CD:**
  - main goes to staging after CI passes;
  - production by hand, with an approval;
  - each deployment is smoke-tested and rolled back if it fails (D-083).
- **Tested:** CI runs the CD script itself, over SSH, against its own production stack.
- **Open:** the business adds its servers' SSH key and addresses to the GitHub environments
  (deployment.md, "CI/CD").

### 11. Automated integration and E2E tests

- **What there is:**
  - **backend: 683 tests**, including real migrations, webhooks signed like Meta's, the worker
    end to end, and drills;
  - **dashboard: 102**;
  - **browser: 28**, through the real server and the production container, including 8 screen
    sizes and WCAG 2.2 AA;
  - the Windows install from Setup_Command.md;
  - the production stack with HTTPS, updates, rollbacks and the staging copy.

### 12. Dependency vulnerability scanning

- **What there is:**
  - pip-audit, npm audit and Trivy on every push;
  - the same weekly on a schedule;
  - Dependabot pull requests;
  - dependency review on pull requests (D-084).

### 13. Deployment rollback

- **Automatic:** an update that doesn't become healthy puts back the code and the database
  (Week 11).
- **Manual:** `update.py --rollback`, for a problem found later. It steps the schema back and
  keeps the data written since. CD also uses it when the smoke test fails (D-083).
- **Tested:** `test_deploy_update.py` (13 tests). CI rolls back a real deployment that had its
  own migration.

### 14. Responsive UI

- **What there is:** every page works from a 320 px phone to a 1920 px monitor, and installs as
  a phone app (Week 12).
- **Tested:** every page at 8 sizes, signed in and out, on every change (Week 13).

### 15. Accessibility testing

- **What there is:** WCAG 2.2 AA (Week 13).
- **Tested:** axe-core on every page at phone and desktop size, with 0 violations allowed.
- **Open:** a manual check with a screen reader before a public launch.

### 16. Audit logs

- **What there is:**
  - who did what, in plain words, with filters, per-person and per-lead history, and a CSV
    export;
  - hash-chained and append-only (Weeks 7 and 10);
  - Week 14 adds devices, profiles, deletions, exports and error status.

### 17. Staging environment

- **What there is:**
  - `APP_ENV=staging`: a banner, hidden from search engines, never messages anyone;
  - set up with `STAGING=1 deploy/install.sh`;
  - filled from an anonymised production backup (`scripts.staging_refresh`);
  - deployed by CD before production (D-082).
- **Tested:**
  - `test_staging_is_marked_and_hidden_from_search_engines`;
  - `test_the_staging_copy_is_anonymised`;
  - `test_the_staging_refresh_refuses_on_production`;
  - CI makes a staging copy from the production stack's real backup.

## Test counts (Week 14)

| Suite | Tests |
|---|---|
| Backend (pytest) | 683 |
| Dashboard (Vitest) | 102 |
| Browser (Playwright) | 28 |
