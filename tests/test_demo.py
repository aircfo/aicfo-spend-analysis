"""The Acme demo: the public dashboard is made from it, so every part of the page needs something to show."""

import json
import re
from pathlib import Path

import pytest

from aicfo_spend.cli import main as engine
from aicfo_spend.forecast import describe_forecast, forecast_after
from aicfo_spend.pace import describe_forecast_check, describe_pace, pace_of
from aicfo_spend.report import build_month
from aicfo_spend.settings import load_settings
from aicfo_spend.workspace import PEOPLE_FILE_NAME
from demo.acme import THIS_MONTH, TODAY, build_acme_demo, main
from demo.site import build_site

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
        "Acme",
        THIS_MONTH.label,
        TODAY.isoformat(),
        "person",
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
        "API spend not tied to a current key",
        "empty seat",
        "key with no team",
        "no team on the people list",
    }
    assert [row["category"] for row in rows(spend, "api_by_cost_category")] == [
        "Cost of revenue",
        "R&D",
        "Sales and marketing",
        "Uncategorized",
        "Not tied to a current key",
    ]
    for product in ("seats_cents", "extra_usage_cents", "api_cents"):
        assert sum(number(row, product) for row in rows(spend, "by_team")) > 0


def test_is_a_company_that_has_finished_every_setup_stage(dashboard: dict[str, object]) -> None:
    stages = rows(dashboard, "setup", "stages")

    assert [stage["id"] for stage in stages] == ["ramp", "usage_export", "seat_prices", "roster", "bills", "schedule"]
    assert all(stage["done"] is True for stage in stages)


def test_shows_what_changed_from_last_month(dashboard: dict[str, object]) -> None:
    assert part(dashboard, "teams", "previous_month") == "2026-10"
    assert number(dashboard, "headline", "last_month", "total_cents") > 0
    assert any(row["last_month_cents"] != row["on_pace_for_cents"] for row in rows(dashboard, "teams", "rows"))


def test_is_a_month_running_over_its_forecast(dashboard: dict[str, object]) -> None:
    headline = part(dashboard, "headline")

    assert part(headline, "through") == "2026-11-23"
    assert number(headline, "on_pace_for_cents") > number(headline, "forecast", "total_cents") * 125 // 100
    assert all(row["forecast_cents"] is not None for row in rows(headline, "by_type"))
    assert all(row["forecast_cents"] is not None for row in rows(dashboard, "teams", "rows"))


def test_raises_both_kinds_of_alert(dashboard_path: Path) -> None:
    workspace = dashboard_path.parents[2]
    alerts = pace_of(workspace, load_settings(workspace), THIS_MONTH, TODAY).alerts

    assert any(alert.startswith("Spike: Engineering") for alert in alerts)
    assert any(alert.startswith("Spike: Support") for alert in alerts)
    assert any(alert.startswith("Over pace: 2026-11") for alert in alerts)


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
    vendors = rows(dashboard, "teams", "company_wide_tools", "vendors")
    assert [row["vendor"] for row in vendors] == ["Cursor", "Perplexity", "Granola"]
    assert all(number(row, "so_far_cents") > 0 for row in vendors)

    months = rows(dashboard, "checks", "bills", "months")
    assert sorted(str(row["month"]) for row in months) == ["2026-10", "2026-11"]
    october = next(row for row in months if row["month"] == "2026-10")
    assert (october["off"], october["not_checked"]) == (0, 0) and number(october, "match") >= 2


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


NEW_SECTIONS = ("headline", "actions", "teams", "people", "counts", "forecast_ahead", "daily", "checks")


def test_has_something_in_every_section_the_redesigned_page_reads(dashboard: dict[str, object]) -> None:
    assert [name for name in NEW_SECTIONS if not dashboard.get(name)] == []
    for keys in (
        ("actions", "items"),
        ("teams", "rows"),
        ("people", "rows"),
        ("people", "least_used", "rows"),
        ("counts", "seats"),
        ("forecast_ahead", "accuracy"),
        ("forecast_ahead", "method"),
        ("daily", "days"),
        ("daily", "spikes"),
        ("checks", "to_fix"),
        ("checks", "bills", "months"),
        ("savings", "opportunities"),
        ("savings", "check_ins"),
        ("savings", "already_made"),
        ("savings", "renewals"),
        ("usage", "models"),
        ("usage", "teams"),
    ):
        assert rows(dashboard, *keys), f"{'.'.join(keys)} is empty"


def test_the_headline_counts_company_wide_tools_and_is_over_its_forecast(dashboard: dict[str, object]) -> None:
    headline = part(dashboard, "headline")
    types = {str(row["type"]): row for row in rows(headline, "by_type")}
    tools = sum(number(row, "so_far_cents") for row in rows(dashboard, "teams", "company_wide_tools", "vendors"))

    assert list(types) == ["seats", "extra usage", "api", "company-wide tools"]
    assert number(headline, "so_far_cents") == sum(number(types[name], "so_far_cents") for name in ("seats", "extra usage", "api")) + tools
    assert part(headline, "vs_forecast", "standing") == "over"
    assert number(headline, "vs_forecast", "percent") >= 25
    assert (types["seats"]["standing"], types["api"]["standing"]) == ("on", "over")
    assert [line["id"] for line in rows(headline, "verdict", "sentences")] == ["pace", "types", "team", "api-key"]
    assert part(headline, "verdict", "drivers") == {"type": "api", "team": "Support", "api_key": "prod-support-bot"}


