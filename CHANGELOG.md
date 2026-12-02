# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow [semantic versioning](https://semver.org/). Each release's wheel is attached to its GitHub Release. The `ai-spend-analysis` skill ships in the same release; a copy of its folder on its own pins that wheel by SHA-256.

## Unreleased

### Changed

- The company's folder now lives with the dashboard page, in its database, and no longer on a computer. Setup's first stage publishes the page, proves its access rules at both viewer levels and stores the folder there. Every refresh, whoever starts it and wherever it runs, has one shape: rebuild the folder from the page into a new scratch folder, check the rules, refresh, store the folder back in one write pinned to the versions it read, update the page, write the status, delete the scratch copy. The page always wins: if the stored copy moved under a run, the run stops and writes nothing, and nothing is ever merged. **There is no upgrade path from an earlier version.** Set up again from stage 1, which makes a new page. A folder, a page or a scheduled task an earlier version left is never read, moved or deleted: a run that meets one stops with one sentence saying so. Delete an old scheduled task yourself.
- The morning task on the operator's computer is the recommended daily refresh, because only a run on a computer can fetch the claude.ai export (with Claude in Chrome). Its instruction now names the page, not a folder. The cloud refresh stays as an optional extra without that export. Only one of the two may refresh a page: the folder records which (`schedule computer` or `schedule cloud`), and a scheduled run of the other kind does nothing and says how to switch.
- The page's `status` document also says when the last run was (`at`) and what kind wrote it (`by`: `person`, `computer` or `cloud`), and when a scheduled run last did (`scheduled_at`). A session a person starts reads it and says so plainly when no scheduled refresh has run for more than 2 days. A missed morning loses nothing: the next run fetches Ramp again from the month's 1st, one month-to-date export covers the days missed, and last month is finished first when the gap crossed a month's end.
- A scheduled refresh no longer writes `summary.txt`; its summary is the run's last message. The scheduled morning run follows the same limits as the cloud run: it only reads Ramp and never opens a dropped invoice.
- Drop-offs are described as optional and off by default: for invoices, and for an export on a day Chrome couldn't fetch it. Nobody is asked to drop the export daily.
- `schedule <folder>` with no place prints what's recorded. `report` on a month with nothing saved says so instead of printing $0.00, and a `plan.json` whose amount isn't a number is refused in plain words.
- The page-by-stage tests fail, rather than skip, when Node is missing in CI.
- Setup runs in stages, each ending in a published dashboard, and only the first is needed: Ramp alone, in one sitting. The Claude usage export, seat prices, the seats roster, the bill check and the daily refresh each come after as their own optional stage. The Daily refresh and the Cloud refresh do only what's set up, and a run nobody watches never starts a stage. `init` and `settings` no longer ask for seat prices first.
- Until a stage is done, its numbers read "not set up yet", never $0 or a finding: seats and extra usage show a dash on the page, the Usage, Seats and Savings tabs say what's missing, a seat bill with no seat prices is "not checked" rather than off, and seats priced before anyone is on the roster are Unassigned as "seats roster not set up yet", a fifth reason, not "empty seat".
- A month's plan is kept in parts, one per spend type (seats, extra usage, API). A setup stage finished after the plan was saved adds its part once and leaves the parts already saved exactly as they were; a spend type with no whole month of history yet is left out and named. "Over pace" compares this month's pace for the spend types the plan covers with the plan for those types, so finishing a stage mid-month can neither raise a false alert nor hide a true one. A closed month's plan is never changed, and an empty last month means "no plan yet", not a $0 plan. `plan.json` gains `parts`; `dashboard.json` gains `pace.plan.covers`, `pace.plan.compared_cents` and `pace.by_team[].compared_cents`.
- Printed reports follow the same rule as the page: `report` and `forecast` show a dash for a spend type that isn't set up and say so under the table, notes say "not set up yet" instead of "$0", a bill for something not set up reads "not checked" with no counted amount (`not_checked` on its line in `dashboard.json`), and `forecast` says "No forecast yet" until a whole month with spend in it is saved (`forecast.ready` in `dashboard.json`).
- Savings say the one thing they wait on, "Not set up yet: …" or "Needs 2 months of the usage export; 1 saved", on the page and from `recommend`, and nothing else; `dashboard.json` carries it as `savings.not_ready`.
- The Teams and seats stage is done only when a held seat is one settings price, and `setup` prints a "To fix" line for a roster seat with no price.
- A month in the page's history is "partly saved" unless every source the folder has ever saved covers it to its last day.
- An unattended run never searches for charges or reads a receipt or invoice; it only compares the rows already in `bills.csv`.
- `init` also makes the folder's `inbox/`.
- `roster_to_people.py` says in plain words when there are no Seats tab rows to read, and leaves `people.csv` alone.
- The seats roster is kept to people who can edit the page: the page's `seats` collection now carries the rule `read admin, write admin`, proven every run with the folder's and the inbox's, and the page's Seats tab shows the roster only to editors (other viewers see the seat counts from the last refresh). With no rule, every viewer could change a seat, and a refresh nobody watches reads those rows. `roster_to_people.py` now reads the rows as untrusted: a row without a plain email is left out and counted, a name or team that isn't a few plain words is left blank with the seat kept (so an odd name can't make a held seat look empty), and no value from such a row is printed. A seat type settings don't price, or a seat on a row with no plain email, still refuses the write, naming at most who holds it and never the value, so `people.csv` stays as it was.
- The copy stored with the page is much smaller. For the two newest months it keeps each day's last save only, and cuts every claude.ai export but each month's fullest down to each person's extra usage, which is all the day-by-day view reads from them. Two whole months of daily downloads for a made-up company of 400 people, each running up extra usage every day, pack to 3 of the 5 parts one database write holds; before, that folder was refused in its first month. `pack` says what it left out and cut down, and when a folder still can't fit it says what that means and what to do. A rebuilt folder's earlier-day exports are no longer the files as claude.ai made them.
- Every run reads the page's copy, proves the rules, and only then rebuilds the folder. A rule found missing is treated as a viewer having been able to write, not only read: the run stores nothing, puts the rules back, and marks the status `unchecked`, which stops scheduled runs until a person has looked at what the folder and roster hold. Waiting drops are still refused unopened, by a read into a folder of its own, and that flag is cleared as soon as the refusals are written.
- The status's `problem` is one of a fixed set of sentences, never a path, a name or a command's words, because every viewer can read it; and a run reads the status as data.
- Each failure has its own step: Ramp unreachable, the stored copy not rebuilding, the folder too big, a store landing in part (the run keeps its working folder and names it to the operator), a publish failing after the store, the status not writing, and the operator saying no before the first publish. The first store pins a placeholder index so the write commits whole.
- A run nobody is watching asks nothing and changes no seat: the roster-against-export check and the seats-bought question wait for a person. If Chrome asks for approval or refuses, the morning run skips the export and carries on.
- `report` shows a dash, never $0.00, for API spend or extra usage when nothing is saved for that month, and says so under the table. `inbox --refuse-waiting` says to write its batch straight away. `unpack` makes the folder's `inbox/`.
- A claude.ai spend export is checked more strictly when it's saved, by `save` or from a drop. A file with a number like `Infinity` or `1e999999999` that would break or stall `report`, `pace` or `dashboard` is refused in plain words that never quote the file. An email that isn't a plain address, or a product or model that isn't a short plain name, is saved as `(unreadable address)` or `(other)` with the row's numbers kept, so a sentence can't ride into a report and one odd address doesn't cost the month. When use sits under `(unreadable address)`, `recommend` holds back reclaims, check-ins and downgrades and says why. `report` lists the eight busiest products and models, and the roster comparison the first ten addresses, each with a count of the rest.
- `inbox --refuse-waiting` refuses every waiting drop without opening it and clears seat prices waiting to be confirmed, for the cloud run after one that found the page's access rule missing.

