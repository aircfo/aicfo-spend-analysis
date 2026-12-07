# aicfo-spend-analysis

Open-source AI spend analysis built on Ramp: the engine in `src/aicfo_spend/` and the Claude skill in `skills/ai-spend-analysis/`, released together as one plugin. Finance teams outside airCFO install it, and the repo is public, so nothing from a real company may ever land here. The design is [context/architecture.md](context/architecture.md); read it before changing behavior.

## Check your work

`scripts/check.sh` runs everything CI runs: Ruff (lint and format), ty, mypy and the tests. Run it before saying you're done and report the result honestly, including failures. CI runs the same in its `Check` job on Python 3.10 (the version in `.python-version`, the oldest supported), and the tests and mypy again on 3.13. `scripts/check.sh --quick` leaves out the tests and is what the pre-commit hook in `.githooks/` runs; turn the hook on once per clone with `git config core.hooksPath .githooks`.

`uv run ruff format .` and `uv run ruff check --fix .` fix most of what Ruff reports.

## How changes ship

Branch → pull request → CI passes → merge. The default branch is protected. Use conventional commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`).

Merging ships nothing to users: installs get the release tag named in `.claude-plugin/marketplace.json`, never `main`. A person runs the release, following [context/deploy-setup.md](context/deploy-setup.md). Merging does rebuild the public demo page, from made-up data.

Changes to the paths in `.github/CODEOWNERS` (CI config, dependencies and `uv.toml`, the plugin files, the launcher) need a code owner's approval. Say so when a change touches one.

## Hard rules

- **No company data in this repo, ever.** Tests use made-up data. Never commit a company's files, real names or keys; check every change against real names from the people list and spend exports before committing.
- **Money is `Decimal`**, never `float`. Read JSON with `parse_float=Decimal`.
- **Standard library only at run time**, Python 3.10 or later. Cloud routines can't install packages. Dev tools (pytest, mypy, Ruff, ty) live in the `dev` dependency group. The one exception is the skill's optional Mac export script, which brings Playwright itself with `uv run --with playwright`.
- **One version.** `.claude-plugin/plugin.json`, `src/aicfo_spend/__init__.py`, `ENGINE_VERSION` in the skill's `scripts/run_engine.py` and the release tag in `.claude-plugin/marketplace.json` always match, and tests check it. A release also pins the uploaded wheel's SHA-256 in `run_engine.py`.
- **`uv.toml` holds the 5-day package age limit.** An exception to it needs a code owner's approval.
- **Type-hint everything.** ty and mypy both run; mypy runs strict and is what refuses an explicit `Any`: take `object` and narrow it.
- **Errors people see are plain words** that say what to fix, raised as a `UserError` (`SettingsError`, `WorkspaceError`, `InputError`) and printed by the CLI.
- **Tests are named as sentences.**

## Where things live

- `src/aicfo_spend/`: the engine. `cli.py` declares the `aicfo-spend` command, which is the tool's whole interface.
- `skills/ai-spend-analysis/`: the Claude skill (`SKILL.md`) and its scripts, including the launcher `run_engine.py`.
- `src/aicfo_spend/wrapped/` and `skills/ai-wrapped/`: Wrapped (a working name), a year-in-review card of Claude use. Its skill runs the engine through the spend skill's launcher.
- `.claude-plugin/`: the plugin and its one-plugin marketplace.
- `tests/`: the tests, on made-up data. `evals/`: behavior tests for the skill.
- `demo/`: builds the public demo page for a made-up company.
- `context/`: how the tool works and why. `docs/adding-a-vendor.md`: the guide for adding a vendor.

## Docs to keep current

- After a change in behavior, update `context/architecture.md` in the same change. A change to the skill's steps updates its `SKILL.md` too.
- After a significant choice, add a dated entry at the top of `context/decisions.md`.
- After adding or moving a file the tool writes, or a collection on the page, update `context/data-storage.md`.
- After a change to how a release is made, update `context/deploy-setup.md`.
- Every change a user would notice goes in `CHANGELOG.md` under `[Unreleased]`.
