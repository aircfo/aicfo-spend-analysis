# aicfo-spend-analysis — design

**Status:** approved 2026-10-27; v0.3.3 released. v0.3.0 was the first as a Claude plugin. The v0.3.0 scripts it replaces live in `legacy/` until the cut-over checks a real month against them.

`aicfo-spend-analysis` is a small open-source tool, built on Ramp, that tells a company where its AI money went and where spending is heading. It reads the AI spend Ramp already collects through the Admin keys plugged into Ramp, so Ramp holds the keys and the tool never does. It runs without Claude. The `ai-spend-analysis` Claude skill ships beside it in this repo, which installs as one plugin; the skill is a thin layer that fetches the data, runs the tool and shows the results.

## What it does

The whole tool, in five sentences:

1. Each month it answers two questions about a company's AI spend: where did it go, and where is it heading?
2. It reads data the company already has: API spend for Anthropic and OpenAI and the people list from Ramp, plus each person's extra usage from the claude.ai spend export.
3. Every dollar goes to a person and a team; anything it can't place shows as Unassigned with the reason, so every dollar is accounted for.
4. It projects where this month will land and what next month will cost, and flags any day that spikes.
5. Claude fetches the data and shows the results; the math is an open-source Python tool anyone can run on their own files, and each new vendor is a small add-on.

```mermaid
flowchart LR
  ramp["<b>Ramp</b><br/>API spend by key, Anthropic and OpenAI;<br/>people and teams"] --> tool
  export["<b>claude.ai spend export</b><br/>each person's extra usage"] --> tool
  people["<b>People file</b><br/>seat types, added by hand"] --> tool
  tool["<b>aicfo-spend</b><br/>1. assign every dollar to a person and a team<br/>2. project the month and flag spikes"] --> went["<b>Where it went</b><br/>by team, person, product and model,<br/>with Unassigned and its reason"]
  tool --> heading["<b>Where it's heading</b><br/>this month and next, and spike alerts"]
```

Claude gathers the inputs and presents the answers; the open-source tool does the two steps in the middle.

**What a month looks like** (made-up numbers):

| Team | Seats | Extra usage | API | Total |
| --- | --- | --- | --- | --- |
| Engineering | $600 | $820 | $410 | $1,830 |
| Sales | $300 | $95 | $0 | $395 |
| Unassigned | $0 | $40 | $25 | $65 |
| **Total** | **$900** | **$955** | **$435** | **$2,290** |

- **Unassigned:** $40 of extra usage from someone with no team on the people list, and $25 from an API key with no team.
- **Forecast:** this month is on pace for $2,400, 5% above last month.
- **Alerts:** one spike, Engineering's API spend on the 14th at three times a normal day, drafted for someone to send.

Claude shows this as a dashboard page in tabs, with the seats roster in its Settings, which editors see; the tool itself writes the same numbers to plain files.

**Words used here**

- **Seat:** the flat monthly fee for one person's plan, such as Claude Team or ChatGPT Business.
- **Extra usage:** what a person spends beyond what their seat includes.
- **API spend:** pay-per-use charges when software calls a model with an API key.
- **Admin key:** an organization-level key that can read the usage bill. It can also manage the account, so Ramp keeps it, not the tool.
- **Team:** a group of people for reporting; Ramp calls it a department.

## Done when

v1 is done when these three things are true. The first two are commands that print a result; the third is checked on the pull request.

1. **September matches the dashboard.** `aicfo-spend report 2026-09` gives the same seats, extra usage and API totals for airCFO, the first install, as the v0.3.0 dashboard, within $1 a line, after those numbers have been reviewed by hand.
2. **The forecast is scored.** `aicfo-spend forecast --as-of 2026-08-31 --score 2026-09` prints how far the forecast was from September's actual total, in dollars and percent. No target is set, because one month of history is too thin to set one.
3. **A second vendor fits.** OpenAI's API spend and real ChatGPT seats show up beside Anthropic's, and the pull request that adds them changes only OpenAI's folder.

**Not in v1:** companies not on Ramp (described under Inputs, built later), a FOCUS export, budgets, department-head sign-off, an accounting-system tie-out, splitting a shared key, currencies other than USD, a web UI, and sending anything (alerts and summaries are drafts).

## Setup in stages

Setup used to need everything before it showed anything: seat prices, the roster and the claude.ai export all came before the first page. Now it runs in stages, each ending in a published dashboard, and only the first is needed.

| Stage (`id`) | Done when the folder holds | What it adds |
| --- | --- | --- |
| Ramp (`ramp`) | a saved Ramp API-spend download and a saved Ramp people list | API spend by key, person and team, with this month's pace |
| Claude usage export (`usage_export`) | any saved claude.ai spend export | each person's extra usage, and who uses Claude |
| Seat prices (`seat_prices`) | a priced seat type in settings | what seats cost each month |
| Teams and seats (`roster`) | a `people.csv` row that holds a seat settings price | seat costs on the right team, and unused seats |
| Bills (`bills`) | a charge in `bills.csv` | the check against what the vendors charged |
| Daily refresh (`schedule`) | a `daily_refresh` record in `roster.json`, written by `aicfo-spend schedule` | fresh numbers daily, and alerts |