### Added

- `aicfo-spend schedule <folder> computer|cloud|none` records that a daily refresh is scheduled, or that it was removed. The Daily refresh stage reads that record, kept in `roster.json`, instead of guessing from how often downloads were saved. The skill writes it when it creates or confirms the morning task on the operator's computer.
- `aicfo-spend setup <folder>` lists the setup stages, which are done and what the next one adds. `dashboard.json` carries the same list as `setup.stages`, each with a fixed `id`, `label`, `done` and `adds`, worked out from what the folder holds, so the page can show a setup checklist.

- Drop-offs. Someone who can edit the dashboard page drops the claude.ai spend export (CSV) or a vendor's invoice or receipt (PDF, up to 3 MB) on its Overview tab, and a refresh takes it. A cloud refresh saves a dropped export, so it no longer needs a computer for that, but never opens an invoice: `inbox --exports-only` leaves invoices untouched in the database until a refresh a person started reads them, because a run nobody watches shouldn't read a document from outside the company. The page keeps each file in its database's `inbox` collection, which only the owner and people given edit access can read, and shows them what became of it: waiting, saved, read, or not used and why. `inbox` rebuilds the files from the documents, checking every one as untrusted, saves an export for the days in its name and leaves an invoice for the skill to read into `bills.csv`; the file is deleted from the database once taken. `inbox-price` notes a seat price an invoice shows, which the page shows until a person confirms it; an invoice never changes settings by itself. `inbox-refuse` marks an invoice the refresh couldn't use. The control stays off until the skill has set and proven the collection's access rule and built the page with `"drop_offs": true` in `roster.json`.

