# Where the data lives

A map of every place this tool keeps data, what each holds and what writes it. The shapes are defined in the code linked here and explained in [architecture.md](architecture.md); this page copies neither.

**This repo holds no company data.** Test files are made up, and a privacy check runs before every commit ([architecture.md, Privacy](architecture.md#privacy)).

## 1. The company's folder (the workspace)

One folder per company, outside any git repo. A computer only ever holds a scratch copy for one run; the lasting copy is the packed file in section 2.

| File | What it holds | Written by | Shape defined in |
| --- | --- | --- | --- |
| `aicfo-spend.json` | Settings: seat prices, seats bought, visibility, alert thresholds, known changes | A person or Claude at setup; the engine never writes it | [settings.py](../src/aicfo_spend/settings.py) |
| `people.csv` | Each person's seat type, plus anyone not in Ramp | The skill, from the page's seat roster, or by hand | [sources/people.py](../src/aicfo_spend/sources/people.py) |
| `raw/<YYYY-MM>/` | Every download (Ramp's numbers, the claude.ai spend export), saved once and made read-only | `aicfo-spend save` | [raw_store.py](../src/aicfo_spend/raw_store.py) |
| `out/<YYYY-MM>/spend.csv` | The month's spend, one row per vendor, product, person and key | `aicfo-spend report` | [spend_table.py](../src/aicfo_spend/spend_table.py) |
| `out/<YYYY-MM>/usage.csv` | Who used which product and model | `aicfo-spend report` | [usage.py](../src/aicfo_spend/usage.py) |
| `out/<YYYY-MM>/plan.json` | The forecast saved for the month, saved once and never recomputed (`aicfo-spend forecast` only replays it) | The first `aicfo-spend pace` or `dashboard` run that needs it | [pace.py](../src/aicfo_spend/pace.py) |
| `out/<YYYY-MM>/alerts.txt` | Drafted alerts; never sent by the tool | `aicfo-spend pace` | [pace.py](../src/aicfo_spend/pace.py) |
| `out/<YYYY-MM>/dashboard.json` | The numbers the shared page shows | `aicfo-spend dashboard` | [dashboard.py](../src/aicfo_spend/dashboard.py), [page_data.py](../src/aicfo_spend/page_data.py) |
| `bills.csv` | What each vendor charged, to check spend against | Claude, from Ramp's charges and receipts, and from invoices dropped on the page | [bills.py](../src/aicfo_spend/bills.py) |
| `recommendations.csv` | Seat recommendations and what done ones saved | `aicfo-spend recommend` and `decide` | [recommendations.py](../src/aicfo_spend/recommendations.py) |
| `roster.json` | The skill's own record: the seat roster, where the daily refresh runs, and the operator's choices for other AI tools | The skill; `aicfo-spend schedule` and `tool` | [setup_state.py](../src/aicfo_spend/setup_state.py), [tool_settings.py](../src/aicfo_spend/tool_settings.py) |
| `dashboard-url.txt` | The address of the company's dashboard page | The skill | [workspace.py](../src/aicfo_spend/workspace.py) |

## 2. The dashboard page (Claude's artifact storage)

The page is a Claude artifact. The workspace is stored with it as one packed file plus a small index, and the page's own database holds a few collections. Who may read and write each is in [architecture.md, Install and the Claude skill](architecture.md#install-and-the-claude-skill).

| Store | What it holds | Written by | Shape defined in |
| --- | --- | --- | --- |
| The packed file, published with the page | The whole workspace, so no laptop is the only copy | `aicfo-spend pack`, published by the skill | [page_store.py](../src/aicfo_spend/page_store.py) |
| `workspace` collection | The index naming the packed file and its fingerprint | The skill, after `pack` | [page_store.py](../src/aicfo_spend/page_store.py) |
| `inbox` collection | Files dropped on the page for the next refresh; deleted once taken | An editor of the page | [inbox.py](../src/aicfo_spend/inbox.py) |
| `seats` collection | The seat roster: name, email, team, seat types; never spend | An editor of the page | [seat_rows.py](../skills/ai-spend-analysis/scripts/seat_rows.py) |
| `tools` collection | Choices made on the page for other AI tools, until a refresh records them | An editor of the page | [tool_settings.py](../src/aicfo_spend/tool_settings.py) |
| `status` collection | The last refresh's result; every viewer can read it | The skill, at the end of a run | [SKILL.md](../skills/ai-spend-analysis/SKILL.md) |

## 3. What the tool reads and never stores elsewhere

- **Ramp** holds the Admin keys and the AI spend. Claude fetches it through the Ramp connector; the engine only reads the files `save` filed under `raw/`.
- **claude.ai** holds the spend export. It reaches back 90 days, so it is saved at least monthly.

## 4. Wrapped (working name)

A separate folder per run, holding no workspace: `exports/` (usage exports the Owner saved), `extras.json`, and `out/` with the card files (`company-card.json`, `my-card.json`, and the `.html` page built from each). With `--people-files` the Owner's run also writes `out/people/<email>.json`, one person's own request and token totals in each and no dollars; each goes to its own person only. A personal run reads that person's own Claude sessions and keeps two working files in its folder on their computer: `sessions.json`, a digest with each session's title and the start of its first request, and `tags.json`, one work tag per session. A third, `session-counts.json`, holds numbers only. None is sent anywhere, and no text from them reaches a card. A tags file made on claude.ai (`claude-ai-tags.json`) holds a date, an hour and a tag per conversation, and no title. The shapes are in [architecture.md](architecture.md#wrapped-working-name) and `src/aicfo_spend/wrapped/shapes.py`.

## 5. This repository

- `tests/` holds made-up data only.
- GitHub Releases holds each version's wheel; the launcher pins its fingerprint ([deploy-setup.md](deploy-setup.md)).
