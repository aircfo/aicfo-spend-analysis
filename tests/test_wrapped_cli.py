"""The `aicfo-spend wrapped` commands, run the way the skill runs them."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from aicfo_spend.cli import main
from tests.factories import usage_export

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "skills" / "ai-spend-analysis" / "scripts" / "run_engine.py"
PAGE_BUILDER = ROOT / "skills" / "ai-wrapped" / "scripts" / "build_card_page.py"


def a_folder_with_an_export(tmp_path: Path) -> Path:
    folder = tmp_path / "wrapped"
    (folder / "exports").mkdir(parents=True)
    export = usage_export(
        ("pat@example.com", "Claude Code", 40, 1000, 0, 500, "0"),
        ("sam@example.com", "Chat", 10, 200, 0, 100, "0"),
    )
    (folder / "exports" / "usage-acme-2026-11-01-to-2026-11-30.csv").write_bytes(export)
    return folder


def a_tags_file(folder: Path, name: str, *days: str) -> Path:
    path = folder / name
    conversations = [{"date": day, "hour": 14, "tag": "writing"} for day in days]
    path.write_text(json.dumps({"format": 1, "kind": "wrapped-tags", "conversations": conversations}), encoding="utf-8")
    return path


def card_in(folder: Path, name: str) -> dict[str, object]:
    loaded = json.loads((folder / "out" / name).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def test_wrapped_company_writes_the_company_card_and_says_where(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = a_folder_with_an_export(tmp_path)

    assert main(["wrapped", str(folder), "company", "--name", "Acme"]) == 0

    card = card_in(folder, "company-card.json")
    assert (card["kind"], card["name"]) == ("company", "Acme")
    assert card["totals"] == {"requests": 50, "tokens": 1800, "people_active": 2}
    assert "company-card.json" in capsys.readouterr().out
    assert not (folder / "out" / "people").exists()


def test_wrapped_company_writes_a_file_for_each_person_only_when_asked(tmp_path: Path) -> None:
    folder = a_folder_with_an_export(tmp_path)

    assert main(["wrapped", str(folder), "company", "--people-files"]) == 0

    assert sorted(path.name for path in (folder / "out" / "people").iterdir()) == ["pat@example.com.json", "sam@example.com.json"]


def test_wrapped_me_builds_a_card_from_an_owners_file_and_every_tags_file_given(tmp_path: Path) -> None:
    folder = a_folder_with_an_export(tmp_path)
    main(["wrapped", str(folder), "company", "--people-files"])
    first = a_tags_file(folder, "claude-ai-tags.json", "2026-11-03", "2026-11-04")
    second = a_tags_file(folder, "more-tags.json", "2026-11-05")

    code = main(
        [
            "wrapped",
            str(folder),
            "me",
            "--name",
            "Pat",
            "--owner-file",
            str(folder / "out" / "people" / "pat@example.com.json"),
            "--tags",
            str(first),
            "--tags",
            str(second),
        ]
    )

    card = card_in(folder, "my-card.json")
    assert code == 0
    assert (card["kind"], card["name"]) == ("person", "Pat")
    totals = card["totals"]
    assert isinstance(totals, dict)
    assert (totals["sessions"], totals["requests"]) == (3, 40)
    assert "example.com" not in json.dumps(card)


def test_wrapped_sessions_writes_an_empty_list_when_the_computer_holds_no_sessions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "wrapped"
    empty = tmp_path / "nothing-here"
    empty.mkdir()

    assert main(["wrapped", str(folder), "sessions", "--claude-home", str(empty), "--claude-app", str(empty)]) == 0

    digest = json.loads((folder / "sessions.json").read_text(encoding="utf-8"))
    assert digest["sessions"] == []
    assert capsys.readouterr().out.strip()


def test_wrapped_me_with_nothing_to_read_exits_1_with_a_plain_message(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["wrapped", str(tmp_path), "me"]) == 1

    assert capsys.readouterr().err.startswith("aicfo-spend: ")


def test_wrapped_company_with_no_exports_exits_1_with_a_plain_message(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["wrapped", str(tmp_path), "company"]) == 1

    assert "exports" in capsys.readouterr().err


def test_the_skills_launcher_and_page_builder_turn_exports_into_a_card_page(tmp_path: Path) -> None:
    folder = a_folder_with_an_export(tmp_path)

    engine = subprocess.run(
        [sys.executable, str(LAUNCHER), str(folder), "wrapped", "company", "--name", "Acme"],
        capture_output=True,
        text=True,
        check=False,
    )
    page = subprocess.run(
        [sys.executable, str(PAGE_BUILDER), str(folder / "out" / "company-card.json")],
        capture_output=True,
        text=True,
        check=False,
    )

    assert (engine.returncode, engine.stderr) == (0, "")
    assert (page.returncode, page.stderr) == (0, "")
    assert "Acme" in (folder / "out" / "company-card.html").read_text(encoding="utf-8")


def test_a_year_that_is_not_a_year_exits_1_with_a_plain_message(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["wrapped", str(tmp_path), "sessions", "--year", "26"]) == 1

    assert "a year like 2026" in capsys.readouterr().err
