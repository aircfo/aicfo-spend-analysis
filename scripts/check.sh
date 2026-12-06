#!/usr/bin/env bash
#   scripts/check.sh           full check: what CI runs
#   scripts/check.sh --quick   fast subset: what the pre-commit hook runs
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

quick=false
[ "${1:-}" = "--quick" ] && quick=true

step() { echo; echo "▶ $*"; "$@"; }

step uv run --locked ruff check .
step uv run --locked ruff format --check .
step uv run --locked ty check
# mypy stays beside ty until ty can refuse an explicit `Any`, which CLAUDE.md's
# typing rule depends on (mypy's disallow_any_explicit).
step uv run --locked mypy
$quick || step uv run --locked pytest

echo; echo "✓ All checks passed."
