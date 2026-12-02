"""The built page at three points of setup: Ramp alone, part-way, and Acme with every stage done.

Each test first checks the data handed to the page, then runs the page's own script on it and
checks the words it shows. The script runs in Node against stand-in elements (run_page.js), so
this covers what the page says, not how it looks or anything that needs a click or its database.
Without Node the page-script tests are skipped, and the data checks still run.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

import build_dashboard_page as builder
from aicfo_spend.bills import BILLS_FILE_NAME
from aicfo_spend.dashboard import build_dashboard, write_dashboard
from aicfo_spend.months import Month
from aicfo_spend.pace import pace_of
from aicfo_spend.raw_store import CLAUDE_SPEND_EXPORT, RAMP_API_KEYS, RAMP_PEOPLE, save_raw
from aicfo_spend.settings import load_settings
from aicfo_spend.workspace import create_workspace
from demo.acme import THIS_MONTH, build_acme_demo
from tests.factories import ramp_key, ramp_keys_answer, ramp_people_answer, ramp_user, usage_export
from tests.workspaces import SAVED_AT, SEPTEMBER, save_month

OCTOBER = Month(2026, 10)
TODAY = date(2026, 10, 22)
RUN_PAGE = Path(__file__).with_name("run_page.js")
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="running the page's script needs Node")

Shown = dict[str, str]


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
    data: object = json.loads(text[start:text.index("</script>", start)])
    assert isinstance(data, dict)
    return data, page


def shown_by(page: Path) -> Shown:
    """What the page's script puts in each element it fills, by the element's id. Hidden ones read as empty."""
    assert NODE is not None
    ran = subprocess.run([NODE, str(RUN_PAGE), str(page)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stderr
    said: object = json.loads(ran.stdout)
    assert isinstance(said, dict)
    return {str(name): "" if element["hidden"] else str(element["text"]) for name, element in said.items()}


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
        "ramp": True, "usage_export": False, "seat_prices": False, "roster": False, "bills": False, "schedule": False,
    }
    assert part(data, "savings", "not_ready") == "Not set up yet: seat recommendations need the Claude usage export."
    assert part(data, "savings", "notes") == []
    assert part(data, "pace", "plan", "covers") == ["api"]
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
    assert shown["savings-kpis"].startswith("Savings opportunities\nNot set up yet\nSeat recommendations need the Claude usage export.")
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
    assert shown["pace-chip"] == "▲ $10 (3%) over the $300 forecast (made Sep 30)"
    assert "doesn't cover" not in shown["why"]
    assert "Total | $210 | $310 | $300 | +$10 (+3%) | $300" in shown["teams-table"]
    assert shown["daily-heading"] == "Spend vs. Forecast, Day by Day"


def test_part_way_hands_the_page_a_plan_in_parts_and_bills_not_checked(part_way_page: tuple[dict[str, object], Path]) -> None:
    data, _ = part_way_page

    assert stages_done(data) == {
        "ramp": True, "usage_export": True, "seat_prices": False, "roster": False, "bills": True, "schedule": False,
    }
    assert part(data, "pace", "plan") == {
        "total_cents": 30000, "made_as_of": "2026-09-30", "saved_on": "2026-10-20", "covers": ["api"], "compared_cents": 31000,
    }
    on_pace = part(data, "pace", "on_pace_for_cents")
    assert isinstance(on_pace, int) and on_pace > 31000
    by_product = part(data, "pace", "by_product")
    assert isinstance(by_product, list)
    assert {row["product"]: row["plan_cents"] for row in by_product} == {"seats": None, "extra usage": None, "api": 30000}
    assert str(part(data, "savings", "not_ready")).startswith("Needs 2 months of the usage export; 1 saved.")
    bills = part(data, "bills")
    assert isinstance(bills, list)
    lines = {line["product"]: (line["ties"], line["not_checked"]) for section in bills for line in section["lines"]}
    assert lines == {"seats": (None, "seat prices aren't set up yet"), "api": (True, None)}


@needs_node
def test_part_way_compares_only_what_the_forecast_covers_and_says_what_it_leaves_out(part_way_page: tuple[dict[str, object], Path]) -> None:
    data, page = part_way_page
    shown = shown_by(page)

    assert part(data, "headline", "forecast", "covers") == ["api"]
    assert part(data, "headline", "forecast", "partial") is True
    assert shown["on-pace"] == "$399"
    assert shown["pace-chip"] == "▲ $10 (3%) over the $300 forecast for API only (made Sep 30)"
    assert shown["why"].startswith("The forecast doesn't cover extra usage, so the $89 on pace there is left out of the comparison.")
    assert "Extra usage$89not in the forecast" in shown["mix"]
    # No forecast line against the whole month, and no mark on the month's bar.
    assert shown["daily-heading"] == "Spend, Day by Day"
    assert shown["daily-note"].endswith("no forecast line: the forecast is for API only")
    assert shown["daily-why"] == part(data, "headline", "forecast", "not_covered_text")
    assert "October | $399 | — | on pace · $270 so far · forecast is for API only" in shown["months-table"]
    assert "October's forecast is for API only ($300), so it has no mark against the whole month." in shown["months-foot"]
    assert shown["tick-made"] == "Tick: the forecast made Sep 30, for API only"
    assert "Sales\n$89\nnot in forecast" in shown["ov-teams"]
    assert shown["teams-note"].endswith("forecast made Sep 30, for API only")
    lines = shown["teams-table"].splitlines()
    assert lines[0].split(" | ")[3] == "Forecast, for API only"
    assert "Sales | $60 | $89 | — | not in forecast | $0" in lines
    assert lines[-1] == "Total | $270 | $399 | $300 | +$10 (+3%) | $300"


@needs_node
def test_part_way_counts_a_bill_setup_hasnt_reached_as_not_checked_never_as_off(part_way_page: tuple[dict[str, object], Path]) -> None:
    shown = shown_by(part_way_page[1])

    assert "September bills: 1 matches, 1 not checked yet" in shown["data-summary"]
    assert " off" not in shown["data-summary"]


@needs_node
def test_part_way_says_how_many_months_savings_need_and_lists_only_the_stages_left(part_way_page: tuple[dict[str, object], Path]) -> None:
    shown = shown_by(part_way_page[1])

    waiting = "Needs 2 months of the usage export; 1 saved. A month counts once it's saved whole; this month counts from the 14th."
    assert shown["ov-savings"] == shown["savings-list"] == waiting
    assert shown["savings-kpis"].startswith("Savings opportunities\nNot ready yet\n" + waiting)
    assert shown["setup-count"] == "3 of 6 steps done"
    assert [step.split(" · ")[0].lstrip("✓") for step in shown["setup-list"].splitlines() if "done" not in step.split(" · ")[1][:4]] == [
        "Seat prices", "Teams and seats", "Daily refresh",
    ]
    # Extra usage is set up now, so it shows as money; seats still aren't, so they stay a dash.
    assert "Pat Lee | Sales | — | 400 | $60 | $0 | $60" in shown["people-table"]
    assert "Seats" not in shown["method"]


def test_acme_hands_the_page_every_stage_done_and_nothing_waiting(acme_page: tuple[dict[str, object], Path]) -> None:
    data, _ = acme_page

    assert set(stages_done(data).values()) == {True}
    assert part(data, "savings", "not_ready") is None
    assert part(data, "pace", "plan", "covers") == ["seats", "extra usage", "api"]
    assert part(data, "pace", "plan", "compared_cents") == part(data, "pace", "on_pace_for_cents")
    bills = part(data, "bills")
    assert isinstance(bills, list) and bills
    assert all(line["not_checked"] is None for section in bills for line in section["lines"])


@needs_node
def test_acme_shows_money_everywhere_and_nothing_as_not_set_up(acme_page: tuple[dict[str, object], Path]) -> None:
    data, page = acme_page
    shown = shown_by(page)

    everything = "\n".join(shown.values())
    assert "Not set up yet" not in everything and "not set up yet" not in everything
    assert "not checked" not in everything and "not in forecast" not in everything
    assert "doesn't cover" not in shown["why"] and " only" not in shown["pace-chip"]
    # With every stage done the Overview never fills its checklist.
    assert "setup-list" not in shown and "setup-count" not in shown
    assert "—" not in shown["vendors-table"].split("Cursor")[0]
    assert "The median person costs" in shown["people-foot"]
    opportunities = part(data, "savings", "opportunities")
    check_ins = part(data, "savings", "check_ins")
    assert isinstance(opportunities, list) and isinstance(check_ins, list)
    assert f"{len(opportunities)} changes · {len(check_ins)} check-ins" in shown["savings-kpis"]
    assert shown["data-summary"].startswith("Data through Nov 23 · ")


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
    assert shown["teams-loose"] == part(data, "teams", "not_on_a_team", "text")
    assert "Per employee\n—\nNo people list saved" in shown["kpis"]
    assert shown["people-foot"] == "1 person."
    # Nothing can be on a team before the people list is saved, so it isn't called a fix to make.
    assert "Spend isn't on teams yet, because Ramp's people list isn't saved yet." in shown["data-notes"]
    assert "has no team" not in shown["data-notes"]
    assert shown["data-summary"].endswith("2 things to fix")


@needs_node
def test_data_from_before_the_redesign_asks_for_a_refresh_and_nothing_else(tmp_path: Path) -> None:
    page = tmp_path / "dashboard.html"
    old = {"about": {"company": "Acme", "month": "2026-10"}, "spend": {"total_cents": 53000}, "notes": []}
    page.write_text(builder.build_page(old, builder.TEMPLATE.read_text(encoding="utf-8")), encoding="utf-8")

    shown = shown_by(page)

    assert shown["title"] == "Acme"
    assert "old-data" in shown and "on-pace" not in shown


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
    for filled in ("on-pace", "ov-teams", "teams-table", "vendors-table", "months-table", "next-table", "savings-kpis", "usage-team-table", "data-summary"):
        assert shown[filled], f"{filled} is empty in the team view"
    assert "people-table" not in shown and "least-table" not in shown
    assert len(people) > 10 and not [person for person in people if person in everything]
