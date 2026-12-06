"""The built page at three points of setup: Ramp alone, part-way, and Acme with every stage done.

Each test first checks the data handed to the page, then runs the page's own script on it and
checks the words it shows. The script runs in Node against stand-in elements (run_page.js), so
this covers what the page says, not how it looks or anything that needs a click or its database.
Without Node the page-script tests are skipped, and the data checks still run.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import date
from pathlib import Path

import build_dashboard_page as builder
import pytest

from aicfo_spend.bills import BILLS_FILE_NAME
from aicfo_spend.dashboard import build_dashboard, write_dashboard
from aicfo_spend.months import Month
from aicfo_spend.pace import pace_of
from aicfo_spend.raw_store import CLAUDE_SPEND_EXPORT, RAMP_API_KEYS, RAMP_PEOPLE, RAMP_VENDOR_SPEND, save_raw
from aicfo_spend.settings import load_settings
from aicfo_spend.tool_settings import set_tool
from aicfo_spend.workspace import create_workspace
from demo.acme import THIS_MONTH, build_acme_demo
from tests import test_page_data as workspaces
from tests.factories import ramp_key, ramp_keys_answer, ramp_people_answer, ramp_user, ramp_vendor_spend_answer, usage_export
from tests.skill.page_runner import needs_node, page_of, run_page, shown_by, shown_in
from tests.workspaces import SAVED_AT, SEPTEMBER, save_month

OCTOBER = Month(2026, 10)
TODAY = date(2026, 10, 22)


def ramp_only(folder: Path) -> Path:
    """Stage 1 alone: September whole ($300), October through the 21st ($210), and Ramp's people list."""
    create_workspace(folder, "Acme")
    save_month(folder, SEPTEMBER, backend_cents=30000)
    keys = ramp_keys_answer(ramp_key("backend", 21000, "sam.cho@example.com"))
    save_raw(folder, RAMP_API_KEYS, OCTOBER.first_day, date(2026, 10, 21), keys, saved_at=SAVED_AT)
    people = ramp_people_answer(ramp_user("pat.lee@example.com", "Sales"), ramp_user("sam.cho@example.com", "Engineering"))
    save_raw(folder, RAMP_PEOPLE, OCTOBER.first_day, OCTOBER.first_day, people, saved_at=SAVED_AT)
    return folder


def part_way(folder: Path) -> Path:
    """Ramp, then a plan saved from it, then this month's export and two bills, with no seat prices yet."""
    ramp_only(folder)
    pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 20))
    export = usage_export(("pat.lee@example.com", "Chat", 400, 100000, 5000, 20000, "60.00"))
    save_raw(folder, CLAUDE_SPEND_EXPORT, OCTOBER.first_day, date(2026, 10, 21), export, saved_at=SAVED_AT)
    (folder / BILLS_FILE_NAME).write_text(
        "month,vendor,product,amount_usd,months,kind,credit_usd,charge_id,note\n"
        "2026-09,anthropic,seats,75.00,,,,c1,\n"
        "2026-09,anthropic,api,300.00,,,,c2,\n",
        encoding="utf-8",
    )
    return folder


def built(folder: Path, month: Month, today: date) -> tuple[dict[str, object], Path]:
    settings = load_settings(folder)
    write_dashboard(folder, month, build_dashboard(folder, settings, month, today))
    assert builder.main([str(folder), month.label]) == 0
    page = folder / "out" / month.label / "dashboard.html"
    text = page.read_text(encoding="utf-8")
    start = text.index('id="spend-data">') + len('id="spend-data">')
    data: object = json.loads(text[start : text.index("</script>", start)])
    assert isinstance(data, dict)
    return data, page


def part(value: object, *keys: str) -> object:
    for key in keys:
        assert isinstance(value, dict), f"expected an object holding {key!r}"
        value = value[key]
    return value


def stages_done(data: dict[str, object]) -> dict[str, object]:
    stages = part(data, "setup", "stages")
    assert isinstance(stages, list)
    return {str(stage["id"]): stage["done"] for stage in stages}


@pytest.fixture(scope="module")
def ramp_only_page(tmp_path_factory: pytest.TempPathFactory) -> tuple[dict[str, object], Path]:
    return built(ramp_only(tmp_path_factory.mktemp("ramp-only") / "acme"), OCTOBER, TODAY)


@pytest.fixture(scope="module")
def part_way_page(tmp_path_factory: pytest.TempPathFactory) -> tuple[dict[str, object], Path]:
    return built(part_way(tmp_path_factory.mktemp("part-way") / "acme"), OCTOBER, TODAY)