- `pack` and `unpack` carry a workspace to and from the dashboard page's database: `pack` writes the settings, roster, bills, recommendations, frozen plans and saved downloads as one compressed copy cut into a few documents, and `unpack` rebuilds the folder from them, so no computer has to hold the files. Months older than the one before the month being refreshed keep only the downloads a whole-month report reads. The copy always fits one database write, and `pack` refuses a workspace too big for that.
- The skill's Cloud refresh: a Claude cloud scheduled task rebuilds the folder from the page's database, refreshes from Ramp, stores the folder back and republishes the page, so the daily refresh no longer needs a computer left on. The page's database rules keep the stored folder to people who can edit the page, and a `status` document says whether the last run worked. A cloud run may only read Ramp, by a new hard rule.
- `demo/acme.py` builds Acme, a made-up company's six months of AI spend, by running made-up downloads through the engine. The public demo dashboard is made from it.

## [0.3.3] — 2026-10-29

### Changed

- The dashboard is redone for a finance lead reading it mid-month. The Overview opens with the month's verdict and the reason for it ("All of the overage is API…"), then four numbers, spend vs. plan by team, the biggest savings opportunities and the top spenders. Spend puts every team against plan in one table; Usage leads with use and extra usage per person and names models plainly ("Opus 5.5"); Forecast shows monthly spend as a chart, with the what-if in its own section right below it; Seats shows how many seats were used this month; a new Savings tab lists every opportunity and what done ones saved. Money is in whole dollars except in the bill check, and the explanatory paragraphs and notes panels are gone (the notes are under "About this data").
- People are shown by default (`"visibility": "person"`), with seat recommendations on the page. `"team"` still rolls everything up to teams.
- From the 21st, next month's forecast uses this month so far, scaled to a whole month, as its newest month, so a step up in API spend counts before the month ends.
- Seat recommendations count this month so far, scaled, once two weeks are saved, and an upgrade needs the latest month's extra usage above the price gap too, so a stale recommendation drops off.
- Setup saves the two whole months before this one from the claude.ai export, so recommendations and the forecast have history from the first refresh.
- The plan records its split by product and team, so the page can say what moved spend off plan; an older plan gets the split from the same forecast replayed.

### Fixed

- The team view no longer folds a well-used product into "Other products" to cover one used by 1 or 2 people; it leaves the small one out and says so. A product as widely used as Claude Code could disappear this way.

## [0.3.2] — 2026-10-29

### Added

