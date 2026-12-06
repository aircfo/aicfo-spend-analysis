"""Packing a workspace for the dashboard page's database and rebuilding it elsewhere."""

import base64
import gzip
import hashlib
import io
import json
import random
import re
import tarfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from aicfo_spend import page_store
from aicfo_spend.cli import main as engine
from aicfo_spend.dashboard import build_dashboard
from aicfo_spend.errors import InputError
from aicfo_spend.forecast import describe_forecast, forecast_after
from aicfo_spend.months import Month
from aicfo_spend.pace import describe_pace, pace_of
from aicfo_spend.page_store import COLLECTION, pack, unpack
from aicfo_spend.raw_store import CLAUDE_SPEND_EXPORT, RAMP_API_KEYS, RAMP_PROVIDER_TOTALS, save_raw, saved_files
from aicfo_spend.recommendations import find_recommendations
from aicfo_spend.report import build_month, summarize
from aicfo_spend.settings import load_settings
from aicfo_spend.vendors.anthropic.spend_export import READ_COLUMNS, read_export_usage, read_spend_export
from aicfo_spend.workspace import WorkspaceError, create_workspace
from demo.acme import TODAY, build_acme_demo
from tests.factories import ramp_key, ramp_keys_answer, ramp_totals_answer, usage_export
from tests.workspaces import fetched

NOVEMBER = Month(2026, 11)
OCTOBER = Month(2026, 10)
# By February, Acme's October and November are old months, read only whole.
A_LATER_DAY = date(2027, 2, 10)
# A database document holds 256 KiB.
DOCUMENT_LIMIT_BYTES = 256 * 1024


@pytest.fixture(scope="module")
def acme(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_acme_demo(tmp_path_factory.mktemp("store") / "acme").parents[2]


def files_in(folder: Path, under: str) -> dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted((folder / under).rglob("*")) if path.is_file()}


def dashboard_of(workspace: Path) -> str:
    return json.dumps(build_dashboard(workspace, load_settings(workspace), NOVEMBER, TODAY), sort_keys=True, default=str)


def month_report(workspace: Path, month: Month) -> str:
    return summarize(build_month(workspace, month, load_settings(workspace)))


def index_of(documents: Path) -> dict[str, object]:
    index: dict[str, object] = json.loads((documents / COLLECTION / "index.json").read_text(encoding="utf-8"))
    return index


def change_index(documents: Path, **changes: object) -> None:
    """Rewrite the index as someone with access to the database could."""
    (documents / COLLECTION / "index.json").write_text(json.dumps({**index_of(documents), **changes}), encoding="utf-8")


def stored(documents: Path) -> tuple[dict[str, object], bytes]:
    """What a store carries apart from the file's name, which is new every time."""
    index = index_of(documents)
    del index["file"]
    return index, fetched(documents).read_bytes()


def packed_archive(documents: Path) -> bytes:
    return base64.b64decode(fetched(documents).read_bytes())


def repack(documents: Path, archive: bytes) -> None:
    """Swap in another archive with a matching index, as someone who can edit the page and its database could."""
    text = base64.b64encode(archive)
    fetched(documents).write_bytes(text)
    change_index(documents, sha256=hashlib.sha256(archive).hexdigest(), file_sha256=hashlib.sha256(text).hexdigest(), characters=len(text))


def archive_holding(name: str) -> bytes:
    plain = io.BytesIO()
    with tarfile.open(fileobj=plain, mode="w") as tar:
        member = tarfile.TarInfo(name)
        member.size = 2
        tar.addfile(member, io.BytesIO(b"{}"))
    return gzip.compress(plain.getvalue())


def is_an_earlier_days_export(name: str) -> bool:
    """A spend export from the two newest months that isn't its month's fullest; Acme's November is saved through the 23rd."""
    recent = name.startswith(("raw/2026-10/claude-spend-export", "raw/2026-11/claude-spend-export"))
    return recent and not any(f"_{end}_saved" in name for end in ("2026-10-31", "2026-11-23"))


def is_a_spend_export(name: str) -> bool:
    return "/claude-spend-export_" in name


def test_rebuilds_every_setting_and_every_download_but_the_spend_exports_byte_for_byte(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)

    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    rebuilt = tmp_path / "rebuilt"
    original = files_in(acme, "raw")
    # No month's report reads the people list saved on Acme's very first day, so it stays behind.
    del original["raw/2026-06/ramp-people_2026-06-01_2026-06-01_saved-20260601T130500Z.json"]
    copy = files_in(rebuilt, "raw")
    assert sorted(copy) == sorted(original)
    assert {name: content for name, content in copy.items() if not is_a_spend_export(name)} == {
        name: content for name, content in original.items() if not is_a_spend_export(name)
    }
    assert len(copy) - sum(is_a_spend_export(name) for name in copy) > 100
    assert sum(is_an_earlier_days_export(name) for name in copy) == 52
    for name in ("aicfo-spend.json", "people.csv", "bills.csv", "recommendations.csv", "out/2026-11/plan.json", "out/2026-10/plan.json"):
        assert (rebuilt / name).read_bytes() == (acme / name).read_bytes()


