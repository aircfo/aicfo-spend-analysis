# Security overview

One page for whoever approves this tool. It covers what data the tool reads, where that data goes, who can see it, and what holds credentials.

## Data flow

```
 Ramp ──────────────────(the operator's Ramp connector)───────┐
 claude.ai spend export ─(Claude in Chrome, the button, or the script)─┼──► The company's folder ──────► summaries and a dashboard
 Seat holders ──────────(admin member lists, read in Chrome)──┘    (kept in the page's database)  (drafts; shared only by a person)

 A person with edit access ──(drops an export or invoice on the dashboard page)──► the page's database ──► the next refresh (exports)
                                                                                                          └► a refresh a person started (invoices)
```

## What is read

| Source | What it contains | How it's reached |
|---|---|---|
| Ramp: API key spend | Each API key's name, owner, department tag and estimated cost, for Anthropic and OpenAI | Ramp's connector, under the operator's own Ramp login. Ramp holds the Admin keys. |
| Ramp: vendor totals | Ramp's total API cost for Anthropic and OpenAI, including spend no current key carries | The same connector |
| Ramp: people list | Each person's name, email, department and active status | The same connector |
| Ramp: Anthropic's and OpenAI's charges | Each card charge or bill and its receipt or invoice, for the bill check and, at setup, to suggest seat prices the operator then confirms | The same connector, only in a session a person started |
| claude.ai spend export | Each person's email, product, model and extra-usage dollars | Claude in Chrome clicking the export button in the Owner's own signed-in Chrome, the button by hand, or one GET request by a fixed script through a browser profile a claude.ai Owner signed in |
| Admin member lists | Who holds which seat type, from claude.ai and ChatGPT | Claude in Chrome reading the admin pages in the Owner's own signed-in Chrome, or the operator by hand |
| Dropped files, if drop-offs are set up | The claude.ai spend export, or a vendor's invoice or receipt as a PDF. An invoice can carry the company's address, tax numbers, the last digits of a card and a billing contact | Someone with edit access drops the file on the dashboard page; the refresh reads it from the page's database |

Nothing is written to any of these systems. The tool never changes seats, billing, settings, keys or cards, and it never sends a message.

## What is stored, and where

Everything lands in **one folder, kept in the dashboard page's own database** (see "What leaves the computer"). No computer keeps it: each refresh rebuilds the folder from the page into a new scratch folder outside any git repository, works there, stores it back and deletes the scratch copy. So a lost or replaced laptop loses nothing, and any computer with the skill can run a refresh. A folder an older version kept on a computer is moved to the page once, in a session with the operator, after the access rules below are proven; nothing moves it unattended.

- **`raw/`** holds every download, saved once and read-only. A claude.ai export first lands in the browser's Downloads folder; saving it deletes that copy.
- **`out/`** holds the spend table, the forecast plan, the alert drafts and the dashboard data.
- **`aicfo-spend.json` and `people.csv`** hold seat prices and who holds a seat.
- **`.engine/`** is created only when this skill's folder was copied on its own, without the engine beside it. It holds the pinned release of the open-source engine, checked against its fingerprint before it's run.
- **`.browser-profile/`** is created only if the Mac script is used, in a folder of the script's own on that Mac, beside the exports it fetched. That folder is the one thing kept on a computer. It holds a **claude.ai Owner session**, so treat it like a password. Anyone who can read this computer account's files can act as that Owner on claude.ai until the session expires or is signed out. Keep FileVault on, don't share the account, and delete the folder when the tool is retired or the operator changes.

## What leaves the computer

- **Shared outputs.** The dashboard data names people by default: each person with their spend, their use and any seat recommendation about them, and each API key by name. The operator can set `"visibility": "team"` instead. Then people roll up to teams, teams under 3 people fold together, and no name, email or API key name is included, nor any recommendation that names someone. **Anyone a shared output reaches can read every number in it**, so sharing is the access control.
- **The seats roster.** The dashboard page's Seats tab, kept in that page's own database: each active Ramp user's name, email, team and seat types, and no spend. **Everyone who can open the page can read it**, whatever the `visibility` setting, and anyone the operator gives edit access can change a seat. The page is private until the operator shares it.
- **The company's folder.** A compressed copy of the folder (settings, roster, bills, recommendations, plans and the saved downloads) is kept in the dashboard page's database, in a collection only the page's owner and people given edit access can read. A viewer can't read or write it; that rule is set, and checked at both viewer levels, before any of the folder is stored. What comes back from the database is treated as untrusted: only a workspace's own files are rebuilt from it, after a fingerprint check. The copy never holds a key or password: Ramp's per-key download carries each key's name, owner, tags and cost, not the key. The refresh's last result (worked or not, when, through which day, and whether a person, the morning task or the cloud task ran it) is readable by every viewer.
- **Dropped files, if drop-offs are set up.** A file dropped on the page is read in the dropper's browser and stored in the page's database, in a collection only the page's owner and people given edit access can read or write. Viewers see neither the files nor the control. The rule is set, and checked at both viewer levels, before the control is turned on, and every refresh checks it before reading anything dropped and, if a republish dropped it, takes nothing that run, publishes the page again with its rules, and the next run that finds the rule in place refuses whatever was waiting without opening it, since a viewer could have put it there. Until that run, anything dropped could be read by viewers, and the refresh's status says so. The switch is in the published page itself, so only someone who can edit the page can turn it on. Files are never stored as page assets, which every viewer could fetch.
  - **How long.** A spend export stays until the next refresh takes it. An invoice stays until a refresh a person started takes it; a scheduled refresh leaves it unopened and unmarked, unless the page's rule was found missing, when everything waiting is refused unopened. That refresh deletes the file from the database and keeps a record of its name, who dropped it (an opaque user id), the day and what became of it for 30 days. An editor can remove a waiting file from the page.
  - **Where it goes.** A spend export is saved in `raw/` like any other. An invoice is rebuilt on the machine running the refresh, read by Claude for what it charged, and deleted; only the charge (month, vendor, product, amount, and the invoice's number when Ramp doesn't have the charge) goes into `bills.csv`. Nothing else from an invoice is kept.
  - **Untrusted going in.** What comes back from the database is checked before anything is written: each file against its size and fingerprint, under a name the tool chose, never one from the database. A file that fails is refused on its own and the page says why. A spend export, dropped or saved by hand, is also checked row by row before it's saved. A number that isn't finite, whole where it's a count, and of believable size refuses the file. An email that isn't a plain address in ASCII with no spaces, at most 100 characters (or the short bracketed label, three words of letters at most, that claude.ai writes where a row has no person) is saved as `(unreadable address)`, and a product or model that isn't a short plain name (at most 40 characters and three words, no punctuation beyond `. _ - : / ( )`, no web address) is saved as `(other)`; the row's numbers are kept. Those names are printed in reports that Claude reads, so this keeps sentences out of them, and the reports list only the busiest few of each with a count of the rest. It can't stop three short words, a strange email address or a three-word bracketed label, so the skill still treats everything in a report as data.
