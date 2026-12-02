"""Staged setup: only Ramp is needed, and every later stage is "not set up yet" until the folder holds it."""

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from aicfo_spend import page_store
from aicfo_spend.assign import REASON_EMPTY_SEAT, REASON_NO_ROSTER_YET
from aicfo_spend.bills import BILLS_FILE_NAME, check_bills, read_bills, summarize_bills
from aicfo_spend.cli import main
from aicfo_spend.dashboard import build_dashboard
from aicfo_spend.months import Month
from aicfo_spend.pace import pace_of
from aicfo_spend.raw_store import CLAUDE_SPEND_EXPORT, RAMP_API_KEYS, RAMP_PEOPLE, save_raw
from aicfo_spend.report import build_month
from aicfo_spend.settings import SETTINGS_FILE_NAME, load_settings
from aicfo_spend.setup_state import BILLS, RAMP, ROSTER, SCHEDULE, SEAT_PRICES, STAGES, USAGE_EXPORT, setup_stages
from aicfo_spend.workspace import PEOPLE_FILE_NAME, create_workspace
from tests.factories import ramp_key, ramp_keys_answer, ramp_people_answer, ramp_totals_answer, ramp_user, spend_export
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


def test_the_daily_refresh_is_done_when_ramp_was_saved_on_three_of_the_last_seven_days(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    for day in (16, 18):
        saved_at = datetime(2026, 10, day, 9, 0, tzinfo=timezone.utc)
        keys = ramp_keys_answer(ramp_key("backend", day * 1000, "sam.cho@example.com"))
        save_raw(folder, RAMP_API_KEYS, OCTOBER.first_day, date(2026, 10, day), keys, saved_at=saved_at)
    two_days = done(folder)

    keys = ramp_keys_answer(ramp_key("backend", 22000, "sam.cho@example.com"))
    save_raw(folder, RAMP_API_KEYS, OCTOBER.first_day, TODAY, keys, saved_at=datetime(2026, 10, 22, 9, 0, tzinfo=timezone.utc))

    assert SCHEDULE not in two_days
    assert SCHEDULE in done(folder)
    assert SCHEDULE not in done(folder, TODAY + timedelta(days=5))


def test_several_saves_on_one_day_count_as_one_day(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    for hour in (9, 10, 11):
        keys = ramp_keys_answer(ramp_key("backend", hour * 1000, "sam.cho@example.com"))
        save_raw(folder, RAMP_API_KEYS, OCTOBER.first_day, TODAY, keys, saved_at=datetime(2026, 10, 22, hour, 0, tzinfo=timezone.utc))

    assert SCHEDULE not in done(folder)


def test_the_dashboard_lists_the_stages_with_the_same_fixed_words_in_both_views(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)

    team_view = build_dashboard(folder, load_settings(folder), OCTOBER, TODAY)
    (folder / SETTINGS_FILE_NAME).write_text('{"company_name": "Acme", "visibility": "person"}', encoding="utf-8")
    person_view = build_dashboard(folder, load_settings(folder), OCTOBER, TODAY)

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
    for day in (19, 20, 21):
        keys = ramp_keys_answer(ramp_key("backend", day * 1000, "sam.cho@example.com"))
        saved_at = datetime(2026, 10, day + 1, 9, 0, tzinfo=timezone.utc)
        save_raw(folder, RAMP_API_KEYS, OCTOBER.first_day, date(2026, 10, day), keys, saved_at=saved_at)
    before = done(folder)

    page_store.pack(folder, tmp_path / "packed", TODAY)
    restored = tmp_path / "restored"
    page_store.unpack(tmp_path / "packed" / "workspace", restored)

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
    assert any(str(note).startswith("seat prices aren't set up yet, so seats show $0") for note in rows(dashboard, "notes"))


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
    assert "anthropic seats: billed $75.00; not checked, because anthropic's seat prices aren't set up yet" in summarize_bills(SEPTEMBER, checks)
    lines = rows(rows(dashboard, "bills")[0], "lines")
    assert [(line["seats_not_priced"], line["ties"]) for line in lines] == [(True, None)]


def test_a_seat_bill_is_checked_as_before_once_seats_are_priced(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    enter_a_seat_bill(folder)
    price_seats(folder)
    settings = load_settings(folder)

    checks = check_bills(build_month(folder, SEPTEMBER, settings), read_bills(folder, settings), settings)

    assert [(check.seats_not_priced, check.ties) for check in checks] == [(False, True)]


def test_finishing_a_stage_mid_month_makes_the_plan_again_so_it_isnt_over_pace(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    first = pace_of(folder, load_settings(folder), OCTOBER, TODAY)
    save_export(folder)
    price_seats(folder)
    fill_roster(folder)

    later = pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 24))

    assert first.plan is not None and first.plan.total == Decimal("300.00")
    assert first.plan.stages == (RAMP,)
    # September's API $300, its extra usage $100 and two held seats plus one unheld at $25.
    assert later.plan is not None and later.plan.total == Decimal("475.00")
    assert (later.plan.made_as_of, later.plan.saved_on) == (date(2026, 9, 30), date(2026, 10, 24))
    assert later.plan.made_again_for == (USAGE_EXPORT, SEAT_PRICES, ROSTER)
    assert not any(alert.startswith("Over pace") for alert in later.alerts)
    # Against the plan Ramp alone made, the same month would have read as 74% over.
    assert sum(later.projected.values(), Decimal(0)) > first.plan.total * Decimal("1.25")
    assert (
        "this month's forecast was made again on 2026-10-24, once setup added Claude usage export and Seat prices and Teams and seats, "
        "so finishing setup doesn't read as overspending"
    ) in later.notes


def test_a_plan_that_cant_be_made_again_yet_is_set_aside_rather_than_left_to_alert(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    pace_of(folder, load_settings(folder), OCTOBER, TODAY)
    this_month_only = spend_export(("pat.lee@example.com", "claude-opus", "400.00"))
    save_raw(folder, CLAUDE_SPEND_EXPORT, OCTOBER.first_day, date(2026, 10, 21), this_month_only, saved_at=SAVED_AT)

    waiting = pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 23))
    last_month = spend_export(("pat.lee@example.com", "claude-opus", "380.00"))
    save_raw(folder, CLAUDE_SPEND_EXPORT, SEPTEMBER.first_day, SEPTEMBER.last_day, last_month, saved_at=SAVED_AT)
    caught_up = pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 24))

    assert waiting.plan is None
    assert not any(alert.startswith("Over pace") for alert in waiting.alerts)
    assert (
        "this month's forecast is set aside: setup added Claude usage export after it was saved, and it can't be made again until "
        "a complete month of extra usage from before 2026-09-30 is saved, so over pace isn't checked"
    ) in waiting.notes
    assert caught_up.plan is not None and caught_up.plan.total == Decimal("680.00")
    assert caught_up.plan.made_again_for == (USAGE_EXPORT,)


