# aicfo-spend-analysis

Open-source AI spend analysis, built on Ramp. Each month it answers two questions about a company's AI spend: **where did it go**, and **where is it heading?**

- Every dollar of Anthropic and OpenAI spend goes to a person and a team. Anything it can't place shows as Unassigned, with the reason.
- It projects this month and next, and flags days that spike.
- Ramp holds the Admin keys. This tool reads the AI spend Ramp already collects and never touches a key.
- It's plain Python with no add-on packages, and it runs without Claude. In Claude, the `ai-spend-analysis` skill that ships in this repo fetches the data and shows the results.

## Status

v1.0.0 is the latest release; it keeps no upgrade path from v0.3.3, the release before it, so set up again from stage 1 (v0.3.0 was the first that installs as a Claude plugin); [CHANGELOG.md](CHANGELOG.md) says what's in it, and the design is [context/architecture.md](context/architecture.md). Until a real month has been checked against them, the v0.3.0 scripts it replaces live in [`legacy/`](legacy/), moved here from `claude-startup-finance` with their history.

## What you need

- **Ramp**, with your Anthropic or OpenAI Admin key (or both) added in Ramp's AI spend settings. A Ramp admin adds them, and this tool never touches a key.
- **A Claude Team plan and one of its Owners.** Each person's extra usage comes only from claude.ai's spend export, and the export and the member list are reached through an Owner's sign-in. Whoever runs the tool doesn't have to be that Owner.
- **Claude Code 2.1.275 or later**, to install the plugin. The engine on its own runs without Claude.
- **Python 3.10 or later.** The one built into macOS is 3.9, so a Mac needs a newer one.

## In Claude

This repo installs as one Claude plugin, the engine and the skill together:

```
/plugin install ai-spend-analysis --marketplace aircfo/aicfo-spend-analysis
```

That installs the tagged release the marketplace file names, never unreleased work. To try unreleased work instead, load a checkout with `claude --plugin-dir <checkout>`. Then ask "set up AI spend tracking". Setup is a conversation in stages, and the first one needs only Ramp: Claude reads API spend and your people list from Ramp and publishes a dashboard that stays private until you share it. Your company's files are kept with that page, packed into one file published with it, so nothing depends on one laptop. Anyone you share the page with may be able to read that file through Claude's tools, so share the page only with people who may see names and spend, and don't open it to anyone with the link. In Cowork a run reads who the page is shared with and stores nothing when it's open that way; Claude Code's tools don't report sharing, so a session asks you, and a run nobody is watching can't check and says so. A copy already stored on a page that is later made public is open until the page is private again; [the design](context/architecture.md) says more. That takes one sitting. Each later stage is optional and adds one thing to the same page: the Claude usage export (each person's extra usage), seat prices, who holds which seat, a check against the vendors' bills, and a refresh each morning, run by a scheduled task on your own computer (a cloud task can do it instead, without the claude.ai export). Until a stage is done, the page says "not set up yet" where its numbers would go; say "continue setup" to add the next one. The skill is [skills/ai-spend-analysis/SKILL.md](skills/ai-spend-analysis/SKILL.md), and [its security overview](skills/ai-spend-analysis/references/security-overview.md) is one page for whoever approves it.

## Without Claude

```
uv tool install git+https://github.com/aircfo/aicfo-spend-analysis@v1.0.0
aicfo-spend init ~/acme-ai-spend --company "Acme"
aicfo-spend settings ~/acme-ai-spend
```

`init` sets up a company's folder, which must sit outside any git repo because it will hold real spend data. Save Ramp's API spend and people list into it and the reports work; seat prices and seats bought go into its `aicfo-spend.json` when you have them, and `settings` checks the file and summarizes it. `aicfo-spend setup <folder>` lists the setup stages, which are done and what the next one adds.

Then save the month's inputs and report on it:

```
aicfo-spend save ~/acme-ai-spend ramp-people --start 2026-10-01 --file users.json
aicfo-spend save ~/acme-ai-spend ramp-api-keys --start 2026-09-01 --end 2026-09-30 --file keys.json
aicfo-spend save ~/acme-ai-spend ramp-provider-totals --start 2026-09-01 --end 2026-09-30 --file totals.json
aicfo-spend save ~/acme-ai-spend claude-spend-export --start 2026-09-01 --end 2026-09-30 --file spend.csv
aicfo-spend report ~/acme-ai-spend 2026-09
aicfo-spend forecast ~/acme-ai-spend
aicfo-spend pace ~/acme-ai-spend
aicfo-spend dashboard ~/acme-ai-spend
```

