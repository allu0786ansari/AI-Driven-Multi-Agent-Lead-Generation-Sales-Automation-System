# Lead desk: a guide for admins

What an admin does daily, weekly and when something changes. Setup and going live:
[go_live.md](go_live.md). The server: [deployment.md](deployment.md).

## Every day (10 minutes)

0. **Overview** (Week 14, where you land after signing in): the top lists what needs you now:
   leads waiting for an owner, hot leads nobody answered, people at their limit, new errors, slow
   answers. Each line opens the right page.
1. **Leads -> Unassigned:** give new leads to salespeople ("Give to..."). The list suggests whoever
   has the most room. Nobody can be given more open leads than their limit.
2. **Alerts:** anything "Not delivered" (the reason is in the alert) and system alerts (gear icon).
3. **Settings -> System:** everything green? The line "Before real customers use it" should be
   empty once you are live.

## Every week

- **Performance:** credits, sales, reply times per person; the queue's waiting time.
- **Analytics:** leads per day, from lead to sale, first reply, and **Before and now** against the
  figures you entered.
- **Analytics -> Costs** against Meta's invoice (monthly).
- **Settings -> Errors:** anything open? Mark fixed ones resolved (you are told if they come back)
  and ignore what is not worth fixing. **Settings -> Performance:** is 95% of answers still well
  under a second, and how fast is the AI model?
- **Audit log:** a quick look at settings, team and lead-owner changes. Keep the **weekly
  fingerprint email**: it proves later that the log was not rewritten.

## Every month

- **The restore drill** (deployment.md, 5 minutes): proves the off-site backups can be read.
- **Update:** `python3 deploy/update.py` on the server, or let CD do it (deployment.md, "CI/CD":
  staging first, then production with your approval). It rolls itself back if anything goes
  wrong; if a problem shows up later, `python3 deploy/update.py --rollback` goes back one version
  and keeps the data.
- **Settings -> Go-live checklist:** run it again after any change to Meta, tokens or the server.

## The team

- **Team -> Add person:** by default they get an **invitation email** and choose their own
  password (the link works once, for 3 days). The list shows "Invited" until they accept;
  **Send again** or **Cancel invitation** there. The alternative, and the only one until email is
  set up, is a **temporary password**, shown once: give it to them in person.
- **Forgot password:** people reset it themselves from the sign-in page with an emailed code. You
  can also **Email a reset code** from their row, or give a **Temporary password**.
- **A wrong email:** edit it on the person. Both addresses are told and they are signed out.
- **Leaving or on leave:** switch the person off (they are signed out at once, and their open leads
  go back to Unassigned). **Unlock** if they were locked out by wrong passwords.
- **Limits:** Settings -> Giving out leads (default), or per person on the Team page.
- **History** on a person: everything that happened to their account.
- **Devices** (Week 14): the Team page says on how many devices each person is signed in; open
  **devices** to sign them out of one (a lost phone, a shared shop PC) or all.
- **Delete account** (Week 14): for someone who left for good and asks for their data to go. Their
  name, email and phone are removed and their open leads go back to the queue; what they did
  stays in the records as "Deleted user". Deactivating is enough otherwise, and can be undone.
- Keep **two admins**.

## Settings that matter most

| Section | What |
|---|---|
| Business | The name the assistant uses for the shop |
| Questions and scoring | What makes a lead warm or hot |
| Follow-ups | When quiet customers get a reminder, and the offer text |
| WhatsApp templates | Must match what Meta approved; the page warns if not |
| Message prices | From Meta's rate card, for the cost figures |
| Who gets alerts | Admins copied on hot leads, the shop's own address |
| Customer data | How long to keep customers who stop writing |
| Privacy notice | Who customers contact about their data; shown at `/privacy` |
| Before automation | Your figures from before, for comparison |
| Go-live checklist | Is everything connected and working |
| System | How the server is doing right now |
| Errors | Every error, grouped; resolve or ignore (Week 14) |
| Performance | Response times, slowest parts, AI model speed, page loads (Week 14) |
| Export data | Everything the business holds, as a ZIP of CSV files (Week 14) |

## When a customer asks for their data

Open the lead -> **Download their data** (a JSON file with the record, messages, consent and
history). Send it to them. Answer every privacy question or complaint within 90 days; the contact
is in Settings -> Privacy notice.

## When a customer asks to be forgotten

Open the lead -> **Erase personal data**. It cannot be undone; the anonymous figures stay. Older
backups keep the data until they are replaced (14 days locally, 30 off-site).

## If something goes wrong

| Seen | Do |
|---|---|
| A system alert: off-site backup failed | Settings -> System says why (drive missing, wrong key, bucket); fix in backend/.env |
| A system alert: errors piling up | Settings -> System lists them; send the trace IDs to whoever maintains the server |
| A system alert: "New error: ..." | Settings -> Errors -> open it: where, who, how often, the details. Send them to whoever maintains the code; mark it resolved once fixed |
| A system alert: "The dashboard is slow" | Settings -> Performance: which part, since when. Usually the AI model or a full disk |
| A system alert: "Customers' messages are waiting" | Settings -> System: is the background work and the AI model working? Restart the server if it is stuck |
| A new version misbehaves | `python3 deploy/update.py --rollback` on the server (or on staging first), deployment.md "Updating" |
| A system alert: audit log changed | Someone with server access edited the database: compare with a backup and the fingerprint emails, check who has access |
| The uptime monitor says the server is down | Restart the server; if it doesn't come back, `... logs app` says why |
| Invitations or reset codes don't arrive | Settings -> Go-live checklist -> Account emails; check SMTP in backend/.env and the spam folder |
| Customers complain about slow answers | Settings -> Go-live checklist -> AI model shows the speed; a faster model or WORKER_CONCURRENCY |
