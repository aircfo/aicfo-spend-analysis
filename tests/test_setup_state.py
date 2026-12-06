"""Staged setup: only Ramp is needed, and every later stage is "not set up yet" until the folder holds it."""

import base64
import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from aicfo_spend import inbox, page_store
from aicfo_spend.assign import REASON_EMPTY_SEAT, REASON_NO_ROSTER_YET
from aicfo_spend.bills import BILLS_FILE_NAME, check_bills, read_bills, summarize_bills
from aicfo_spend.cli import main
from aicfo_spend.dashboard import build_dashboard
from aicfo_spend.months import Month
from aicfo_spend.pace import pace_of
from aicfo_spend.raw_store import CLAUDE_SPEND_EXPORT, RAMP_API_KEYS, RAMP_PEOPLE, save_raw
from aicfo_spend.report import build_month
from aicfo_spend.settings import SETTINGS_FILE_NAME, load_settings
from aicfo_spend.setup_state import (
    BILLS,
    NOT_SCHEDULED,
    ON_THIS_COMPUTER,
    RAMP,
    ROSTER,
    ROSTER_FILE_NAME,
    SCHEDULE,
    SEAT_PRICES,
    STAGES,
    USAGE_EXPORT,
    record_schedule,
    scheduled_where,
    setup_problems,
    setup_stages,
)
from aicfo_spend.workspace import PEOPLE_FILE_NAME, create_workspace
from tests.factories import ramp_key, ramp_keys_answer, ramp_people_answer, ramp_user, spend_export, usage_export
from tests.workspaces import PEOPLE_CSV_HEADER, SAVED_AT, SEPTEMBER, TWO_SEATS, save_month

OCTOBER = Month(2026, 10)
TODAY = date(2026, 10, 22)
SEAT_SETTINGS = '{"company_name": "Acme", "seats": {"anthropic": {"standard": {"price_usd": 25, "bought": 3}}}}'
ALL_STAGES = [RAMP, USAGE_EXPORT, SEAT_PRICES, ROSTER, BILLS, SCHEDULE]


def empty_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "acme"
    create_workspace(folder, "Acme")
    return folder


def save_ramp(folder: Path) -> None:
    """Stage 1: September whole ($300), October through the 21st ($210), and Ramp's people list."""
    save_month(folder, SEPTEMBER, backend_cents=30000)
    keys = ramp_keys_answer(ramp_key("backend", 21000, "sam.cho@example.com"))
    save_raw(folder, RAMP_API_KEYS, OCTOBER.first_day, date(2026, 10, 21), keys, saved_at=SAVED_AT)
    people = ramp_people_answer(ramp_user("pat.lee@example.com", "Sales"), ramp_user("sam.cho@example.com", "Engineering"))
    save_raw(folder, RAMP_PEOPLE, date(2026, 10, 1), date(2026, 10, 1), people, saved_at=SAVED_AT)


def save_export(folder: Path) -> None:
    for month, through in ((SEPTEMBER, SEPTEMBER.last_day), (OCTOBER, date(2026, 10, 21))):
        export = spend_export(("pat.lee@example.com", "claude-opus", "100.00"))
        save_raw(folder, CLAUDE_SPEND_EXPORT, month.first_day, through, export, saved_at=SAVED_AT)


def price_seats(folder: Path) -> None:
    (folder / SETTINGS_FILE_NAME).write_text(SEAT_SETTINGS, encoding="utf-8")


def fill_roster(folder: Path) -> None:
    (folder / PEOPLE_FILE_NAME).write_text(PEOPLE_CSV_HEADER + TWO_SEATS, encoding="utf-8")


def enter_a_seat_bill(folder: Path) -> None:
    (folder / BILLS_FILE_NAME).write_text(
        "month,vendor,product,amount_usd,months,kind,credit_usd,charge_id,note\n2026-09,anthropic,seats,75.00,1,invoice,,,\n",
        encoding="utf-8",
    )


def done(folder: Path, today: date = TODAY) -> list[str]:
    return [stage.id for stage in setup_stages(folder, load_settings(folder), today) if stage.done]


def setup_section(dashboard: dict[str, object]) -> list[dict[str, object]]:
    setup = dashboard["setup"]
    assert isinstance(setup, dict) and isinstance(setup["stages"], list)
    return setup["stages"]


def part(value: object, *keys: str) -> object:
    for key in keys:
        assert isinstance(value, dict), f"expected an object holding {key!r}"
        value = value[key]
    return value


def rows(dashboard: dict[str, object], *keys: str) -> list[dict[str, object]]:
    value: object = dashboard
    for key in keys:
        assert isinstance(value, dict)
        value = value[key]
    assert isinstance(value, list)
    return value


def test_a_new_folder_has_every_stage_listed_and_none_done(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)

    stages = setup_stages(folder, load_settings(folder), TODAY)

    assert [stage.id for stage in stages] == ALL_STAGES
    assert [stage.done for stage in stages] == [False] * 6