`report` shows the month by team and vendor, how it moved from last month, API spend by cost category (from a `Cost category` tag in Ramp or `api_cost_categories` in settings), and who used Claude and how much (by team, product and model). With `other_ai_vendors` in settings and Ramp's spend by vendor saved, what other AI vendors were paid counts in the total as its own group, "Company-wide tools", in `report`, `pace`, `forecast` and the dashboard. `recommend` suggests seat changes and credit bundles, keeps them in a ledger, and once `decide` marks one done, reports what it saved. With a `bills.csv` of what the vendors charged, `report` also checks the month against the bills. `forecast` projects next month; add `--as-of 2026-08-31 --score 2026-09` to replay a past forecast and see how far off it was. `pace` shows where this month stands and drafts the two alerts: a team's day spiking, and the month on pace to run well over its forecast. `dashboard` writes all of it to `out/<month>/dashboard.json` for a shared page in five tabs: Overview, Spend, Forecast (with a what-if for next month), Savings and Usage, plus Settings, which only people who can edit the page see, for dropped files and corrections to the seat roster. `pack` writes the workspace as a few small documents for the dashboard page's database and `unpack` rebuilds it from them in an empty folder, which is where the skill keeps it: every refresh rebuilds the folder from the page and stores it back. `inbox` takes the files people drop on that page (the claude.ai spend export, or a vendor's invoice) from the documents its database holds, checks each one, saves an export as a download and leaves an invoice for whoever runs the refresh to read; with `--exports-only`, as an unattended run passes, it leaves every invoice unopened; `inbox-price` notes a seat price an invoice shows for a person to confirm, and `inbox-refuse` marks an invoice that couldn't be used. It names each person by default, for transparency about who uses AI and what it costs; set `"visibility": "team"` to roll people up to teams instead, with teams under 3 people folded together.

Spend downloads cover the month to date, from the 1st; the people list is one day's snapshot. `ramp-provider-totals` is Ramp's AI spend summary (cost grouped by provider) for the same days as `ramp-api-keys`, so spend no current key carries is counted too. `ramp-vendor-spend` is Ramp's spend report grouped by vendor, for other AI vendors. Ramp's answers are saved as Ramp returns them, with every page joined into one list. In Claude, the skill does these steps for you.

`pack <folder> <out>` and `unpack <documents> <folder> --file <path>` carry a folder to and from the dashboard page. `pack` writes the folder as one text file to publish (`<out>/files/d/<random name>.txt`; the name gives each store a new file and is not a privacy measure) and a small index for the page's database (`<out>/workspace/index.json`), and prints the file's SHA-256. `unpack` rebuilds the folder from that index and the file as fetched back, after checking both fingerprints, and refuses anything else without writing a file. The skill runs both; you only need them to move a folder by hand.

No install? Run it from a checkout: `PYTHONPATH=src python3 -m aicfo_spend --help`.

## Development

```
scripts/check.sh
```

That runs Ruff, ty, mypy and the tests, the same as CI. `git config core.hooksPath .githooks` turns on the pre-commit hook, which runs the fast part (`scripts/check.sh --quick`).

See [CLAUDE.md](CLAUDE.md) for the rules every change follows, and [docs/adding-a-vendor.md](docs/adding-a-vendor.md) to add a vendor (usually no code).

**See it first:** [the demo dashboard](https://aircfo.github.io/aicfo-spend-analysis/) is the real page on made-up data, for a company called Acme. It's rebuilt from this repo whenever `main` changes, by `python -m demo.site <folder>`.

To see the tool on made-up data, build Acme, the company behind the demo dashboard. The folder has to be outside this repo:

```
uv run python -m demo.acme ~/acme-demo
python3 skills/ai-spend-analysis/scripts/build_dashboard_page.py ~/acme-demo
```

## License

MIT. See [LICENSE](LICENSE).
