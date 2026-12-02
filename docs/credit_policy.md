# Lead ownership and performance credits (Week 8)

How leads get an owner, how salespeople earn credits, and why the rules are what they are.
Code: `backend/app/domain/credits.py` (the rules), `app/domain/assignment.py` (who may own a
lead), `app/services/credits.py` and `app/services/assignment.py` (applying them).
Decisions: D-045 to D-048.

## Who owns a lead

| How the lead arrives | Owner | Credited as the source |
|---|---|---|
| A customer starts the chat through a salesperson's **own WhatsApp link** or QR code | That salesperson, immediately | That salesperson, for good |
| An ad, lead form, comment or ordinary message | **Nobody**: it waits in Leads → **Unassigned** | Nobody (the business's own marketing) |
| An admin gives an unassigned lead to a salesperson | That salesperson | Unchanged |
| An admin moves a lead to another salesperson | The new salesperson | Unchanged: the source never moves |

Rules:
- **Only admins assign.** Assignments are recorded in three places, all append-only:
  - the lead's owner history (who, from whom, by whom, when, note);
  - its activity;
  - the audit log.

  The salesperson gets a "New lead for you" alert.
- **Capacity.** An admin can't give a lead to someone who already has their limit of open leads
  (default 15, set in Settings → Giving out leads, or per person on the Team page). A lead counts as
  open until it is Bought or Lost. A customer who comes through someone's own link is never refused;
  it counts towards their limit.
- **Admins don't own leads** and don't earn credits. An admin can still reply to any customer, take
  over a chat and change a lead's status.
- **When a salesperson leaves** (deactivated, or made an admin), their open leads go back to the
  queue. Their closed leads and credits stay with them.
- **A salesperson sees only their own leads**, and alerts and live updates about them. They also
  see their own performance, their link, products, and their account. Business analytics,
  settings, other people's leads and the team are admin pages.

### The own link

Each salesperson has a code (e.g. `K7MQ2X`), shown on their **My performance** page as a
`wa.me` link and a QR code. The link opens WhatsApp with a ready-made first message ending in
`(Ref: K7MQ2X)`.

How the code is used:
- **Who it attributes:** only a new customer (a phone number never seen before) whose first message
  carries an active salesperson's code becomes that salesperson's lead.
- **What it can't do:** an existing customer is never re-attributed, so a link can't be used to
  claim someone else's customer.
- **Codes that don't count:** an unknown code, a deactivated salesperson's code, or an old code
  after an admin issued a new one (Team → new code). The lead then waits for an admin as usual.
- **What the assistant sees:** the code is removed from the text the assistant answers.

The business number for the link is `WHATSAPP_DISPLAY_NUMBER` in `backend/.env`.

## How credits are earned (policy version 1)

| Rule | Points | To whom | When |
|---|---|---|---|
| Own lead qualified | +10 | the salesperson whose link brought the customer | the assistant's scoring first rates the lead warm or hot |
| Fast first reply | +3 (≤ 5 min) or +1 (≤ 60 min) | the owner | their first personal message after the lead was given to them |
| Sale | +20 | the owner | the lead is marked Bought |
| Own-lead sale bonus | +4 | the owner | the sale came through their own link |
| Sale of a colleague's lead | 15 to the owner, 5 to the originator | | the lead came through one person's link and was sold by another |
| Reversal | minus the original | whoever earned it | a sale is undone (status changed from Bought) within 30 days |

Examples:
- **Own link, sold yourself:** a customer comes through Ravi's link, qualifies, Ravi replies within
  5 minutes and sells. That's 10 + 3 + 20 + 4 = **37**.
- **Lead given by an admin:** Priya replies within the hour and sells. That's 1 + 20 = **21**.
- **Own-link lead sold by a colleague:** Ravi's link lead is moved to Priya, who sells it. Priya
  gets **15**, Ravi gets **5** (plus his 10 if it qualified).
- **Sale undone:** marked Bought by mistake, then Lost the next day. The 20 (and any bonus) is
  reversed; the reversal is visible on the statement.

**Credits** on the dashboard means the total for the period after reversals. **Rank** is among
active salespeople by credits in the same period; equal credits share a rank.

## Why these rules (research)

**Only recorded events, and an append-only ledger.** Nobody, an admin included, can add, edit or
delete points; there is no route for it. Corrections are rule-made reversal entries, and the
original stays on the statement. This follows sales-crediting practice:
- encode default rules in the system so that only true exceptions reach a person;
- log every exception;
- let salespeople audit their own credit breakdown.

You asked for the admin not to be able to interfere; here that is a property of the software,
not a policy.

**The source is locked at the first touch.** A guard recommended against "credit grabbing" is a
locked source field, set at the first meaningful touch and never edited. Here it is
`sourced_by_user_id`, set when the customer's first message arrives through a link.

**A bonus for self-sourced leads.** Companies that reward self-sourcing typically pay a 10–20%
"kicker" on self-sourced deals. We use 20%, the +4 on a +20 sale.

**But only once the lead qualifies.** A credit for every link click would reward sharing the link
with friends. Credit comes when the scoring, not the salesperson, rates the lead warm or hot.
Setting a lead to "hot" by hand earns nothing.

**Splits are fixed in advance.** When a lead changes hands, the commonly used rules are
closer-weighted splits (e.g. 75/25), written down beforehand rather than argued case by case.
Ours is 15/5 of a sale.

**Speed.** The often-cited Harvard Business Review analysis found that the odds of qualifying a
lead drop sharply within minutes; going from 5 to 10 minutes cut them substantially. Very few
companies reply within 5 minutes. Fast replies earn a little, sales earn much more: outcome over
activity. Leads given at night or before opening start their clock at the next working hour (Settings), so
nobody is penalised for sleeping.

**Symmetric clawback.** Sale credit can be reversed for a fixed period (30 days); after that it
stands. Reversals happen only by rule.

**No penalties and no activity points.** Message counts and logins earn nothing, because they are
easy to inflate. The sale is the biggest number. Slow replies show up in the reply-time figures,
not as negative points.

## What the numbers on the pages mean

**My performance** (salespeople) and **Performance** (admins, for everyone and per person). All
figures are for the chosen period of 7, 30 or 90 days.
- **Leads received:** leads given to the person in the period, split into "given by an admin" and
  "from your own link".
- **Own-link leads that qualified:** for admins, a high own-link count with few qualified can mean
  the link is being shared with people who aren't customers.
- **First reply:** from when the lead was given (moved into working hours) to the person's first
  message.
  - The page shows the median, the share within 5 minutes and the share within 60 minutes.
  - Leads still **waiting** for a first reply are counted separately, not left out.
- **Win rate:** Bought ÷ (Bought + Lost), for leads they own that closed in the period.
- **Unassigned queue (admins):** open leads with no owner, how long the oldest has waited, and the
  median time from a lead arriving to being assigned. This is the admin's own response time.

## Changing the rules later

Point values and rules live in `app/domain/credits.py`. To change them:
1. Decide the new rules and a start date with the team. Sales-compensation practice is to give
   notice and never apply changes retroactively.
2. Raise `POLICY_VERSION`, change the rules and add a DECISIONS entry.

Old entries keep their version and points: they are never recalculated.

## Sources

- [Sales Quota Crediting Rules + Edge Cases (Pulse RevOps)](https://pulserevops.netlify.app/revenue-architecture/ra0279): transfer splits, fixed splits, symmetric clawbacks, logging exceptions, credit breakdowns on statements
- [How to Incentivize Self-Sourced Deals (QuotaPath)](https://www.quotapath.com/blog/incentivizing-self-sourced-deals/): 10–20% kicker, locked source field, source-to-conversion reporting
- [Sales Rep Self-Sourcing (WorldatWork)](https://worldatwork.org/publications/workspan-daily/sales-rep-self-sourcing-an-innovative-approach-to-lead-generation): rewarding self-sourced leads, tracking them in the CRM
- [Best Practices for Sales Credits (Oracle)](https://docs.oracle.com/en/cloud/saas/sales/fastg/best-practices-for-sales-credits.html): revenue splits total 100%, locking the credit owner
- [Lead response time study (Workato, citing Harvard Business Review)](https://workato.com/the-connector/lead-response-time-study): odds of qualifying fall sharply after 5 minutes; under 1% of companies reply within 5 minutes
- [Sales leaderboards (Salesforce)](https://www.salesforce.com/blog/sales-leaderboard/): leaderboards as motivation