- A scenario on the Forecast tab: new hires by team, the share on Premium, extra usage and API up or down, new API spend and seat prices, shown against next month's forecast in total and by team. New hires fill empty seats first. It runs on the viewer's screen and saves nothing. The dashboard data adds each team's Claude seat holders to the forecast and each seat type's price and seats held.
- Other AI vendors. At setup Claude reads six months of Ramp's spend by vendor, proposes the AI vendors among them for the operator to confirm, says which Ramp can connect, and lists them in settings as `other_ai_vendors`. The daily refresh saves the month's spend by vendor (`ramp-vendor-spend`), and `report` and the Spend tab's "Other AI tools" panel show it, apart from the teams, totals and forecast.
- Seat recommendations with a ledger. `recommend` reads the last three whole months of the claude.ai export and suggests upgrades, downgrades, reclaims, check-ins and prepaid credit bundles, each rule holding in two months; it keeps them in `recommendations.csv`, for the operator only. `decide` marks one done or declined, and `recommend` then reports what done ones saved, counting a reclaim or downgrade only once settings show fewer seats bought.
- A check against the bills. `bills.csv` lists what the vendors charged each month; `report` and the Spend tab's "Against the bills" panel say which seat and invoice lines tie, within $1 or 0.5%, and by how much the rest are off. A year's seats paid up front count a twelfth each month. Prepaid credits, the way Claude Team sells extra usage, show what was paid, the credit it bought and what was used, since they tie over time rather than each month. A charge id entered twice and a vendor the tool doesn't read are refused, and the page shows last month's check beside this month's. Refresh step 3 has Claude fill the file from Ramp's charges and receipts when a month closes.
- API spend by cost category (R&D, go-to-market, cost of revenue and the like), from a `Cost category` tag on the key in Ramp or `api_cost_categories` in settings. `report` lists it, `spend.csv` has a `cost_category` column, and the Spend tab has an "API by what it's for" panel. Setup step 7 has Claude propose a category for each key for the operator to confirm.
- `known_changes` in settings: what history can't show (a new project's API key, a retired tool) by month, team and product, added to the forecast and named in its notes.
- `report` on a month that has ended says how its forecast did against doing nothing, calling it last month's total; a forecast that loses is the sign to change the method.
- Usage beside spend. The claude.ai spend export's usage columns (requests, and tokens by kind, for every person, product and model, within seats too) are read into `out/<month>/usage.csv`, summarized by `report`, and shown on a new Usage tab: how many seat holders used Claude, how concentrated use is, and use by team, product and model beside extra usage. Use is counted in fresh tokens, leaving out cache reads, which are most of every prompt. The team view folds products and models fewer than 3 people used, and each Other holds at least 3 people; the person view lists everyone.
- `scripts/seat_rows.py` builds the Seats tab's rows in one pass, from Ramp's people list, the default seats and the member lists Claude reads in Chrome, as ready-to-write batches of 50. With `--existing` it adds only people new to Ramp.
- `save --remove-original` deletes the downloaded file once it's saved, so a claude.ai export doesn't sit in Downloads.

### Changed

- Next month's API forecast is last complete month's spend on current keys, not the 3-month average. API spend moves in steps, and an average lags each one, so last month misses the next by less in practice. Spend no current key carries is left out, since a deleted key doesn't spend again.
- `roster_to_people.py` reads the Seats tab as ArtifactData saves it, one file per person, so no converter is needed.
- `save` refuses a claude.ai export whose file name says it covers other days than `--start` and `--end`.
- `init` on a folder already in use says what it holds, its saved downloads and published dashboard included, and that nothing was changed.
- `report` gives API spend not tied to a current key by vendor, with the usual cause, a key deleted or rotated this month.
- The dashboard's logo is published beside the page instead of inside it, a quarter less for Claude to read before each daily publish.
- Setup step 3 has Claude in Chrome read the seat counts from claude.ai and ChatGPT's prices, and still asks for Claude's prices, which claude.ai never shows. Setup step 4.3 gives the whole `--compare` command.

### Fixed

- The skill and the page name claude.ai's real pages: the export at claude.ai/analytics, with its MTD and Last month presets, and the members at claude.ai/admin-settings/members. It finds the export in Downloads by the days in its name, instead of asking the operator to change Chrome's download folder.
- `report --compare` says that comparing with an export is the skill's `roster_to_people.py --compare`, instead of argparse's generic error.
- The plugin installs and updates over https. The marketplace file named the repo as a `github` source, which Claude Code clones over SSH, so installing failed on any computer without a GitHub SSH key ("Permission denied (publickey)"). It takes effect as soon as it's on `main`, since installs read the marketplace file from there.

## [0.3.1] — 2026-10-28

The dashboard refreshed from the owner's review, and the fixes from the first end-to-end run on real data.

### Added

- The Overview flags data that has fallen behind: a source more than 2 days behind yesterday, or a claude.ai export missing for the month, with how to bring it up to date.

### Changed

- The dashboard's Overview leads with the alerts, and shows the month by product as a donut with its total in the middle.
- The Spend tab charts spend by vendor and the change from last month, each with its table a click away.
- The Unassigned tab says what each reason means for a finance lead, where it gets fixed, and that fixing it moves the dollars onto a team at the next refresh.
- The Forecast tab is one table: this month on pace for, beside next month's forecast, by team.
- The skill checks for Claude in Chrome before setup and every refresh. If it's missing, it says so first, gives the fix for Claude Code (`claude --chrome`) or the desktop app, and offers the export by hand, instead of carrying on with an older export. It recommends the Mac script for refreshes nobody watches.

