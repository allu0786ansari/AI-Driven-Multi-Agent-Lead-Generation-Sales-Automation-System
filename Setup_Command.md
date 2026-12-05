# Setup_Command: install and test Lead desk on a new computer, from beginning to end

This guide is for someone who has **just downloaded the project as a zip** and wants to install it
and test it on their own computer. Follow it from top to bottom, one block at a time. There is no
need to read the week-by-week build log (docs/RUNLOG.md).

Everything here runs in **test mode**:
- you don't need a Meta (WhatsApp, Instagram, Facebook) account;
- you don't need an AI model or any paid service;
- nothing is sent to real customers.

Customer messages are simulated by a script, and the assistant answers from the sample product list.

The commands are for **Windows 10 or 11** (PowerShell). On macOS or Linux, use the same steps with the
small changes listed in [macOS and Linux](#macos-and-linux).

**Time:** about 30 minutes, most of it downloads. The automatic tests add about 5 minutes.

**The test account** used throughout:

| Email | Password |
|---|---|
| `owner@store.test` | `sandbox-pass-123` |

---

## Contents

0. [Install the tools (once per computer)](#0-install-the-tools-once-per-computer)
1. [Unzip and open PowerShell in the project folder](#1-unzip-and-open-powershell-in-the-project-folder)
2. [Backend: Python environment and packages](#2-backend-python-environment-and-packages)
3. [The settings file (.env)](#3-the-settings-file-env)
4. [Database, test account and products](#4-database-test-account-and-products)
5. [Backend tests](#5-backend-tests)
6. [Dashboard: packages, tests and build](#6-dashboard-packages-tests-and-build)
7. [Start the server and sign in](#7-start-the-server-and-sign-in)
8. [Fill it with demo customers](#8-fill-it-with-demo-customers)
9. [Browser tests (automatic)](#9-browser-tests-automatic)
10. [Try it by hand](#10-try-it-by-hand)
11. [Stop, start again, start from scratch](#11-stop-start-again-start-from-scratch)
12. [Other options](#12-other-options): Docker instead of steps 2-7, and a real AI model

Then: [macOS and Linux](#macos-and-linux), [Troubleshooting](#troubleshooting),
[How this guide was checked](#how-this-guide-was-checked).

---

## 0. Install the tools (once per computer)

| Tool | Version | Where to get it | Notes |
|---|---|---|---|
| **Python** | **3.13** recommended; 3.11, 3.12, 3.14 and 3.15 also work. **Not 3.10 or older** | https://www.python.org/downloads/ | In the installer, tick **"Add python.exe to PATH"**. Keep "py launcher" ticked |
| **Node.js** | **24 LTS** (22.12 or newer works) | https://nodejs.org/ | Default options. Includes `npm` |
| A browser | Chrome or Edge | | For the dashboard |

You also need about 2 GB of free disk space and an internet connection for the downloads.

After installing, **close and reopen PowerShell** so it finds the new tools. Then check them:

```powershell
py -3.13 --version
node --version
npm --version
```
You should see `Python 3.13.x`, `v24.x.x` (or `v22.12` or newer), and a version number for npm.

If you have a different version (3.11, 3.12, 3.14 or 3.15), write it instead wherever this guide
says `py -3.13`: for example `py -3.15`. `py --list` shows the versions installed.

---

## 1. Unzip and open PowerShell in the project folder

1. **Unzip.** Right-click the zip file, choose **Extract All...**, and extract it to a short path,
   for example `C:\lead-desk`.

   A short path avoids Windows' 260-character limit on file paths, which the dashboard's packages
   can hit when the folder is deep inside Downloads.

2. **Find the project folder.** It is the folder that directly contains `backend`, `frontend`,
   `docs` and `README.md`.

   Extract All often puts the files one level down: for example
   `C:\lead-desk\lead_gen_agent\` (the zip that was sent to you) or
   `C:\lead-desk\AI-Driven-Multi-Agent-Lead-Generation-Sales-Automation-System-main\` (a zip
   downloaded from GitHub). Use whichever folder has `backend` and `frontend` in it.

   **Below, `C:\lead-desk` means that folder.** If yours is one level down, use its full path
   instead: for example `cd C:\lead-desk\lead_gen_agent\backend` where the guide says
   `cd C:\lead-desk\backend`. Or move the inner folder's contents up to `C:\lead-desk`.

3. **Open PowerShell.** Start menu → type **PowerShell** → open **Windows PowerShell** (a normal
   window; you don't need "Run as administrator"). Then go to the project folder:

   ```powershell
   cd C:\lead-desk
   Get-ChildItem
   ```
   The list must include `backend`, `docs` and `frontend`.

4. **Allow PowerShell to run local scripts** (once per Windows user). Python's environment and npm
   both need this:

   ```powershell
   Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
   ```
   If it asks "Do you want to change the execution policy?", type `Y` and press Enter. If it says
   the setting is controlled by your organisation, see [Troubleshooting](#troubleshooting).

---

## 2. Backend: Python environment and packages

Run these from the project folder:

```powershell
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python --version
python -m pip install --upgrade pip
pip install -r requirements-dev.lock
```

- `py -3.13 -m venv .venv` creates a private Python environment in `backend\.venv`. It takes a few
  seconds and prints nothing.
- After `Activate.ps1`, the prompt starts with **`(.venv)`**. Every Python command in this guide
  needs that. In a new PowerShell window, activate it again (step 7 shows how).
- `python --version` must say **Python 3.11 to 3.15**. If it says 3.10 or older, the environment
  was made with the wrong Python. Delete it with `Remove-Item -Recurse -Force .venv`, then start
  this step again with `py -3.13`.
- The last command takes 1-3 minutes and ends with `Successfully installed ...` and a long list
  of package names.

`requirements-dev.lock` installs the **exact versions that were tested**, on Windows, macOS and
Linux. It contains the product's packages (`requirements.txt`) and the test tools
(`requirements-dev.txt`). Don't use `requirements.lock` here; that one is for the Docker image.

---

## 3. The settings file (.env)

The server reads its settings from `backend\.env`. Start from the example file:

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
notepad .env
```

The `python -c` line prints a long random string (64 characters). This is your sign-in secret.
Select it in PowerShell and copy it (right-click usually copies).

Notepad opens `.env`. **Change these three lines**, then save (Ctrl+S) and close Notepad:

| Find the line | Change it to |
|---|---|
| `JWT_SECRET=change-me-in-env` | `JWT_SECRET=` followed by the string you just copied |
| `META_APP_SECRET=change-me-in-env` | `META_APP_SECRET=sandbox-secret` |
| `META_VERIFY_TOKEN=change-me-in-env` | `META_VERIFY_TOKEN=sandbox-verify-token` |

Why these three:
- `JWT_SECRET` signs everyone's sign-ins.
- The other two are what the simulated "Meta" messages are signed with. The browser tests in step 9
  expect `sandbox-secret`.

Leave everything else as it is. The example file is already in test mode:
- `LLM_PROVIDER=fake`: answers come from the product list, no AI model needed;
- `META_API_MODE=fake`: nothing is sent to WhatsApp, Instagram or Messenger;
- `ALERTS_MODE=log`: alerts appear on the dashboard, nobody is emailed.

`.env` holds secrets. Never send it to anyone or upload it.

---

## 4. Database, test account and products

Still in the `backend` folder, with `(.venv)` showing:

```powershell
python -m alembic upgrade head
python -m scripts.create_user --email owner@store.test --name Owner --business-name "Sharma Kitchen Store" --password sandbox-pass-123
python -m scripts.load_catalog
```

**What you should see:**
- **The first command** creates the database `backend\data\app.db`. It prints one line per
  database version. The last is:
  `Running upgrade 0013 -> 0014, user_sessions, error_groups, error_events, perf_buckets ...`
- **The second command** prints:
  `Created user owner@store.test (admin of a new business, business_id=...)`.
- **The third command** prints:
  ```
  ...catalog.sample.json: 8 products are valid.
  Imported: 8 created, 0 updated, 0 unchanged.
  Search index (hashing-v1-512): 8 embedded, 0 unchanged.
  ```

The test account is an **admin** of the business "Sharma Kitchen Store". The products are 8 sample
kitchen appliances (mixer grinders, air fryers, a kettle ...).

---

## 5. Backend tests

```powershell
python -m pytest
```

This takes about 4 minutes. Rows of dots appear while it runs. The last line must say
**`682 passed in ...`**. The tests use their own temporary databases, so your `app.db` is not
touched.

---

## 6. Dashboard: packages, tests and build

```powershell
cd ..\frontend
npm ci
npm test
npm run build
```

**What you should see:**
- **`npm ci`** (1-2 minutes): `added 150 packages ...` and `found 0 vulnerabilities`. Warnings
  marked `npm warn` are fine.
- **`npm test`**: `Test Files  7 passed (7)` and `Tests  102 passed (102)`.
- **`npm run build`**: ends with `✓ built in ...`. This writes the finished dashboard to
  `frontend\dist`, which the server shows to the browser.

---

## 7. Start the server and sign in

```powershell
cd ..\backend
python -m uvicorn app.main:app
```

The window now belongs to the server. **Leave it open.** Everything happens while it runs.

You should see `Application startup complete.` and
`Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)`.

Lines with `WARNING ... setup:` above it are normal in test mode. They list what is still to set up
before real customers can use it: test mode, the test model, no off-site backups, alerts only in
the log, and no uptime monitor.

Now open **http://127.0.0.1:8000** in Chrome or Edge and sign in with `owner@store.test` /
`sandbox-pass-123`. An admin starts on the **Overview** page. Click **Leads**.

The Leads page is still empty. Next you fill it.

**Opening another PowerShell window for the project** (needed in steps 8 and 9):
```powershell
cd C:\lead-desk\backend
.\.venv\Scripts\Activate.ps1
```

---

## 8. Fill it with demo customers

Open a **second** PowerShell window and run:

```powershell
cd C:\lead-desk\backend
.\.venv\Scripts\Activate.ps1
python -m scripts.simulate demo
```

It sends 14 simulated messages, signed exactly as Meta signs them: WhatsApp messages, Instagram
comments and DMs, a Facebook comment, a Messenger chat, an ad lead form and a spam comment. Each line
ends with `-> 200 {"stored":1,"duplicates":0,"skipped":0}`.

Wait about 5 seconds and refresh the browser. The Leads page opens on **Needs you**: 4 customers
waiting for a person (Rahul Sharma, Lakshmi R, Arjun Mehta, meena.cooks). Click the **All** tab to
see all **8**:
- Arjun Mehta
- Vikram Nair
- Lakshmi R
- Rahul Sharma
- meena.cooks
- Form Lead 0111
- an Instagram customer and a Messenger customer who wrote without a name

The spam comment is filtered out.

Keep this second window open. It is the "customer's phone" for the rest of the test.

---

## 9. Browser tests (automatic)

This step is optional, but recommended. It is best done now, on fresh demo data. 28 tests click
through the dashboard in a real Chrome and check:
- signing in, inviting a person, forgot password and change of email (through the test mailbox);
- the Overview, signing out another device, downloading your data, error tracking and performance;
- the leads inbox and replying;
- products, settings, the team and the audit log;
- the System page and the go-live checklist;
- every page at 8 screen sizes, from a 320 px phone to a 1920 px monitor;
- accessibility (WCAG 2.2 AA) on every page.

The server must still be running (step 7). Open a **third** PowerShell window:

```powershell
cd C:\lead-desk\frontend
npx playwright install chromium
npm run e2e
```

- `npx playwright install chromium` downloads a test copy of Chromium (about 150 MB), once per
  computer.
- `npm run e2e` takes about 4-6 minutes. It ends with **`28 passed`**.

The tests leave changes you will see in step 10:
- Vikram Nair's personal data is erased (the "erase on request" test);
- meena.cooks is marked as bought;
- a salesperson "Ravi E2E", an invited person and a test product are added.

To try step 10 on untouched data, [start from scratch](#11-stop-start-again-start-from-scratch)
first and load the demo again (step 8).

---

## 10. Try it by hand

The server runs in the first window. The second window is the customer.

1. **Leads.** Click **Arjun Mehta**. You see:
   - the conversation (he came from a Click-to-WhatsApp ad, asked about a product, gave his
     details and agreed to offers);
   - the assistant's replies;
   - his score, **88 Hot**, with the reasons (+20 wants the product, +15 buying this month ...);
   - a box to answer him yourself.

2. **Be a customer.** In the second window:
   ```powershell
   python -m scripts.simulate whatsapp --text "What is the price of the air fryer?"
   ```
   Within a few seconds, **Test Customer** appears at the top of the **All** tab. Open it. The assistant has
   answered:
   ```
   Here are the options that match:
   • CrispAir 4.2L Digital Air Fryer – ₹4,999 (in stock)
   • CrispAir 6L Air Fryer with Window – ₹6,799 (in stock)
   How many would you need?
   ```

3. **Answer as the salesperson.** On that lead, type a message in the box at the bottom and press
   **Send**.
   - Sending pauses the assistant for this customer.
   - In test mode the message is recorded, not sent; it shows in the conversation.

4. **More customers.** `python -m scripts.simulate --list` lists every scenario. For example:
   - `python -m scripts.simulate wa-hot`: a customer ready to buy, which raises an alert;
   - `python -m scripts.simulate ig-comment`: an Instagram comment, answered by DM;
   - `python -m scripts.simulate stop`: a customer who writes STOP and is never messaged again.

5. **Alerts.** Hot leads, customers who need a person, and problems (the number next to Alerts
   counts the unread ones). After `wa-hot` there is a "🔥 Hot lead" alert.

6. **Products.** The 8 sample products. Try **Import** with your own CSV, or edit a price.

7. **Team → Add a person.** Enter a name and an email (for example `priya@store.test`). Choose
   *Salesperson* and **Send an invitation email**, then **Add**.

   In test mode emails are not sent: they wait in the **test mailbox**. Open a
   **private/incognito window** at http://127.0.0.1:8000/mailbox, type `priya@store.test`, and
   open the invitation's link. Choose a password: **at least 15 characters** (a short phrase such
   as `blue kettle market monsoon` works); the bar under it shows how strong it is. A salesperson
   sees only their own leads and fewer pages.

   **Forgot password:** sign out, click **Forgot password?**, enter `priya@store.test`. The mailbox
   now has a 6-digit code; type it on the reset page with a new password.

   (The other choice, **Make a temporary password**, shows a password once, to give in person.)

8. **Analytics.** Leads by source, replies, costs, and "Before and now". To fill "Before and now",
   first enter some numbers under **Settings → Before automation**.

9. **Settings.**
   - **System** shows every health check in plain words.
   - **Go-live checklist → Run the checks** lists what is missing for real customers, each with
     how to fix it. In test mode it is mostly red; that is expected.
   - The other sections are the business's own rules: questions and scoring, who gets which
     leads, follow-ups, reply texts, WhatsApp templates, message prices, who gets alerts, how long
     to keep customer data.

10. **Audit log.** Every sign-in, team change and setting change, with who did it.
    - The green line at the top, **"Intact: ... entries checked"**, shows that nobody has changed
      the log behind the dashboard's back.
    - **Export CSV** downloads it.

11. **Activity.** Every webhook the server received from "Meta", and what happened to it.

12. **Privacy.** http://127.0.0.1:8000/privacy is the public privacy notice, written from the
    settings. Fill in **Settings → Privacy notice** and see it change. On a lead, an admin can
    **Download their data**.

13. **Overview, devices, errors** (Week 14).
    - **Overview** (the first page for admins) lists what needs you now, today's numbers, the team
      and the system.
    - **You page → Where you're signed in:** open http://127.0.0.1:8000 in a second browser (or a
      private window), sign in, and the list shows two devices. **Sign out** the other one, then
      refresh that window: it is back at the sign-in page.
    - **You page → Download my data** and the theme (light, dark, like the device).
    - **Settings → Errors** and **Settings → Performance:** every error, grouped, and how fast the
      dashboard answers. **Settings → Export data** downloads everything as a ZIP.

14. **On a phone.** Make the browser window narrow (or press F12 → device toolbar). The navigation
    moves to the bottom, as on a phone.

    Real phone notifications need the server on **https**, so they cannot be tried on
    `127.0.0.1`. See docs/deployment.md, "Phone notifications".

Day-to-day guides: [docs/guide_salesperson.md](docs/guide_salesperson.md) and
[docs/guide_admin.md](docs/guide_admin.md).

---

## 11. Stop, start again, start from scratch

**Stop the server:** click its window and press **Ctrl+C**.

**Start it again later** (your data is kept in `backend\data\app.db`):
```powershell
cd C:\lead-desk\backend
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app
```
There is no need to repeat steps 2-6.

**Start from scratch** (an empty database, the same settings). Stop the server first, then:
```powershell
cd C:\lead-desk\backend
.\.venv\Scripts\Activate.ps1
Remove-Item data\app.db*
python -m alembic upgrade head
python -m scripts.create_user --email owner@store.test --name Owner --business-name "Sharma Kitchen Store" --password sandbox-pass-123
python -m scripts.load_catalog
```
Then start the server (step 7) and load the demo customers (step 8).

Delete only `data\app.db*`. The `data` folder also holds the sample catalog and test data.

**Remove everything:** stop the server and delete the project folder. Nothing was installed
outside it, apart from Python, Node.js and Playwright's test browser.

---

## 12. Other options

### Docker Desktop instead of steps 2-7

This option needs neither Python nor Node.js on the computer. It runs the product the way a server
would: in **production mode**, where the API documentation page is switched off and an unsafe
setting stops it from starting. The automatic tests (steps 5, 6 and 9) are not part of it.

1. Install **Docker Desktop** (https://www.docker.com/products/docker-desktop/) and start it. Wait
   until it says "Engine running".

2. In PowerShell, in the project folder (step 1), make the settings file and a random secret:
   ```powershell
   cd C:\lead-desk
   Copy-Item backend\.env.example backend\.env
   $b = New-Object byte[] 48; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); [Convert]::ToBase64String($b)
   notepad backend\.env
   ```

3. In Notepad, make the three changes from step 3, using the string just printed as `JWT_SECRET`.
   Also find these lines near the middle and remove the `# ` at their start:
   ```
   INITIAL_USER_EMAIL=owner@store.test
   INITIAL_USER_PASSWORD=sandbox-pass-123
   INITIAL_BUSINESS_NAME=Sharma Kitchen Store
   ```
   Change the values to the ones shown here. Then save and close.

4. Build and start it. The first time takes 5-10 minutes:
   ```powershell
   docker compose up -d --build
   docker compose logs app
   ```
   Among the lines (the `[bootstrap] warning: ...` ones are normal in test mode):
   ```
   [bootstrap] database is up to date
   [bootstrap] created the first account (admin): owner@store.test
   [bootstrap] loaded the catalog from /app/backend/data/catalog.sample.json: ...
   [bootstrap] starting the server on port 8000
   INFO:     Uvicorn running on http://0.0.0.0:8000 (Press CTRL+C to quit)
   ```
   If the log says `cannot start: ...`, fix that line in `backend\.env` and run
   `docker compose up -d` again.

5. Load the demo customers and open the dashboard:
   ```powershell
   docker compose exec app python -m scripts.simulate demo
   ```
   Then open **http://127.0.0.1:8000** and continue with [step 10](#10-try-it-by-hand). Put
   `docker compose exec app` in front of every `python -m scripts...` command there.

6. **Stop:** `docker compose down`. The data is kept and comes back with `docker compose up -d`.
   **From scratch:** `docker compose down -v` deletes the data too.

Port 8000 can be used by only one of them at a time: stop the step 7 server before starting
Docker, or the other way round.

### A real AI model (Ollama)

Test mode answers from the product list only. To try real AI answers:
1. Install Ollama from https://ollama.com.
2. In PowerShell, run `ollama pull llama3.1:8b`. It downloads about 5 GB.
3. In `backend\.env`, set `LLM_PROVIDER=ollama`, then restart the server.

On a computer without a graphics card each answer takes 20-60 seconds. Choosing the model for a real
shop is covered in docs/go_live.md, step 3.

Going live with real customers (Meta accounts, a server with https, alerts by email): see
**[docs/go_live.md](docs/go_live.md)**.

---

## macOS and Linux

Use the same steps in **Terminal**, with these differences:

| Step | Windows (PowerShell) | macOS / Linux |
|---|---|---|
| 0 | Python from python.org | macOS: python.org installer or `brew install python@3.13 node@24`. Ubuntu 24.04: `sudo apt install python3 python3-venv` (gives 3.12), Node.js 24 from nodejs.org or NodeSource |
| 0 | `py -3.13 --version` | `python3.13 --version` (or `python3 --version` if that is 3.11-3.15) |
| 1 | Extract All, `Set-ExecutionPolicy ...` | `unzip <file>.zip -d ~/lead-desk`. No execution policy step |
| 2 | `py -3.13 -m venv .venv` | `python3.13 -m venv .venv` (or `python3 -m venv .venv` if `python3` is 3.11-3.15) |
| 2 | `Remove-Item -Recurse -Force .venv` | `rm -rf .venv` |
| 2, 7, 8, 11 | `.\.venv\Scripts\Activate.ps1` | `source .venv/bin/activate` |
| 3 | `Copy-Item .env.example .env` | `cp .env.example .env` |
| 3 | `notepad .env` | `nano .env` (Ctrl+O, Enter to save; Ctrl+X to close), or `open -e .env` on macOS |
| 6, 7 | `cd ..\frontend`, `cd ..\backend` | `cd ../frontend`, `cd ../backend` |
| 9 | `npx playwright install chromium` | Linux: `npx playwright install --with-deps chromium` (asks for your password to install system libraries) |
| 11 | `Remove-Item data\app.db*` | `rm -f data/app.db*` |
| Docker secret | the `$b = New-Object ...` line | `python3 -c "import secrets; print(secrets.token_urlsafe(48))"` |

Paths such as `C:\lead-desk\backend` become `~/lead-desk/backend` (or wherever you unzipped it).

---

## Troubleshooting

| What you see | What to do |
|---|---|
| `py : The term 'py' is not recognized` | Python is not installed, or PowerShell was open during the install. Reinstall from python.org with "Add python.exe to PATH" and the py launcher ticked, then open a new PowerShell |
| `No suitable Python runtime found` after `py -3.13` | That version is not installed. `py --list` shows the ones you have; use any of 3.11 to 3.15 (`py -3.15`, say) |
| `pip install` says `Could not find a version that satisfies the requirement ...` or `No matching distribution found for ...`, often after `Ignored the following versions that require a different python version` | The environment's Python is too old (3.10 or older). Check `python --version` with `(.venv)` showing. Then `Remove-Item -Recurse -Force .venv` and redo step 2 with `py -3.13` |
| `ERROR: pip's dependency resolver does not currently take into account all the packages that are installed ... but you have ... which is incompatible` | The packages went into your main Python (or Anaconda), not into `.venv`, and clash with another project's packages. Make sure the prompt starts with `(.venv)` (activate it as in step 2), then run `pip install -r requirements-dev.lock` again. Your other projects are not affected by `.venv` |
| `pip install -r requirements.txt -r requirements-dev.txt` fails or picks different versions | Install the tested versions instead: `pip install -r requirements-dev.lock` (step 2) |
| An error about `uvloop` on Windows | You installed `requirements.lock` (for Docker only) from an older copy. Use `pip install -r requirements-dev.lock` |
| `python` opens the Microsoft Store | You ran `python` before activating `.venv`. Activate it (step 7, last block), or turn off Settings → Apps → Advanced app settings → App execution aliases → python.exe |
| `Activate.ps1 cannot be loaded because running scripts is disabled` (also `npm.ps1`) | Run the `Set-ExecutionPolicy` line from step 1. If your organisation blocks it, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` in each new window instead |
| `pip install` fails with `Microsoft Visual C++ 14.0 is required` or `Failed building wheel` | A package had to be compiled because there is no ready-made one for your Python. Use 64-bit Python 3.13 from python.org (on a Windows ARM laptop: 3.13 or newer) |
| `Database tables not found or out of date. Run: alembic upgrade head` | Run `python -m alembic upgrade head` in the `backend` folder |
| `Password ...` refused by `create_user` | Use the password from this guide, or one of 15-128 characters that is not a common password and not the email |
| After signing in you see "Overview", not the leads | Week 14: admins start on the Overview. Click **Leads** in the menu |
| A yellow "Staging" bar at the top | `APP_ENV=staging` is set in backend\.env. For the office PC use `development` (the default) |
| A new password is refused with "at least 15 characters" | New passwords need 15 or more (Week 13). Use a short phrase of 3-4 words. Existing passwords keep working |
| An invitation or reset code doesn't appear | In test mode it is in the test mailbox: http://127.0.0.1:8000/mailbox. Wait up to 5 seconds (the worker sends it) and press **Refresh** |
| `Too many requests` | Forgot password and codes are limited (5 an hour per email). Wait, or start from scratch (step 11) |
| `npm ci` fails with `EBADENGINE` or a syntax error | Node.js is too old. Install Node.js 24 LTS |
| `npm ci` fails with `ENAMETOOLONG` or a path error | The folder is too deep. Move the project to `C:\lead-desk` (step 1) |
| The browser shows `{"detail":"Not Found"}` at http://127.0.0.1:8000 | The dashboard was not built. Run `npm run build` in `frontend` (step 6), then restart the server |
| `[Errno 10048]` or `address already in use` | Something else uses port 8000: another server window, or Docker. Close it, or run `python -m uvicorn app.main:app --port 8001` and open http://127.0.0.1:8001 (add `--url http://127.0.0.1:8001` to the simulate commands) |
| `Cannot reach http://127.0.0.1:8000. Is the server running` | Start the server (step 7) and keep its window open |
| simulate prints `-> 401` or `-> 403` | `META_APP_SECRET` in `.env` changed after the server started. Restart the server |
| Leads page stays empty after `simulate demo` | Click the **All** tab. Wait 5 seconds and refresh. The server window shows any error |
| "Incorrect email or password" | Check the email and password from the table at the top. After 5 wrong tries the account is locked for 15 minutes |
| Browser tests fail at sign-in | The tests expect `owner@store.test` / `sandbox-pass-123` and `META_APP_SECRET=sandbox-secret`. Start from scratch (step 11), load the demo (step 8), and run them again |
| `npx playwright install` cannot download | A firewall or proxy blocks it. Skip step 9; the other steps don't need it |

---

## How this guide was checked

**On real Windows, on every change.** The project's GitHub checks include a "windows" job. It runs
steps 2-9 of this guide on a Windows machine, in Windows PowerShell 5.1, with Python 3.13, 3.14 and
3.15, and every run gives:
- the install from `requirements-dev.lock`, with `pip check` clean;
- the database, the account and the catalog;
- `682 passed` (backend), `102 passed` (dashboard) and the build;
- 8 demo customers and `28 passed` (browser tests).

The only stand-in is Notepad: the three `.env` edits are made by a script.

**By hand, from the zip:**

On 4 December 2026, this file was followed command by command, in order, on a clean Linux machine:
- from a zip of the repository, extracted into an empty folder;
- with Python 3.13, Node.js 22 and new, empty `.venv` and `node_modules` folders;
- in **PowerShell 7** (with the Windows commands as written), and again in **bash** with the
  [macOS and Linux](#macos-and-linux) changes.

**Results, in both runs:**
- all 12 database versions applied;
- the account and the 8 products created;
- `576 passed` (backend; 577 since the Windows fix), `69 passed` (dashboard), and the build OK;
- the server started, and the demo loaded 8 customers;
- the air-fryer question was answered as shown in step 10;
- `16 passed` (browser tests);
- start from scratch worked.

In the PowerShell run, the hands-on checks in step 10 matched too: Arjun Mehta at 88 Hot, the
`wa-hot` alert, and the audit line "Intact".

The Docker option was checked as far as that machine allowed. Docker Hub was blocked there, so the
image could not be built. Two checks cover it instead:
- The container's own start command (`python -m scripts.bootstrap serve`) was run in production
  mode with the `backend\.env` from the Docker steps (secret made by the PowerShell line). It
  created the account and loaded the 8 products, and the demo loaded 8 customers.
- Building the image and running it is tested on every change by the project's GitHub checks (the
  "docker" job).

**What could not be run on Linux** (the Windows job above covers Windows PowerShell 5.1 and the
Windows install):
- the Windows installers;
- Notepad (the same three lines were changed with a text editor);
- `npx playwright install` (that machine already had Chromium; on a normal computer it downloads,
  as it does in the project's GitHub checks);
- the Ollama option.