def test_every_action_rule_finds_something_to_do(dashboard: dict[str, object]) -> None:
    actions = rows(dashboard, "actions", "items")

    assert {action["rule"] for action in actions} == {"api-key-needs-owner", "extra-usage-mostly-one-model", "team-over-forecast"}
    assert actions[0]["title"] == "Give 3 API keys an owner and a monthly limit"
    assert str(actions[0]["detail"]).startswith("prod-support-bot, ")
    # One key with no owner is under the floor, so it's listed as a key and isn't an action.
    assert number(dashboard, "spend", "api_keys_summary", "with_no_owner") > number(
        dashboard, "spend", "api_keys_summary", "needing_an_owner"
    )
    assert all(action["who"] in ("Team lead", "Ramp admin", "claude.ai admin") for action in actions)


def test_lists_every_team_then_company_wide_tools_then_what_is_on_no_team(dashboard: dict[str, object]) -> None:
    teams = rows(dashboard, "teams", "rows")

    assert [row["kind"] for row in teams[-2:]] == ["company-wide tools", "not on a team"]
    assert len(teams) == 10 and all(row["forecast_cents"] is not None and row["last_month_cents"] is not None for row in teams)
    assert len(rows(dashboard, "teams", "not_on_a_team", "parts")) == 4
    assert len(rows(dashboard, "teams", "company_wide_tools", "vendors")) == 3


def test_savings_count_unassigned_seats_apart_from_check_ins_with_a_renewal_date(dashboard: dict[str, object]) -> None:
    savings = part(dashboard, "savings")
    kinds = [row["kind"] for row in rows(savings, "opportunities")]

    assert "drop unassigned seats" in kinds and "check in" not in kinds
    assert number(savings, "unassigned_seats", "seats") == 3
    # The year is twelve times the month as shown, in whole dollars: $327 a month reads $3,924.
    assert (number(savings, "monthly_cents"), number(savings, "yearly_cents")) == (32690, 392400)
    assert part(savings, "yearly_text") == "$3,924 at a yearly rate"
    assert all(row["since"] for row in rows(savings, "already_made"))
    assert rows(savings, "renewals")[0]["text"] == "Claude seats renew Mar 1, 2027: seat cuts on yearly billing take effect then."


def test_forecasts_three_months_with_the_known_change_and_scores_four_past_forecasts(dashboard: dict[str, object]) -> None:
    ahead = part(dashboard, "forecast_ahead")

    assert [month["month"] for month in rows(ahead, "months")] == ["2026-12", "2027-01", "2027-02"]
    support = next(row for row in rows(ahead, "by_team") if row["team"] == "Support")
    assert support["known_changes"] == [{"product": "api", "amount_cents": 40000, "note": "the support bot opens to every customer"}]
    assert [score["month"] for score in rows(ahead, "accuracy")] == ["2026-07", "2026-08", "2026-09", "2026-10"]
    assert all(score["with_company_wide_tools"] for score in rows(ahead, "accuracy"))
    assert part(ahead, "to_date", "quarter", "months") == 2


def test_the_text_commands_say_forecast_and_count_company_wide_tools(dashboard_path: Path) -> None:
    workspace = dashboard_path.parents[2]
    settings = load_settings(workspace)

    pace = describe_pace(pace_of(workspace, settings, THIS_MONTH, TODAY))
    forecast = describe_forecast(forecast_after(workspace, settings, TODAY))
    check = describe_forecast_check(workspace, settings, build_month(workspace, THIS_MONTH.previous_month(), settings)) or ""

    assert "Forecast: $7,684.36 (made as of 2026-10-31, saved 2026-11-01)" in pace
    assert "Company-wide tools" in pace and "Over pace: 2026-11 is on pace for" in pace
    assert "Company-wide tools: $730.80" in forecast and "Forecast with them: $" in forecast
    assert "the forecast saved on 2026-10-01" in check
    assert "plan" not in (pace + forecast + check).lower()


def test_report_and_recommend_never_say_plan(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    workspace = str(build_acme_demo(tmp_path / "acme").parents[2])

    assert engine(["report", workspace, "2026-10"]) == 0
    assert engine(["recommend", workspace, "2026-10"]) == 0

    printed = capsys.readouterr().out
    assert "All AI spend, the teams above and company-wide tools: $" in printed
    assert "plan" not in printed.lower()


def test_the_demo_site_is_one_whole_page_that_says_it_is_made_up(tmp_path: Path) -> None:
    page = build_site(tmp_path / "site")

    text = page.read_text(encoding="utf-8")
    assert page.name == "index.html" and (page.parent / "aircfo-logo.png").is_file()
    assert text.startswith("<!doctype html>") and text.rstrip().endswith("</html>")
    assert "Acme is a made-up company and every number here is invented" in text
    assert "<title>Acme AI spend</title>" in text and "__DASHBOARD_JSON__" not in text
    # Every address is on a made-up .example domain; "wght@400" is the font link, not an address.
    assert all(address.endswith(".example") or address.startswith("wght@") for address in EMAIL.findall(text))