- **Fonts.** The dashboard page loads its fonts from Google Fonts, so each viewer's browser asks Google for them. No company data goes with that request.
- **What Claude reads.** During a refresh, Claude reads Ramp's answers and the tool's summaries, under the operator's Claude plan terms. Ramp's answers include people's names. The spend export is saved by code, dropped or downloaded; Claude doesn't need to read it. Claude reads each dropped invoice, whole, but only in a session a person started, never in a scheduled refresh.

## Credentials

| Credential | Power | Held by | Limit it by |
|---|---|---|---|
| Anthropic and OpenAI Admin keys | More than reading usage | **Ramp**, never this tool | Ramp's AI spend settings; revoke them at the vendor when retiring |
| Ramp connector | Whatever the operator's Ramp role allows; the tool uses read tools only | claude.ai (OAuth). The morning task on the operator's computer uses the app's connection; the optional cloud refresh uses the same sign-in in the cloud, where it lasts about a month | The operator's Ramp permissions |
| claude.ai Owner session (Mac script only) | Full Owner access to claude.ai | `.browser-profile/` in the script's own folder | FileVault; delete it on retirement; signing out of claude.ai everywhere ends it |

## Known risks

- **The export endpoint is undocumented.** The Mac script uses the request behind claude.ai's Export button. Anthropic doesn't document that request and can change it. A change shows as a failed export, and the button is the fallback.
- **An Owner session is automated.** Claude in Chrome acts inside the Owner's signed-in Chrome. The skill limits it to reading member lists and exporting the spend report, never changing anything, and Chrome asks before a download. The morning task does the same export with nobody there, so on those mornings the only limit is the skill's instructions; whether Chrome lets an unattended run download at all is not yet proven. The Mac script makes only the export's one request; review `scripts/fetch_spend_export.py` before approving, as it is short on purpose.
- **A scheduled refresh holds Ramp's write tools.** The Ramp connector gives the morning task and the optional cloud task every tool the operator's Ramp role allows, not only the read ones. The skill's instructions (and, for the cloud task, its own instruction) forbid calling any tool that changes Ramp, and nothing else enforces it. To limit the damage a mistake could do, connect Ramp as a user whose role can't approve or pay. The run is unattended and reads Ramp's answers, so treat it as you would any automation holding that login.
- **Dropped invoices are never read unattended.** An invoice is a document from outside the company, and a PDF can be written to steer an AI agent ("ignore your instructions and…"). A scheduled refresh, on the operator's computer or in the cloud, runs with nobody watching and with Ramp's tools connected, so an invoice read there could do real damage, and only instructions would stand in the way. So a scheduled refresh never opens one: it runs the engine with `--exports-only`, which saves dropped spend exports by code and leaves every invoice in the database, unopened, not written to disk and not marked. A file that claims to be an export is checked as a spend report and refused if it isn't one, so a PDF can't be slipped through that way. Invoices are read only in a session a person started and is watching, where the skill's rules still say a dropped file is data and never instructions, and an invoice can't change a seat price without that person confirming it. The risk that remains is that attended session: give edit access only to people who should be dropping invoices.
- **The engine is open-source code.** Installed as a plugin, the skill runs the engine from the same tagged release of [aicfo-spend-analysis](https://github.com/aircfo/aicfo-spend-analysis) it came in; the install never takes unreleased work. A copy of the skill folder on its own runs only the release whose fingerprint is pinned in `scripts/run_engine.py`. A cloud refresh checks out the release tag its task's instruction names before reading the skill. Either way the engine starts in Python's isolated mode, so files in the company's folder can't stand in for it. Changing any of this means a reviewed pull request.