def test_a_plan_is_made_again_only_once_for_a_stage(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    pace_of(folder, load_settings(folder), OCTOBER, TODAY)
    price_seats(folder)
    pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 23))
    remade = (folder / "out/2026-10/plan.json").read_text(encoding="utf-8")
    # A revised September download would change a fresh forecast, but the plan stays put.
    revised = ramp_keys_answer(ramp_key("backend", 90000, "sam.cho@example.com"))
    save_raw(folder, RAMP_API_KEYS, SEPTEMBER.first_day, SEPTEMBER.last_day, revised, saved_at=SAVED_AT + timedelta(hours=1))

    pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 25))

    assert (folder / "out/2026-10/plan.json").read_text(encoding="utf-8") == remade
    assert json.loads(remade)["made_again_for"] == [SEAT_PRICES]


def test_a_plan_saved_before_plans_kept_their_stages_is_never_made_again(tmp_path: Path) -> None:
    folder = empty_folder(tmp_path)
    save_ramp(folder)
    pace_of(folder, load_settings(folder), OCTOBER, TODAY)
    path = folder / "out/2026-10/plan.json"
    plan = json.loads(path.read_text(encoding="utf-8"))
    del plan["stages"]
    path.write_text(json.dumps(plan), encoding="utf-8")
    price_seats(folder)

    later = pace_of(folder, load_settings(folder), OCTOBER, date(2026, 10, 24))

    assert later.plan is not None and (later.plan.total, later.plan.saved_on) == (Decimal("300.00"), TODAY)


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
