import json
from decimal import Decimal
from pathlib import Path

import pytest

from aicfo_spend.errors import InputError
from aicfo_spend.sources.people import read_people_file
from aicfo_spend.sources.ramp import read_key_spend, read_people, read_provider_totals
import re

from aicfo_spend.vendors.anthropic import spend_export as spend_export_reader
from aicfo_spend.vendors.anthropic.spend_export import (
    NAME_COLUMNS,
    PERSON_SPEND_COLUMNS,
    READ_COLUMNS,
    USAGE_COLUMNS,
    columns_read,
    parse_export_usage,
    parse_spend_export,
    read_spend_export,
    spend_per_person,
)
from aicfo_spend.workspace import PEOPLE_FILE_NAME
from tests.factories import ramp_key, ramp_keys_answer, ramp_people_answer, ramp_totals_answer, ramp_user, spend_export


def write(path: Path, content: bytes) -> Path:
    path.write_bytes(content)
    return path


def test_reads_key_spend_in_dollars_from_cents(tmp_path: Path) -> None:
    path = write(tmp_path / "keys.json", ramp_keys_answer(ramp_key("app", 1340, "pat.lee@example.com", "Sales")))

    [spend] = read_key_spend(path)

    assert spend.amount_usd == Decimal("13.40")
    assert spend.vendor == "anthropic"
    assert spend.key_name == "app"
    assert spend.owner_email == "pat.lee@example.com"
    assert spend.department_tag == "Sales"


def test_keeps_fractions_of_a_cent_exact(tmp_path: Path) -> None:
    path = write(tmp_path / "keys.json", ramp_keys_answer(ramp_key("app", 1234.5)))

    [spend] = read_key_spend(path)

    assert spend.amount_usd == Decimal("12.345")


def test_leaves_out_keys_that_spent_nothing_or_have_no_estimate(tmp_path: Path) -> None:
    path = write(
        tmp_path / "keys.json", ramp_keys_answer(ramp_key("idle", 0), ramp_key("unpriced", None), ramp_key("busy", 5))
    )

    assert [spend.key_name for spend in read_key_spend(path)] == ["busy"]


def test_reads_a_key_with_no_owner_and_no_tags(tmp_path: Path) -> None:
    path = write(tmp_path / "keys.json", ramp_keys_answer(ramp_key("orphan", 99, provider="OPENAI")))

    [spend] = read_key_spend(path)

    assert (spend.vendor, spend.owner_email, spend.department_tag) == ("openai", "", "")


def test_names_the_key_whose_cost_it_cannot_read(tmp_path: Path) -> None:
    path = write(tmp_path / "keys.json", ramp_keys_answer(ramp_key("app", 100, currency="EUR")))

    with pytest.raises(InputError, match="key 'app' is priced in 'EUR'; only USD"):
        read_key_spend(path)


def test_reads_ramps_total_for_each_vendor_exactly(tmp_path: Path) -> None:
    path = write(tmp_path / "totals.json", ramp_totals_answer(OPENAI="250.12345678", ANTHROPIC="612.3456789"))

    assert read_provider_totals(path) == {"openai": Decimal("250.12345678"), "anthropic": Decimal("612.3456789")}


def test_adds_up_a_vendors_rows_when_ramp_splits_them_by_day(tmp_path: Path) -> None:
    rows = [{"provider": "OPENAI", "total_cost": 1.25}, {"provider": "OPENAI", "total_cost": 2.5}]
    path = write(tmp_path / "totals.json", json.dumps({"cost": {"data": rows}}).encode())

    assert read_provider_totals(path) == {"openai": Decimal("3.75")}


def test_reads_ramp_people_by_lowercase_email(tmp_path: Path) -> None:
    path = write(
        tmp_path / "people.json",
        ramp_people_answer(ramp_user("Pat.Lee@Example.com", "Sales"), ramp_user("sam.cho@example.com", "", True)),
    )

    people = read_people(path)

    assert people["pat.lee@example.com"].team == "Sales"
    assert people["pat.lee@example.com"].active
    assert not people["sam.cho@example.com"].active


def test_reads_seats_and_team_overrides_from_the_people_file(tmp_path: Path) -> None:
    (tmp_path / PEOPLE_FILE_NAME).write_text(
        "email,name,team,vendor,seat_type\n"
        "PAT.LEE@example.com,,,Anthropic,Premium\n"
        "max.ito@example.com,Max Ito,Finance,,\n",
        encoding="utf-8",
    )

    seat, outsider = read_people_file(tmp_path)

    assert (seat.email, seat.vendor, seat.seat_type, seat.team) == ("pat.lee@example.com", "anthropic", "premium", "")
    assert (outsider.team, outsider.vendor) == ("Finance", "")


def test_skips_blank_lines_a_spreadsheet_leaves_in_the_people_file(tmp_path: Path) -> None:
    (tmp_path / PEOPLE_FILE_NAME).write_text(
        "email,name,team,vendor,seat_type\npat.lee@example.com,,,anthropic,standard\n,,,,\n", encoding="utf-8"
    )

    assert [row.email for row in read_people_file(tmp_path)] == ["pat.lee@example.com"]


def test_people_file_needs_vendor_and_seat_type_together(tmp_path: Path) -> None:
    (tmp_path / PEOPLE_FILE_NAME).write_text(
        "email,name,team,vendor,seat_type\npat.lee@example.com,,,anthropic,\n", encoding="utf-8"
    )

    with pytest.raises(InputError, match="line 2 needs both vendor and seat_type"):
        read_people_file(tmp_path)