@pytest.fixture(scope="module")
def acme_page(tmp_path_factory: pytest.TempPathFactory) -> tuple[dict[str, object], Path]:
    folder = tmp_path_factory.mktemp("demo") / "acme"
    build_acme_demo(folder)
    assert builder.main([str(folder), THIS_MONTH.label]) == 0
    page = folder / "out" / THIS_MONTH.label / "dashboard.html"
    data: object = json.loads((folder / "out" / THIS_MONTH.label / "dashboard.json").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data, page


def test_ramp_alone_hands_the_page_its_stages_and_what_savings_wait_on(ramp_only_page: tuple[dict[str, object], Path]) -> None:
    data, _ = ramp_only_page

    assert stages_done(data) == {
        "ramp": True,
        "usage_export": False,
        "seat_prices": False,
        "roster": False,
        "bills": False,
        "schedule": False,
    }
    assert part(data, "savings", "not_ready") == "Not set up yet: seat recommendations need the Claude usage export."
    assert part(data, "savings", "notes") == []
    assert part(data, "headline", "forecast", "covers") == ["api"]
    assert part(data, "usage") is None
    notes = part(data, "notes")
    assert isinstance(notes, list) and not any("$0" in str(note) for note in notes)


@needs_node
def test_ramp_alone_shows_dashes_for_seats_and_extra_usage_never_zero_dollars(ramp_only_page: tuple[dict[str, object], Path]) -> None:
    shown = shown_by(ramp_only_page[1])

    assert "Sam Cho | Engineering | — | — | — | $210 | $210" in shown["people-table"]
    assert "Anthropic | — | — | $210 | $210" in shown["vendors-table"]
    assert "Total | — | — | $210 | $210" in shown["vendors-table"]
    assert shown["mix"].startswith("SeatsNot set up yetNeeds Seat prices\nExtra usageNot set up yetNeeds Claude usage export\nAPI$310")
    for part_of_page in ("people-table", "vendors-table", "mix", "kpis", "ov-teams", "teams-table"):
        assert "$0" not in shown[part_of_page]


@needs_node
def test_ramp_alone_says_not_set_up_yet_wherever_a_later_stage_would_show(ramp_only_page: tuple[dict[str, object], Path]) -> None:
    shown = shown_by(ramp_only_page[1])

    assert shown["usage-body"] == ""
    waiting = "Not set up yet: seat recommendations need the Claude usage export. Ask Claude to continue setup."
    assert shown["ov-savings"] == shown["savings-list"] == waiting
    assert shown["kpis"].endswith("Savings opportunities\nNot set up yet\nSeat recommendations need the Claude usage export.")
    assert shown["seat-summary"].startswith("Not set up yet. Needs Seat prices")
    assert shown["least-wrap"].startswith("Not set up yet. Needs Teams and seats")
    assert shown["scenario-body"] == ""
    assert shown["method"].startswith("API is each team's spend on current keys in October")
    everything = "\n".join(shown.values())
    for words in ("None right now", "0 changes", "changes already made", "median person", "up to $0", "$0/mo"):
        assert words not in everything


@needs_node
def test_ramp_alone_lists_every_stage_with_what_is_done_and_what_the_next_adds(ramp_only_page: tuple[dict[str, object], Path]) -> None:
    shown = shown_by(ramp_only_page[1])

    assert shown["setup-count"] == "1 of 6 steps done"
    steps = shown["setup-list"].splitlines()
    assert steps[0] == "✓Ramp · done"
    assert steps[1] == "Claude usage export · nextAdds: Each person's extra usage, and who uses Claude and how much."
    assert [step.split(" · ")[1][:15] for step in steps[2:]] == ["not set up yetA"] * 4
    assert shown["settings-setup-list"] == shown["setup-list"]


@needs_node
def test_ramp_alone_compares_the_month_with_the_forecast_ramp_made(ramp_only_page: tuple[dict[str, object], Path]) -> None:
    shown = shown_by(ramp_only_page[1])

    assert shown["on-pace"] == "$310"
    # The chip names the forecast alone; when it was saved is on the Forecast tab.
    assert shown["pace-chip"] == "▲ $10 (3%) over the $300 forecast"
    assert "doesn't cover" not in shown["why"]
    assert "Total | $210 | $310 | $300 | +$10 (+3%)" in shown["teams-table"].splitlines()
    assert shown["daily-heading"] == "Spend vs. Forecast, Day by Day"


def test_part_way_hands_the_page_a_forecast_in_parts_and_bills_not_checked(part_way_page: tuple[dict[str, object], Path]) -> None:
    data, _ = part_way_page

    assert stages_done(data) == {
        "ramp": True,
        "usage_export": True,
        "seat_prices": False,
        "roster": False,
        "bills": True,
        "schedule": False,
    }
    forecast = part(data, "headline", "forecast")
    assert isinstance(forecast, dict)
    assert (forecast["total_cents"], forecast["made_as_of"], forecast["saved_on"], forecast["covers"]) == (
        30000,
        "2026-09-30",
        "2026-10-20",
        ["api"],
    )
    assert part(data, "headline", "vs_forecast", "compared_cents") == 31000
    on_pace = part(data, "headline", "on_pace_for_cents")
    assert isinstance(on_pace, int) and on_pace > 31000
    by_type = part(data, "headline", "by_type")
    assert isinstance(by_type, list)
    assert {row["type"]: row["forecast_cents"] for row in by_type} == {"seats": None, "extra usage": None, "api": 30000}
    assert str(part(data, "savings", "not_ready")).startswith("Needs 2 months of the usage export; 1 saved.")
    assert part(data, "checks", "bills", "months") == [
        {"month": "2026-09", "checked": 2, "match": 1, "off": 0, "not_checked": 1, "not_judged": 0},
    ]


@needs_node
def test_part_way_compares_only_what_the_forecast_covers_and_says_what_it_leaves_out(part_way_page: tuple[dict[str, object], Path]) -> None:
    data, page = part_way_page
    shown = shown_by(page)

    assert part(data, "headline", "forecast", "covers") == ["api"]
    assert part(data, "headline", "forecast", "partial") is True
    assert shown["on-pace"] == "$399"
    assert shown["pace-chip"] == "▲ $10 (3%) over the $300 forecast for API only"
    assert shown["why"].startswith("The forecast doesn't cover extra usage, so the $89 on pace there is left out of the comparison.")
    assert "Extra usage$89not in the forecast" in shown["mix"]
    # No forecast line against the whole month, and no mark on the month's bar.
    assert shown["daily-heading"] == "Spend, Day by Day"
    assert shown["daily-note"] == "No forecast line: the forecast is for API only"
    assert shown["daily-why"] == part(data, "headline", "forecast", "not_covered_text")
    assert "October's forecast is for API only ($300), so it has no line against the whole month." in shown["months-foot"]
    assert shown["tick-made"] == "Tick: forecast, for API only"
    assert "Sales\n$89\nnot in forecast" in shown["ov-teams"]
    assert "saved Oct 20 from spend through Sep 30" in shown["forecast-made"]
    lines = shown["teams-table"].splitlines()
    assert lines[0].split(" | ")[3] == "Forecast, for API only"
    assert "Sales | $60 | $89 | — | not in forecast" in lines
    assert lines[-1] == "Total | $270 | $399 | $300 | +$10 (+3%)"


@needs_node
def test_part_way_counts_a_bill_setup_hasnt_reached_as_not_set_up_never_as_off(part_way_page: tuple[dict[str, object], Path]) -> None:
    shown = shown_by(part_way_page[1])

    assert "September bills: 1 matches, 1 not set up yet" in shown["data-summary"]
    assert " off" not in shown["data-summary"]


@needs_node
def test_part_way_says_how_many_months_savings_need_and_lists_only_the_stages_left(part_way_page: tuple[dict[str, object], Path]) -> None:
    shown = shown_by(part_way_page[1])

    waiting = "Needs 2 months of the usage export; 1 saved. A month counts once it's saved whole; this month counts from the 14th."
    assert shown["ov-savings"] == shown["savings-list"] == waiting
    assert shown["kpis"].endswith("Savings opportunities\nNot ready yet\n" + waiting)
    assert shown["setup-count"] == "3 of 6 steps done"
    assert [step.split(" · ")[0].lstrip("✓") for step in shown["setup-list"].splitlines() if "done" not in step.split(" · ")[1][:4]] == [
        "Seat prices",
        "Teams and seats",
        "Daily refresh",
    ]
    # Extra usage is set up now, so it shows as money; seats still aren't, so they stay a dash.
    assert "Pat Lee | Sales | — | 400 | $60 | $0 | $60" in shown["people-table"]
    assert "Seats" not in shown["method"]


def test_acme_hands_the_page_every_stage_done_and_nothing_waiting(acme_page: tuple[dict[str, object], Path]) -> None:
    data, _ = acme_page

    assert set(stages_done(data).values()) == {True}
    assert part(data, "savings", "not_ready") is None
    assert part(data, "headline", "forecast", "covers") == ["seats", "extra usage", "api", "company-wide tools"]
    assert part(data, "headline", "vs_forecast", "compared_cents") == part(data, "headline", "on_pace_for_cents")
    months = part(data, "checks", "bills", "months")
    assert isinstance(months, list) and months
    assert all(month["not_checked"] == 0 for month in months)


@needs_node
def test_acme_shows_money_everywhere_and_nothing_as_not_set_up(acme_page: tuple[dict[str, object], Path]) -> None:
    data, page = acme_page
    shown = shown_by(page)

    everything = "\n".join(shown.values())
    assert "Not set up yet" not in everything and "not set up yet" not in everything
    assert "No data yet" not in everything and "no data yet" not in everything and "not in forecast" not in everything
    assert "not-drawn" not in shown or shown["not-drawn"] == ""
    assert "doesn't cover" not in shown["why"] and " only" not in shown["pace-chip"]
    # With every stage done the Overview never fills its checklist.
    assert "setup-list" not in shown and "setup-count" not in shown
    assert "—" not in shown["vendors-table"].split("Cursor")[0]
    opportunities = part(data, "savings", "opportunities")
    check_ins = part(data, "savings", "check_ins")
    assert isinstance(opportunities, list) and isinstance(check_ins, list)
    assert len(shown["savings-list"].splitlines()) == len(opportunities) and len(shown["check-ins-list"].splitlines()) == len(check_ins)
    # The headings carry no counts or running commentary: the tables and lists say it.
    for words in (
        "median person",
        "check-ins",
        "saved so far",
        "biggest first",
        "Biggest change first",
        "least-used of",
        "Most extra usage",
        "(made ",
        "Show as table",
        "What was forecast",
        "Mark done",
        "so far $",
    ):
        assert words not in everything
    assert shown["data-summary"].startswith("Data through Nov 23 · ")


@needs_node
def test_acme_is_titled_with_the_company_and_the_month_stands_alone_above_it(acme_page: tuple[dict[str, object], Path]) -> None:
    shown = shown_by(acme_page[1])

    assert shown["title"] == "Acme AI Spend Breakdown"
    assert shown["eyebrow"] == "November 2026"


@needs_node
def test_acme_lists_each_action_on_its_own_row_with_what_to_do_and_why(acme_page: tuple[dict[str, object], Path]) -> None:
    data, page = acme_page
    shown = shown_by(page)

    items = part(data, "actions", "items")
    assert isinstance(items, list) and items
    lines = shown["actions"].splitlines()
    assert lines[0] == "Action | Description"
    assert lines[1:] == [f"{item['title']} | {item['detail']}" for item in items]
    # Who would act isn't printed beside an action or a saving.
    for who in {str(item["who"]) for item in items}:
        assert who not in shown["actions"] and f"· {who}" not in shown["ov-savings"] + shown["savings-list"]


@needs_node
def test_acme_heads_month_to_date_columns_with_the_month_and_totals_api_spend_under_its_bars(
    acme_page: tuple[dict[str, object], Path],
) -> None:
    data, page = acme_page
    shown = shown_by(page)

    assert shown["teams-table"].splitlines()[0] == "Team | Nov MTD | On pace | Forecast | On pace against forecast | vs. forecast"
    assert shown["keys-table"].splitlines()[0] == "Key | Owner | Team | Nov MTD | MoM +/-: change since Oct 1–23"
    by_type = part(data, "headline", "by_type")
    assert isinstance(by_type, list)
    api = next(row["so_far_cents"] for row in by_type if row["type"] == "api")
    assert isinstance(api, int)
    assert shown["category-bars"].splitlines()[-1] == f"Total${api // 100:,}"
    assert "Company-wide tool\n" not in shown["vendors-table"] and "Cursor | " in shown["vendors-table"]


@needs_node
def test_acme_opens_the_forecast_tab_with_its_assumptions_and_names_next_months_forecast(acme_page: tuple[dict[str, object], Path]) -> None:
    page = acme_page[1]
    shown = shown_by(page)
    markup = page.read_text(encoding="utf-8")

    assert '<h2 id="scenario-heading">Forecast Assumptions</h2>' in markup
    assert markup.index('id="scenario-panel"') < markup.index('id="forecast-kpis"') < markup.index('id="months-heading"')
    assert shown["scenario-month"] == "December"
    # Nothing moved yet, so the line gives the forecast alone.
    assert shown["scenario-change"] == ""
    assert "What if:" not in markup and "What If" not in markup


@needs_node
def test_a_folder_with_nothing_saved_shows_no_pace_rather_than_on_pace_for_nothing(tmp_path: Path) -> None:
    folder = tmp_path / "acme"
    create_workspace(folder, "Acme")

    data, page = built(folder, OCTOBER, TODAY)
    shown = shown_by(page)

    assert set(stages_done(data).values()) == {False}
    assert shown["on-pace"] == "—"
    nothing = "Nothing is saved for October yet. Ask Claude to refresh the dashboard."
    assert shown["why"] == shown["spend-nothing"] == shown["forecast-nothing"] == nothing
    assert shown["spend-body"] == shown["forecast-body"] == ""
    assert shown["kpis"].startswith("Spent so far\n—")
    assert shown["ov-teams"] == "No spend is saved for October yet."
    assert shown["data-summary"].startswith("No data saved yet")
    assert "$0" not in shown["on-pace"] + shown["why"] + shown["pace-chip"] + shown["kpis"] + shown["mix"] + shown["ov-teams"]


@needs_node
def test_keys_saved_before_the_people_list_arent_called_a_fix_to_make(tmp_path: Path) -> None:
    folder = tmp_path / "acme"
    create_workspace(folder, "Acme")
    keys = ramp_keys_answer(ramp_key("backend", 21000, "sam.cho@example.com"))
    save_raw(folder, RAMP_API_KEYS, OCTOBER.first_day, date(2026, 10, 21), keys, saved_at=SAVED_AT)

    data, page = built(folder, OCTOBER, TODAY)
    shown = shown_by(page)

    assert stages_done(data)["ramp"] is False
    assert shown["pace-chip"] == "No forecast yet"
    assert "Not on a team\n$310\nno forecast yet" in shown["ov-teams"]
    assert "Per employee\n—\nNo people list saved" in shown["kpis"]
    # Nothing can be on a team before the people list is saved, so it isn't called a fix to make.
    assert "Spend isn't on teams yet, because Ramp's people list isn't saved yet." in shown["data-notes"]
    assert "has no team" not in shown["data-notes"]
    assert shown["data-summary"].endswith("2 things to fix")


@needs_node
def test_a_page_built_with_no_dashboard_data_says_so_and_draws_no_tab(tmp_path: Path) -> None:
    page = tmp_path / "dashboard.html"
    empty = {"about": {"company": "Acme", "month": "2026-10"}}
    page.write_text(builder.build_page(empty, builder.TEMPLATE.read_text(encoding="utf-8")), encoding="utf-8")

    shown = shown_by(page)

    assert shown["title"] == "Acme AI Spend Breakdown"
    assert shown["no-data"] == "This page has no dashboard data in it. Ask Claude to refresh the dashboard."
    assert "on-pace" not in shown


@needs_node
def test_the_team_view_page_fills_every_tab_and_names_no_one(tmp_path: Path) -> None:
    folder = tmp_path / "acme"
    build_acme_demo(folder)
    settings_file = folder / "aicfo-spend.json"
    settings: object = json.loads(settings_file.read_text(encoding="utf-8"))
    assert isinstance(settings, dict)
    settings["visibility"] = "team"
    settings_file.write_text(json.dumps(settings), encoding="utf-8")
    people = {row.split(",")[0] for row in (folder / "people.csv").read_text(encoding="utf-8").splitlines()[1:]}

    data, page = built(folder, THIS_MONTH, date(2026, 11, 24))
    shown = shown_by(page)

    assert data["people"] is None
    everything = "\n".join(shown.values())
    for filled in (
        "on-pace",
        "ov-teams",
        "teams-table",
        "vendors-table",
        "months",
        "next-table",
        "savings-list",
        "usage-team-table",
        "data-summary",
    ):
        assert shown[filled], f"{filled} is empty in the team view"
    assert "people-table" not in shown and "least-table" not in shown
    assert len(people) > 10 and not [person for person in people if person in everything]


# ---- States the three fixtures above never reach ----


@needs_node
def test_a_month_under_its_forecast_reads_under_everywhere_with_one_sign(tmp_path: Path) -> None:
    def half_the_api(folder: Path) -> None:
        workspaces.save_october_again(folder, ramp_key("backend", 10500, "sam.cho@example.com"))

    dashboard = workspaces.built(tmp_path, workspaces.save_ramp, workspaces.save_the_forecast, half_the_api)
    shown = shown_by(page_of(tmp_path / "page", dashboard))

    assert shown["pace-chip"] == "▼ $145 (48%) under the $300 forecast"
    assert shown["why"] == "API is $145 under."
    assert "API$155−$145 vs. forecast" in shown["mix"]
    assert "Engineering\n$155\n−$145" in shown["ov-teams"]
    assert "Total | $105 | $155 | $300 | −$145 (−48%)" in shown["teams-table"].splitlines()
    assert shown["forecast-lead"] == part(dashboard, "forecast_ahead", "lead_text")
    assert "−−" not in "\n".join(shown.values()) and "−0" not in "\n".join(shown.values())


@needs_node
def test_a_team_the_forecast_held_nothing_for_reads_not_in_forecast_and_never_over(tmp_path: Path) -> None:
    def a_new_teams_key(folder: Path) -> None:
        workspaces.save_october_again(
            folder, ramp_key("backend", 21000, "sam.cho@example.com"), ramp_key("lab-bot", 35000, None, "Research")
        )

    dashboard = workspaces.built(tmp_path, workspaces.save_ramp, workspaces.save_the_forecast, a_new_teams_key)
    shown = shown_by(page_of(tmp_path / "page", dashboard))

    assert "Research\n$517\nnot in forecast" in shown["ov-teams"]
    assert "Research | $350 | $517 | — | not in forecast" in shown["teams-table"].splitlines()
    assert "Ask Research what's behind its spend | " in shown["actions"] and "Team lead" not in shown["actions"]


@needs_node
def test_a_month_that_has_ended_drops_on_pace_and_so_far_for_what_it_came_to(tmp_path: Path) -> None:
    def an_unowned_key_too(folder: Path) -> None:
        workspaces.save_keys(
            folder,
            OCTOBER,
            OCTOBER.last_day,
            ramp_key("backend", 66000, "sam.cho@example.com"),
            ramp_key("orphan", 20000, None, "Engineering"),
            saved_at=workspaces.LATER,
        )

    dashboard = workspaces.built(
        tmp_path, workspaces.save_ramp, workspaces.save_the_forecast, an_unowned_key_too, today=workspaces.NOVEMBER_5
    )
    shown = shown_by(page_of(tmp_path / "page", dashboard))

    assert (shown["hero-label"], shown["on-pace"]) == ("Ended at", "$860")
    assert shown["fresh"] == "Data through Oct 31 · month closed"
    assert shown["kpis"].startswith("Spent\n$860\nOct 1–31") and "vs. September\n+$560" in shown["kpis"]
    assert shown["teams-table"].splitlines()[0].startswith("Team | Spent | Ended at | Forecast | Against forecast")
    assert "Not yet spent" not in shown["months-legend"]
    assert shown["forecast-lead"].startswith("November is forecast at $860, level with what October ended at")
    # The quarter and the savings are still running; nothing about October is.
    everything = "\n".join(shown.values()).replace("This quarter so far", "").replace("Saved so far", "")
    assert "on pace" not in everything.lower() and "so far" not in everything.lower()


@needs_node
def test_a_spend_type_with_nothing_saved_this_month_yet_reads_no_data_yet_and_never_as_nothing_spent(tmp_path: Path) -> None:
    def september_only(folder: Path) -> None:
        workspaces.save_keys(folder, SEPTEMBER, SEPTEMBER.last_day, ramp_key("backend", 30000, "sam.cho@example.com"))
        people = ramp_people_answer(ramp_user(workspaces.PEOPLE[1], "Engineering"), ramp_user(workspaces.PEOPLE[2], "Engineering"))
        save_raw(folder, RAMP_PEOPLE, OCTOBER.first_day, OCTOBER.first_day, people, saved_at=SAVED_AT)
        workspaces.price_seats(folder)
        workspaces.fill_roster(folder)

    folder = workspaces.started(tmp_path, september_only, workspaces.save_the_forecast)
    pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 2))
    dashboard = workspaces.build(folder, today=date(2026, 10, 2))
    shown = shown_by(page_of(tmp_path / "page", dashboard))

    assert "APINo data yetforecast $300, not compared yet" in shown["mix"]
    assert shown["pace-chip"] == "On the $75 forecast"
    assert shown["why"].startswith("No API is saved for October yet, so the $300 forecast for it isn't compared yet.")
    # API has no figure in the vendor table either: a dash, where $0 would say nothing was spent.
    assert shown["vendors-table"].splitlines()[1:] == ["Anthropic | $75 | — | — | $75", "Total | $75 | — | — | $75"]
    assert "October's forecast isn't all compared yet ($75), so it has no line against the whole month." in shown["months-foot"]


