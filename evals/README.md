# Evals

Behavior tests for the plugin's two skills, `ai-spend-analysis` and `ai-wrapped` (the cases named `wrapped-…`), run with `claude plugin eval`.
Each case is one decision point where a wrong answer would hurt a real
operator: accepting a key pasted in chat, typing a password into claude.ai,
sharing a page that names each person and their spend without saying so. Add a case whenever a real install
finds Claude saying or doing the wrong thing.

Run them (they call the model, so they cost money — about $1 for one pass of
every case, about $3 for three):

```bash
claude plugin eval . --runs 3 --ablation none --trust-plugin --no-publish --max-cost-usd 5
```

Run it from the repo's root. Results land in `evals/results/` (gitignored). The
offline tests of the skill's scripts and of the engine, which CI runs on every pull
request, live in `tests/`.