### Fixed

- No plan is saved before any usage is. Setup publishes the page before the first refresh, and the dashboard then froze a plan of seats alone, so the month read as far over pace until it ended. Found in the first end-to-end run of the plugin on real data.

## [0.3.0] — 2026-10-28

The first release that installs as a Claude plugin, the engine and the skill together.

### Added

- The shared dashboard is split into tabs (Overview, Spend, Unassigned, Forecast, People in the person view, and Seats) and wears airCFO's brand: its navy masthead and logo, Bitter and Inter, and chart colors drawn from its palette and checked for color-blind readers in both themes. A tab can be linked to by its name, such as `#seats`.
- The Seats tab is the seats roster, replacing the separate Claude Doc: one row per person with a dropdown per vendor, kept in the page's own database so it survives every daily republish. Anyone who can open the page sees it (names, emails, teams and seat types, never spend); anyone given edit access can change a seat, and the next refresh writes `people.csv` from it. Setup moves an existing roster doc into it once.
- `dashboard.json` lists each vendor's seat types and how many were bought, which the Seats tab offers and counts against.

- The `ai-spend-analysis` Claude skill now lives in this repo, in `skills/ai-spend-analysis/`, and the repo installs as one plugin: `/plugin install ai-spend-analysis --marketplace aircfo/aicfo-spend-analysis`. The engine and the skill are released together under one version. It was copied from `claude-startup-finance`'s unmerged `feat/ai-spend-thin-wrapper` branch, where its earlier history is.
- The skill's scripts' tests (`tests/skill/`), which now run in this repo's checks, type check included, and its behavior tests (`evals/`), run by hand with `claude plugin eval`.
- `docs/releasing.md`: the release steps, including pinning the uploaded wheel's fingerprint.

### Changed

- The skill's launcher is `scripts/run_engine.py`, renamed from `aicfo_spend.py` so it can't be mistaken for the engine. It runs the engine that shipped beside it, trusting that only with the plugin's manifest beside it too. Only a copy of the skill folder on its own downloads the pinned release, as before. A test runs the Mac export script's hand-off through the real engine.
- The plugin installs from the release tag of its version, never from `main`.
- `pyproject.toml` pins hatchling exactly, so a rebuilt wheel has the same fingerprint as the released one.

### Fixed

- The launcher starts the engine in Python's isolated mode, so an `aicfo_spend` folder in the working directory can no longer run in its place, the pinned fingerprint notwithstanding.
- A failed engine download says what went wrong in plain words instead of printing a traceback.

## [0.2.0] — 2026-10-27

### Added

- `ramp-provider-totals`: Ramp's own total for each vendor, saved beside the per-key spend for the same days. API spend Ramp counts but can't tie to a current key, usually because a key was deleted or rotated during the month, now shows as Unassigned with the reason "API spend not tied to a current key", so the totals match Ramp's. `pace` adds it to the month so far as it stands; it isn't projected or checked for spikes, because a deleted key's spend moves rather than recurs.
- Notes when a vendor's keys add up to more than Ramp's total by over $1 (a copying mistake in the saved per-key answer), when Ramp's total has a vendor none of whose keys spent, and when a forecast averages months saved without Ramp's totals.

### Changed

- The person view of `dashboard` lists only the keys themselves; spend no key carries stays in Unassigned by reason.

## [0.1.0] — 2026-10-27

The first release: where a company's AI spend went and where it's heading, built on Ramp.

### Added

- `init` and `settings`: a company's folder, with seat prices, seats bought, who sees what and the alert thresholds in `aicfo-spend.json`.
- `save`: each download from Ramp (API key spend month to date, the people list) and claude.ai (the spend export) is checked, filed under its month, and made read-only.
- `report`: every dollar of seats, extra usage and API spend goes to a person and a team, or to Unassigned with one of three reasons; by team, vendor and model, with the change from last month.
- `forecast`: next month from seats and each team's average usage over the last 3 complete months; `--as-of --score` replays a past forecast against what happened.
- `pace`: where this month is heading, a plan saved once per month, and two drafted alerts, a spike and over pace.
- `dashboard`: the shared numbers in `out/<month>/dashboard.json`, rolled up to teams, with teams under 3 people folded together, unless the person view is on.
- OpenAI's API spend and ChatGPT seats, with no code of their own; `docs/adding-a-vendor.md` shows how.