@needs_node
def test_a_tool_billed_once_a_year_says_so_beside_the_twelfth_it_counts(tmp_path: Path) -> None:
    folder = workspaces.started(
        tmp_path,
        workspaces.save_ramp,
        workspaces.october_to_its_end,
        workspaces.a_yearly_cursor_bill,
        workspaces.cursor_is_yearly_from_november,
        workspaces.november_so_far,
    )
    dashboard = workspaces.build(folder, workspaces.NOVEMBER, workspaces.NOVEMBER_5)
    shown = shown_by(page_of(tmp_path / "page", dashboard))

    assert "Company-wide tools$400on forecast" in shown["mix"]
    assert shown["teams-tools"].endswith(
        "Cursor is billed yearly: $400, a twelfth of $4,800 in yearly charges, counts this month; nothing was paid this month."
    )
    # The vendor table counts the twelfth, so its total still adds up, and says what was paid beside it.
    assert "CursorBilled yearly, $0 paid this month | $400 | $400" in shown["vendors-table"]


@needs_node
def test_a_forecast_that_covers_one_tool_of_two_says_some_tools_and_which_one_it_leaves_out(tmp_path: Path) -> None:
    def two_tools(folder: Path) -> None:
        workspaces.write_settings(folder, other_ai_vendors=["Cursor", "Perplexity"])
        save_raw(
            folder,
            RAMP_VENDOR_SPEND,
            SEPTEMBER.first_day,
            SEPTEMBER.last_day,
            ramp_vendor_spend_answer(("Cursor", "4800"), ("Perplexity", "120")),
            saved_at=SAVED_AT,
        )
        save_raw(
            folder,
            RAMP_VENDOR_SPEND,
            workspaces.OCTOBER.first_day,
            workspaces.THROUGH,
            ramp_vendor_spend_answer(("Cursor", "0"), ("Perplexity", "120")),
            saved_at=workspaces.LATER,
        )

    folder = workspaces.started(tmp_path, workspaces.save_ramp, two_tools, workspaces.save_the_forecast)
    set_tool(folder, "Cursor", workspaces.OCTOBER, billing="yearly")
    shown = shown_by(page_of(tmp_path / "page", workspaces.build(folder)))

    # Not "for API and company-wide tools only": the forecast holds Perplexity and not Cursor.
    assert "forecast for API and some company-wide tools only" in shown["pace-chip"]
    assert "Forecast, for API and some company-wide tools only" in shown["teams-table"]
    assert "company-wide tools only" not in shown["teams-table"].replace("some company-wide tools only", "")
    assert shown["teams-tools"].endswith(
        "Cursor isn't in October's forecast, so the $400 on pace for it is left out of the forecast and the gap."
    )


