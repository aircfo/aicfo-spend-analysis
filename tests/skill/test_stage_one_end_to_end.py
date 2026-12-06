"""Setup stage 1, as SKILL.md names its commands: from an empty folder and Ramp alone to a built page."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import build_dashboard_page as builder
import pytest

from aicfo_spend import cli, dashboard, pace
from aicfo_spend.cli import main as engine
from aicfo_spend.months import Month
from tests.factories import ramp_key, ramp_keys_answer, ramp_people_answer, ramp_totals_answer, ramp_user


def embedded(page: str) -> dict[str, object]:
    start = page.index('id="spend-data">') + len('id="spend-data">')
    data: object = json.loads(page[start : page.index("</script>", start)])
    assert isinstance(data, dict)
    return data


def part(value: object, *keys: str) -> object:
    for key in keys:
        assert isinstance(value, dict), f"expected an object holding {key!r}"
        value = value[key]
    return value


class TheTwentySecond(date):
    """The commands ask the clock for today, and the page they build depends on the day."""

    @classmethod
    def today(cls) -> TheTwentySecond:
        return cls(2026, 10, 22)


def test_ramp_alone_goes_from_an_empty_folder_to_a_built_page(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for module in (cli, pace, dashboard):
        monkeypatch.setattr(module, "date", TheTwentySecond)
    today = date(2026, 10, 22)
    yesterday = today - timedelta(days=1)
    month = Month.of(yesterday)
    before = month.previous_month()
    folder = tmp_path / "AI-Spend"
    inbox = tmp_path / "inbox"
    inbox.mkdir()

    def save(source: str, content: bytes, start: date, end: date | None = None) -> None:
        file = inbox / f"{source}.json"
        file.write_bytes(content)
        days = ["--start", start.isoformat()] + (["--end", end.isoformat()] if end else [])
        assert engine(["save", str(folder), source, *days, "--file", str(file)]) == 0

    assert engine(["init", str(folder), "--company", "Acme"]) == 0
    for first, last, scale in ((month.first_day, yesterday, 1), (before.first_day, before.last_day, 2)):
        keys = ramp_keys_answer(
            ramp_key("backend", 30000 * scale, "sam.cho@example.com"),
            ramp_key("support-bot", 1200 * scale, "pat.lee@example.com", provider="OPENAI"),
        )
        save("ramp-api-keys", keys, first, last)
        save("ramp-provider-totals", ramp_totals_answer(ANTHROPIC=f"{300 * scale}.00", OPENAI=f"{12 * scale}.00"), first, last)
    people = ramp_people_answer(ramp_user("pat.lee@example.com", "Support"), ramp_user("sam.cho@example.com", "Engineering"))
    save("ramp-people", people, today)
    for command in ("report", "pace", "dashboard"):
        assert engine([command, str(folder), month.label]) == 0
    assert builder.main([str(folder), month.label]) == 0
    assert engine(["setup", str(folder)]) == 0

    said = capsys.readouterr()
    assert said.err == ""
    assert "Next: Claude usage export." in said.out
    # Step 7 shows this output to the owner as it is: nothing later stages add may read as a $0.
    assert "$0.00" not in said.out and "shows $0" not in said.out
    assert "(— seats and extra usage: not set up yet)" in said.out
    data = embedded((folder / "out" / month.label / "dashboard.html").read_text(encoding="utf-8"))
    assert part(data, "spend", "total_cents") == 31200
    assert part(data, "spend", "by_team") == [
        {"team": "Engineering", "seats_cents": 0, "extra_usage_cents": 0, "api_cents": 30000, "total_cents": 30000},
        {"team": "Support", "seats_cents": 0, "extra_usage_cents": 0, "api_cents": 1200, "total_cents": 1200},
    ]
    stages = part(data, "setup", "stages")
    assert isinstance(stages, list)
    assert [(stage["id"], stage["done"]) for stage in stages] == [
        ("ramp", True),
        ("usage_export", False),
        ("seat_prices", False),
        ("roster", False),
        ("bills", False),
        ("schedule", False),
    ]
    assert part(data, "about", "made_on") == "2026-10-22"
    forecast = part(data, "headline", "forecast")
    assert isinstance(forecast, dict)
    assert (forecast["total_cents"], forecast["made_as_of"], forecast["saved_on"], forecast["covers"]) == (
        62400,
        "2026-09-30",
        "2026-10-22",
        ["api"],
    )
    assert part(data, "headline", "vs_forecast", "compared_cents") == part(data, "headline", "on_pace_for_cents")
    assert (folder / "out" / month.label / "alerts.txt").read_text(encoding="utf-8") == "No alerts.\n"
    assert part(data, "savings", "not_ready") == "Not set up yet: seat recommendations need the Claude usage export."
    assert part(data, "forecast", "by_team")
    assert part(data, "checks", "bills") == {"needs": ["bills"], "months": []}
    assert part(data, "savings", "open") == []