def test_spend_export_counts_net_spend_and_skips_zero_rows(tmp_path: Path) -> None:
    path = write(
        tmp_path / "export.csv",
        spend_export(("pat.lee@example.com", "claude-opus", "12.3456"), ("sam.cho@example.com", "claude-haiku", "0")),
    )

    [usage] = read_spend_export(path)

    assert (usage.email, usage.model, usage.amount_usd) == ("pat.lee@example.com", "claude-opus", Decimal("12.3456"))


@pytest.mark.parametrize("amount", ["NaN", "Infinity", "twelve"])
def test_spend_export_refuses_a_spend_that_isnt_a_number(tmp_path: Path, amount: str) -> None:
    path = write(tmp_path / "export.csv", spend_export(("pat.lee@example.com", "claude-opus", amount)))

    with pytest.raises(InputError, match="line 2 has a spend that isn't a number"):
        read_spend_export(path)


def test_an_export_cut_down_to_each_person_gives_every_person_the_same_extra_usage() -> None:
    export = spend_export(
        ("noor@acme.example", "claude-opus", "12.50"),
        ("noor@acme.example", "claude-sonnet", "0.25"),
        ("bo@acme.example", "claude-sonnet", "0"),
        ("cy@acme.example", "claude-haiku", "3"),
    ).decode()

    cut = spend_per_person(export, "export.csv")

    assert cut == "user_email,model,total_net_spend_usd\nnoor@acme.example,,12.75\ncy@acme.example,,3\n"


def test_cutting_an_export_down_a_second_time_changes_nothing() -> None:
    export = spend_export(("noor@acme.example", "claude-opus", "12.50"), ("noor@acme.example", "claude-sonnet", "0.25")).decode()

    once = spend_per_person(export, "export.csv")

    assert spend_per_person(once, "export.csv") == once


def test_a_person_whose_extra_usage_cancels_out_keeps_their_rows_so_they_are_still_read() -> None:
    export = spend_export(("noor@acme.example", "claude-opus", "5.00"), ("noor@acme.example", "claude-sonnet", "-5.00")).decode()

    cut = spend_per_person(export, "export.csv")

    assert [(usage.email, usage.amount_usd) for usage in parse_spend_export(cut, "cut.csv")] == [
        ("noor@acme.example", Decimal("5.00")),
        ("noor@acme.example", Decimal("-5.00")),
    ]
    assert spend_per_person(cut, "cut.csv") == cut


EVERY_COLUMN = (
    "user_email,account_uuid,product,model,total_requests,total_prompt_tokens,total_completion_tokens,total_net_spend_usd,"
    "total_gross_spend_usd,user_id,total_uncached_input_tokens,total_cache_read_tokens,total_cache_write_5m_tokens,"
    "total_cache_write_1h_tokens,total_web_search_count,slack_channel_id,teams_channel_id,is_current_member\n"
    "pat.lee@example.com,acct-1,Claude Code,claude-opus,11,22,33,4.40,5.50,user-1,66,77,88,99,3,C01,T01,true\n"
    "sam.roe@example.com,acct-1,Chat,claude-sonnet,1,2,3,0.00,0.00,user-2,6,7,8,9,0,,,false\n"
)


def test_keeps_only_the_columns_the_engine_reads_and_every_row() -> None:
    cut = columns_read(EVERY_COLUMN)

    assert cut.splitlines() == [
        "user_email,product,model,total_requests,total_completion_tokens,total_net_spend_usd,total_uncached_input_tokens,"
        "total_cache_read_tokens,total_cache_write_5m_tokens,total_cache_write_1h_tokens",
        "pat.lee@example.com,Claude Code,claude-opus,11,33,4.40,66,77,88,99",
        "sam.roe@example.com,Chat,claude-sonnet,1,3,0.00,6,7,8,9",
    ]
    for dropped in ("acct-1", "user-1", "5.50", "C01", "T01", "true"):
        assert dropped not in cut


def test_every_reader_gets_the_same_rows_from_the_cut_export() -> None:
    cut = columns_read(EVERY_COLUMN)

    assert parse_export_usage(cut, "cut.csv") == parse_export_usage(EVERY_COLUMN, "export.csv")
    assert parse_spend_export(cut, "cut.csv") == parse_spend_export(EVERY_COLUMN, "export.csv")
    assert spend_per_person(cut, "cut.csv") == spend_per_person(EVERY_COLUMN, "export.csv")
    assert parse_export_usage(cut, "cut.csv")[0][0].cache_write_tokens == 88 + 99


def test_cutting_an_export_a_second_time_changes_nothing() -> None:
    once = columns_read(EVERY_COLUMN)

    assert columns_read(once) is once


def test_cutting_never_adds_a_column_or_touches_a_file_with_none_of_them() -> None:
    older = "user_email,user_id,model,total_net_spend_usd\npat.lee@example.com,u1,claude-opus,4.40\n"

    assert columns_read(older) == "user_email,model,total_net_spend_usd\npat.lee@example.com,claude-opus,4.40\n"
    assert columns_read("name,amount\nx,1\n") == "name,amount\nx,1\n"
    assert columns_read("") == ""


def test_the_kept_columns_are_exactly_the_ones_the_readers_name() -> None:
    """A reader that starts reading another column has to add it to READ_COLUMNS, or the stored copy would lose it."""
    source = Path(spend_export_reader.__file__).read_text(encoding="utf-8")
    named = set(re.findall(r'record\.get\("(\w+)"\)', source)) | set(re.findall(r'_(?:count|number)\(record, "(\w+)"', source))

    assert named | set(USAGE_COLUMNS) | set(PERSON_SPEND_COLUMNS) | set(NAME_COLUMNS) | {"user_email"} == set(READ_COLUMNS)
    assert len(READ_COLUMNS) == len(set(READ_COLUMNS)) == 10