@needs_node
def test_a_tool_left_out_by_choice_is_a_note_in_the_data_checks_and_not_a_thing_to_fix(tmp_path: Path) -> None:
    loaded: object = json.loads(build_acme_demo(tmp_path / "acme").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    dashboard = dict(loaded)
    checks = dashboard["checks"]
    assert isinstance(checks, dict)
    to_fix = checks["to_fix"]
    assert isinstance(to_fix, list)
    dashboard["checks"] = {**checks, "to_note": [{"id": "tool-left-out", "text": "Cursor is left out by choice."}]}
    shown = shown_by(page_of(tmp_path / "page", dashboard))

    assert f"{len(to_fix)} things to fix" in shown["data-summary"]
    assert "Cursor is left out by choice." in shown["data-notes"].splitlines()
    assert "To fix: Cursor is left out by choice." not in shown["data-notes"]


@needs_node
def test_tools_named_but_never_downloaded_show_no_data_yet_and_never_zero(tmp_path: Path) -> None:
    dashboard = workspaces.built(tmp_path, *workspaces.LADDER["tools named but never downloaded"])
    shown = shown_by(page_of(tmp_path / "page", dashboard))

    assert "Company-wide toolsNo data yetSpend by vendor isn't saved yet" in shown["mix"]
    assert "Company-wide tools\n—\nno data yet" in shown["ov-teams"]
    assert "Company-wide tools | — | — | — | no data yet" in shown["teams-table"].splitlines()
    assert "Cursor | no data yet | no data yet" in shown["vendors-table"]
    assert shown["teams-tools"] == "Company-wide tools' spend isn't saved yet, so they show no figure."
    for where in ("mix", "ov-teams", "vendors-table"):
        tools = [line for line in shown[where].splitlines() if "ompany-wide tool" in line]
        assert tools and not [line for line in tools if "$0" in line], where


@needs_node
def test_ramp_alone_says_what_the_months_ahead_leave_out_beside_every_total(ramp_only_page: tuple[dict[str, object], Path]) -> None:
    data, page = ramp_only_page
    shown = shown_by(page)

    assert (
        shown["forecast-partial"]
        == part(data, "forecast_ahead", "not_set_up_text")
        == ("Seats and extra usage aren't set up yet, so the months ahead leave them out.")
    )
    assert "Next three months\n$930\nNov–Jan · set-up spend only" in shown["forecast-kpis"]
    assert "about $3,700\na year · set-up spend only" in shown["forecast-kpis"]
    assert "no change vs. October on pace" in shown["forecast-kpis"] and "$0 (0%)" not in shown["forecast-kpis"]


@needs_node
def test_acme_rounds_the_yearly_rate_and_leads_the_forecast_tab_with_the_engines_sentence(
    acme_page: tuple[dict[str, object], Path],
) -> None:
    data, page = acme_page
    shown = shown_by(page)

    assert re.search(r"At December's rate\nabout \$\d{2,3},000\na year", shown["forecast-kpis"])
    assert shown["forecast-lead"] == part(data, "forecast_ahead", "lead_text")
    assert shown["forecast-partial"] == ""
    assert shown["settings-setup-count"] == "All 6 steps done"
    # The engine's notes are written for the terminal; the page shows no file name, ISO date or cents from them.
    assert not re.search(r"\.json|\d{4}-\d{2}-\d{2}|\.00\b", shown["data-notes"])


# ---- Data the page can't read ----


@needs_node
def test_a_section_the_page_cant_read_leaves_the_other_panels_drawn_and_says_so(
    acme_page: tuple[dict[str, object], Path], tmp_path: Path
) -> None:
    broken: dict[str, object] = json.loads(json.dumps(acme_page[0]))
    broken["daily"] = {"days": [{"day": 7, "total_cents": "lots"}, None, "x"], "spikes": 3, "forecast_line": []}
    broken["usage"] = {"teams": "none", "models": [None, 4], "by_product": {}, "seats": 9, "mostly": []}
    spend = broken["spend"]
    assert isinstance(spend, dict)
    spend["api_keys"] = [None, 5, "key", {"api_key": 7}]
    broken["actions"] = {"items": [None, "do it"], "more": "many"}

    shown = shown_by(page_of(tmp_path / "page", broken), damaged=True)

    assert shown["on-pace"] == shown_by(acme_page[1])["on-pace"]
    for filled in ("ov-teams", "teams-table", "vendors-table", "months", "next-table", "savings-list", "data-summary"):
        assert shown[filled], f"{filled} is empty"
    assert shown["daily-panel"] == ""


@pytest.mark.parametrize(
    "element, panel",
    [
        ("months", "the monthly chart"),
        ("keys-table", "the API keys"),
        ("vendors-table", "spend by vendor"),
        ("mix-bar", "the spend types"),
    ],
)
@needs_node
def test_a_panel_that_fails_is_named_at_the_foot_and_every_other_panel_is_still_drawn(
    acme_page: tuple[dict[str, object], Path], element: str, panel: str
) -> None:
    whole = shown_by(acme_page[1])
    shown = shown_in(run_page(acme_page[1], {"fault": element}), damaged=True)

    assert shown["not-drawn"] == f"Part of this page couldn't be drawn from its data ({panel}). Ask Claude to refresh the dashboard."
    drawn = (
        "on-pace",
        "kpis",
        "actions",
        "ov-teams",
        "teams-table",
        "people-table",
        "next-table",
        "savings-list",
        "usage-kpis",
        "data-summary",
    )
    for other in drawn:
        assert shown[other] == whole[other] != "", other


@pytest.mark.parametrize(
    "section",
    [
        "headline",
        "teams",
        "spend",
        "forecast_ahead",
        "savings",
        "counts",
        "checks",
        "people",
        "usage",
        "daily",
        "actions",
        "setup",
        "forecast",
        "seat_types",
    ],
)
@pytest.mark.parametrize(
    "junk", [None, 7, "text", [], [None], {"rows": 7, "months": "x", "by_type": {}, "opportunities": [3], "stages": [None, 2]}]
)
@needs_node
def test_any_one_section_holding_junk_never_stops_the_page_or_blanks_the_tabs(
    acme_page: tuple[dict[str, object], Path], tmp_path: Path, section: str, junk: object
) -> None:
    broken: dict[str, object] = json.loads(json.dumps(acme_page[0]))
    broken[section] = junk

    shown = shown_by(page_of(tmp_path / "page", broken), damaged=True)
    whole = shown_by(acme_page[1])

    assert shown["title"] == "Acme AI Spend Breakdown"
    if section != "headline":
        assert shown["on-pace"].startswith("$")
        # The part is named at the foot, and nowhere does its absence read as a fact about the company.
        if (junk is None and section in ("usage", "people")) or (isinstance(junk, dict) and section == "seat_types"):
            # Nothing there is what the engine writes for these two until their stage is set up,
            # and seat prices are a part with a list for each vendor that has any.
            assert shown.get("not-drawn", "") == ""
            return
        assert shown["not-drawn"].startswith("Part of this page couldn't be drawn from its data (") and shown["not-drawn"].endswith(
            "). Ask Claude to refresh the dashboard."
        )
        said = "\n".join(text for name, text in shown.items() if text != whole.get(name))
        for false_fact in ("None right now", "Not set up yet", "No data saved yet", "No spend is saved"):
            assert false_fact not in said, (false_fact, section)


@pytest.mark.parametrize(
    "section, words, place",
    [
        ("savings", "the savings", "savings-list"),
        ("teams", "the teams", "ov-teams"),
        ("counts", "the seat counts", "seat-summary"),
        ("usage", "usage", "usage-empty"),
        ("checks", "the data checks", "data-summary"),
    ],
)
@needs_node
def test_a_part_of_the_wrong_kind_is_named_at_the_foot_and_its_panel_says_it_couldnt_be_read(
    acme_page: tuple[dict[str, object], Path], tmp_path: Path, section: str, words: str, place: str
) -> None:
    broken: dict[str, object] = json.loads(json.dumps(acme_page[0]))
    broken[section] = {"rows": "seven", "opportunities": 3}

    shown = shown_by(page_of(tmp_path / "page", broken), damaged=True)

    assert shown["not-drawn"] == f"Part of this page couldn't be drawn from its data ({words}). Ask Claude to refresh the dashboard."
    assert shown[place] == f"{words[0].upper()}{words[1:]} couldn't be read from this page's data."


@needs_node
def test_the_engines_data_at_every_setup_stage_is_all_of_the_kind_the_page_reads(tmp_path: Path) -> None:
    for stage, steps in workspaces.LADDER.items():
        for view in ("person", "team"):
            dashboard = workspaces.built(tmp_path / f"{stage}-{view}", *steps, view=view)
            assert builder.wrong_sections(dashboard) == [], (stage, view)
            assert shown_by(page_of(tmp_path / f"page-{stage}-{view}", dashboard)).get("not-drawn", "") == "", (stage, view)


def with_text_for_a_headline_amount(dashboard: dict[str, object]) -> None:
    headline = dashboard["headline"]
    assert isinstance(headline, dict)
    headline["so_far_cents"] = "x"


def with_text_for_the_forecast_total(dashboard: dict[str, object]) -> None:
    headline = dashboard["headline"]
    assert isinstance(headline, dict) and isinstance(headline["forecast"], dict)
    headline["forecast"]["total_cents"] = "768436"


def with_an_earlier_month_that_is_no_row(dashboard: dict[str, object]) -> None:
    history = dashboard["history"]
    assert isinstance(history, list)
    history[0] = None


@pytest.mark.parametrize(
    ("damage", "words"),
    [
        (with_text_for_a_headline_amount, "the month's headline"),
        (with_text_for_the_forecast_total, "the month's headline"),
        (with_an_earlier_month_that_is_no_row, "the earlier months"),
    ],
)
@needs_node
def test_an_amount_that_is_text_or_an_earlier_month_that_is_no_row_is_named_at_the_foot(
    acme_page: tuple[dict[str, object], Path], tmp_path: Path, damage: Callable[[dict[str, object]], None], words: str
) -> None:
    broken: dict[str, object] = json.loads(json.dumps(acme_page[0]))
    damage(broken)

    shown = shown_by(page_of(tmp_path / "page", broken), damaged=True)

    assert shown["not-drawn"] == f"Part of this page couldn't be drawn from its data ({words}). Ask Claude to refresh the dashboard."
    assert not [text for text in shown.values() if "NaN" in text or "undefined" in text or "over the — forecast" in text]


def test_the_page_and_its_builder_hold_the_same_table_of_parts() -> None:
    template = builder.TEMPLATE.read_text(encoding="utf-8")
    table = template[template.index("const SECTION_KINDS = {") :]
    in_page = dict(re.findall(r'(\w+): "(part or nothing|part|list|rows)"', table[: table.index("};")]))

    assert in_page == builder.SECTION_KINDS


@needs_node
def test_with_no_export_saved_yet_extra_usage_is_a_dash_for_each_person_and_last_month_is_compared_without_it(tmp_path: Path) -> None:
    shown = shown_by(page_of(tmp_path / "page", workspaces.built(tmp_path, *workspaces.NO_EXPORT_YET)))

    assert "On pace vs. September\n+$10\n+3% on $375 · without extra usage" in shown["kpis"]
    people = shown["people-table"].splitlines()
    assert people[1].split(" | ")[4] == "—", people
    assert "November is forecast at" in shown["forecast-lead"] and "isn't compared with October's pace" in shown["forecast-lead"]
    assert shown["next-table"].splitlines()[-1].endswith(" | —")


@needs_node
def test_seats_forecast_before_the_roster_are_explained_under_the_team_table_and_no_team_reads_over_for_them(tmp_path: Path) -> None:
    steps = (workspaces.save_ramp, workspaces.price_seats, workspaces.save_the_forecast, workspaces.fill_roster)
    shown = shown_by(page_of(tmp_path / "page", workspaces.built(tmp_path, *steps)))

    assert shown["teams-seats"] == (
        "Seats were forecast before the roster said who holds them, so for October each team is compared on its other spend. "
        "Seats are compared for the company as a whole, above."
    )
    sales = next(line for line in shown["teams-table"].splitlines() if line.startswith("Sales"))
    assert "not in forecast" in sales and "over" not in sales


@needs_node
def test_with_the_roster_in_place_before_the_forecast_there_is_no_note_about_seats(tmp_path: Path) -> None:
    steps = (workspaces.save_ramp, workspaces.price_seats, workspaces.fill_roster, workspaces.save_the_forecast)

    assert shown_by(page_of(tmp_path / "page", workspaces.built(tmp_path, *steps)))["teams-seats"] == ""


@needs_node
def test_the_data_checks_say_tools_are_counted_and_api_is_counted(acme_page: tuple[dict[str, object], Path]) -> None:
    notes = shown_by(acme_page[1])["data-notes"].splitlines()

    assert "Company-wide tools are counted through Nov 23." in notes
    assert "API is counted through Nov 23." in notes and "Extra usage is counted through Nov 23." in notes
