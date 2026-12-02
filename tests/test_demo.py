"""The Acme demo: the public dashboard is made from it, so every part of the page needs something to show."""

import json
import re
from pathlib import Path

import pytest

from aicfo_spend.cli import main as engine
from aicfo_spend.workspace import PEOPLE_FILE_NAME
from demo.acme import THIS_MONTH, TODAY, build_acme_demo, main

EMAIL = re.compile(r"[\w.+-]+@[\w.-]+")


@pytest.fixture(scope="module")
def dashboard_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_acme_demo(tmp_path_factory.mktemp("demo") / "acme")


@pytest.fixture(scope="module")
def dashboard(dashboard_path: Path) -> dict[str, object]:
    loaded: object = json.loads(dashboard_path.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def part(value: object, *keys: str) -> object:
    for key in keys:
        assert isinstance(value, dict), f"expected an object holding {key!r}"
        value = value[key]
    return value


def rows(value: object, *keys: str) -> list[dict[str, object]]:
    found = part(value, *keys)
    assert isinstance(found, list)
    return found


def number(value: object, *keys: str) -> int:
    found = part(value, *keys)
    assert isinstance(found, int)
    return found


def test_is_dated_the_fixed_day_whenever_it_is_built(dashboard: dict[str, object]) -> None:
    about = part(dashboard, "about")

    assert (part(about, "company"), part(about, "month"), part(about, "made_on"), part(about, "view")) == (
        "Acme", THIS_MONTH.label, TODAY.isoformat(), "person",
    )


def test_builds_the_same_dashboard_every_time(dashboard_path: Path, tmp_path: Path) -> None:
    again = build_acme_demo(tmp_path / "acme")

    assert again.read_text(encoding="utf-8") == dashboard_path.read_text(encoding="utf-8")


def test_leaves_no_top_level_section_empty(dashboard: dict[str, object]) -> None:
    assert [name for name, section in dashboard.items() if not section] == []


def test_puts_spend_on_teams_people_and_keys_with_every_unassigned_reason(dashboard: dict[str, object]) -> None:
    spend = part(dashboard, "spend")

    assert len(rows(spend, "by_team")) >= 8
    assert {row["vendor"] for row in rows(spend, "by_vendor")} == {"anthropic", "openai"}
    assert len(rows(spend, "by_person")) >= 35
    assert {row["vendor"] for row in rows(spend, "api_keys")} == {"anthropic", "openai"}
    assert {row["reason"] for row in rows(spend, "unassigned_by_reason")} == {
        "API spend not tied to a current key", "empty seat", "key with no team", "no team on the people list",
    }
    assert [row["category"] for row in rows(spend, "api_by_cost_category")] == [
        "Cost of revenue", "R&D", "Sales and marketing", "Uncategorized", "Not tied to a current key",
    ]
    for product in ("seats_cents", "extra_usage_cents", "api_cents"):
        assert sum(number(row, product) for row in rows(spend, "by_team")) > 0


def test_is_a_company_that_has_finished_every_setup_stage(dashboard: dict[str, object]) -> None:
    stages = rows(dashboard, "setup", "stages")

    assert [stage["id"] for stage in stages] == ["ramp", "usage_export", "seat_prices", "roster", "bills", "schedule"]
    assert all(stage["done"] is True for stage in stages)


def test_shows_what_changed_from_last_month(dashboard: dict[str, object]) -> None:
    change = part(dashboard, "change_from_last_month")

    assert part(change, "previous_month") == "2026-10"
    for table in ("by_team", "by_model", "by_person"):
        assert any(row["previous_cents"] != row["current_cents"] for row in rows(change, table))


def test_is_a_month_running_over_its_plan(dashboard: dict[str, object]) -> None:
    pace = part(dashboard, "pace")

    assert part(pace, "through") == "2026-11-23"
    assert number(pace, "on_pace_for_cents") > number(pace, "plan", "total_cents") * 125 // 100
    assert all(row["plan_cents"] is not None for row in rows(pace, "by_product"))
    assert all(row["plan_cents"] is not None for row in rows(pace, "by_team"))


def test_raises_both_kinds_of_alert(dashboard: dict[str, object]) -> None:
    alerts = part(dashboard, "alerts")
    assert isinstance(alerts, list)

    assert any(str(alert).startswith("Spike: Engineering") for alert in alerts)
    assert any(str(alert).startswith("Spike: Support") for alert in alerts)
    assert any(str(alert).startswith("Over pace: 2026-11") for alert in alerts)


def test_forecasts_december_from_november_so_far_with_a_known_change(dashboard: dict[str, object]) -> None:
    forecast = part(dashboard, "forecast")

    assert part(forecast, "month") == "2026-12"
    assert part(forecast, "run_rate") == {"extra usage": "2026-11-23", "api": "2026-11-23"}
    assert part(forecast, "known_changes") == {"Support": {"api_cents": 40000}}
    assert len(rows(forecast, "by_team")) >= 8
    assert part(forecast, "seat_holders")


def test_has_three_whole_months_of_history(dashboard: dict[str, object]) -> None:
    history = rows(dashboard, "history")

    assert [(row["month"], row["whole"]) for row in history] == [("2026-08", True), ("2026-09", True), ("2026-10", True)]


def test_has_every_kind_of_recommendation_open_or_done(dashboard: dict[str, object]) -> None:
    savings = part(dashboard, "savings")

    assert sorted(str(row["action"]) for row in rows(savings, "open")) == ["check in", "check in", "downgrade", "reclaim", "upgrade"]
    done = {str(row["action"]): row for row in rows(savings, "done")}
    assert sorted(done) == ["buy credit bundles", "reclaim", "upgrade"]
    # A seat taken back and an upgrade that worked: both saved money with nothing gone wrong.
    assert all(number(done[action], "saved_cents") > 0 and not done[action]["problem"] for action in ("reclaim", "upgrade"))
    assert number(savings, "saved_cents") == sum(number(row, "saved_cents") for row in done.values())


def test_shows_seats_bought_held_and_used_for_both_vendors(dashboard: dict[str, object]) -> None:
    seat_types = part(dashboard, "seat_types")

    claude = {str(row["seat_type"]): row for row in rows(seat_types, "anthropic")}
    assert sorted(claude) == ["premium", "standard"]
    assert number(claude["standard"], "bought") > number(claude["standard"], "held") > number(claude["standard"], "active")
    assert [row["seat_type"] for row in rows(seat_types, "openai")] == ["business"]


def test_shows_usage_by_team_product_model_and_person(dashboard: dict[str, object]) -> None:
    usage = part(dashboard, "usage")

    assert number(usage, "active_seat_holders") < number(usage, "seat_holders")
    assert number(usage, "busiest_tenth_share_percent") > 0
    assert len(rows(usage, "by_team")) >= 8
    assert len(rows(usage, "by_product")) == 5
    assert len(rows(usage, "by_model")) >= 4
    assert len(rows(usage, "by_person")) >= 35


def test_lists_other_ai_vendors_and_checks_two_months_of_bills(dashboard: dict[str, object]) -> None:
    vendors = rows(dashboard, "other_ai_vendors", "vendors")
    assert [row["vendor"] for row in vendors] == ["Cursor", "Perplexity", "Granola"]
    assert all(number(row, "total_cents") > 0 for row in vendors)

    bills = rows(dashboard, "bills")
    assert [row["month"] for row in bills] == ["2026-10", "2026-11"]
    october = rows(bills[0], "lines")
    assert {(row["product"], row["kind"]) for row in october} == {
        ("api", "invoice"), ("extra usage", "credits"), ("seats", "invoice"),
    }
    assert all(row["ties"] for row in october if row["kind"] == "invoice")


def test_names_only_made_up_people(dashboard_path: Path) -> None:
    workspace = dashboard_path.parents[2]
    text = dashboard_path.read_text(encoding="utf-8") + (workspace / PEOPLE_FILE_NAME).read_text(encoding="utf-8")
    text += "".join(path.read_text(encoding="utf-8") for path in sorted((workspace / "raw").rglob("*")) if path.is_file())

    addresses = set(EMAIL.findall(text))
    assert len(addresses) > 40
    assert [address for address in addresses if not address.endswith(".example")] == []


def test_makes_a_workspace_the_engine_reads_as_any_other(dashboard_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    workspace = dashboard_path.parents[2]

    assert engine(["report", str(workspace), "2026-10"]) == 0

    printed = capsys.readouterr().out
    assert "AI spend for 2026-10 (Acme)" in printed
    assert "Against the bills" in printed


def test_says_plainly_when_the_folder_is_already_in_use(dashboard_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(dashboard_path.parents[2])]) == 1

    assert "already in use" in capsys.readouterr().out


def test_refuses_a_folder_that_already_holds_anything(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    left_behind = tmp_path / "raw" / "2026-11" / "someone-elses-download.csv"
    left_behind.parent.mkdir(parents=True)
    left_behind.write_text("email\n", encoding="utf-8")

    assert main([str(tmp_path)]) == 1

    assert "already in use" in capsys.readouterr().out
    assert [path.name for path in tmp_path.rglob("*") if path.is_file()] == ["someone-elses-download.csv"]