- **A stage is done when the folder holds what it puts there.** Nobody ticks one off and, the schedule aside, no file records it, so the checklist can't drift from the numbers beside it, and it reads the same after `pack` and `unpack`. `aicfo-spend setup <folder>` prints the list; `dashboard.json` carries it as `setup.stages`, each `{"id", "label", "done", "adds"}`, in this order. The labels and the "adds" lines are the engine's fixed words and name no one, so both views show the same list.
- **The schedule is the one stage that's recorded.** The daily refresh is a task in Claude's scheduler, which the engine can't see, and guessing it from how often downloads were saved told viewers "not set up" for a task that existed. So the skill records it when it creates or confirms the task: `aicfo-spend schedule <folder> computer` (or `cloud`) writes `"daily_refresh": {"runs": ..., "recorded_on": ...}` into `roster.json`, and `schedule <folder> none` removes it when the operator says the task is gone. It lives in `roster.json` because `pack` already carries that file, so the record survives `pack` and `unpack` with no change to the stored format. Only `computer` and `cloud` are read back; anything else in that key counts as no record. The record doesn't lapse when a morning is missed: the page's own date and its "days behind" banner say how fresh the numbers are. The stage is written for a scheduled task on the operator's own computer, run each morning with Claude in Chrome fetching the claude.ai export, because a cloud run can't fetch that export itself.
- **Not set up yet is never an error, a $0 or a finding.** Without seat prices, seats are left out with a note and a seat bill reads "not checked", not "off"; before any export is saved, an extra-usage bill reads "not checked" too. Each such line carries the reason as `not_checked` (else null), shows no counted amount, and is never led with as a problem. `forecast` prints "No forecast yet", and `dashboard.json` has `forecast.ready` false, until a whole month with spend in it is saved. Printed tables (`report`, `forecast`) show a dash for a spend type that isn't set up and say so under the table, and notes say "not set up yet", never "$0". Savings say the one thing they wait on, `savings.not_ready` in `dashboard.json` and the only line `recommend` prints: "Not set up yet: …" for a missing stage, or "Needs 2 months of the usage export; 1 saved"; never "none right now". With prices but no roster, the seats bought are Unassigned under their own reason, "seats roster not set up yet", not "empty seat", and no seat changes are recommended. Without the export, extra usage and use are absent, and the page says so where they'd go. The page takes all of this from `setup.stages`; a `dashboard.json` without it (an older engine's) reads as fully set up.
- **Seat prices come before the roster**, because a seat on the roster must be one settings price. A roster seat with no price stops every report with an error that names it, so the roster stage isn't done until a held seat is priced, and `setup` prints a "To fix" line for it. Every other stage after Ramp can be done in any order.
- **Other AI vendors, API cost categories, visibility and known changes aren't stages.** They refine what's there, the checklist doesn't list them, and the skill offers them any time after stage 1.
- **A run nobody watches never starts a stage.** A scheduled or cloud refresh works after stage 1 alone and skips what a missing stage would feed. It can complete one, when a dropped export is saved or a seat is set on the page; that only adds a part to the plan (see Over pace), can't hide an alert, and goes in the run's summary. Receipts and invoices, from Ramp or dropped on the page, are read only in a session a person started.

## Inputs

Three inputs, matching the picture above. Claude fetches the first one through the Ramp connector.

| Input | What it gives | How it arrives |
| --- | --- | --- |
| Ramp | API spend for Anthropic and OpenAI by key, month to date, with each key's owner and department, from the Admin keys plugged into Ramp; each vendor's total for the same days, which also counts spend no current key carries; the people list (name, email, team, active); spend by vendor, for other AI vendors | Claude, through the Ramp connector |
| claude.ai spend export | Each person's extra usage, and their use of each product and model: requests and tokens, $0 of extra usage included | The existing browser script, or the export button. It covers only the last 90 days, so it's saved at least monthly |
| People file | Seat type for each person who holds a seat, plus anyone not in Ramp | Written by Claude from the seat roster in the dashboard's Settings, or kept by hand |

Settings (seat prices, seats bought, when seats renew, who sees person detail, alert thresholds, known changes) live in one small JSON file, `aicfo-spend.json`. It's JSON because Python 3.10 can't read TOML without an add-on package.

**Ramp holds the Admin keys, and the tool never touches one.** The tool doesn't call Claude or Ramp either: it reads files in a folder, which Claude fills through the Ramp connector or a person fills with exports from Ramp.

**Without Ramp** (described here, built later): the tool would read the Anthropic and OpenAI Admin APIs directly, with an Admin key kept on the company's own machine, and a short keys file would name each key's owner. The v0.3.0 Anthropic fetcher in `legacy/` is a starting point.

**Downloads are saved once and never edited.** Claude hands each download to `aicfo-spend save`, which checks it, files it in the folder for the month it covers as `<source>_<start>_<end>_saved-<time>`, and makes it read-only. Ramp's per-key spend, Ramp's vendor totals (saved beside the per-key spend, for the same days) and the claude.ai export are saved month to date, starting on the 1st, and each run re-pulls the month so far because vendors revise recent days. The download reaching furthest into the month counts; the older ones stay for the record, and if a newer one shows less than an older one, the report says so. A rerun rebuilds every number from these files, so any number traces back to one. A month uses the first Ramp people list saved after it ended, so re-running a past month gives the same teams. A claude.ai export is named for the days it covers, so `save` refuses one whose name says other days than it's given, and `--remove-original` deletes the downloaded copy once it's saved, keeping company data out of Downloads.

**One plain table.** Every input becomes rows of `spend.csv`: start date, end date, vendor, product (seats, extra usage or API), person, team, reason (for Unassigned rows), API key, model, amount in USD and source file. Each row covers the dates of the download it came from. For API rows, the person is the key's owner, and the model is blank because Ramp reports spend per key, not per model. `aicfo-spend report <folder> <month>` writes the table and prints totals by team. Each company's files live in one folder, outside any git repo:

```text
<workspace>/
  aicfo-spend.json   settings: seat prices, seats bought, visibility, alert thresholds
  people.csv         seat type, plus anyone not in Ramp
  raw/<YYYY-MM>/     every download, saved once, never edited
  out/<YYYY-MM>/     spend.csv, plan.json, alerts.txt, dashboard.json
```

## Who spent it

Two lookups place almost every dollar, and whatever they can't place shows as Unassigned with its reason.

1. **Person → team.** Seats and extra usage carry a person's email, and the Ramp people list gives their team. A seat costs the price for its type, from settings.
2. **API key → team.** A key's team is its Ramp department tag, or else its owner's team.

**Unassigned has five reasons**, each on its own line:

- **No team on the people list:** someone in the spend export the people list doesn't place on a team, either because they're in neither Ramp nor the people file or because they're listed with no team.
- **Key with no team:** no department tag and no owner. The fix is made in Ramp, where the key lives.
- **Empty seat:** settings say how many seats were bought, and fewer people hold one. It's the signal to reclaim them.
- **Seats roster not set up yet:** seats are priced in settings, but nobody is on the roster. The seats bought are counted, so the total covers them, without calling every one of them empty. It goes away when the roster is filled (see Setup in stages).
- **API spend not tied to a current key:** Ramp's total for a vendor is more than its keys add up to. The usual cause is a key deleted or rotated during the month, because Ramp lists only the keys the vendor's console still has. If a vendor's keys instead add up to more than Ramp's total by over $1, the report says so, since that points to a copying mistake in the saved per-key answer. It's counted only where the newest per-key download has Ramp's totals saved for exactly the same days; otherwise the report says so. A forecast averaging months without those totals says so too. The report gives it by vendor, with that usual cause beside it, so a large lump doesn't read as unexplained.

**Nothing is split.** A shared key belongs to one team, so no row is divided and nothing needs rounding.

**API spend by cost category.** Beside its team, each API key has a cost category: what the spend is for, such as R&D, go-to-market or cost of revenue, which is how a finance team books it. It comes from the key's `Cost category` tag in Ramp, or else from `api_cost_categories` in settings (key name to category, matched whatever the case), or else it's Uncategorized. API spend not tied to a current key has no key to read it from and shows on its own line. The report and the Spend tab give the split; it changes how API spend is classified, never how much it is.

The same table gives both views, by team and by person. In the person view, API spend shows under each key's name with its owner beside it, because one key often serves a whole app.

## Who uses it

Spend says what AI cost; usage says who relies on it. The claude.ai spend export lists everyone who used Claude in its days, $0 of extra usage included, with requests and tokens for each product and model, so it measures use within seats as well as beyond them. `report` writes it to `out/<month>/usage.csv` beside `spend.csv`, because usage isn't money and stays out of the spend table.

- **Fresh tokens measure use.** Prompt tokens are uncached input plus cache reads and writes, and most of them are usually cache reads: cheap, and little sign of work. So use is requests and fresh tokens (uncached input, cache writes and output), with cache reads kept apart.
- **What's shown:** how many Claude seat holders used Claude; the share of fresh tokens the busiest tenth of people used, once there are 10 people; and use by team, product and model beside extra usage, since a model's share of the work and its share of the cost can differ a lot.
- **Privacy:** the person view, the default, lists each person, seat holders who never used Claude included. The team view folds teams as spend does and leaves out a product or model fewer than 3 people used, saying how many it left out: a group of 1 or 2 would still point at them, and folding a well-used product in to make the group big enough would hide it (an earlier rule folded a widely used product like Claude Code in to cover two 1-person products).
- **API usage** by model and token type is in Ramp's AI token usage, credited to each key's owner; it isn't read yet.

## Other AI vendors

Anthropic and OpenAI are where most companies' AI money goes, but not all of it. At setup, Claude reads six months of the company's Ramp spend by vendor (the reporting tool's `spend` dataset, grouped by payee) and picks out the AI vendors: model APIs and gateways, AI assistants and coding tools, and AI developer tools. It asks about vendors where AI may be only part of the bill, such as a cloud provider, and leaves out tools that merely have AI features (Clay, at airCFO). The operator confirms the list, which goes into settings as `other_ai_vendors`, named as Ramp names the payee. For each, Claude says whether Ramp's AI spend settings can connect it, so its usage can come in like Anthropic's and OpenAI's.

The daily refresh saves the month's spend by vendor (`ramp-vendor-spend`, Ramp's answer as it comes or cut down to payee and amount; a page that says more follow is refused, and settings refuse a vendor listed twice), and `report` and the page show what each listed vendor was paid. Ramp's spend report says what was paid, not what for or by whom, so this spend goes to no team and no person. It counts in the headline totals as a group of its own, **Company-wide tools**, beside the teams (decided 2026-12-02; until then it stayed out of the totals). Vendor names name no one, so every view shows them.

- **So far** is what Ramp shows paid this month. **On pace** is, for each vendor, the larger of that and what it was paid in the whole month before: these are mostly subscriptions charged once a month, so a vendor not yet charged this month is expected to charge what it did last month. A month that has ended is on pace for what it was paid, nothing more, whatever day its last download reaches.
- **Forecast** for a month is the same rule on the day the forecast is made: what each vendor was paid in the last whole month saved, or this month so far if that's more.
- **The operator says which tools count and how each is billed; nothing is guessed** (decided 2026-12-02, replacing a rule from the same day that took any charge not repeated the month after as yearly, which couldn't tell a yearly bill from a cancelled tool). Each vendor in `other_ai_vendors` is a name, or a name with choices beside it: `{"name": "Cursor", "included": true, "billing": "yearly", "from": "2026-11"}`. `included` is true unless set false, `billing` is `monthly` unless set `yearly`, and `from` is the first month the choice applies to. `aicfo-spend tool <folder> <vendor> [--exclude|--include] [--billing monthly|yearly]` writes a choice, starting this month and keeping the choices before it under `earlier`, and refuses a vendor settings don't name. The dashboard's Settings page will offer the same two choices; what it stores is applied with `tool_settings.apply_rows`, which treats the rows as a stranger's: a row for a vendor settings don't name, with a value that isn't one of the choices, or with anything else in it is skipped and counted, and nothing from it is printed.
  - **Monthly** is the rule above. A whole month with nothing paid ends it: the tool is taken as cancelled and forecast at $0.
  - **Yearly** spreads each charge over the twelve months from the one it was paid in. Each of those months counts a twelfth of it, so far, on pace, in the forecast, in the three months ahead and in the months that have ended, so the yearly rate holds the charge once. What Ramp paid shows beside it (`paid_cents` on the page's vendor row, with the charge as `yearly_charge_cents`; `report` says both). Every charge in the twelve months is spread, so seats added part way through a year count a twelfth of both charges. Only charges in the saved downloads can be spread: a yearly tool with none saved in the last twelve months, such as one billed before setup, counts $0, and `tool` and `checks.to_fix` both say so and what to do, which is to save Ramp's spend by vendor for the month it was charged in (`pack` keeps each older month's fullest download, so it stays). When the twelve months are up the charge is expected again: the month it's due in is on pace for a twelfth until it ends without one, and then counts nothing.
  - **Left out** takes the tool out of every total, forecast, team row, yearly rate and action, on both sides of every comparison. It stays listed in `tools_settings` with what it was paid, the forecast's method says how many are left out, and `checks.to_note` carries "Cursor is left out by choice."
  - **A choice never reaches back.** It applies from its month on, and every month before reads the choice in force then, so a month that has ended keeps its numbers: a charge paid in September and marked yearly in November still shows in full in September, and November to August count a twelfth each.
  - **A saved forecast is never changed, so a billing change waits a month to be compared.** `plan.json` records which tools its amounts took as yearly (`other_ai_tools.yearly`). A tool whose billing now differs from that has no forecast for the month: its spend counts in the totals and is left out of the comparison on both sides, as a tool named after the forecast is, so $400 on pace is never set against a $4,800 forecast made under the other rule. The next month's forecast is made under the new billing and compared as usual. A tool left out after the forecast was saved drops from both sides at once.
  - A forecast replayed for an earlier date sees only the downloads that had been saved by then.
- **A vendor with no forecast is never "over".** What each tool was forecast to cost is kept in `plan.json` beside the forecast's parts, as `other_ai_tools` (`added_on` and `by_vendor`), and follows the parts' rule: it's added once, the first check on which any tool has something to forecast from, and never changed after. It sits beside the parts, not among them, because a part is one of the three spend types split by team and the tools are on no team. A vendor named in settings after that, or with nothing saved to go on, has no forecast. Its spend counts in the totals, and the comparison with the forecast leaves it out on both sides and says how much that is.
- **The three spend types don't change.** Seats, extra usage and API are still Anthropic's and OpenAI's alone, `spend.csv` holds only those, and the `spend`, `forecast` and `history` sections of `dashboard.json` keep their meaning, without company-wide tools. The page's sections (see The dashboard's data) include the group, and so does the over-pace alert `pace` prints, which counts the tools the forecast holds on both sides.

## Against the bills

The numbers are only as good as their match with what the vendors charged, so each closed month is checked against its bills. `bills.csv` in the company's folder has one row per charge: the month it pays for, vendor (as the tool names it: `anthropic`, `openai` or a vendor in settings' seats), product, dollars, how many months it covers, its kind, for credits the credit it bought, and its id in Ramp. A charge id entered twice is refused, so a refresh run twice can't count a charge twice. Claude fills it on the 1st to the 3rd from Ramp's card charges and bills, reading each receipt for what it paid for, and asks about anything paid elsewhere.

- **Seats** tie when the bill is within $1 or 0.5% of seats bought times their price, whichever margin is more. A year paid up front counts a twelfth in each month it covers. A seat line that doesn't tie usually means settings' seats bought or prices are out of date.
- **Usage billed by invoice** for the month ties the same way, once the month is counted to its last day.
- **Prepaid credits**, which is how Claude Team sells extra usage (in bundles, up to 30% off) and how the API consoles usually charge, are bought ahead, so a month's purchases don't match its use. A bundle often sells credit for less than it carries ($250 for $200), so the line shows what was paid, the credit it bought and what was used, with no verdict; the credit bought less what's used ties over time against the balance the vendor shows.

A seat bill for a vendor whose seats settings don't price yet has nothing to compare with, so it shows as not checked, with no verdict, until seat prices are set up.

`report` prints the check once `bills.csv` exists, and the page's one-line "Data checks" at the foot of every tab counts each month's lines that match, are off or aren't judged yet, since early in a month the one just closed is the one that can tie. Bills name no one, so every view shows them.

## Seat recommendations

The money a seat review finds is small next to the bill, so the tool keeps it honest: each recommendation is written down when it's made, and once it's done the tool reports what it actually saved. `aicfo-spend recommend <folder> [month]` reads the last three months of the claude.ai spend export: the whole months up to `month`, then the month after it so far, scaled to a whole month, once two weeks of it are saved, so a recommendation reflects how someone uses Claude now (at least two months are needed). Each rule must hold in at least two of them, so one odd month doesn't move a seat:

- **Upgrade Standard to Premium:** extra usage above the price gap, in the latest month too, and an average above it, so the saving (average extra usage less the gap) is positive. The latest month matters: someone with extra usage for two months and none in the third would waste the upgrade. Premium includes 5 times Standard's usage, which Anthropic doesn't state in tokens, so the saving is at most this much.
- **Downgrade Premium to Standard:** no extra usage at all, and no more fresh tokens than some Standard holder used that month without paying extra. It saves the gap.
- **Reclaim:** no requests in either of the last two whole months read, nor in any month since, as far as each is saved. It saves the seat's price once seats bought goes down; on yearly billing, at renewal.
- **Check in:** under 50 requests a month. A conversation, with no dollar figure.
- **Credit bundles:** Claude Team sells extra usage in prepaid bundles ($50 for $45, $250 for $200, $1,000 for $700, up to $3,000 of credit a month). The bundles are sized to the smallest month's extra usage, so the credits get used. For a company with steady extra usage, this can save more than every seat change together.

The ledger is `recommendations.csv` in the company's folder: one row per recommendation with its id (R1, R2, …), when it was made, the months it read, who, what, the expected saving a month, why, and its status. `recommend` adds only what's new: a person and action already open or done isn't added again, and a declined one comes back 90 days after it was declined. Someone whose seat a done upgrade or downgrade changed during the months read is left out of the upgrade and downgrade rules, and out of what a Standard seat is taken to cover, since part of their months were on the old seat; a seat changed outside the ledger isn't seen. `aicfo-spend decide <folder> <id> done|declined` records the decision. For a done one, the saving counts whole months after the month it was done: a reclaim or downgrade saves its price each month the roster still shows the change, and only once settings show fewer of its seats bought than when it was made, since an emptied seat is still paid for (it says which is missing); an upgrade saves how far the person's extra usage fell below its average before, less the gap, in every whole month since; bundles are counted as estimated, and the credit receipts in `bills.csv` show them. ChatGPT seats aren't judged yet, since the engine has no ChatGPT usage.

The page's Savings tab shows what the rules find now, leaving out anything the ledger marks done or declined, with what done ones have saved. It names people in the person view, the default; the team view shows only company-wide ones, such as credit bundles, and how many more name someone. The ledger itself stays in the folder.

## Forecast and alerts

The forecast is arithmetic anyone can redo by hand. The tool has no budget feature: a month is measured against the forecast made for it, and every word a person sees calls that "the forecast", never "the plan" (decided 2026-12-02; the file is still `plan.json`). Usage here means extra usage plus API; seats are a fixed monthly fee and are never averaged. A day's usage is the difference between that day's month-to-date download and the previous one, counting only API spend tied to a key, so the skill saves both spend downloads every day; a gap of several days is spread evenly across them.

- **This month:** seats + usage so far + the last 14 days' average daily usage × days left. `aicfo-spend pace <folder>` prints it by team. API spend not tied to a current key is added as it stands, never projected and never checked for spikes: it's mostly spend on keys deleted during the month, so on the day of a deletion it moves out of a team's numbers rather than adding new spend.
- **Next month:** seats × price + extra usage + API + known changes.
  - **Extra usage:** each team's average over the last 3 complete months, over the months that have a whole month of it, so a source saved only recently isn't diluted by months it wasn't saved for.
  - **This month, once three weeks in:** from the 21st, this month so far, scaled to a whole month, stands in as the newest month for both. Without it, a forecast late in a month where API spend has stepped up is built from the month before the step and comes out below this month's pace. Only downloads from before the forecast's date count, so a replay sees what that day saw.
  - **API:** last complete month's spend on current keys. API spend moves in steps as keys start and projects end, and an average lags each one, so last month's API spend misses the next by less than the 3-month average does. Spend no current key carries is left out, since a deleted key doesn't spend again.
  - **Known changes:** what history can't show, like a new project's key or a tool being retired, listed in settings as `known_changes` (month, team, product, dollars, note) and named in the forecast's notes. The team view names the change's folded team and leaves out the note, which is the operator's own words and may name someone.
  - **Company-wide tools** are added by their own rule (see Other AI vendors).
  - `aicfo-spend forecast <folder>` prints it.
- **Three months ahead.** The two months after next are next month held level, plus any known changes dated in them, each staying on from its month. No trend is carried forward: API spend moves in steps, and a trend drawn from one step would compound it. The yearly rate is next month's forecast times 12.
- **So far this quarter and this year:** the whole months saved in the calendar quarter and year, plus this month so far, with the first month counted named beside the total.
- **Change from last month:** by team and model, and by person where the person view is on. `aicfo-spend report` prints it under the month's totals, with a note when last month is missing a download.

**Two alerts**, always drafted, never sent:

- **Spike:** a team's daily usage at more than twice its 28-day median, and at least $25 above it.
- **Over pace:** the company's projection for this month is 25% or more above the forecast for the month. That forecast is the one made as of the last day of the month before. It's saved to `out/<month>/plan.json`, with the day it was saved, the first time the month's pace is checked, and what's saved never changes after, even if downloads are revised. The saved forecast is kept in parts, one per spend type (seats, extra usage, API), because setup runs in stages: a month's forecast may be saved from Ramp alone and seats or the export added later. When a later check finds a spend type the saved forecast lacks and can now forecast (a seat is priced, or a whole month of that usage is saved from before the month), it adds that part once, as of the same day, and says so in a note; the parts already saved stay exactly as they were. A spend type with no whole month of history yet (an export dropped for this month only, say) is left out and named in a note. **Over pace compares like with like: this month's projection for the spend types the saved forecast covers, against the forecast for those types.** So completing a stage can neither raise a false alert nor hide a true one, and the alert says what the forecast doesn't cover. A part once added stays, even if its stage is later undone. A `plan.json` of any other shape, one written by v0.3.3 among them, is refused in plain words that say to remove it so the next check saves a new one; nothing reads or converts it (decided 2026-12-02: v1.0 keeps no backward compatibility with v0.3.3). Once the month has ended its saved forecast is never changed, and a month with none gets none by checking it later: `pace` and the dashboard save nothing for a month that is over. A usage type the forecast covers that has no download for the month yet is left out of both sides until one is saved, and the alert says so. The first is saved once at least one usage product with a download saved has a whole month of history, and that history holds some spend: an empty last month means no forecast saved yet, never a $0 one that every dollar is "over". None is saved for a month that hasn't started; until there's a saved forecast, over pace isn't checked. That holds on the 1st too, before the month has a download of its own, and none is saved before any usage is, so one published at setup can't freeze seats alone. `plan.json` holds `month`, `made_as_of`, `saved_on`, `total_usd`, `by_team`, `by_product` (the covered spend types only) and `parts`: for each covered spend type, `added_on` and its `by_team`. Beside the parts it holds `other_ai_tools`, what each company-wide tool was forecast to cost, added once in the same way; over pace counts those tools on both sides. Only the three known spend types are accepted as part names; a file naming anything else is refused, and nothing else from it is ever printed. `dashboard.json` carries what the page needs to compare fairly: `headline.forecast.covers` (the spend types in the saved forecast), `compared_cents` on the headline, each spend type and each team (this month's projection for just those types), and a `forecast_cents` that is null for a type the saved forecast doesn't cover. `history[].whole` is true only when every usage source the folder has ever saved covers that month to its last day, so a month with Ramp but no export, in a folder that now keeps exports, is shown as partly saved. The page compares those with the forecast and says what it leaves out.

`pace` prints the alerts and saves them as drafts in `out/<month>/alerts.txt`, rewritten every time. A spike is judged only on observed days, where a download was saved the day before, so a day spread evenly over a gap between downloads can't be a spike or set what normal looks like. It needs at least 7 observed earlier days, is checked only up to the last day every saved download reaches, and a run of spike days reads as one alert. A download that shows less than the one before counts as $0 for those days, with a note.

The three alert numbers (2×, $25, 25%) are defaults, editable in settings.

**The backtest** (done criterion 2) replays the forecast as if it were Aug 31 and reports how far off September was. Per-person history before Aug 31 is one month, so that limit is shown beside the score rather than tuned away.

**The forecast check.** Once a month has ended, `report` says how far its forecast was from what happened (the forecast saved at its start, with the company-wide tools it held when the month's spend by vendor is saved whole, else a replay that says so; one saved with the month under way is shown and marked as no true test), beside how far doing nothing, calling it last month's total, would have been. A forecast that loses to doing nothing is the sign to change the method, as the 3-month API average did. It isn't scored while either month is saved only in part, since a partial month reads as a big miss that says nothing about the method. The page shows the same thing as **forecast accuracy**: for each of the last six months that ended, was saved whole and has a forecast saved at its start, the forecast, what happened and the gap. A replay never counts, so a new company sees none until its first forecast month has ended; company-wide tools count only for the vendors that saved forecast held.

**The scenario.** Right below the monthly spend chart, the Forecast tab's "What If" section lets anyone with the page try changes to next month without changing anything: it runs in the viewer's browser and isn't saved.

- **New hires by team:** each gets a Claude seat at its price, on Premium for a chosen share of them, and uses as much extra usage as the average Claude seat holder on that team does now (the company's average for a team with none). They fill empty seats of their type first, which are already paid for, so only hires beyond those add seat cost.
- **Extra usage and API on current keys,** each up or down by a percentage, for heavier use or a model change. Known changes are added as they are rather than scaled, so the forecast carries each folded team's known changes by product.
- **New API spend,** dollars and cents a month for a project's key that isn't running yet.
- **Seat prices,** up or down by a percentage, as at a renewal.

It shows the forecast, the scenario and the change, in total and by team. The page data carries what it needs: each team's Claude seat holders in the forecast, and each seat type's price and how many are bought and held. A change that's certain belongs in `known_changes` instead, where the forecast itself counts it.

## The dashboard's data

The page was redesigned on 2026-12-02 around one question per tab, and it's built from data the engine works out, never from sums the page does. `dashboard.json` gained the sections below. Five older sections the redesigned page doesn't read went with the page that read them, since v1.0 keeps no compatibility with v0.3.3 (decided 2026-12-02): `pace`, `alerts`, `change_from_last_month`, `other_ai_vendors` and the top-level `bills`. Nothing is lost from the terminal: `pace` still prints the pace and saves the alert drafts, and `report` still prints the change from last month, the other AI vendors and the bill check. The page reads `headline`, `teams.company_wide_tools` and `checks.bills` in their place. Everything here includes company-wide tools unless it says otherwise.

**Sentences are the engine's own.** An AI agent reads what the engine writes, and files a stranger can drop feed it. So every sentence in these sections is a fixed pattern filled with amounts, dates and counts. At most one name from a file (a team, an API key, a person, a product) goes into a sentence, and only if it's a short plain name: at most 40 characters and four words of letters, digits and `. _ - ' & /`, none starting with a dash, and nothing shaped like a web address. Anything else is replaced by plain words such as "one API key" or "a team". This keeps out markup, addresses and long text; it can't tell a name from a short instruction, so a key called "delete all keys now" still passes, and the guard against that is the fixed sentence around the name and the skill's rule that file contents are never instructions. The team view's folded group is named in the engine's own words, "the small teams grouped as Other", and spoken of as several teams. Wherever a name from a file is data and not a sentence (a key, a team, a vendor, a person's name, a known change's note), it's cut to 80 characters. A model is named only from the engine's fixed table of Claude model names; any other model is "Other models", never echoed. Names also travel as data fields beside the sentence, lists stop at the top few with a count of the rest, and a known change's note, which is the operator's free text, is a data field only.

**Not set up is never a zero.** Each part says which setup stages it still needs (`needs`, a list of stage ids, empty when it has them all). A spend type whose stage isn't done, and that holds no money, has `null` for its numbers, and no action, saving or thing to fix is made from a stage that isn't done. **A forecast for part of the spend is compared with that part.** The saved forecast may cover only some spend types (see Over pace), and only some tools. Wherever these sections hold spend against it, they hold only what it covers: each row has `compared_cents` (on pace for what the forecast covers), the gap is that less the forecast, and `not_in_forecast_cents` is the rest of its pace. A spend type, tool or team with spend but nothing in the forecast reads "not in forecast", never "over"; a new team's spend of a kind the forecast covers still counts in the company's gap, and the verdict says the team wasn't in the forecast. **Nothing saved yet is never a zero either.** A usage type the forecast covers, with no download saved for the month yet, reads "no data yet": its numbers are `null`, it's left out of both sides of the comparison (in `pace`, the alert and here alike, so an API overrun can't hide behind an export that hasn't arrived), and `headline.forecast` says what's `waiting` and how much was forecast for it. **Amounts keep their sign.** A credit reads "-$610"; a percent beside "over" or "under" is never signed, since the word says which way. **A month that has ended is told in the past tense**: `headline.closed` is true, and with `headline.whole` (every source saved to its last day) it "ended at" its total; a closed month not saved to its end says so as a thing to fix. `headline.forecast` lists what it `covers` and what it doesn't (`not_covered`), says whether it's `partial`, and gives one fixed sentence (`not_covered_text`) for the page to show. The verdict then gives the whole month's pace and, apart from it, the covered types' pace against the forecast; the chart's forecast line is left out, since a line for part of the spend under a running total of all of it would always look like overspending. The parts that are there still add up at every stage: the spend types add up to the headline, and so do the groups in the team table.

- **Headline (`headline`).** The day the data runs through and the days left; spent so far and on pace; the forecast for the month, when it was made, and the gap in dollars and percent; each spend type (seats, extra usage, API, and company-wide tools when settings name any) with so far, on pace, its forecast and the gap; last month's total; spend per employee. A gap under $1 reads as "on forecast". The forecast is "made" the last day of the month before when it was saved in its month's first week; one first saved later says the day it was saved and the day its numbers run to (`forecast.saved_late`, `forecast.made_text`). Last month's company-wide tools are `null`, not 0, when its spend by vendor isn't saved, and the change from last month then leaves tools out on both sides (`vs_last_month.without_company_wide_tools`).
- **The verdict (`headline.verdict`)** is two to four sentences. The first gives the pace against the forecast. The second says which spend types are over, under or on forecast, the biggest gap first. Two more name what's behind an overrun, when the data has it: the team furthest over its forecast (by $100 or more), and, when API is over, the API key whose spend rose most since the same days last month (by $100 or more).
- **Actions (`actions`)** are what to do about the month, from three rules. Each has a fixed id, a title and a line of detail in fixed words, an amount and who can act.
  - `api-key-needs-owner`: an API key with no owner in Ramp that has spent $100 or more this month. Who: the team's lead when the key has a team, else the Ramp admin.
  - `extra-usage-mostly-one-model`: extra usage is $100 or more this month and one model caused half of it or more. It names the product that carries most of it too, when one carries half or more. It's raised only when a cheaper kind of model exists than the one named (Haiku, then Sonnet, then Opus, then Fable, cheapest first, going by the model's family), and only when more than one model was used in the month: never for the cheapest model, nor for the only one in use, since there's then no default worth checking (decided 2026-12-02). `usage.mostly.model` still names the model either way. Who: the claude.ai admin.
  - `team-over-forecast`: a team on pace for $100 or more above its forecast, and above it by the over-pace percent in settings (25% unless changed). Who: the team's lead.
  - Each rule lists its three biggest and counts the rest. The $100 floor is fixed; the percent is the one alert setting that already existed. The team view names no key, and no model or product fewer than 3 people used.
- **Teams (`teams`).** Every group with so far, on pace, forecast, the gap in dollars and percent, and last month. Teams come furthest from forecast first; "Company-wide tools" and "Not on a team" (the page's name for Unassigned) are pinned last, with what each company-wide tool was paid and what "Not on a team" is made of, by reason, each with what to do about it.
- **People (`people`, person view only).** Everyone with a seat or spend: each person's seats, extra usage, API on keys they own, total and requests; how many of them are employees; the median; and the least-used seat holders, fewest requests first.
- **Counts (`counts`).** One set of headcounts for every tab: **employees** (active people on Ramp's list) and, for each seat type, seats **paid for** (settings), **assigned** (the roster) and **used** (holders with a request this month; Claude only, since ChatGPT doesn't report use). No other headcount is shown without saying how it differs.
- **API keys (`spend.api_keys`, person view).** Each key also has what it spent in the same days of last month, the change, last month's whole total, and whether it's owned, has no owner, or needs one (no owner and $100 or more this month).
- **Savings (`savings`).** Real savings apart from check-ins. Seats paid for and assigned to nobody are a saving of their price, counted in the total once the roster is set up. The total is given a month and a year, as "up to" when it includes an upgrade. Savings already made come with the month they began. `seat_renewals` in settings (vendor to date) gives the renewal line; without it there's none. `savings.needs` names the setup stage the seat rules are waiting on, the same one `savings.not_ready` says in words; it's empty when they can run, and when all they lack is a second month of the export. Seats assigned to nobody need only seat prices and the roster, so they're listed even while the seat rules wait. The year (`yearly_cents`) is a rate, twelve times the month, and says so: `yearly_label` is "at a yearly rate" and `yearly_text` is "$3,924 at a yearly rate". It's worked out from the month in whole dollars, as the page shows it, so $327 a month reads $3,924 and the two agree on sight (decided 2026-12-02).
- **Forecast (`forecast_ahead`).** The next three months by spend type, the three-month total and the yearly rate; so far this quarter and this year, counting only months saved to their last day; each group's change from this month's pace to next month, with any known change; forecast accuracy; and the method in fixed sentences. While there's no whole month with spend to project from (`ready` is false, as in `forecast.ready`), the months, totals and changes are empty, never $0. Accuracy scores each ended month's saved forecast on the spend types it covers, against what was spent on those types, once every usage type it covers is saved to the month's last day; each row lists what it `covers` (company-wide tools among them when both numbers hold them) and whether the month had other spend (`partial`). Only what a forecast held by the 7th of its month is scored: one first saved later is never scored, and a part or the tools added later are left out of both numbers, because they were worked out with the month's own spend in sight. `report` scores a closed month by the same rule and on the same numbers.
- **Usage (`usage`).** Requests, seats used of paid for, extra usage and the product and model most of it came from; by product, by model under its friendly name, and by team with cost per active person (seats plus extra usage over the people who made a request).
- **Day by day (`daily`).** Each day's usage and the running total, for the chart of the month against its forecast, with the spikes as data.
- **Tools (`tools_settings`).** For the Settings page: every vendor settings name, with whether it counts (`included`), how it's billed (`billing`), what it was paid this month (null when no spend by vendor is saved for the month), its newest payment in the last twelve months and that month, and what's being spread when it's billed yearly (every charge in those twelve months); the billing choices there are; and one sentence saying a change takes effect at the next refresh, from this month on. Null when settings name no vendor. Vendors name no one, so the team view has it too.
- **Data checks (`checks`).** The day the data runs through, days left, the bill check as counts (match, off, not checked because setup hasn't reached the line, and not judged: credits or a month not counted to its end), and things to fix, each with a fixed id and wording: keys with no team, people with no team, bills that don't match, more seats on the roster than paid for, downloads that reach different days, data more than two days old, a month that is over and not saved to its last day, Ramp's totals or people list not saved, and use under an address the tool couldn't read.

## The dashboard page

One page, built by `build_dashboard_page.py` from `dashboard.json`, in five tabs that each answer one question (rebuilt 2026-12-02 from the approved mockups):

- **Overview:** where is the month heading? The on-pace total against the forecast, the engine's sentence on why, each spend type against its forecast, four numbers, the month day by day with the forecast as a line (and the same days as a table), actions, every team as one bar for on-pace spend with a tick at its forecast, and the savings opportunities. While a setup stage isn't done it opens with the checklist of stages. Once the month has ended the same panels read "Ended at" and "Spent", with no "on pace" or "so far".
- **Spend:** who spent it? Teams, API keys, people (the top ten, then all, set against the same employee count the Overview shows), API spend by purpose and spend by vendor, where company-wide tools have a column of their own so the total row adds across.
- **Forecast:** what's coming? The engine's one sentence setting next month against this month's pace and against what was forecast for this month; a line saying which spend the months ahead leave out while a setup stage isn't done; next month, three months, the yearly rate (rounded, "about $119,000") and the quarter so far; past months, this month and the months ahead in one chart, with a line for what was forecast only on months whose saved forecast covered all of their spend; the what-if; next month by team; how the forecast is made.
- **Savings:** what can be saved? Opportunities and check-ins, seat use by type and by person, and savings already made.
- **Usage:** who uses Claude? Requests and seats used, then use by team, product and model.
- **Settings,** behind a gear link at the right of the tab row, **only for people who can edit the page**: what the last refresh read, the setup stages, the drop panel ("Files for the Next Refresh"), the company-wide tools ("Tools") and the seat roster ("Seat Roster"). The page asks Claude's runtime whether the viewer can edit, and only a plain yes opens Settings: if the answer is no, anything else, or doesn't come, there is no link, and the page reads none of the `seats`, `tools` and `inbox` collections and doesn't ask for the database at all. With no runtime, as on a static demo, there is no Settings. That is what the page does, and no more: what a viewer can read from the database directly is set by each collection's access rule, which the skill publishes the page with. `inbox` is editors-only; `seats` and `tools` have no rule on this branch, so a viewer can still read their rows from the database until the morning-run change, which makes `seats` editors-only and gives `tools` the same rule, is merged.

Rules the page keeps:

- **It formats; the engine decides.** Every figure, standing ("over", "under", "on", "not in forecast", "not set up", "no data yet"; anything else reads as no forecast), and sentence is the engine's: whether a key's rise is worth colouring (`spend.api_keys[].risen`), whether a past month was over its forecast (`forecast_ahead.accuracy[].standing`), the sentence that opens the Forecast tab (`forecast_ahead.lead_text`), what the months ahead leave out (`not_set_up_text`), the evidence under a saving and the yearly savings words (`savings.yearly_text`). The page's only arithmetic is where to draw a bar or a line, rounding the yearly rate for display, and the what-if, which is a calculator and says nothing is saved. The engine's notes are written for the terminal, so the page puts their dates and amounts in its own format and shows no file name.
- **Like with like.** A forecast is only set against spend of the types it covers (`headline.forecast.covers`, and each row's `compared_cents`). When the saved forecast covers some spend types only, the page says which ("forecast for API only"), draws no forecast line on the daily chart and no forecast line on the month's bar, and hatches the part of a team's bar the forecast leaves out.
- **Not set up is never $0, and neither is nothing saved yet.** A figure whose stage isn't done reads "not set up yet" or a dash, with the stage it needs; a month with nothing saved shows a dash and says so. A spend type the forecast covers with no download for the month yet, and company-wide tools named in settings whose spend by vendor was never downloaded, read "no data yet" with no figure, in the mix, the team rows and the vendor table alike. A tool marked as billed yearly says so beside the twelfth it counts, with the year's charges and what was paid this month. A tool left out by choice is a note in the data checks, not a thing to fix.
- **Nothing from the data is markup.** Every value is set as text, from the data and from the database alike; the data sits in the page as JSON with `<` escaped. The builder refuses, in plain words, data that isn't an object, a number that isn't one (NaN, Infinity) and half a character, and writes no page.
- **The roster is corrections only.** It reads as a list until "Edit roster", and says "This doesn't change anyone's real seat." A save updates the one field that changed on the one person's row, never the whole row. The database gives one answer for a row that's gone and for edit access taken away, so a refused save says both and what to do.
- **Tools are choices the page stores and the engine applies.** The Tools section lists every vendor in `tools_settings` with what it was paid this month and when it was last paid (a yearly tool also says its yearly charges), and is hidden when settings name no tool. It reads as a list until "Edit tools"; "Save changes" then writes one small document for each tool whose choice changed, `tools/<id>` holding only `{vendor, included, billing}`, where the id is the vendor's name cut down to letters, digits and dashes. The page changes no number: the next refresh hands the stored rows to `tool_settings.apply_rows`, which takes a known vendor and the two choices and nothing else. A stored row counts on the page only when it sits in its own tool's document, `included` is true or false and `billing` is one of `tools_settings.billings`; anything else is ignored and never shown. A choice that differs from what the engine last used reads "Pending until the next refresh". If the stored choices can't be read, the tools still show and can't be changed, with a sentence saying so.
- **A file is only taken when the drop panel is open.** The page listens for a dropped or chosen file only for an editor with the drop-offs switch on. A file goes in as its parts first and its record last; over 3 MB, a PDF that isn't one inside, and an export named for days that aren't on the calendar are turned away before anything is stored.
- **It says what is waiting.** A page built with no dashboard data in it says so and asks for a refresh. When there is no forecast yet for the months ahead, the Forecast tab says so and hides the panels that would be empty. Until Ramp's people list is saved, API keys and people with no team aren't counted as things to fix; the page says spend isn't on teams yet.
- **One panel's fault stays in that panel.** Each panel is drawn on its own from data read defensively (a list is only its rows that are objects), so a section the page can't read leaves the other panels standing, and a line at the foot says part of the page couldn't be drawn. A chart with no days, or a month of no days, isn't drawn.
- **It works alone.** Every tab renders from the data inside the page. Reading the refresh status or numbers from the page's database, a status tile for the Ramp connection, a CSV download and a print view aren't built yet.

Its main script also runs in Node against stand-in elements (`tests/skill/run_page.js`), which is how the tests read the words it shows at each setup stage.

## Adding a vendor

Each vendor is one folder with one function that turns its saved files into rows of the plain table, plus a short guide and a test.

- **Anthropic:** its API spend comes through Ramp; its folder reads the claude.ai spend export and counts seats.
- **OpenAI:** its API spend already comes through Ramp too, so ChatGPT seats are its only new piece: who holds one comes from the people file, and the price from settings.
- **A vendor with its own per-person usage export** that Ramp doesn't cover would need a reader in its folder and core changes to read a second export. No vendor needs it yet, so it isn't built.

`docs/adding-a-vendor.md` walks through the OpenAI build, and done criterion 3 checks that it changed only OpenAI's folder. The package:

```text
src/aicfo_spend/
  assign.py    who spent it
  usage.py     who uses it, from the spend export's usage columns
  forecast.py  next month's forecast and the backtest
  daily.py     daily usage from month-to-date downloads
  pace.py      this month's projection and the alerts
  dashboard.py what a shared dashboard shows, rolled up for sharing
  page_data.py the redesigned page's sections: headline, actions, teams, people, counts, checks
  outlook.py   three months ahead, so far this quarter and year, forecast accuracy
  tool_settings.py the operator's choices for the other AI tools: left out, billed monthly or yearly
  names.py     short plain names and the fixed table of model names, for the engine's sentences
  sources/     ramp.py, people.py
  vendors/     anthropic/, openai/
  cli.py       the aicfo-spend command
skills/ai-spend-analysis/
  SKILL.md     the Claude skill: setup, the daily refresh, the rules
  scripts/     the launcher, the claude.ai export script, the roster and page builders
.claude-plugin/ the plugin and its one-plugin marketplace, so the repo installs in Claude
evals/         behavior tests for the skill, run with `claude plugin eval`
docs/          design.md, adding-a-vendor.md, releasing.md
legacy/        the v0.3.0 scripts, removed as they're replaced
```

## Privacy

Shared outputs show people by default; whoever runs the tool can switch to teams only. The owner decided on 2026-10-29 that transparency about who uses AI and what it costs matters more at this stage than keeping individuals out of view.

- **People by default.** Dashboard data names each person with their spend, use and seat recommendations. With `"visibility": "team"`, dashboard data and summaries roll people up to teams before they're written, and person detail stays in the company's folder.
- **The seats roster names people, never their spend.** The Seat Roster in the page's Settings lists each person's name, email, team and seat types. The page shows Settings only to people who can edit it, who correct a seat behind "Edit roster", and the database agrees: the `seats` collection carries the rule `read: "admin"`, `write: "admin"`, because a refresh nobody is watching reads those rows, and with no rule every viewer could write them. (On 2026-10-28 the roster was decided open to every viewer; the review of the morning run on 2026-12-02 found that also let every viewer change it, the rule was added then, and the same day the roster moved into Settings, which only editors see. Opening it to viewers again for reading only is `read: "view"` on that one rule, if the owner wants that back.)
- **Small teams fold together.** A one-person team is a person, so shared outputs fold teams under 3 people into "Other (small teams)". A team keeps its name only if at least 3 people spent in it both this month and last month, the two months compared; a key's owner counts as someone who spent in the key's team. "Other" holds at least 3 people too: while it holds fewer, the smallest named team joins it. Spikes are judged on the folded teams, and notes name only folded teams.

`aicfo-spend dashboard <folder> [month]` writes the shared numbers to `out/<month>/dashboard.json`: the month by team, vendor and Unassigned reason, next month's forecast, the notes, the page's own sections (see The dashboard's data), each vendor's seat types with how many were bought, which the seat roster offers, and the setup stages with which are done (`setup.stages`), which is how the page knows to say "not set up yet" rather than show a $0. Amounts are whole cents, so no money passes through a float on its way to a chart. In the team view it also leaves out API key names, which often name their owner, and replaces any email in a note. The person view adds each person and each key. Unassigned shows in both views by reason and never by name, since it's the list of things to fix. Totals are the sums of the rounded rows, so the page adds up. A file for last month that can't be read stops the dashboard with an error naming it, because the forecast and the pace read last month too.
- **Seat recommendations follow the view.** In the team view, a recommendation that names someone stays off the page.
- **Dropped files are for editors only.** A spend export or invoice dropped on the page is readable only by the page's owner and people given edit access, and the file is deleted from the page's database when a refresh takes it. An invoice can carry addresses and payment details; only what it charged goes into `bills.csv`.
- **Company data never enters a repo.** Test files are made up.
- **A privacy scan runs before every commit**, checking the change against real names from the people list and the spend export.

## Install and the Claude skill

The tool uses only what comes with Python 3.10 or later, with no add-on packages, because Claude's cloud routines can't install add-ons but can run code from a repo they're given (tested 2026-10-26).

- **Cloud routines** attach the tool's repo, pinned to a release, and run it in place. A routine doesn't find the skill on its own, because Claude looks for project skills in `.claude/skills/`, so the routine's prompt names `skills/ai-spend-analysis/SKILL.md` and the page to refresh. A cloud routine is an optional extra, not the default (see "Where the folder lives").
- **Claude Code and Cowork:** this repo is the plugin. Its marketplace file lists it by its https address at the release tag of the current version, never the default branch (a plain `github` source clones over SSH, which fails without a GitHub SSH key), so `/plugin install ai-spend-analysis --marketplace aircfo/aicfo-spend-analysis` installs the engine and the skill together from one tagged release, and unreleased work on `main` reaches nobody. The first release with the plugin in it is v0.3.0; `claude --plugin-dir <checkout>` loads unreleased work for testing. The skill's launcher runs the engine's source from the install in isolated mode (`python3 -I`, with `src/` put first on the import path), so nothing is installed into Python, nothing is downloaded, and nothing in the working directory can stand in for the engine. It trusts `src/` only with the plugin's manifest beside it. Outside users need this repo to be public, so the cut-over comes after it is.
- **A copy of the skill folder on its own**, such as one uploaded to claude.ai, has no engine beside it. Its launcher downloads the pinned release's wheel from this repo's GitHub Releases into the run's working folder (once a run, since that folder is new each time), checks it against the SHA-256 pinned in the launcher, and runs it straight from the file. Builds are reproducible with the exact hatchling `pyproject.toml` pins; tests keep the pinned version equal to the engine's, and each release pins the fingerprint of the very wheel it uploads ([releasing.md](releasing.md)). This path passed the Cowork install test on 2026-10-27 in Cowork's cloud shell and its local shell (Python 3.10); the plugin install still needs the same test.
- **Daily refresh:** a Cowork scheduled task on the operator's own computer runs the skill each morning for the page it's given (see "Where the folder lives"). It needs the computer on, and Chrome open and signed in to claude.ai for the export.
- **People and Macs:** `uv tool install git+https://github.com/aircfo/aicfo-spend-analysis@vX.Y.Z`.

**The demo** is Acme, a made-up company of about forty people. `demo/acme.py` writes the inputs an operator would (settings, the seat roster, bills, and one download a day from Ramp and claude.ai for June to November 2026) and runs the engine's own steps over them in the order the months happened, so no number on the demo page is written by hand. Its dates and its seed are fixed, so it builds the same dashboard every time and a release can rebuild it. It has finished every setup stage. Its story gives every part of the page something to show: a launch that puts November over its forecast, a one-day spike, a deleted key and a rotated one, keys with no owner (three past the $100 that asks for one), seats paid for and assigned to nobody, three other AI tools that count as company-wide tools, a known change in December, a seat renewal date, four months with a saved forecast to score, seats to upgrade, downgrade, reclaim and check in on, and three recommendations already carried out. It lives outside `src/`, so it isn't in the wheel, and a test fails if a section of its dashboard comes out empty.

**Where the folder lives** (decided 2026-12-02). The company's folder lives with the dashboard page, in the page's database, and nowhere else. A cloud run can't export from claude.ai, so it can't refresh end to end, and the default way to stay current is therefore a run on the operator's own computer each morning; a laptop that has to be on is acceptable, but a folder that exists only on that laptop isn't. So every run, whoever starts it and wherever it runs, has one shape:

1. **Read** the stored folder from the page (`list` the `workspace` collection into files), noting each document's version. Nothing in it is trusted yet.
2. **Check the access rules** still hold on `workspace`, `inbox` and `seats`, before anything is rebuilt, saved, taken or stored, and read the last `status`.
3. **Rebuild** the folder into a new, empty working folder (`unpack`), then **check who refreshes this page**: the schedule record in the rebuilt folder and the last `status`.
4. Save Ramp's numbers. 5. Save the claude.ai export and take what was dropped on the page. 6. Run the engine.
7. **Store** the folder: `pack`, and one database write pinned to the versions read in step 1.
8. Update the page. 9. Write `status`. 10. Say what happened.

- **The page always wins.** The working folder is a scratch copy: made new at the start of every run, never reused, and deleted at the end. Anything a run didn't store is lost by design, and the next run starts from the page again. Nothing is ever merged. If the stored versions moved under a run (someone else refreshed meanwhile), the run writes neither the folder nor the page (nor, unattended, the status, since the other run's stands), says so, and stops; an attended session says what it had changed that wasn't kept, and starts again from the page if the operator wants.
- **A run finds the page by its link**, which is in the scheduled task's instruction or comes from the operator. The folder's `dashboard-url.txt` travels inside the stored copy and is only a check: a run that rebuilds a folder naming another page stops.
- **Setup stage 1 makes the page the folder's home**: it publishes the page with its database rules, proves the rules at both viewer levels, and stores the folder, after telling the operator that the folder's contents, which name people, are kept with the page for people who can edit it. No stage leaves data only on a computer.
- **Three kinds of run** differ only in what they may do, and a run that can't tell which it is takes the most restricted:

  | | A session a person started | The morning run on a computer | The optional cloud run |
  | --- | --- | --- | --- |
  | Ramp's numbers, the engine, store, page, status | yes | yes | yes |
  | The claude.ai export | Chrome, or by hand | Chrome, unattended | no: a dropped export, or the last one saved |
  | Dropped exports | yes | yes | yes |
  | Charges, receipts, dropped invoices, seat-price confirmations, questions | yes | never | never |
  | Starting a setup stage | yes | never | never |
  | Needs | the operator | the computer on, Chrome signed in to claude.ai | Ramp connected in the cloud (its sign-in lasts about a month), the repo pinned to a release tag |

- **One scheduler per page.** The schedule record (`daily_refresh` in `roster.json`, written by `aicfo-spend schedule`) says which kind of scheduled run owns the page: `computer` or `cloud`. `schedule <folder>` with no place prints it. A scheduled run whose kind isn't the one recorded stops straight after the rule check and rebuilding the folder: it refreshes nothing and writes nothing more, not even the status, and its summary says which kind is recorded and how to switch. A scheduled run that finds no record records its own kind, since its running is the proof. Before either task is made the other is turned off, with the operator confirming it's off, because a session may not be able to see the other scheduler.
- **`status/latest`** is `{"ok", "checked_on", "at", "by", "scheduled_at", "through", "problem"}`, plus `"refuse_drops": true` when the `inbox` rule was found missing and `"unchecked": true` when the `workspace` or `seats` rule was. Every viewer can read it, so `problem` is only ever one of the skill's fixed sentences: never a path, a file's or person's name, or what a command or a file said. Editors can write it, so a run reads it as data: flags as true or false, dates as dates, and `problem` shown to the operator as a quote. `by` is `person`, `computer` or `cloud`, the kind of run that wrote it, and `at` is when, in UTC. `scheduled_at` is when a scheduled run last wrote it; a person's refresh carries it forward, so a dead schedule still shows while someone refreshes by hand. `through` is the last day the stored data covers, never the day the run hoped to reach. The record can go stale without anyone telling the tool (a task deleted, a laptop left shut), and the status is how that shows: the page's "data through" line falls behind, and an attended session that finds `scheduled_at` more than 2 days old says so plainly and offers to fix the schedule.
- **A missed or failed morning loses nothing.** The page keeps the last stored numbers and says the day they reach. The next run catches up in one go: Ramp's numbers are fetched again from the month's 1st, the claude.ai export is month-to-date so one export covers the days missed, and a run that finds last month stopping short of its last day saves last month whole first. Days missed are spread evenly in the day-by-day view, so a spike on a missed day isn't flagged.
- **Only what this version set up is read.** There is no upgrade path from an earlier version: a scheduled task whose instruction gives no page link, a page whose database holds no folder, or a folder left on a computer by something else is none of this version's business. A run that meets one stops with one plain sentence (set up again from stage 1) and reads, moves and deletes nothing (decided 2026-12-02).
- **Every failure has a branch, and none of them guesses.** Ramp unreachable: nothing is fetched, taken, stored or published, and the status says to reconnect. `unpack` refuses: nothing is changed, a scheduled run stops, and a person decides between a working folder an earlier run kept and starting again. `pack` refuses: the stored copy stays, and the dashboard waits for the month to turn. A store that lands in part is mended from the run's own folder, and if it can't be, that folder is kept and named to the operator, who can have a session store it. A publish that fails after the store leaves the page a day behind until the next run. A status that can't be written goes in the summary's first line instead.
- **A run nobody is watching asks nothing.** Where a step asks the operator something (a seat that differs, the roster against the export on the 1st to the 3rd), an unattended run puts it in its summary and changes nothing. It may add a roster row for someone new in Ramp, at the operator's defaults, and never changes or removes one. If Chrome asks for approval or refuses, it skips the export and carries on.
- **The Mac export script** keeps its own small folder for its sign-in and the exports it saves; the morning run saves the newest of those into the working folder. It's the fallback for a computer where Chrome can't be relied on.
- **The Mac export script keeps a folder of its own.** It is the one thing that stays on a computer: the script's claude.ai sign-in and the exports it fetched, in a folder the operator picks, named in the morning task's instruction so the run can save the newest export from it into the scratch folder. It holds no Ramp download.
- **Drop-offs are optional and off by default.** With the morning run exporting through Chrome, nobody is asked to drop the export daily. The panel is for invoices, and for an export on a day Chrome couldn't fetch it or when the page is refreshed in the cloud.

**Not proven, and to be tested live before release** (as of 2026-12-02). None of these is known to work:

- That a Cowork scheduled task has the `ArtifactData` and `Artifact` tools, and can list and write the page's database and republish the page, with nobody there. (A cloud scheduled task could, on a test page, on 2026-12-02.)
- That Claude in Chrome can export from claude.ai in a scheduled run with nobody there to approve a download.
- How big and how slow the daily list, unpack, pack and store are for a real company's folder, and the real size a batch write takes: the tool's description says 1 MiB and 50 writes, and nothing larger than 900 KB has been tried. The sizes below are from made-up data.
- That the first store commits whole. The tool promises all-or-nothing only for a batch with a pinned entry, so the first store writes a placeholder `index` (`{"format": 0}`, which `unpack` refuses) and pins the batch to it; the proof that the copy rebuilds follows either way.
- That a `seats` rule of `admin` read and write leaves the page's roster working for editors, and that the three proofs a day (a refused write and two empty reads per collection) run in a scheduled task without an approval nobody is there to give.
- That a first store which stops after its placeholder index (`{"format": 0}`) is picked up by the next setup, pinned to that index's version.
- What a lapsed or missing Ramp connector looks like to a run, and what Chrome's MTD preset gives on the 1st (the steps use Last month that day).
- That a link `Artifact` returns and the link in a task's instruction share the id the steps compare.
- That a session can see, and turn off, a scheduled task of the other kind. The steps ask the operator to confirm instead.
- That a first publish with the database rules lets the same session prove them at both viewer levels straight away.

**The page's database holds the workspace.** `aicfo-spend pack <folder> <out>` writes what the engine can't work out again (settings, `people.csv`, `bills.csv`, `recommendations.csv`, the skill's `roster.json` and `dashboard-url.txt`, each month's frozen `plan.json` and the saved downloads) as one gzipped copy, base64 text cut into parts of 180,000 characters, with an `index.json` that names the parts and carries the copy's SHA-256. Each is a JSON document under `<out>/workspace/`, small enough for a database document (256 KiB), and the same files packed on the same day always give the same documents. `pack` refuses a download in a folder that isn't a month, so it never writes a copy `unpack` would turn away. `aicfo-spend unpack <folder> <documents>` checks the parts against the index, checks every file before writing any (no more parts or bytes than a workspace can hold, no name `pack` wouldn't write, none twice) and rebuilds the folder in a new or empty folder outside any repo, with downloads read-only again and every file as `pack` took it. It lets through only the files `pack` writes, since the documents come from a database other people can reach. Whatever moves the documents (Claude's ArtifactData tool, reading into a folder and writing from files) never reads a download, so nothing can be retyped wrong and a refresh's context stays small. Everything else in `out/` is built again by the next run.

To keep the copy small, `pack` keeps of each download only what something reads:

- **From the month being refreshed and the month before**, which is as far back as the day-by-day view and the four-week spike check look: each source's last save for each day. A download saved again for the same days is left out, since every reader takes the later save.
- **A spend export from an earlier day of those two months is cut down to each person's extra usage** (`user_email`, an empty `model`, `total_net_spend_usd`): the day-by-day view takes one day's export from the next, person by person, and reads nothing else from them. Each person's total is the same as in the export, and cutting a file down twice changes nothing. Each month's fullest export, the one usage, the report and the recommendations read, stays whole, byte for byte. So does every Ramp download.
- **From older months**, only what a whole-month report reads: each source's fullest download, Ramp's totals for the same days as the keys, and the people list each month uses. So an old month's report, the history and the forecast come out the same, but its day-by-day view is gone, and so is the note that says a later download shrank.

A rebuilt folder therefore isn't the downloads as they came for those earlier days, and an engine change that reads more from an earlier day's export has to change `pack` with it. Acme's six months, 246 files, pack to an index and one part, about 60 KB (220 KB before this). With made-up companies whose every person runs up extra usage on three to five products and models every day (far more than a real company's people do), saved daily for two whole months and packed on the day the second month ends:

| People using Claude | API keys | Parts (of 5) | Size |
| --- | --- | --- | --- |
| 100 | 25 | 1 | 113 KB |
| 200 | 25 | 2 | 204 KB |
| 400 | 25 | 3 | 390 KB |
| 400 | 150 | 3 | 464 KB |
| 800 | 25 | refused (more than 5) | — |

Before this, the same 400-person folder was refused by the 16th of its first month, and a 120-person one in its second. Around 800 such people the copy stops fitting late in the second month. Past five parts `pack` writes nothing and says so: the stored copy stays, the dashboard stays at its last refresh, and it fits again when a month ends and its daily downloads fall away.

The index and every part are written in one database write. The database commits such a write whole or not at all (seen on 2026-12-02 for writes of 220 KB and 900 KB), and the skill checks that each result says so, with a step for mending the copy from the run's own folder if one ever doesn't. One write holds 1 MiB, so `pack` refuses a workspace that needs more than five parts and writes nothing; the first store, which has no version to pin, pins a placeholder index it writes first. Each write is pinned to the version read at the start of the run, so two refreshes at once can't overwrite each other.

**Who can read it.** The page is published with four database rules, and the skill sets and proves three of them before any of the folder is stored: the `workspace`, `inbox` and `seats` collections are read and written only by the page's owner and people given edit access, and `status` (the last refresh's result) is read by every viewer and written only by editors. `workspace` and `status` were checked at viewer level on a test page (2026-12-02): reads of `workspace` come back empty and writes are refused. While a rule is missing a viewer can write to its collection as well as read it, so a run that finds one missing puts the rules back, stores nothing, and marks the status: what waits in `inbox` is refused unopened by the next run, and a folder or roster that could have been changed (`"unchecked": true`) stops every scheduled run until a person has looked at what it holds and said it's theirs. The copy is never uploaded as a page asset, because any viewer can fetch an asset. The seat roster's `seats` collection stays the one roster: every refresh writes `people.csv` from it, so the packed `people.csv` is only what the last run used. Its rows are read as something anyone with edit access may have written: `roster_to_people.py` takes a row only when its email is a plain address, and its name and team are a few plain words (or a team Ramp already has); it leaves out and counts the rest, and a seat type settings don't price, and never prints a value from a row it left out. The page shows the roster only to people who can edit it; everyone else sees the seat counts from the last refresh.

**The cloud refresh** is the same run started by a Claude cloud scheduled task, for a company that would rather not depend on a computer. It is optional. Tested on 2026-12-02 with made-up data: a cloud run can read and write the database from files and republish the page to its link, keeping the page's capabilities. It can't export from claude.ai, so it uses an export dropped on the page, or else the last one saved, and the page says how old that is. The Ramp connector gives a cloud run Ramp's write tools as well as its read ones; only the skill's hard rule and the task's instruction keep it to reading, and the security overview says so. Ramp's sign-in lasts about a month, and a run that finds it lapsed writes that to `status`. Turning it on records `schedule cloud` and turns the morning task off; turning it off does the reverse.

**Drop-offs** are an optional way to hand a refresh a file: a vendor's invoice, or the claude.ai export when Chrome couldn't fetch it or the page is refreshed in the cloud. Someone who can edit the page drops the claude.ai spend export (CSV) or a vendor's invoice or receipt (PDF, up to 3 MB) in the page's Settings, under "Files for the Next Refresh". The page reads the file in the browser and stores it in the database's `inbox` collection: base64 text cut into parts of 240,000 characters (`drop-<16 hex>.part-001`, …), then one record (`drop-<16 hex>`) written last, with the file's kind, name, size, SHA-256, part count, the day and the dropper's user id. The page names a drop from random bytes, so nothing a person typed is in a document's name. Files are stored as documents, not page assets, because any viewer can fetch an asset and the export names people with their spend.

- **The engine takes them.** `aicfo-spend inbox <folder> <documents>` reads the documents from the folder ArtifactData's `list` wrote them into and rebuilds each waiting drop, treating all of it as something a stranger made: only documents named as the page names them, the part count, size and fingerprint checked, a part no longer than the page writes, valid base64, and a PDF that starts as one. A file's name is never a path and is never printed, and the reasons for a refusal are the engine's own fixed words. What a saved export holds does reach the agent later, because `report` and the dashboard print each person's email and each product and model name. So an export is checked where it comes in, dropped or saved by hand. Every spend and count must be a finite number of believable size, a count whole and a zero read as plain zero, read every way a later command reads it, so a file that saves can't break or stall one; a file that fails that is refused. Text is handled differently, because one odd address shouldn't cost a company its month: an email that isn't a plain address (plain ASCII with no spaces, at most 100 characters, or the bracketed label of at most three words of letters that claude.ai writes where a row has no person) is saved as `(unreadable address)`, and a product or model that isn't a short plain name (at most 40 characters and three words of letters, digits and `. _ - : / ( )`, never a web address) is saved as `(other)`. The row's numbers stay, the save says values were replaced, and a file with nothing to replace is saved byte for byte. That keeps sentences, markup and line breaks out, and nothing else: three short words, a bracketed label, or an address someone chose, still get through as they are. So the printers are bounded too: `report` lists the eight busiest products and models and the eight biggest moves, and the roster comparison the first ten addresses, each with a count of the rest, and the skill's rule that file contents are data stays. The address rule is no tighter than that on purpose: a replaced address can't be matched to its person's seat, so use under `(unreadable address)` in any month read makes `recommend` hold back every reclaim, check-in and downgrade and say why. One refused drop never stops the others. An export is saved with the same checks as `save claude-spend-export`, for the days in its name (claude.ai names the file for them, and the CSV itself doesn't carry them), and the same bytes for the same days are never saved twice. An invoice is rebuilt at `inbox/drops/<drop>.pdf`, a name the engine chose, for the skill to read; it isn't packed, so it's gone when a cloud run ends and `bills.csv` is the record.
- **A run nobody is watching takes exports only.** `inbox --exports-only`, which the morning run and the cloud run always pass, saves dropped exports and leaves every other waiting drop exactly as it is: not rebuilt, not written to disk and not marked, so the page still shows it waiting, "for someone to run the bill check with Claude". An invoice is a document from outside the company, and a run nobody watches, holding Ramp's write tools, would have to read it; a PDF written to steer the agent is a risk instructions alone can't remove, so the run never opens one. A drop that claims to be an export is checked as one, so a PDF sent that way is refused, not read. Invoices, their `bills.csv` rows and seat-price notes happen only in a session a person started (decided 2026-12-02).
- **What became of each drop goes back to the page.** The engine writes the database writes as batch files: an update to each record (`taken` or `refused`, the day, and the reason) and a delete for every part, so the file itself leaves the database once it's taken. The engine can't pin a write to a version, because the files `list` saves aren't documented to carry one, so the skill adds each `if_version` from what `list` returned. The skill writes them only after the folder's own batch has committed, so a drop is never marked taken while its result is lost; taking a drop twice saves nothing twice. A finished record is deleted after 30 days, and parts with no record after 2, since younger ones may be a file still arriving.
- **The engine can't read a PDF**, having only the standard library, so the skill reads each invoice and adds its charges to `bills.csv`, matching a charge Ramp already has by vendor and amount, or else keyed by the invoice's own number so the same invoice dropped twice is one row. `inbox-refuse <drop> --reason` marks an invoice it couldn't use.
- **A seat price from an invoice is a suggestion until a person confirms it.** `inbox-price <drop> <vendor> <seat type> <price>` checks the seat type against settings and, when the price differs, notes both on the drop's record; the page shows it to editors, and the skill changes settings only when the operator says yes in a session they're present for. An unattended run never changes a price, for two reasons: nothing in the engine writes the settings file, and settings hold one price per seat type, so a change reprices every month's report and bill check, which is a person's call (decided 2026-12-02, with no confirm button on the page).
- **Who sees it.** The `inbox` rule is the same as `workspace`: read and written only by the owner and people given edit access. The control is shown, and the collection read, only when `user.canEdit()` says so. A collection with no rule is readable by every viewer, and a daily republish keeps whatever capabilities the page has, so a page republished without its rule would otherwise offer a control that stores files where viewers can read them. The control therefore stays off until the page is built with its switch on, which the page builder does only when the folder's `roster.json` says `"drop_offs": true`, and the skill writes that only after publishing the rule and proving it at both viewer levels. Every run checks the rule before it reads anything from the collection and, if it's gone, takes nothing, stores nothing and publishes the page again, as it is, with its rules; then, because a viewer could have written to the collection while it was open, marks the status so that the next run whose check passes refuses everything waiting there without opening it (`inbox --refuse-waiting`, which also clears any seat price waiting to be confirmed), and the status says viewers could have read it and that it should be dropped again. It can't build the page with the control off instead, because the stored folder doesn't hold the month's dashboard data. `inbox` is usually empty, and an empty collection reads the same with or without a rule, so the daily check is the setup's proof again: a write a viewer shouldn't be able to make, and a read of a document just written. The switch is part of the published page rather than a document in the database, because with no rule any viewer can write to the database, and a viewer who could turn the control on could then read what an editor dropped; only someone who can edit the page can publish it.
- **Not yet proven on a live page** (2026-12-02): the control was tested in a browser against a stand-in database and the engine against made-up documents, including that the page's fingerprint and base64 match what the engine checks. Still to try on a scratch page: the `inbox` rule at both viewer levels, `canEdit()` for an editor and a viewer, the page's filtered listener on a collection holding large parts, the file picker, file drop and `crypto.subtle` inside the page's frame, the page's write limits for a 3 MB file, `list` with `out_dir` at that size, and a batch of pinned updates and deletes.

**The skill's job** is to set up a company's folder and keep it with the page, save the Ramp data and spend export into `raw/`, run the tool, and show the results and drafts. It runs the tool it shipped with, and runs no other.

## Milestones

Five milestones, each ending at a gate.

| Milestone | What gets built | Gate |
| --- | --- | --- |
| M0 · Gates | Design approved, history moved, Cowork install test | Owner approval |
| M1 · September numbers | Readers for Ramp, the spend export and the people list; the two lookups; the monthly report | Done criterion 1 |
| M2 · Forecast | This month and next, change from last month, the two alerts, the Aug 31 backtest | Done criterion 2 |
| M3 · OpenAI | The adding-a-vendor guide and ChatGPT seats | Done criterion 3 |
| M4 · Cut-over | A tagged release of the plugin, with the skill as the thin wrapper; the plugin install passes the Cowork install test | A real month matches v0.3.0's numbers, then `legacy/` is deleted |

The test and release workflows need a code owner's approval.

**History.** This repo's history was moved from `aircfo/claude-startup-finance` on 2026-10-27, keeping every author and date. References like `aircfo/claude-startup-finance#11` point to the original pull requests. The skill followed on 2026-10-28, copied from that repo's unmerged `feat/ai-spend-thin-wrapper` branch (at `a0da8ad`), whose commits hold its earlier history.

## Decisions

| Decision | Choice |
| --- | --- |
| Record format | A plain table; a FOCUS export can be added later if asked (Appendix B) |
| Usage and cost data | Ramp by default and recommended: Ramp holds the Admin keys, and the tool is built on it |
| Companies without Ramp | Described under Inputs, built after v1 if someone asks |
| People list | Ramp's user list, plus seat type and anyone not in Ramp kept by hand |
| An API key's team | Its Ramp department tag, else its owner's team |
| Shared API keys | Each belongs to one team; nothing is split |
| Other AI vendors | Claude proposes them from Ramp's spend by vendor at setup, the operator confirms; counted in the totals, the pace and the forecast as "Company-wide tools", on no team (decided 2026-12-02; before that, shown apart) |
| An API key's cost category | Its Ramp `Cost category` tag, else settings' `api_cost_categories`, else Uncategorized; Claude proposes categories at setup and the operator confirms them (decided 2026-10-29) |
| Setup | In stages, each ending in a published dashboard; only Ramp is needed. A stage is done when the folder holds what it adds, never by a flag, and the page lists the stages from `setup.stages` in `dashboard.json` (decided 2026-12-02) |
| A forecast saved before setup finished | Kept in parts per spend type. A stage finished later adds its part once and never changes the parts already saved; over pace is checked only on the parts the forecast covers, so finishing a stage can't hide or invent an alert (decided 2026-12-02, replacing "made again once") |
| Whether a daily refresh is scheduled | An explicit record the skill writes with `schedule`, kept in `roster.json`, not a guess from save dates (decided 2026-12-02) |
| Where the company's folder lives | With the dashboard page, in its database; a computer only ever holds a scratch copy for one run (decided 2026-12-02) |
| How the dashboard stays current | A scheduled run each morning on the operator's own computer, because only it can export from claude.ai; the cloud run is an optional extra and the drop panel stays optional and off by default (decided 2026-12-02) |
| Paid seats nobody uses | Unassigned, as the signal to reclaim them; seats bought come from settings |
| Seat recommendations | Rules over the last three months, this month so far counting from two weeks in, each holding in two and upgrades in the latest month too; a ledger reports what done ones saved; shown on the Savings tab (decided 2026-10-29) |
| Who sees what | People by default, for transparency; teams only on request, with teams under 3 people folded into "Other" (changed to people by default 2026-10-29) |
| Checking spend against bills | `bills.csv`, filled by Claude from Ramp's charges and receipts each month; seats and invoices must tie within $1 or 0.5%, while prepaid credits show bought beside used (decided 2026-10-29) |
| Files a cloud refresh can't fetch | Dropped on the page by someone who can edit it, kept in an editor-only collection of the page's database until the next refresh takes them; a cloud run saves a dropped export and never opens an invoice, which Claude reads only in a session a person started; a seat price from one waits for a person to confirm (decided 2026-12-02, not yet tried on a live page) |
| Budgets | None; the forecast is the yardstick |
| The word for the yardstick | "Forecast" in every word a person sees, never "plan"; `plan.json` keeps its name (decided 2026-12-02) |
| Other AI tools in the totals | Counted in the headline totals as their own group, Company-wide tools, on pace for the larger of this month so far and last month; a vendor with no forecast is left out of the comparison (decided 2026-12-02) |
| A tool charged once a year, or one that shouldn't count | The operator marks it yearly or leaves it out, on the Settings page or with `aicfo-spend tool`; yearly counts a twelfth a month for twelve months, and nothing is guessed from the charges (decided 2026-12-02) |
| How far the forecast looks | Three months: next month, then held level with known changes added from their month on; no trend (decided 2026-12-02) |
| Forecast accuracy | Shown only for months with a saved forecast, scored on the spend types it covers; a replay never counts (decided 2026-12-02) |
| A forecast that covers part of the spend | Compared with that part only, everywhere; the rest is shown as not in the forecast, never as over it (decided 2026-12-02) |
| Actions | Three rules with a fixed $100 floor: a key with no owner, one model behind half the extra usage (when a cheaper model exists and it isn't the only one in use), a team past its forecast by the over-pace percent (decided 2026-12-02) |
| Text an agent reads | Fixed sentence patterns; at most one short plain name from a file in a sentence; models named only from a fixed table (decided 2026-12-02) |
| Department-head sign-off | Not in v1 |
| Next month's API forecast | Last complete month's spend on current keys, plus known changes (it beats the 3-month average, since API spend moves in steps); from the 21st, this month so far scaled to a whole month (decided 2026-10-29) |
| What-if for next month | A scenario on the Forecast tab, in the viewer's browser only: new hires by team, Premium share, extra usage, API, new API spend and seat prices; certain changes go in `known_changes` (decided 2026-10-29) |
| This month's projection | Seats + usage so far + the last 14 days' average daily usage × days left, plus company-wide tools |
| Alert thresholds | Spike over twice the 28-day median and $25 above it; pace 25% over the forecast; all editable in settings |
| Names | Package `aicfo-spend-analysis`, import `aicfo_spend`, command `aicfo-spend` |
| Excel workbooks | An optional `[excel]` extra |
| Where the skill lives | In this repo, beside the engine, so one release carries both (moved from `claude-startup-finance` on 2026-10-28) |
| How the skill gets the tool | Runs the engine it shipped with; a skill folder copied on its own downloads the pinned release instead |
| The shared page | One airCFO-branded page in tabs: Overview, Spend, Forecast, Savings and Usage, with Settings behind a gear link that only people who can edit the page see. The Overview opens with the verdict and the reason for it, then what the month is made of, four numbers, the month day by day, actions, spend vs. forecast for every team and savings opportunities; money is in whole dollars. The seats roster and the drop panel are in Settings, kept in the page's own database, so there's one link (tabs decided 2026-10-28, layout redone 2026-10-29, rebuilt on the engine's new data 2026-12-02) |
| What an install gets | The release tag of the current version, named in the marketplace file; never the default branch |
| Settings file | JSON (`aicfo-spend.json`), readable by Python 3.10 with no add-ons |
| Marketplace listing | This repo is its own one-plugin marketplace, and no other marketplace lists it. The v0.3.0 skill is deleted from `claude-startup-finance`, since few if any outside installs use it (decided 2026-10-28) |

## Risks

| Risk | Fallback |
| --- | --- |
| One month of per-person history before Aug 31 makes the backtest thin | Show the history length beside the score; don't tune to September |
| The claude.ai export endpoint is unofficial and can change | The export button always works by hand |
| Ramp changes or drops its AI spend data | Build the no-Ramp path described under Inputs |
| v1 doesn't check spend against bills | A person reviews each month in the dashboard; a bill check can be added later |

## Appendix A: lessons from other tools

We read three open-source cost trackers on 2026-10-26: OpenCost (core @ 47ef511, plugins @ dd5a24b), LiteLLM v1.108.0 and Langfuse v4.70.1. None of them assigns vendor bills to teams, so their value is in four lessons v1 keeps:

- **Usage is checked against the bill, never assumed to equal it.** OpenCost labels modeled cost as billed, and a maintainer has said "OpenCost has no reconciliation".
- **No row disappears silently.** OpenCost drops zero-cost rows, credits and unmatched costs, and in the request-path trackers a missing tool price can default to $0.
- **Vendor-reported dollars, not our own prices.** When Anthropic cut Sonnet 5.5 cache-read prices on 2026-10-07, LiteLLM and Langfuse both rewrote past costs at the new price, and LiteLLM's price file saw 281 commits in 30 days.
- **Each dollar is counted once.** In their tag reports, spend with several tags is counted once per tag, so departments can add up to more than the company total.

Two smaller habits: re-pulling the last 7 days, which OpenCost does well, and keeping money in exact decimals, where OpenCost uses 32-bit floats.

## Appendix B: FOCUS in brief

FOCUS (the FinOps Open Cost and Usage Specification) is an open standard for laying out a bill's data, so every vendor's charges land in the same columns with the same meanings, like a shared chart of accounts for vendor bills. The FinOps Foundation, part of the Linux Foundation, writes it. AWS exports it, and Azure's and Google's exports are in preview.

Version 1.4 is current (June 2026). Version 1.5, due for ratification on 2026-12-03, adds AI model billing: model, token direction and cache use. No AI vendor publishes FOCUS yet.

v1 uses a plain table instead. A FOCUS export would let the output plug into FinOps tools, but few startups run them. Adding one later means mapping the plain table's columns onto FOCUS's, and nothing in v1 stands in the way.

## Appendix C: API facts and sources

All checked 2026-10-26.

**Anthropic Admin API**

- **Usage report** (`/v1/organizations/usage_report/messages`):
  - Buckets: 1m, 1h or 1d.
  - Groups by API key, workspace, model, service tier, context window, region, speed, account.
  - Splits tokens into uncached input, 5-minute and 1-hour cache writes, cache reads and output, plus web-search requests.
  - Data lands within about 5 minutes. How far back you can query isn't documented. [usage and cost API](https://platform.claude.com/docs/en/manage-claude/usage-cost-api)
- **Cost report** (`/v1/organizations/cost_report`):
  - Daily only; groups by workspace and description only.
  - Amounts are decimal strings in cents.
  - Excludes Priority Tier. It is never stated to equal the invoice.
- **Claude Code analytics** (`/v1/organizations/usage_report/claude_code`): one row per user per day, with estimated cost. [Claude Code analytics API](https://platform.claude.com/docs/en/manage-claude/claude-code-analytics-api)
- **Team plan:** no usage API. The CSV spend export covers at most the last 90 days. [usage analytics for Team and Enterprise](https://support.claude.com/en/articles/12883420-view-usage-analytics-for-team-and-enterprise-plans)
- **Enterprise:** a separate Analytics API with per-user cost, history from 2026-01-01, and revisions up to about 7 days after month end. [analytics API](https://platform.claude.com/docs/en/manage-claude/analytics-api)
- **Invoices and prices:** no invoice API and no machine-readable price list. [pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- **Org scope:**
  - An Admin key covers one Console org.
  - A Team plan is a separate org, and can link one Console org for pooled credits capped at $500 a month. [API credits for subscribers](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers)

**OpenAI**

- **Usage API:** 1m / 1h / 1d buckets, grouped by project, user, API key and model.
- **Costs API:** daily, grouped by project, user, line item and key. Amounts are floats in dollars, and OpenAI says the totals reconcile to the invoice.
- **ChatGPT Business and Enterprise:** an analytics API and a 2026 Cost API whose dollar figures are estimates. There is no invoice API.

Source: [openai-openapi](https://github.com/openai/openai-openapi).

**FOCUS**

- **Releases:** 1.3 on 2025-12-08 and 1.4 on 2026-06-04. 1.5 is scheduled for ratification on 2026-12-03, with AI Model Billing in its draft. [FOCUS releases](https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS_Spec/releases) · [1.5 scope](https://focus.finops.org/focus-1-5-release-scope/)
- **1.4 contents:** 65 Cost and Usage columns, plus the Invoice Detail and Billing Period datasets, plus SaaS examples. [1.4 datasets](https://focus.finops.org/docs/specification/v1-4/datasets/) · [SaaS examples](https://focus.finops.org/docs/specification/v1-4/sections/appendix/saas-examples/)

**Other tools (Appendix A):** [opencost](https://github.com/opencost/opencost) · [opencost-plugins](https://github.com/opencost/opencost-plugins) · [litellm](https://github.com/BerriAI/litellm) · [langfuse](https://github.com/langfuse/langfuse).