def test_gives_the_same_dashboard_from_the_rebuilt_workspace(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    assert dashboard_of(tmp_path / "rebuilt") == dashboard_of(acme)


def test_keeps_only_each_persons_extra_usage_from_an_earlier_days_export(acme: Path, tmp_path: Path) -> None:
    packed = pack(acme, tmp_path / "documents", TODAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))
    name = "raw/2026-11/claude-spend-export_2026-11-01_2026-11-17_saved-20261118T130500Z.csv"

    kept = read_spend_export(tmp_path / "rebuilt" / name)
    original = read_spend_export(acme / name)

    assert packed.cut_down == 52
    assert (tmp_path / "rebuilt" / name).read_bytes().startswith(b"user_email,model,total_net_spend_usd\n")
    assert len((tmp_path / "rebuilt" / name).read_bytes()) < len((acme / name).read_bytes()) / 10
    assert {usage.email for usage in kept} == {usage.email for usage in original}
    for email in {usage.email for usage in original}:
        assert sum(usage.amount_usd for usage in kept if usage.email == email) == sum(
            usage.amount_usd for usage in original if usage.email == email
        )


def test_keeps_every_row_of_each_months_fullest_export_and_only_the_columns_the_engine_reads(acme: Path, tmp_path: Path) -> None:
    packed = pack(acme, tmp_path / "documents", TODAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    # June to November: one fullest export a month.
    assert packed.columns_only == 6
    for month, end in (("2026-06", "2026-06-30"), ("2026-10", "2026-10-31"), ("2026-11", "2026-11-23")):
        (fullest,) = (acme / "raw" / month).glob(f"claude-spend-export_*_{end}_saved-*.csv")
        kept = tmp_path / "rebuilt/raw" / month / fullest.name
        was = fullest.read_bytes().split(b"\n")[0].decode().split(",")
        header = kept.read_bytes().split(b"\n")[0].decode().split(",")
        assert header == [column for column in was if column in READ_COLUMNS] and set(header) == set(READ_COLUMNS)
        assert {"account_uuid", "user_id", "total_gross_spend_usd"} <= set(was) - set(header)
        assert read_export_usage(kept) == read_export_usage(fullest)
        assert read_spend_export(kept) == read_spend_export(fullest)
        assert kept.read_bytes().count(b"\n") == fullest.read_bytes().count(b"\n")
        assert len(kept.read_bytes()) < len(fullest.read_bytes()) * 0.85


def test_the_stored_copy_is_smaller_for_dropping_the_columns_nothing_reads(
    acme: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    slim = pack(acme, tmp_path / "slim", TODAY).characters

    monkeypatch.setattr("aicfo_spend.page_store.columns_read", lambda text: text)
    whole = pack(acme, tmp_path / "whole", TODAY).characters

    assert slim < whole * 0.95


def test_pace_forecast_and_recommendations_come_out_the_same_from_the_rebuilt_workspace(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))
    rebuilt = tmp_path / "rebuilt"

    def said(workspace: Path) -> list[object]:
        settings = load_settings(workspace)
        return [
            describe_pace(pace_of(workspace, settings, NOVEMBER, TODAY)),
            describe_forecast(forecast_after(workspace, settings, TODAY)),
            find_recommendations(workspace, settings, NOVEMBER, TODAY),
            [month_report(workspace, month) for month in (Month(2026, 6), Month(2026, 9), OCTOBER, NOVEMBER)],
        ]

    assert said(rebuilt) == said(acme)


def spend_export_in(workspace: Path) -> Path:
    (saved,) = saved_files(workspace, CLAUDE_SPEND_EXPORT, NOVEMBER)
    return saved.path


def test_an_export_with_only_the_older_spend_columns_is_stored_without_gaining_any(tmp_path: Path) -> None:
    workspace = tmp_path / "acme"
    create_workspace(workspace, "Acme")
    older = b"user_email,account_uuid,model,total_net_spend_usd\npat.lee@example.com,abc,claude-sonnet,12.50\n"
    save_raw(workspace, CLAUDE_SPEND_EXPORT, date(2026, 11, 1), date(2026, 11, 23), older)

    pack(workspace, tmp_path / "documents", TODAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    kept = spend_export_in(tmp_path / "rebuilt")
    assert kept.read_bytes() == b"user_email,model,total_net_spend_usd\npat.lee@example.com,claude-sonnet,12.50\n"
    assert read_export_usage(kept) == read_export_usage(spend_export_in(workspace))


def test_an_export_that_already_holds_only_those_columns_is_stored_as_its_own_bytes(tmp_path: Path) -> None:
    workspace = tmp_path / "acme"
    create_workspace(workspace, "Acme")
    # Windows line ends and a quoted name: nothing to drop, so nothing is rewritten.
    cut = b'user_email,product,model,total_requests,total_net_spend_usd\r\npat.lee@example.com,"Claude Code",claude-sonnet,4,1.25\r\n'
    save_raw(workspace, CLAUDE_SPEND_EXPORT, date(2026, 11, 1), date(2026, 11, 23), cut)

    packed = pack(workspace, tmp_path / "documents", TODAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    assert packed.columns_only == 1
    assert spend_export_in(tmp_path / "rebuilt").read_bytes() == cut


def test_a_file_that_is_no_export_at_all_is_stored_as_it_is(tmp_path: Path) -> None:
    workspace = tmp_path / "acme"
    create_workspace(workspace, "Acme")
    month = workspace / "raw/2026-11"
    month.mkdir(parents=True)
    by_hand = month / "claude-spend-export_2026-11-01_2026-11-23_saved-20261124T130500Z.csv"
    by_hand.write_bytes(b"\xff\xfe not text at all")

    pack(workspace, tmp_path / "documents", TODAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    assert (tmp_path / "rebuilt" / by_hand.relative_to(workspace)).read_bytes() == by_hand.read_bytes()


def test_a_row_with_fewer_cells_than_the_header_keeps_the_cells_it_has(tmp_path: Path) -> None:
    workspace = tmp_path / "acme"
    create_workspace(workspace, "Acme")
    short = b"user_email,account_uuid,product,model,total_net_spend_usd,user_id\npat.lee@example.com,abc,Chat,claude-sonnet,3.00,u1\nsam.roe@example.com,def,Chat\n"
    save_raw(workspace, CLAUDE_SPEND_EXPORT, date(2026, 11, 1), date(2026, 11, 23), short)

    pack(workspace, tmp_path / "documents", TODAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    kept = spend_export_in(tmp_path / "rebuilt")
    assert (
        kept.read_bytes()
        == b"user_email,product,model,total_net_spend_usd\npat.lee@example.com,Chat,claude-sonnet,3.00\nsam.roe@example.com,Chat\n"
    )
    assert read_export_usage(kept) == read_export_usage(spend_export_in(workspace))


def test_packing_a_rebuilt_workspace_gives_the_same_copy(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "first", TODAY)
    unpack(tmp_path / "first", tmp_path / "rebuilt", fetched(tmp_path / "first"))

    pack(tmp_path / "rebuilt", tmp_path / "second", TODAY)

    assert stored(tmp_path / "second") == stored(tmp_path / "first")


def test_leaves_out_a_save_that_a_later_save_of_the_same_days_replaced(tmp_path: Path) -> None:
    workspace = build_acme_demo(tmp_path / "acme").parents[2]
    first = workspace / "raw/2026-11/ramp-api-keys_2026-11-01_2026-11-17_saved-20261118T130500Z.json"
    again = first.with_name("ramp-api-keys_2026-11-01_2026-11-17_saved-20261118T190000Z.json")
    already_left_out = pack(workspace, tmp_path / "before", TODAY).left_out
    again.write_bytes(first.read_bytes())

    packed = pack(workspace, tmp_path / "documents", TODAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    assert (tmp_path / "rebuilt" / again.relative_to(workspace)).is_file()
    assert not (tmp_path / "rebuilt" / first.relative_to(workspace)).exists()
    assert packed.left_out == already_left_out + 1
    assert dashboard_of(tmp_path / "rebuilt") == dashboard_of(workspace)


def big_company(folder: Path, people: int, keys: int) -> Path:
    """A made-up company saving an export and Ramp's answers every day of October and November, everyone running up extra usage daily."""
    create_workspace(folder, "Bigco")
    numbers = random.Random(7)
    models = ["claude-sonnet-5-5", "claude-haiku-5-5", "claude-opus-5-5"]
    rates = {
        (f"person{number:03d}.surname{number:03d}@bigco.example", model): numbers.randint(5, 400)
        for number in range(people)
        for model in models
    }
    day = date(2026, 10, 1)
    while day <= date(2026, 11, 30):
        days = day.day
        saved_at = datetime(day.year, day.month, day.day, 13, 5, tzinfo=timezone.utc) + timedelta(days=1)
        export = usage_export(
            *(
                (
                    email,
                    "Chat",
                    rate * days,
                    rate * days * 9000,
                    rate * days * 40000,
                    rate * days * 700,
                    f"{rate * days * numbers.randint(1, 40) / 100:.2f}",
                )
                for (email, _), rate in rates.items()
            )
        )
        answer = ramp_keys_answer(
            *(
                ramp_key(
                    f"service-key-{number:03d}",
                    days * (number + 1) * 317,
                    owner_email=f"person{number:03d}.surname{number:03d}@bigco.example",
                )
                for number in range(keys)
            )
        )
        save_raw(folder, CLAUDE_SPEND_EXPORT, day.replace(day=1), day, export, saved_at=saved_at)
        save_raw(folder, RAMP_API_KEYS, day.replace(day=1), day, answer, saved_at=saved_at)
        save_raw(folder, RAMP_PROVIDER_TOTALS, day.replace(day=1), day, ramp_totals_answer(anthropic=f"{days * 900}.50"), saved_at=saved_at)
        day += timedelta(days=1)
    return folder


def test_two_whole_months_of_daily_downloads_for_400_people_pack_to_under_half_a_million_characters(tmp_path: Path) -> None:
    workspace = big_company(tmp_path / "bigco", people=400, keys=150)

    packed = pack(workspace, tmp_path / "documents", date(2026, 12, 1))

    assert packed.characters < 500_000


def test_keeps_a_frozen_plan_frozen(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    assert engine(["pace", str(tmp_path / "rebuilt"), "2026-11"]) == 0

    assert (tmp_path / "rebuilt/out/2026-11/plan.json").read_bytes() == (acme / "out/2026-11/plan.json").read_bytes()


def test_leaves_out_what_the_engine_builds_again(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    assert sorted(path.name for path in (tmp_path / "rebuilt/out/2026-11").iterdir()) == ["plan.json"]


def test_makes_saved_downloads_read_only_again(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    modes = {path.stat().st_mode & 0o777 for path in (tmp_path / "rebuilt/raw").rglob("*") if path.is_file()}
    assert modes == {0o444}


def test_two_packs_of_the_same_folder_hold_the_same_copy_under_different_names(acme: Path, tmp_path: Path) -> None:
    first = pack(acme, tmp_path / "first", TODAY)
    second = pack(acme, tmp_path / "second", TODAY)

    assert stored(tmp_path / "first") == stored(tmp_path / "second")
    assert first.file_sha256 == second.file_sha256
    assert first.published_path != second.published_path


def test_writes_a_small_index_and_the_copy_as_one_file_under_a_long_random_name(acme: Path, tmp_path: Path) -> None:
    packed = pack(acme, tmp_path / "documents", TODAY)

    index = index_of(tmp_path / "documents")
    text = packed.file.read_bytes()
    assert packed.index.stat().st_size < 1000 < DOCUMENT_LIMIT_BYTES
    assert sorted(index) == ["characters", "file", "file_sha256", "files", "format", "packed_on", "sha256"]
    assert index["format"] == 2 and index["packed_on"] == TODAY.isoformat() and index["files"] == packed.files
    assert re.fullmatch(r"d/[A-Za-z0-9_-]{43}\.txt", packed.published_path) and index["file"] == packed.published_path
    assert packed.file == tmp_path / "documents" / "files" / packed.published_path
    assert index["characters"] == packed.characters == len(text) and not text.endswith(b"\n")
    assert index["file_sha256"] == packed.file_sha256 == hashlib.sha256(text).hexdigest()
    assert index["sha256"] == hashlib.sha256(base64.b64decode(text, validate=True)).hexdigest()


def test_replaces_the_file_an_earlier_pack_left_behind(acme: Path, tmp_path: Path) -> None:
    earlier = pack(acme, tmp_path / "documents", TODAY)

    packed = pack(acme, tmp_path / "documents", TODAY)

    assert not earlier.file.exists()
    assert [path.name for path in packed.file.parent.iterdir()] == [packed.file.name]


def test_keeps_every_download_from_the_month_being_refreshed_and_the_one_before(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    for month in ("raw/2026-10", "raw/2026-11"):
        assert len(files_in(tmp_path / "rebuilt", month)) == len(files_in(acme, month)) > 90


def test_keeps_only_what_a_whole_month_report_reads_from_older_months(acme: Path, tmp_path: Path) -> None:
    packed = pack(acme, tmp_path / "documents", A_LATER_DAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))
    rebuilt = tmp_path / "rebuilt"

    assert packed.left_out > 150
    october = sorted(path.name.split("_saved-")[0] for path in (rebuilt / "raw/2026-10").iterdir())
    assert [name for name in october if not name.startswith("ramp-people")] == [
        "claude-spend-export_2026-10-01_2026-10-31",
        "ramp-api-keys_2026-10-01_2026-10-31",
        "ramp-provider-totals_2026-10-01_2026-10-31",
        "ramp-vendor-spend_2026-10-01_2026-10-31",
    ]


def test_reports_an_older_month_the_same_after_its_daily_downloads_are_left_out(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", A_LATER_DAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))
    rebuilt = tmp_path / "rebuilt"

    for month in (Month(2026, 8), Month(2026, 9), OCTOBER, NOVEMBER):
        assert month_report(rebuilt, month) == month_report(acme, month)
    as_of = date(2026, 11, 30)
    assert forecast_after(rebuilt, load_settings(rebuilt), as_of) == forecast_after(acme, load_settings(acme), as_of)


def test_refuses_a_folder_that_is_not_a_workspace(tmp_path: Path) -> None:
    with pytest.raises(InputError, match="isn't a workspace"):
        pack(tmp_path, tmp_path / "documents", TODAY)


def test_refuses_to_unpack_over_a_folder_already_in_use(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)

    with pytest.raises(InputError, match="already has something in it"):
        unpack(tmp_path / "documents", acme, fetched(tmp_path / "documents"))


def test_refuses_to_unpack_inside_a_git_repo(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    (tmp_path / "repo/.git").mkdir(parents=True)

    with pytest.raises(InputError, match="inside the git repo"):
        unpack(tmp_path / "documents", tmp_path / "repo/workspace", fetched(tmp_path / "documents"))


def test_refuses_a_fetched_file_that_is_not_the_one_the_index_names(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    file = fetched(tmp_path / "documents")
    text = file.read_bytes()
    file.write_bytes(text[:1000] + (b"B" if text[1000:1001] != b"B" else b"C") + text[1001:])

    with pytest.raises(InputError, match="its fingerprint is different.*Nothing was rebuilt") as refusal:
        unpack(tmp_path / "documents", tmp_path / "rebuilt", file)

    assert not (tmp_path / "rebuilt").exists()
    assert file.stem not in str(refusal.value) and text[:40].decode() not in str(refusal.value)


def test_refuses_a_file_cut_short_on_the_way_back(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    file = fetched(tmp_path / "documents")
    file.write_bytes(file.read_bytes()[:-4])

    with pytest.raises(InputError, match="its fingerprint is different"):
        unpack(tmp_path / "documents", tmp_path / "rebuilt", file)


def test_refuses_a_copy_whose_fingerprint_is_not_the_one_in_the_index(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    change_index(tmp_path / "documents", sha256="0" * 64)

    with pytest.raises(InputError, match="isn't the copy that was stored. Nothing was rebuilt"):
        unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    assert not (tmp_path / "rebuilt").exists()


def test_refuses_a_file_that_is_not_base64_even_when_its_fingerprint_matches(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    file = fetched(tmp_path / "documents")
    file.write_bytes(b"<html>not a copy</html>")
    change_index(tmp_path / "documents", file_sha256=hashlib.sha256(file.read_bytes()).hexdigest(), characters=len(file.read_bytes()))

    with pytest.raises(InputError, match="isn't what pack wrote. Nothing was rebuilt") as refusal:
        unpack(tmp_path / "documents", tmp_path / "rebuilt", file)

    assert "html" not in str(refusal.value)


def test_says_what_to_fetch_when_no_file_is_given(acme: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    packed = pack(acme, tmp_path / "documents", TODAY)

    assert engine(["unpack", str(tmp_path / "documents"), str(tmp_path / "rebuilt")]) == 1

    said = capsys.readouterr().err
    assert "Nothing was rebuilt" in said and "unpack again with --file" in said
    assert packed.file.stem not in said
    assert not (tmp_path / "rebuilt").exists()


def test_says_when_there_is_no_file_at_the_path_given(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)

    with pytest.raises(InputError, match="There is no file at the path given with --file. Nothing was rebuilt") as refusal:
        unpack(tmp_path / "documents", tmp_path / "rebuilt", tmp_path / "somewhere-else.txt")

    assert "somewhere-else" not in str(refusal.value)


def test_refuses_a_fetched_file_far_bigger_than_any_copy_without_reading_it(
    acme: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    monkeypatch.setattr("aicfo_spend.page_store.MOST_FILE_CHARACTERS", 1000)

    with pytest.raises(InputError, match="far bigger than any copy pack writes. Nothing was rebuilt"):
        unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))


@pytest.mark.parametrize(
    "name",
    [
        "../outside.txt",
        "d/../../outside.txt",
        "/etc/passwd",
        "/d/" + "a" * 43 + ".txt",
        "d/" + "a" * 42 + ".txt",
        "d/" + "a" * 44 + ".txt",
        "d/" + "a" * 43,
        "d/" + "a" * 43 + ".html",
        "d/" + "a" * 42 + "/.txt",
        "d/" + "a" * 42 + "$.txt",
        "e/" + "a" * 43 + ".txt",
        "d/" + "a" * 43 + ".txt\n",
        "https://example.com/d/" + "a" * 43 + ".txt",
        "",
        None,
        7,
        ["d/" + "a" * 43 + ".txt"],
    ],
)
def test_refuses_an_index_that_names_a_file_pack_would_not_write(acme: Path, tmp_path: Path, name: object) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    change_index(tmp_path / "documents", file=name)

    with pytest.raises(InputError, match="doesn't name a file pack wrote.*Nothing was rebuilt") as refusal:
        unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    assert "outside" not in str(refusal.value) and "passwd" not in str(refusal.value) and "example.com" not in str(refusal.value)
    assert not (tmp_path / "rebuilt").exists()


@pytest.mark.parametrize("field", ["sha256", "file_sha256"])
@pytest.mark.parametrize("value", ["", "abc", "g" * 64, "A" * 64, None, 5])
def test_refuses_an_index_without_both_fingerprints(acme: Path, tmp_path: Path, field: str, value: object) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    change_index(tmp_path / "documents", **{field: value})

    with pytest.raises(InputError, match="doesn't carry the two fingerprints pack writes. Nothing was rebuilt"):
        unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))


@pytest.mark.parametrize("field", ["files", "characters"])
@pytest.mark.parametrize("value", [True, False, "1", 1.0, 0, -3, None, [1]])
def test_refuses_an_index_whose_counts_are_not_whole_numbers_even_true_which_python_reads_as_one(
    acme: Path, tmp_path: Path, field: str, value: object
) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    change_index(tmp_path / "documents", **{field: value})

    with pytest.raises(InputError, match="doesn't carry the two counts pack writes. Nothing was rebuilt"):
        unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    assert not (tmp_path / "rebuilt").exists()


def test_refuses_a_one_file_copy_whose_index_says_true_for_its_file_count(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    repack(tmp_path / "documents", archive_holding("aicfo-spend.json"))
    change_index(tmp_path / "documents", files=True)

    with pytest.raises(InputError, match="doesn't carry the two counts"):
        unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))


def test_refuses_a_file_whose_length_is_not_the_one_in_the_index(acme: Path, tmp_path: Path) -> None:
    packed = pack(acme, tmp_path / "documents", TODAY)
    change_index(tmp_path / "documents", characters=packed.characters + 1)

    with pytest.raises(InputError, match="isn't as long as .* says. Nothing was rebuilt"):
        unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))


def test_tells_a_page_stored_in_parts_by_an_earlier_version_to_set_up_again(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = tmp_path / "documents" / COLLECTION
    folder.mkdir(parents=True)
    (folder / "index.json").write_text(
        json.dumps({"format": 1, "packed_on": "2026-12-03", "parts": ["part-001"], "sha256": "0" * 64, "files": 15}), encoding="utf-8"
    )
    (folder / "part-001.json").write_text(json.dumps({"content": "eA=="}), encoding="utf-8")

    assert engine(["unpack", str(tmp_path / "documents"), str(tmp_path / "rebuilt")]) == 1

    assert (
        capsys.readouterr().err
        == "aicfo-spend: This page was stored by an earlier version; set up again from stage 1. Nothing was rebuilt.\n"
    )
    assert not (tmp_path / "rebuilt").exists()


@pytest.mark.parametrize("packed_format", [3, "2", 2.5, True, None, [2]])
def test_refuses_an_index_in_a_format_it_does_not_read(acme: Path, tmp_path: Path, packed_format: object) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    change_index(tmp_path / "documents", format=packed_format)

    with pytest.raises(InputError, match="Nothing was rebuilt"):
        unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))


@pytest.mark.parametrize(
    "name", ["../outside.json", "/tmp/outside.json", "notes.txt", "raw/2026-11/anything.sh", "out/2026-11/dashboard.html"]
)
def test_refuses_a_packed_file_that_does_not_belong_in_a_workspace(acme: Path, tmp_path: Path, name: str) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    repack(tmp_path / "documents", archive_holding(name))

    with pytest.raises(InputError, match="doesn't belong in one"):
        unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    assert not (tmp_path / "outside.json").exists()


def test_reads_the_documents_from_the_folder_or_its_collection(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)

    assert unpack(tmp_path / "documents" / COLLECTION, tmp_path / "rebuilt", fetched(tmp_path / "documents")) > 200


def test_packs_and_unpacks_from_the_command_line(acme: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert engine(["pack", str(acme), str(tmp_path / "documents")]) == 0
    file = fetched(tmp_path / "documents")
    # Whatever fetches the file back may save it under a name of its own.
    saved_as = tmp_path / "download (1).txt"
    saved_as.write_bytes(file.read_bytes())
    assert engine(["unpack", str(tmp_path / "documents"), str(tmp_path / "rebuilt"), "--file", str(saved_as)]) == 0

    printed = capsys.readouterr().out
    assert "Rebuilt" in printed
    assert "Kept 6 spend exports, each month's fullest, with every row and only the columns the tool reads" in printed
    assert (tmp_path / "rebuilt/aicfo-spend.json").read_bytes() == (acme / "aicfo-spend.json").read_bytes()
    assert len(packed_archive(tmp_path / "documents")) > 1000


def test_pack_prints_what_a_store_needs_and_the_files_name_exactly_once(
    acme: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert engine(["pack", str(acme), str(tmp_path / "documents")]) == 0

    said = capsys.readouterr()
    file = fetched(tmp_path / "documents")
    index = index_of(tmp_path / "documents")
    lines = said.out.splitlines()
    assert lines[0] == f"Packed {index['files']} files, {index['characters']} characters."
    assert lines[1:5] == [
        f"Index: {tmp_path / 'documents' / COLLECTION / 'index.json'}",
        f"Files folder: {tmp_path / 'documents' / 'files'}",
        f"File: d/{file.name}",
        f"File sha256: {hashlib.sha256(file.read_bytes()).hexdigest()}",
    ]
    assert (said.out + said.err).count(file.stem) == 1


def test_unpack_never_prints_the_files_name(acme: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    packed = pack(acme, tmp_path / "documents", TODAY)
    elsewhere = tmp_path / "fetched.txt"
    elsewhere.write_bytes(packed.file.read_bytes())

    assert engine(["unpack", str(tmp_path / "documents"), str(tmp_path / "rebuilt"), "--file", str(elsewhere)]) == 0
    assert engine(["unpack", str(tmp_path / "documents"), str(tmp_path / "rebuilt"), "--file", str(elsewhere)]) == 1

    said = capsys.readouterr()
    assert packed.file.stem not in said.out + said.err


def test_says_plainly_when_there_is_nothing_to_unpack(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert engine(["unpack", str(tmp_path), str(tmp_path / "rebuilt")]) == 1

    assert "index.json is missing" in capsys.readouterr().err


def test_carries_the_roster_defaults_and_the_page_link(tmp_path: Path) -> None:
    workspace = build_acme_demo(tmp_path / "acme").parents[2]
    (workspace / "roster.json").write_text('{"kept_in": "dashboard"}\n', encoding="utf-8")
    (workspace / "dashboard-url.txt").write_text("https://claude.ai/artifact/made-up\n", encoding="utf-8")

    pack(workspace, tmp_path / "documents", TODAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    for name in ("roster.json", "dashboard-url.txt"):
        assert (tmp_path / "rebuilt" / name).read_bytes() == (workspace / name).read_bytes()


def test_refuses_a_workspace_that_packs_to_a_file_too_big_to_fetch_back_and_says_what_to_remove(
    acme: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    before = stored(tmp_path / "documents")
    monkeypatch.setattr("aicfo_spend.page_store.MOST_FILE_CHARACTERS", 50_000)

    with pytest.raises(WorkspaceError, match=r"packs to a file of [\d,]+ bytes, and the limit is 50,000") as refusal:
        pack(acme, tmp_path / "documents", TODAY)

    assert stored(tmp_path / "documents") == before
    said = str(refusal.value)
    assert "Nothing was written" in said and "stays at its last refresh" in said
    assert "remove old months' exports" in said and str(acme / "raw") in said


def test_the_biggest_file_it_packs_can_be_fetched_back_in_one_call() -> None:
    # Cowork's file fetch returns at most 4,194,304 bytes in one call.
    assert page_store.MOST_FILE_CHARACTERS == 4_000_000 < 4_194_304


def test_unpacks_beside_an_engine_the_launcher_downloaded(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    (tmp_path / "rebuilt" / ".engine").mkdir(parents=True)

    assert unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents")) > 200


def test_refuses_to_pack_a_download_folder_that_is_not_a_month(tmp_path: Path) -> None:
    workspace = build_acme_demo(tmp_path / "acme").parents[2]
    duplicate = workspace / "raw" / "2026-11 copy"
    duplicate.mkdir()
    a_download = next(path for path in sorted((workspace / "raw" / "2026-11").iterdir()))
    (duplicate / a_download.name).write_bytes(a_download.read_bytes())

    with pytest.raises(InputError, match="isn't a month, so it can't be packed"):
        pack(workspace, tmp_path / "documents", TODAY)


def test_packing_beside_other_files_deletes_none_of_them(acme: Path, tmp_path: Path) -> None:
    neighbour = tmp_path / "documents" / COLLECTION / "aicfo-spend.json"
    neighbour.parent.mkdir(parents=True)
    neighbour.write_text("{}", encoding="utf-8")

    page = tmp_path / "documents" / "files" / "index.html"
    beside = tmp_path / "documents" / "files" / "d" / "notes.txt"
    beside.parent.mkdir(parents=True)
    page.write_text("<p>the page</p>", encoding="utf-8")
    beside.write_text("kept", encoding="utf-8")

    pack(acme, tmp_path / "documents", TODAY)
    packed = pack(acme, tmp_path / "documents", TODAY)

    assert neighbour.read_text(encoding="utf-8") == "{}"
    assert page.read_text(encoding="utf-8") == "<p>the page</p>" and beside.read_text(encoding="utf-8") == "kept"
    assert sorted(path.name for path in beside.parent.iterdir()) == sorted([packed.file.name, "notes.txt"])


def test_refuses_a_copy_that_unpacks_to_far_more_than_a_workspace(acme: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    monkeypatch.setattr("aicfo_spend.page_store.MOST_UNPACKED_BYTES", 1000)

    with pytest.raises(InputError, match="far more than a workspace holds"):
        unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    assert not (tmp_path / "rebuilt").exists()


@pytest.mark.parametrize("archive", [b"not a compressed copy", gzip.compress(b"not an archive of files")])
def test_says_plainly_when_the_copy_is_not_one_pack_made(acme: Path, tmp_path: Path, archive: bytes) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    repack(tmp_path / "documents", archive)

    with pytest.raises(InputError, match="isn't a copy pack made|doesn't belong|no aicfo-spend.json"):
        unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))


def test_a_refused_copy_leaves_no_half_built_folder(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    plain = io.BytesIO()
    with tarfile.open(fileobj=plain, mode="w") as tar:
        for name in ("aicfo-spend.json", "people.csv", "../outside.json"):
            member = tarfile.TarInfo(name)
            member.size = 2
            tar.addfile(member, io.BytesIO(b"{}"))
    repack(tmp_path / "documents", gzip.compress(plain.getvalue()))

    with pytest.raises(InputError, match="doesn't belong in one"):
        unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    assert not (tmp_path / "rebuilt").exists()
    assert not (tmp_path / "outside.json").exists()


def test_refuses_a_copy_whose_file_count_differs_from_its_index(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    repack(tmp_path / "documents", archive_holding("aicfo-spend.json"))

    with pytest.raises(InputError, match="its index says a different number"):
        unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))


def test_refuses_a_file_that_claims_to_be_far_bigger_than_its_bytes(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    plain = io.BytesIO()
    with tarfile.open(fileobj=plain, mode="w", format=tarfile.PAX_FORMAT) as tar:
        settings = tarfile.TarInfo("aicfo-spend.json")
        settings.size = 2
        tar.addfile(settings, io.BytesIO(b"{}"))
        sparse = tarfile.TarInfo("people.csv")
        sparse.size = 0
        sparse.pax_headers = {"GNU.sparse.size": str(400 * 1024 * 1024), "GNU.sparse.map": "0,0"}
        tar.addfile(sparse, io.BytesIO(b""))
    repack(tmp_path / "documents", gzip.compress(plain.getvalue()))

    with pytest.raises(InputError, match="doesn't belong in one|far more than a workspace holds"):
        unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    assert not (tmp_path / "rebuilt").exists()


def test_says_plainly_when_a_document_is_nested_absurdly_deep(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    (tmp_path / "documents" / COLLECTION / "index.json").write_text("[" * 100_000, encoding="utf-8")

    with pytest.raises(InputError, match="isn't a JSON document"):
        unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))


def test_refuses_to_pack_more_than_unpack_would_accept(acme: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("aicfo_spend.page_store.MOST_UNPACKED_BYTES", 1000)

    with pytest.raises(InputError, match="Nothing was written"):
        pack(acme, tmp_path / "documents", TODAY)

    assert not (tmp_path / "documents" / COLLECTION / "index.json").exists()


def test_a_rebuilt_workspace_has_the_folders_later_steps_write_into(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)

    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    assert all((tmp_path / "rebuilt" / name).is_dir() for name in ("raw", "out", "inbox"))


def test_says_a_first_store_didnt_finish_when_only_its_placeholder_index_is_there(tmp_path: Path) -> None:
    (tmp_path / "documents" / COLLECTION).mkdir(parents=True)
    (tmp_path / "documents" / COLLECTION / "index.json").write_text('{"format": 0}', encoding="utf-8")

    with pytest.raises(InputError, match="that store didn't finish, so the page holds no folder yet"):
        unpack(tmp_path / "documents", tmp_path / "rebuilt", None)


def test_the_rebuilt_dashboard_holds_every_section_the_page_reads_and_they_match(acme: Path, tmp_path: Path) -> None:
    pack(acme, tmp_path / "documents", TODAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    original = build_dashboard(acme, load_settings(acme), NOVEMBER, TODAY)
    rebuilt = build_dashboard(tmp_path / "rebuilt", load_settings(tmp_path / "rebuilt"), NOVEMBER, TODAY)

    # Named one by one, so a section that came back empty on both sides can't pass for a match.
    for section in (
        "headline",
        "actions",
        "savings",
        "teams",
        "people",
        "counts",
        "forecast_ahead",
        "daily",
        "checks",
        "usage",
        "tools_settings",
        "spend",
        "forecast",
        "history",
    ):
        assert original[section], section
        assert json.dumps(rebuilt[section], sort_keys=True, default=str) == json.dumps(original[section], sort_keys=True, default=str), (
            section
        )


def test_a_tool_billed_yearly_reads_the_same_from_the_rebuilt_workspace_a_year_of_months_later(tmp_path: Path) -> None:
    workspace = build_acme_demo(tmp_path / "acme").parents[2]
    assert engine(["tool", str(workspace), "Cursor", "--billing", "yearly"]) == 0
    settings_file = workspace / "aicfo-spend.json"
    # The choice starts in the month the command ran; move it back so November reads it.
    settings_file.write_text(
        settings_file.read_text(encoding="utf-8").replace(f'"from": "{Month.of(date.today()).label}"', '"from": "2026-11"'),
        encoding="utf-8",
    )
    before = build_dashboard(workspace, load_settings(workspace), NOVEMBER, TODAY)
    tools = before["tools_settings"]
    assert isinstance(tools, dict)
    cursor = next(row for row in tools["rows"] if row["vendor"] == "Cursor")
    assert cursor["billing"] == "yearly" and cursor["yearly_charge_cents"] > 0

    pack(workspace, tmp_path / "documents", TODAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    # The yearly spread reads every charge in the last twelve months, so each older month's spend by vendor has to come back.
    assert dashboard_of(tmp_path / "rebuilt") == dashboard_of(workspace)
    saved_months = {path.parent.name for path in (workspace / "raw").glob("*/ramp-vendor-spend_*.json")}
    rebuilt_months = {path.parent.name for path in (tmp_path / "rebuilt" / "raw").glob("*/ramp-vendor-spend_*.json")}
    assert rebuilt_months == saved_months and len(saved_months) >= 6


def test_keeps_an_earlier_save_of_the_same_days_that_totals_more_so_the_report_still_says_the_newest_shrank(tmp_path: Path) -> None:
    workspace = build_acme_demo(tmp_path / "acme").parents[2]
    newest = max((workspace / "raw/2026-11").glob("ramp-api-keys_*.json"), key=lambda path: path.name)
    start, end = (date.fromisoformat(text) for text in newest.name.split("_")[1:3])
    # Saved again later the same day with less in it: a download cut short.
    save_raw(
        workspace,
        RAMP_API_KEYS,
        start,
        end,
        ramp_keys_answer(ramp_key("prod-support-bot", 100)),
        saved_at=datetime(2026, 12, 1, 23, 0, tzinfo=timezone.utc),
    )
    assert "less than an earlier download's" in month_report(workspace, NOVEMBER)

    pack(workspace, tmp_path / "documents", TODAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    assert month_report(tmp_path / "rebuilt", NOVEMBER) == month_report(workspace, NOVEMBER)


def test_keeps_an_earlier_days_export_that_totals_more_than_any_kept_one(tmp_path: Path) -> None:
    workspace = tmp_path / "acme"
    create_workspace(workspace, "Acme")
    first = date(2026, 11, 1)

    def at(day: int, hour: int) -> datetime:
        return datetime(2026, 11, day, hour, tzinfo=timezone.utc)

    save_raw(
        workspace,
        CLAUDE_SPEND_EXPORT,
        first,
        date(2026, 11, 10),
        usage_export(("pat.lee@example.com", "Chat", 5, 10, 10, 10, "500.00")),
        saved_at=at(11, 9),
    )
    save_raw(
        workspace,
        CLAUDE_SPEND_EXPORT,
        first,
        date(2026, 11, 10),
        usage_export(("pat.lee@example.com", "Chat", 5, 10, 10, 10, "90.00")),
        saved_at=at(11, 15),
    )
    save_raw(
        workspace,
        CLAUDE_SPEND_EXPORT,
        first,
        date(2026, 11, 20),
        usage_export(("pat.lee@example.com", "Chat", 9, 10, 10, 10, "120.00")),
        saved_at=at(21, 9),
    )
    save_raw(workspace, RAMP_API_KEYS, first, date(2026, 11, 20), ramp_keys_answer(ramp_key("service-key", 100)), saved_at=at(21, 9))
    assert "less than an earlier download's $500.00" in month_report(workspace, NOVEMBER)

    pack(workspace, tmp_path / "documents", date(2026, 11, 21))
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    assert month_report(tmp_path / "rebuilt", NOVEMBER) == month_report(workspace, NOVEMBER)


def test_on_the_first_of_a_month_the_month_just_ended_is_the_one_being_refreshed(acme: Path, tmp_path: Path) -> None:
    # A run on December 1 refreshes November, so October is still "the one before" and keeps every day.
    pack(acme, tmp_path / "documents", date(2026, 12, 1))
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    assert len(files_in(tmp_path / "rebuilt", "raw/2026-10")) == len(files_in(acme, "raw/2026-10")) > 90


def test_an_older_month_keeps_the_totals_saved_for_the_same_days_as_its_keys_when_fuller_totals_exist(tmp_path: Path) -> None:
    workspace = tmp_path / "acme"
    create_workspace(workspace, "Acme")
    first = date(2026, 10, 1)
    saved_at = datetime(2026, 11, 1, 9, tzinfo=timezone.utc)
    save_raw(workspace, RAMP_API_KEYS, first, date(2026, 10, 20), ramp_keys_answer(ramp_key("service-key", 100)), saved_at=saved_at)
    save_raw(workspace, RAMP_PROVIDER_TOTALS, first, date(2026, 10, 20), ramp_totals_answer(ANTHROPIC="150"), saved_at=saved_at)
    # Totals alone were saved again for more days; the keys still pair with the totals for their own days.
    save_raw(workspace, RAMP_PROVIDER_TOTALS, first, date(2026, 10, 31), ramp_totals_answer(ANTHROPIC="400"), saved_at=saved_at)

    pack(workspace, tmp_path / "documents", A_LATER_DAY)
    unpack(tmp_path / "documents", tmp_path / "rebuilt", fetched(tmp_path / "documents"))

    kept = sorted(path.name.split("_saved-")[0] for path in (tmp_path / "rebuilt" / "raw/2026-10").iterdir())
    assert "ramp-provider-totals_2026-10-01_2026-10-20" in kept
    assert month_report(tmp_path / "rebuilt", OCTOBER) == month_report(workspace, OCTOBER)