def test_the_ramp_stage_is_done_once_api_spend_and_the_people_list_are_both_saved(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_month(folder, Month(2026, 8), backend_cents=30000)
    spend_only = done(folder)

    save_ramp(folder)

    assert spend_only == []
    assert done(folder) == [RAMP]


def test_each_later_stage_is_done_when_the_folder_holds_what_it_adds(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)

    save_export(folder)
    after_export = done(folder)
    price_seats(folder)
    after_prices = done(folder)
    fill_roster(folder)
    after_roster = done(folder)
    enter_a_seat_bill(folder)

    assert after_export == [RAMP, USAGE_EXPORT]
    assert after_prices == [RAMP, USAGE_EXPORT, SEAT_PRICES]
    assert after_roster == [RAMP, USAGE_EXPORT, SEAT_PRICES, ROSTER]
    assert done(folder) == [RAMP, USAGE_EXPORT, SEAT_PRICES, ROSTER, BILLS]


def test_stages_can_be_done_in_any_order(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)

    price_seats(folder)
    enter_a_seat_bill(folder)

    assert done(folder) == [RAMP, SEAT_PRICES, BILLS]


def test_a_people_file_with_only_team_overrides_isnt_a_roster(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    (folder / PEOPLE_FILE_NAME).write_text(PEOPLE_CSV_HEADER + "pat.lee@example.com,,Marketing,,\n", encoding="utf-8")

    assert ROSTER not in done(folder)


def test_a_bills_file_with_only_its_header_isnt_the_bills_stage(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    (folder / BILLS_FILE_NAME).write_text("month,vendor,product,amount_usd\n", encoding="utf-8")

    assert BILLS not in done(folder)


def test_the_dashboard_lists_the_stages_with_the_same_fixed_words_in_both_views(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)

    (folder / SETTINGS_FILE_NAME).write_text('{"company_name": "Acme", "visibility": "team"}', encoding="utf-8")
    team_view = build_dashboard(folder, load_settings(folder), OCTOBER, TODAY)
    (folder / SETTINGS_FILE_NAME).write_text('{"company_name": "Acme", "visibility": "person"}', encoding="utf-8")
    person_view = build_dashboard(folder, load_settings(folder), OCTOBER, TODAY)

    assert (part(team_view, "about", "view"), part(person_view, "about", "view")) == ("team", "person")
    stages = setup_section(team_view)
    assert stages == setup_section(person_view)
    assert all(sorted(stage) == ["adds", "done", "id", "label"] for stage in stages)
    assert [(stage["id"], stage["label"], stage["adds"]) for stage in stages] == list(STAGES)
    assert [stage["id"] for stage in stages if stage["done"]] == [RAMP]


def test_the_stages_read_the_same_after_the_folder_is_packed_and_unpacked(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    save_export(folder)
    price_seats(folder)
    fill_roster(folder)
    enter_a_seat_bill(folder)
    record_schedule(folder, ON_THIS_COMPUTER, TODAY)
    before = done(folder)

    packed = page_store.pack(folder, tmp_path / "packed", TODAY)
    restored = tmp_path / "restored"
    page_store.unpack(tmp_path / "packed" / "workspace", restored, packed.file)

    assert done(restored) == before == ALL_STAGES


def test_ramp_alone_builds_a_dashboard_whose_seats_and_extra_usage_arent_findings(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    settings = load_settings(folder)

    dashboard = build_dashboard(folder, settings, OCTOBER, TODAY)

    assert rows(dashboard, "spend", "by_team") == [
        {"team": "Engineering", "seats_cents": 0, "extra_usage_cents": 0, "api_cents": 21000, "total_cents": 21000}
    ]
    assert rows(dashboard, "spend", "unassigned_by_reason") == []
    assert dashboard["seat_types"] == {}
    notes = [str(note) for note in rows(dashboard, "notes")]
    assert any(note.startswith("seats aren't set up yet") for note in notes)
    assert any(note.startswith("extra usage isn't set up yet") for note in notes)
    assert not any("$0" in note for note in notes)


def test_seats_priced_before_anyone_is_on_the_roster_arent_called_empty(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    price_seats(folder)
    settings = load_settings(folder)

    before = build_month(folder, OCTOBER, settings)
    fill_roster(folder)
    after = build_month(folder, OCTOBER, settings)

    assert [(row.reason, row.amount_usd) for row in before.rows if row.product == "seats"] == [(REASON_NO_ROSTER_YET, Decimal(75))]
    assert any(note.startswith("nobody is on the seats roster yet, so the seats bought show as Unassigned") for note in before.notes)
    assert [row.reason for row in after.rows if row.product == "seats" and row.reason] == [REASON_EMPTY_SEAT]


def test_a_seat_bill_isnt_called_off_before_seats_are_priced(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    enter_a_seat_bill(folder)
    settings = load_settings(folder)

    checks = check_bills(build_month(folder, SEPTEMBER, settings), read_bills(folder, settings), settings)
    dashboard = build_dashboard(folder, settings, OCTOBER, TODAY)

    assert [(check.seats_not_priced, check.ties) for check in checks] == [(True, None)]
    said = summarize_bills(SEPTEMBER, checks)
    assert "anthropic seats: billed $75.00; not checked, because seat prices aren't set up yet" in said
    assert "$0.00" not in said and "DOESN'T TIE" not in said
    assert rows(dashboard, "checks", "bills", "months") == [
        {"month": "2026-09", "checked": 1, "match": 0, "off": 0, "not_checked": 1, "not_judged": 0},
    ]


def test_a_seat_bill_is_checked_as_before_once_seats_are_priced(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    enter_a_seat_bill(folder)
    price_seats(folder)
    settings = load_settings(folder)

    checks = check_bills(build_month(folder, SEPTEMBER, settings), read_bills(folder, settings), settings)

    assert [(check.seats_not_priced, check.ties) for check in checks] == [(False, True)]


def test_the_setup_command_ticks_what_is_done_and_names_the_next_stage(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = empty_folder(tmp_path)
    main(["setup", str(folder)])
    before = capsys.readouterr().out
    save_ramp(folder)

    assert main(["setup", str(folder)]) == 0

    after = capsys.readouterr().out
    assert "Next: save Ramp's API spend and people list. Nothing shows until that's done." in before
    assert "[done] Ramp: API spend by key, person and team, with this month's pace." in after
    assert "[    ] Seat prices: What seats cost each month" in after
    assert "Next: Claude usage export. Each stage after Ramp is optional, and the dashboard works without it." in after


def test_init_and_settings_say_seat_prices_can_wait(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["init", str(tmp_path / "acme"), "--company", "Acme"])
    main(["settings", str(tmp_path / "acme")])

    out = capsys.readouterr().out
    assert "Next: save Ramp's API spend and people list" in out
    assert "Seats: not set up yet. The dashboard works without them" in out


def test_the_daily_refresh_is_done_only_once_it_is_recorded_however_often_ramp_is_saved(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    for day in (16, 18, 20, 21, 22):
        keys = ramp_keys_answer(ramp_key("backend", day * 1000, "sam.cho@example.com"))
        saved_at = datetime(2026, 10, day, 9, 0, tzinfo=timezone.utc)
        save_raw(folder, RAMP_API_KEYS, OCTOBER.first_day, date(2026, 10, day), keys, saved_at=saved_at)
    saved_most_days = done(folder)

    said = record_schedule(folder, ON_THIS_COMPUTER, TODAY)

    assert SCHEDULE not in saved_most_days
    assert said == "Recorded: a daily refresh runs on this computer. Setup and the dashboard show that stage as done."
    assert SCHEDULE in done(folder)
    # The record doesn't lapse when a morning is missed: the page's own date says how fresh it is.
    assert SCHEDULE in done(folder, TODAY + timedelta(days=30))
    assert scheduled_where(folder) == ON_THIS_COMPUTER


def test_the_daily_refresh_stops_being_done_when_the_task_is_recorded_as_removed(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    record_schedule(folder, ON_THIS_COMPUTER, TODAY)

    said = record_schedule(folder, NOT_SCHEDULED, TODAY)

    assert said == "Recorded: no daily refresh is scheduled. Setup and the dashboard show that stage as not done."
    assert SCHEDULE not in done(folder)
    assert scheduled_where(folder) is None


def test_recording_the_daily_refresh_keeps_what_the_skill_wrote_beside_it(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    (folder / ROSTER_FILE_NAME).write_text('{"defaults": {"anthropic": "standard"}, "drop_offs": true}', encoding="utf-8")

    record_schedule(folder, ON_THIS_COMPUTER, TODAY)
    kept = json.loads((folder / ROSTER_FILE_NAME).read_text(encoding="utf-8"))
    record_schedule(folder, NOT_SCHEDULED, TODAY)

    assert kept == {
        "defaults": {"anthropic": "standard"},
        "drop_offs": True,
        "daily_refresh": {"runs": "computer", "recorded_on": "2026-10-22"},
    }
    assert json.loads((folder / ROSTER_FILE_NAME).read_text(encoding="utf-8")) == {"defaults": {"anthropic": "standard"}, "drop_offs": True}


@pytest.mark.parametrize(
    "content", ["not json", "[1, 2]", '{"daily_refresh": "computer"}', '{"daily_refresh": {"runs": "<b>nightly</b>"}}']
)
def test_a_record_that_isnt_as_the_engine_writes_it_counts_as_no_daily_refresh(tmp_path: Path, content: str) -> None:
    folder = empty_folder(tmp_path)
    (folder / ROSTER_FILE_NAME).write_text(content, encoding="utf-8")

    assert scheduled_where(folder) is None
    assert SCHEDULE not in done(folder)


def test_recording_refuses_to_write_over_a_roster_file_it_cant_read(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = empty_folder(tmp_path)
    (folder / ROSTER_FILE_NAME).write_text("not json", encoding="utf-8")

    assert main(["schedule", str(folder), "computer"]) == 1

    assert "can't be read as the skill wrote it, so nothing was recorded" in capsys.readouterr().err
    assert (folder / ROSTER_FILE_NAME).read_text(encoding="utf-8") == "not json"


def test_the_schedule_command_records_and_clears_the_daily_refresh(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = empty_folder(tmp_path)

    assert main(["schedule", str(folder), "computer"]) == 0
    recorded = done(folder)
    assert main(["schedule", str(folder), "none"]) == 0

    assert recorded == [SCHEDULE]
    assert done(folder) == []
    assert "Recorded: a daily refresh runs on this computer." in capsys.readouterr().out


def test_a_usage_bill_before_the_usage_export_is_not_checked_rather_than_off(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    (folder / BILLS_FILE_NAME).write_text(
        "month,vendor,product,amount_usd,months,kind,credit_usd,charge_id,note\n"
        "2026-09,anthropic,extra usage,120.00,,,,c2,\n"
        "2026-09,anthropic,extra usage,200.00,,credits,250.00,c5,\n"
        "2026-09,anthropic,seats,75.00,,,,c1,\n",
        encoding="utf-8",
    )
    settings = load_settings(folder)

    checks = check_bills(build_month(folder, SEPTEMBER, settings), read_bills(folder, settings), settings)
    said = summarize_bills(SEPTEMBER, checks)
    dashboard = build_dashboard(folder, settings, OCTOBER, TODAY)

    assert [check.ties for check in checks] == [None, None, None]
    assert "anthropic extra usage: billed $120.00; not checked, because the Claude usage export isn't set up yet" in said
    assert (
        "anthropic extra usage: $200.00 paid for $250.00 of credits; what was used isn't known, "
        "because the Claude usage export isn't set up yet"
    ) in said
    assert "$0.00" not in said and "DOESN'T TIE" not in said and "counted" not in said
    assert {check.not_checked for check in checks} == {"the Claude usage export isn't set up yet", "seat prices aren't set up yet"}
    assert rows(dashboard, "checks", "bills", "months") == [
        {"month": "2026-09", "checked": 3, "match": 0, "off": 0, "not_checked": 3, "not_judged": 0},
    ]


def test_a_usage_bill_is_checked_as_before_once_any_export_is_saved(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    save_export(folder)
    (folder / BILLS_FILE_NAME).write_text(
        "month,vendor,product,amount_usd,months,kind,credit_usd,charge_id,note\n2026-09,anthropic,extra usage,120.00,,,,c2,\n",
        encoding="utf-8",
    )
    settings = load_settings(folder)

    checks = check_bills(build_month(folder, SEPTEMBER, settings), read_bills(folder, settings), settings)

    assert [(check.not_checked, check.ties) for check in checks] == [("", False)]
    assert "DOESN'T TIE" in summarize_bills(SEPTEMBER, checks)


def test_a_true_over_pace_alert_stays_when_a_stage_is_completed_mid_month(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    on_plan = pace_of(folder, load_settings(folder), OCTOBER, TODAY)
    runaway = ramp_keys_answer(ramp_key("backend", 90000, "sam.cho@example.com"))
    save_raw(folder, RAMP_API_KEYS, OCTOBER.first_day, TODAY, runaway, saved_at=SAVED_AT + timedelta(days=30))
    over = pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 23))
    # The export arrives for this month only, as a dropped file saved by an unattended run would.
    this_month_only = spend_export(("pat.lee@example.com", "claude-opus", "5.00"))
    save_raw(folder, CLAUDE_SPEND_EXPORT, OCTOBER.first_day, TODAY, this_month_only, saved_at=SAVED_AT + timedelta(days=30))

    after = pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 23))
    dashboard = build_dashboard(folder, load_settings(folder), OCTOBER, date(2026, 10, 23))

    assert on_plan.alerts == []
    assert [alert.startswith("Over pace") for alert in over.alerts] == [True]
    assert USAGE_EXPORT in done(folder)
    assert after.plan is not None and (after.plan.total, after.plan.covers, after.plan.saved_on) == (Decimal("300.00"), ("api",), TODAY)
    assert after.alerts == [
        "Over pace: 2026-10 is on pace for $1,427.14 of API, 376% above the $300.00 forecast for it made as of 2026-09-30. "
        "The forecast doesn't cover extra usage, so the $7.05 on pace there isn't counted on either side."
    ]
    assert (
        "the forecast for 2026-10 doesn't cover extra usage: no complete month of it is saved from before 2026-10. "
        "Over pace is checked on API, which it does cover"
    ) in after.notes
    assert part(dashboard, "headline", "vs_forecast", "standing") == "over"
    assert part(dashboard, "headline", "vs_forecast", "compared_cents") == 142714
    assert (part(dashboard, "headline", "forecast", "total_cents"), part(dashboard, "headline", "forecast", "covers")) == (30000, ["api"])
    assert (part(dashboard, "headline", "forecast", "made_as_of"), part(dashboard, "headline", "forecast", "saved_on")) == (
        "2026-09-30",
        "2026-10-22",
    )


def test_finishing_stages_mid_month_adds_their_parts_to_the_plan_and_leaves_the_rest_as_saved(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    first = pace_of(folder, load_settings(folder), OCTOBER, TODAY)
    save_export(folder)
    price_seats(folder)
    fill_roster(folder)

    later = pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 24))

    assert first.plan is not None and (first.plan.total, first.plan.covers) == (Decimal("300.00"), ("api",))
    # September's API $300 as first saved, then its extra usage $100 and three seats at $25.
    assert later.plan is not None and later.plan.total == Decimal("475.00")
    assert later.plan.by_product == {"seats": Decimal("75"), "extra usage": Decimal("100.00"), "api": Decimal("300.00")}
    assert (later.plan.made_as_of, later.plan.saved_on) == (date(2026, 9, 30), TODAY)
    assert later.plan.parts is not None
    assert {product: piece.added_on for product, piece in later.plan.parts.items()} == {
        "api": TODAY,
        "extra usage": date(2026, 10, 24),
        "seats": date(2026, 10, 24),
    }
    assert not any(alert.startswith("Over pace") for alert in later.alerts)
    assert (
        "the forecast for 2026-10 gained extra usage on 2026-10-24, once it was set up; the rest is as saved on 2026-10-22" in later.notes
    )
    assert "the forecast for 2026-10 gained seats on 2026-10-24, once it was set up; the rest is as saved on 2026-10-22" in later.notes


def test_a_part_already_in_the_plan_is_frozen_when_last_months_data_is_revised(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    pace_of(folder, load_settings(folder), OCTOBER, TODAY)
    # A revised September download would change a fresh forecast, but the saved API part stays put.
    revised = ramp_keys_answer(ramp_key("backend", 90000, "sam.cho@example.com"))
    save_raw(folder, RAMP_API_KEYS, SEPTEMBER.first_day, SEPTEMBER.last_day, revised, saved_at=SAVED_AT + timedelta(hours=1))
    price_seats(folder)

    with_seats = pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 23))
    once = (folder / "out/2026-10/plan.json").read_text(encoding="utf-8")
    again = pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 25))

    assert with_seats.plan is not None
    assert with_seats.plan.by_product == {"seats": Decimal("75"), "api": Decimal("300.00")}
    assert again.plan == with_seats.plan
    assert (folder / "out/2026-10/plan.json").read_text(encoding="utf-8") == once
    assert json.loads(once)["parts"]["seats"]["added_on"] == "2026-10-23"


def test_a_part_once_added_stays_when_its_stage_is_undone(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    price_seats(folder)
    pace_of(folder, load_settings(folder), OCTOBER, TODAY)
    (folder / SETTINGS_FILE_NAME).write_text('{"company_name": "Acme"}', encoding="utf-8")

    unpriced = pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 23))
    price_seats(folder)
    priced_again = pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 24))

    assert unpriced.plan is not None and unpriced.plan.covers == ("seats", "api")
    assert priced_again.plan == unpriced.plan


def test_a_part_with_no_whole_month_of_history_is_left_out_then_added_once_it_has_one(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    pace_of(folder, load_settings(folder), OCTOBER, TODAY)
    this_month_only = spend_export(("pat.lee@example.com", "claude-opus", "400.00"))
    save_raw(folder, CLAUDE_SPEND_EXPORT, OCTOBER.first_day, date(2026, 10, 21), this_month_only, saved_at=SAVED_AT)

    waiting = pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 23))
    last_month = spend_export(("pat.lee@example.com", "claude-opus", "380.00"))
    save_raw(folder, CLAUDE_SPEND_EXPORT, SEPTEMBER.first_day, SEPTEMBER.last_day, last_month, saved_at=SAVED_AT)
    caught_up = pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 24))

    assert waiting.plan is not None and (waiting.plan.total, waiting.plan.covers) == (Decimal("300.00"), ("api",))
    # $400 of extra usage in 21 days is far over $300, but the plan has no extra usage to hold it against.
    assert not any(alert.startswith("Over pace") for alert in waiting.alerts)
    assert sum(waiting.compared.values(), Decimal(0)) == Decimal("310.00")
    assert caught_up.plan is not None and caught_up.plan.by_product == {"extra usage": Decimal("380.00"), "api": Decimal("300.00")}
    assert not any("doesn't cover" in note for note in caught_up.notes)


def test_a_closed_months_plan_isnt_changed_by_checking_its_pace_later(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    pace_of(folder, load_settings(folder), OCTOBER, TODAY)
    saved = (folder / "out/2026-10/plan.json").read_text(encoding="utf-8")
    save_export(folder)
    price_seats(folder)

    later = pace_of(folder, load_settings(folder), OCTOBER, date(2026, 11, 3))

    assert (folder / "out/2026-10/plan.json").read_text(encoding="utf-8") == saved
    assert later.plan is not None and later.plan.covers == ("api",)
    assert (
        "the forecast for 2026-10 doesn't cover extra usage: it wasn't set up before 2026-10 ended. Over pace is checked on API, which it does cover"
        in later.notes
    )


def test_a_closed_month_with_no_plan_gets_none_by_checking_its_pace_later(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)

    later = pace_of(folder, load_settings(folder), SEPTEMBER, date(2026, 10, 22))

    assert later.plan is None
    assert not (folder / "out/2026-09/plan.json").exists()


@pytest.mark.parametrize("missing", ["parts", "saved_on"])
@pytest.mark.parametrize("command", ["pace", "dashboard", "report"])
def test_a_saved_forecast_of_another_shape_is_refused_in_plain_words_by_every_command_that_reads_it(
    tmp_path: Path, command: str, missing: str, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    save_raw(
        folder,
        RAMP_API_KEYS,
        OCTOBER.first_day,
        OCTOBER.last_day,
        ramp_keys_answer(ramp_key("backend", 36000, "sam.cho@example.com")),
        saved_at=SAVED_AT + timedelta(days=30),
    )
    pace_of(folder, load_settings(folder), OCTOBER, TODAY)
    path = folder / "out/2026-10/plan.json"
    plan = json.loads(path.read_text(encoding="utf-8"))
    del plan[missing]
    path.write_text(json.dumps(plan), encoding="utf-8")

    # `report` still prints the month and says its forecast check isn't available; the others stop.
    assert main([command, str(folder), "2026-10"]) == (0 if command == "report" else 1)

    said = capsys.readouterr()
    assert "plan.json isn't a saved forecast the tool wrote. Nothing was changed" in (said.out if command == "report" else said.err)
    assert "Traceback" not in said.out + said.err


def test_a_past_months_forecast_of_another_shape_doesnt_stop_this_months_dashboard(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    old = folder / "out/2026-09/plan.json"
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_text(
        json.dumps({"month": "2026-09", "made_as_of": "2026-08-31", "saved_on": "2026-09-01", "total_usd": "300.00"}), encoding="utf-8"
    )

    assert main(["dashboard", str(folder), "2026-10"]) == 0


@pytest.mark.parametrize(
    "parts",
    [
        {"api": {"added_on": "2026-10-22", "by_team": {"Engineering": "300.00"}}, "<script>": {"added_on": "2026-10-22", "by_team": {}}},
        {"api": "everything"},
        {"api": {"added_on": "yesterday", "by_team": {}}},
        ["api"],
    ],
)
def test_a_plan_file_naming_anything_but_the_known_spend_types_is_refused_and_never_printed(
    tmp_path: Path, parts: object, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    pace_of(folder, load_settings(folder), OCTOBER, TODAY)
    path = folder / "out/2026-10/plan.json"
    plan = json.loads(path.read_text(encoding="utf-8"))
    plan["parts"] = parts
    path.write_text(json.dumps(plan), encoding="utf-8")

    assert main(["pace", str(folder), "2026-10"]) == 1

    said = capsys.readouterr()
    assert "plan.json" in said.err
    assert "<script>" not in said.out + said.err and "everything" not in said.out + said.err


def test_an_empty_last_month_means_no_plan_yet_rather_than_a_plan_of_nothing(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_raw(folder, RAMP_API_KEYS, SEPTEMBER.first_day, SEPTEMBER.last_day, ramp_keys_answer(), saved_at=SAVED_AT)
    keys = ramp_keys_answer(ramp_key("backend", 21000, "sam.cho@example.com"))
    save_raw(folder, RAMP_API_KEYS, OCTOBER.first_day, date(2026, 10, 21), keys, saved_at=SAVED_AT)
    settings = load_settings(folder)

    pace = pace_of(folder, settings, OCTOBER, TODAY)
    dashboard = build_dashboard(folder, settings, OCTOBER, TODAY)

    assert pace.plan is None
    assert pace.alerts == []
    assert (
        "no forecast saved yet: 2026-09 was saved with no spend in it, so there's nothing to compare 2026-10 with and over pace isn't checked"
        in pace.notes
    )
    assert not (folder / "out/2026-10/plan.json").exists()
    assert part(dashboard, "headline", "forecast") is None
    assert part(dashboard, "headline", "vs_forecast") is None


def test_an_empty_last_month_means_no_forecast_yet_rather_than_a_forecast_of_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = empty_folder(tmp_path)
    save_raw(folder, RAMP_API_KEYS, SEPTEMBER.first_day, SEPTEMBER.last_day, ramp_keys_answer(), saved_at=SAVED_AT)

    assert main(["forecast", str(folder), "--as-of", "2026-09-30"]) == 0
    dashboard = build_dashboard(folder, load_settings(folder), SEPTEMBER, date(2026, 9, 30))

    said = capsys.readouterr().out
    assert "No forecast yet: the months saved before this date have no spend in them." in said
    assert "$0.00" not in said
    assert part(dashboard, "forecast", "ready") is False


def test_a_forecast_is_ready_once_a_whole_month_with_spend_is_saved(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)

    dashboard = build_dashboard(folder, load_settings(folder), OCTOBER, TODAY)

    assert part(dashboard, "forecast", "ready") is True


def test_a_roster_seat_with_no_price_is_a_problem_to_fix_and_not_a_done_stage(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    price_seats(folder)
    (folder / PEOPLE_FILE_NAME).write_text(PEOPLE_CSV_HEADER + "pat.lee@example.com,Pat Lee,Sales,anthropic,premium\n", encoding="utf-8")
    settings = load_settings(folder)

    problems = setup_problems(folder, settings)
    assert main(["setup", str(folder)]) == 0
    assert main(["report", str(folder), "2026-10"]) == 1

    wording = (
        "1 seat type on the roster has no price in aicfo-spend.json, so reports and the dashboard stop until that's fixed. "
        "Add the price in settings, or change the seat on the roster; `report` names each one."
    )
    assert problems == [wording]
    assert ROSTER not in done(folder)
    said = capsys.readouterr()
    assert f"To fix: {wording}" in said.out
    assert "[    ] Teams and seats" in said.out
    assert "people.csv gives pat.lee@example.com a anthropic premium seat" in said.err


def test_a_roster_whose_seats_are_all_priced_has_no_problems(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    price_seats(folder)
    fill_roster(folder)

    assert setup_problems(folder, load_settings(folder)) == []
    assert ROSTER in done(folder)


def test_savings_say_the_one_thing_they_wait_on_and_nothing_else(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    settings = load_settings(folder)
    before_export = build_dashboard(folder, settings, OCTOBER, TODAY)
    one_part_month = usage_export(("pat.lee@example.com", "Chat", 400, 100000, 5000, 20000, "60.00"))
    save_raw(folder, CLAUDE_SPEND_EXPORT, OCTOBER.first_day, date(2026, 10, 21), one_part_month, saved_at=SAVED_AT)

    after_export = build_dashboard(folder, settings, OCTOBER, TODAY)
    main(["recommend", str(folder), "2026-09"])

    assert part(before_export, "savings", "not_ready") == "Not set up yet: seat recommendations need the Claude usage export."
    waiting = "Needs 2 months of the usage export; 1 saved. A month counts once it's saved whole; this month counts from the 14th."
    assert part(after_export, "savings", "not_ready") == waiting
    assert (part(after_export, "savings", "open"), part(after_export, "savings", "notes")) == ([], [])
    said = capsys.readouterr().out
    assert said.strip().splitlines()[0].startswith("Seat recommendations: Needs 2 months of the usage export;")
    assert "None right now" not in said and "Nothing open" not in said and "Mark one" not in said


def test_printed_reports_show_a_dash_and_not_set_up_yet_instead_of_zero_dollars(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)

    for command in (["report", str(folder), "2026-10"], ["forecast", str(folder), "--as-of", "2026-10-22"]):
        assert main(command) == 0
    pace = pace_of(folder, load_settings(folder), OCTOBER, TODAY)
    dashboard = build_dashboard(folder, load_settings(folder), OCTOBER, TODAY)

    said = capsys.readouterr().out
    assert "Engineering      —            —  $210.00  $210.00" in said
    assert "(— seats and extra usage: not set up yet)" in said
    assert "$0.00" not in said and "shows $0" not in said and "at $0" not in said
    everything_else = [*pace.notes, *pace.alerts, *(str(note) for note in rows(dashboard, "notes"))]
    assert not any("$0" in line for line in everything_else)
    assert any(line.startswith("extra usage isn't set up yet") for line in everything_else)


def test_a_month_missing_a_download_the_folder_keeps_is_partly_saved_in_the_history(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_month(folder, Month(2026, 8), backend_cents=20000)
    save_ramp(folder)
    # The export is saved for September and October, so August holds only its Ramp half.
    save_export(folder)

    dashboard = build_dashboard(folder, load_settings(folder), OCTOBER, TODAY)

    whole = {str(entry["month"]): entry["whole"] for entry in rows(dashboard, "history")}
    assert whole == {"2026-08": False, "2026-09": True}


def test_init_makes_the_inbox_folder_the_save_steps_write_to(tmp_path: Path) -> None:
    main(["init", str(tmp_path / "acme"), "--company", "Acme"])

    assert (tmp_path / "acme" / "inbox").is_dir()


def test_an_over_pace_alert_stays_when_an_unattended_run_saves_a_dropped_export(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    pace_of(folder, load_settings(folder), OCTOBER, TODAY)
    runaway = ramp_keys_answer(ramp_key("backend", 90000, "sam.cho@example.com"))
    save_raw(folder, RAMP_API_KEYS, OCTOBER.first_day, TODAY, runaway, saved_at=SAVED_AT + timedelta(days=30))
    before = pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 23))
    # A viewer drops this month's export on the page, and the scheduled run takes it in.
    documents = tmp_path / "documents"
    drops = documents / inbox.COLLECTION
    drops.mkdir(parents=True)
    content = spend_export(("pat.lee@example.com", "claude-opus", "5.00"))
    (drops / "drop-00000000000000a1.part-001.json").write_text(
        json.dumps({"type": "part", "dropped_on": "2026-10-23", "content": base64.b64encode(content).decode()}), encoding="utf-8"
    )
    (drops / "drop-00000000000000a1.json").write_text(
        json.dumps(
            {
                "type": "drop",
                "format": 1,
                "kind": "export",
                "name": "spend-report-acme-2026-10-01-to-2026-10-22.csv",
                "size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
                "parts": 1,
                "dropped_on": "2026-10-23",
                "by": "u_0000000000000000000000",
                "state": "waiting",
            }
        ),
        encoding="utf-8",
    )

    inbox.take(folder, documents, date(2026, 10, 23), exports_only=True)
    after = pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 23))
    month_end = pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 31))

    assert [alert.startswith("Over pace") for alert in before.alerts] == [True]
    assert done(folder) == [RAMP, USAGE_EXPORT]
    assert [alert.startswith("Over pace: 2026-10 is on pace for $1,427.14 of API, 376% above") for alert in after.alerts] == [True]
    assert [alert.startswith("Over pace") for alert in month_end.alerts] == [True]
    assert after.plan is not None and after.plan == month_end.plan == before.plan


def test_the_schedule_command_with_no_place_says_what_is_recorded_and_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = empty_folder(tmp_path)
    assert main(["schedule", str(folder)]) == 0
    record_schedule(folder, "cloud", TODAY)
    before = (folder / ROSTER_FILE_NAME).read_text(encoding="utf-8")

    assert main(["schedule", str(folder)]) == 0

    said = capsys.readouterr().out.splitlines()
    assert said == ["Daily refresh: none recorded.", "Daily refresh: recorded as running in the cloud (cloud)."]
    assert (folder / ROSTER_FILE_NAME).read_text(encoding="utf-8") == before


@pytest.mark.parametrize("amount", ["NaN", "Infinity", "-Infinity"])
def test_a_plan_file_with_an_amount_that_isnt_a_number_is_refused_in_plain_words(
    tmp_path: Path, amount: str, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    pace_of(folder, load_settings(folder), OCTOBER, TODAY)
    path = folder / "out/2026-10/plan.json"
    plan = json.loads(path.read_text(encoding="utf-8"))
    plan["parts"]["api"]["by_team"]["Engineering"] = amount
    path.write_text(json.dumps(plan), encoding="utf-8")

    assert main(["pace", str(folder), "2026-10"]) == 1

    assert "isn't a saved forecast the tool wrote" in capsys.readouterr().err


def test_a_report_for_a_month_with_nothing_saved_says_so_instead_of_zero_dollars(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = empty_folder(tmp_path)

    assert main(["report", str(folder), "2026-10"]) == 0

    said = capsys.readouterr().out
    assert "Nothing is saved for 2026-10 yet, so there's no spend to show." in said
    assert "$0" not in said


def test_a_month_with_seats_but_no_api_spend_saved_shows_a_dash_for_api_never_zero_dollars(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    save_export(folder)
    price_seats(folder)
    fill_roster(folder)

    assert main(["report", str(folder), "2026-12"]) == 0

    said = capsys.readouterr().out
    assert "(— extra usage and api: nothing saved for this month yet)" in said
    team_table = said.split("\n\n")[1]
    assert "—" in team_table and "$0.00" not in team_table
    assert "no Ramp API spend is saved for 2026-12, so API is left out" in said


def test_a_plan_that_isnt_one_the_tool_wrote_says_a_person_removes_it_not_a_run_nobody_watches(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    pace_of(folder, load_settings(folder), OCTOBER, TODAY)
    path = folder / "out/2026-10/plan.json"
    plan = json.loads(path.read_text(encoding="utf-8"))
    plan["parts"]["api"]["by_team"]["Engineering"] = "NaN"
    path.write_text(json.dumps(plan), encoding="utf-8")

    assert main(["pace", str(folder), "2026-10"]) == 1

    said = capsys.readouterr().err
    assert "Nothing was changed" in said and "a run nobody is watching leaves it and reports this" in said
