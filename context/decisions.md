# Decisions

Significant choices, newest first: the date, the decision, why, and what was turned down. Add an entry in the same change that makes the choice. [architecture.md](architecture.md) describes how the tool works today and keeps a one-line table of every current choice; this log says when and why each one changed.

Entries before 2026-12-06 were gathered from dated notes in the design doc.

## 2026-12-06: Wrapped is built in this repo, as two analyses

A year-in-review of Claude use ("Wrapped" is a working name) ships as a second skill in this plugin and a second group of engine commands. A company card is run by an Owner from usage exports and names no one; a personal card is run by each person from their own sessions. The contract is in [architecture.md](architecture.md#wrapped-working-name).

- **Why this repo:** it reuses the export reader and the page builder's approach, and one plugin install carries both. **Turned down:** a separate repo that depended on this one, and a shared toolkit repo.
- **Why people run their own card:** only a person's own sessions show what they used Claude for and how, and nobody's card is made for them. **Turned down:** the Owner making personal cards from a list of people who agreed.
- **A person's own Claude reads their own sessions and sorts each into a fixed list of work tags.** Only tag counts reach the card. **Why:** an archetype built from which product someone opened says little; one built from what they did with it is worth sharing. **Turned down:** reading no session text at all (the first draft), and archetypes by product.
- **Sessions are read where they are kept:** Claude Code and desktop Cowork on the person's computer, and Chat and Cowork on claude.ai from inside claude.ai, through Claude's past-chats tool. Tried on 2026-12-06, that tool listed conversations back to January.
- **The Owner can hand each person a file of their own totals**, for exact request and token counts across products. It only exists where an Owner has been saving exports, which most companies won't have, so the company run writes the files only when asked.
- **Archetypes, styles and badges follow fixed rules**, with no ranking of one person against another. **Turned down:** "top X%" claims.
- **The work tags, archetypes and styles were approved by the owner on 2026-12-06.** Changed after that approval, from the first run on real data and an independent review, and approved by the owner on 2026-12-07: Automating now means building or setting up what repeats, not running it; a card is one calendar year; scheduled runs are never tagged; a style or a time-of-day badge needs at least 10 sessions; the connectors and longest-session highlights are left off. **Still open:** whether a card ever shows dollars (it shows none).
- **The folder comes before the card's name in a command** (`wrapped <folder> company`), because the skill's launcher passes every command that way. **Turned down:** changing the launcher, which every install of the spend skill depends on.
- **Personal conversations are left off a card** (owner, 2026-12-07). The person's own Claude leaves them out when it tags. **Why:** on the first real run they made "Everything else" the largest kind of work. **Turned down:** counting them under `other`.
- **The public name is undecided** until teammates have seen a built version.

## 2026-12-06: Repo docs follow the airCFO layout

The design doc became `context/architecture.md` and the release steps became `context/deploy-setup.md`, with this log and `context/data-storage.md` added beside them. **Why:** every airCFO repo keeps the same four docs in the same place, so people and Claude know where to look. `docs/adding-a-vendor.md` stays where it is, because it is a guide for outside contributors. **Turned down:** leaving the docs in `docs/` and asking for an exception.

## 2026-12-06: Ruff and ty join the check; mypy stays

`scripts/check.sh` runs Ruff, ty, mypy and the tests, and development is pinned to Python 3.10. **Why:** Ruff and ty are the airCFO standard for Python; 3.10 is the oldest Python the engine supports, so a check on it catches anything newer slipping in. mypy stays for now because it is the tool that refuses an explicit `Any`; whether to drop it later is open. **Turned down:** developing on 3.13.

## 2026-12-06: The v0.3.0 scripts in `legacy/` are deleted

**Why:** they were kept until a real month had been checked against them, and that check is done. Git history and the tag `v1.0.0` keep them.

## 2026-12-03: The company's folder is stored as one packed file and an index

The folder is published with the dashboard page as one file, and the page's database holds only a small index naming it. **Why:** the copy never passes through Claude. The owner accepted that anyone the page is shared with may be able to read the file, since person-level AI spend is not sensitive inside a team. **Turned down:** storing the folder as parts in the page's database (the choice made the day before).

## 2026-12-03: The dashboard page uses plain headings

From the owner's review of the preview page.

## 2026-12-02: The company's folder lives with the dashboard page, on no computer

A computer only ever holds a scratch copy for one run. **Why:** a laptop that has to be on is acceptable; a folder that exists only on that laptop is not.

## 2026-12-02: The dashboard stays current from a morning run on the operator's own computer

**Why:** only that computer can export from claude.ai. A cloud run is an optional extra, and the drop panel is optional and off by default.

## 2026-12-02: Setup happens in stages, and only Ramp is needed to start

Each stage ends in a published dashboard. A stage is done when the folder holds what it adds, never by a flag. Whether a daily refresh is scheduled is an explicit record, not a guess from save dates.

## 2026-12-02: Other AI tools count in the totals as "Company-wide tools"

They sit beside the teams, on no team. The operator says which tools count and whether each is billed monthly or yearly. **Turned down:** showing them apart from the totals, and guessing yearly billing from the charges (it could not tell a yearly bill from a cancelled tool).

## 2026-12-02: Forecast rules

- The forecast looks three months ahead: next month, then held level with known changes added. No trend.
- A forecast that covers part of the spend is compared with that part only; the rest is shown as not in the forecast, never as over it.
- A forecast saved before setup finished is kept in parts per spend type; a stage finished later adds its part once. This replaced "made again once".
- Accuracy is shown only for months with a saved forecast.
- People always read "the forecast", never "the plan"; the file keeps the name `plan.json`.

## 2026-12-02: Actions follow three fixed rules with a $100 floor

A key with no owner, one model behind half the extra usage, and a team past its forecast by the over-pace percent.

## 2026-12-02: Text an agent reads is built from fixed sentence patterns

At most one short plain name from a file in a sentence, and models named only from a fixed table. **Why:** text from a company's files must not be able to steer an agent that reads the page.

## 2026-12-02: An unattended run never changes a seat price or opens an invoice

Files dropped on the page wait in an editor-only collection. A cloud run saves a dropped export; an invoice is read only in a session a person started, and a seat price from one waits for a person to confirm. **Why:** a price change reprices every month's report, which is a person's call.

## 2026-10-29: People are shown by default

Shared outputs name people; teams-only is available on request, with teams under 3 people folded into "Other". **Why:** the owner decided transparency about who uses AI and what it costs matters more at this stage than keeping individuals out of view. **Turned down:** teams only by default.

## 2026-10-29: Spend is checked against the bills

`bills.csv` is filled from Ramp's charges and receipts each month; seats and invoices must tie within $1 or 0.5%.

## 2026-10-29: Next month's API forecast is last month's spend on current keys, plus known changes

**Why:** it beats the 3-month average, since API spend moves in steps. From the 21st, this month so far is scaled to a whole month.

## 2026-10-29: Seat recommendations, cost categories and the what-if

Seat recommendations follow rules over the last three months, with a ledger of what done ones saved. An API key's cost category comes from its Ramp tag, then settings. The what-if for next month runs in the viewer's browser only.

## 2026-10-28: The skill lives in this repo, and the repo is its own marketplace

The skill moved here from `claude-startup-finance`, so one release carries the engine and the skill. No other marketplace lists it. The shared page is one page in tabs.

## 2026-10-27: Design approved

The starting choices: a plain table as the record format; built on Ramp, which holds the Admin keys; standard library only at run time; settings in JSON; no budgets, the forecast is the yardstick.
