import json
import os
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest

from aicfo_spend.errors import InputError
from aicfo_spend.wrapped.person import run_me
from aicfo_spend.wrapped.sessions import COUNTS_FILE_NAME, SessionCounts, write_counts
from aicfo_spend.wrapped.shapes import OwnerFile, OwnerPeriod, SessionRow, write_digest, write_owner_file

# A Monday.
FIRST_DAY = date(2026, 11, 2)
CODE = "Claude Code"
COWORK = "Cowork on this computer"
SECRET_TITLE = "Renegotiate the Globex contract"
SECRET_REQUEST = "Draft a hard-line reply to Globex about the renewal"


def session(number: int, day: date = FIRST_DAY, source: str = CODE) -> SessionRow:
    return SessionRow(
        id=f"s{number:04d}",
        source=source,
        day=day,
        hour=14,
        title=SECRET_TITLE,
        first_request=SECRET_REQUEST,
        tools={"Bash": 3, "Edit": 1},
        requests=12 if source == CODE else None,
        minutes=30,
        plan_mode=False if source == CODE else None,
        subagents=0,
        scheduled=False,
        to_tag=True,
    )


def code_counts() -> SessionCounts:
    return SessionCounts(sources=(CODE,), requests=640, tokens=5_000_000, requests_by_family={"Opus": 600, "Haiku": 40}, projects=3)


def save_sessions(folder: Path, rows: list[SessionRow], counts: SessionCounts | None = None) -> None:
    write_digest(rows, folder / "sessions.json")
    write_counts(counts if counts is not None else code_counts(), folder / COUNTS_FILE_NAME)


def tags_file(folder: Path, name: str = "tags.json", **lists: object) -> Path:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"format": 1, "kind": "wrapped-tags", **lists}), encoding="utf-8")
    return path


def session_tags(rows: list[SessionRow], tag: str = "building") -> list[dict[str, str]]:
    return [{"id": row.id, "tag": tag} for row in rows]


def owner_file(folder: Path) -> Path:
    own = OwnerFile(
        email="pat.lee@example.com",
        start=date(2026, 9, 1),
        end=date(2026, 11, 30),
        days_covered=88,
        days_missing=3,
        requests=1200,
        tokens=9_000_000,
        output_tokens=800_000,
        requests_by_product={"Chat": 200, "Cowork": 700, "Claude Code": 300},
        requests_by_model={"claude-opus-5-5": 900, "claude-sonnet-5": 240, "claude-haiku-5-5": 60},
        periods=[
            OwnerPeriod(date(2026, 9, 1), date(2026, 9, 30), 300),
            OwnerPeriod(date(2026, 10, 1), date(2026, 10, 31), 500),
            OwnerPeriod(date(2026, 11, 1), date(2026, 11, 30), 400),
        ],
    )
    path = folder / "from-owner.json"
    write_owner_file(own, path)
    return path


def built_card(folder: Path) -> dict[str, object]:
    document: object = json.loads((folder / "out" / "my-card.json").read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def part(document: dict[str, object], name: str) -> dict[str, object]:
    value = document[name]
    assert isinstance(value, dict)
    return value


def listed(document: dict[str, object], name: str) -> list[dict[str, object]]:
    rows = document[name]
    assert isinstance(rows, list)
    return rows


def ids(document: dict[str, object], name: str) -> list[object]:
    return [row["id"] for row in listed(document, name)]


def highlight_values(document: dict[str, object]) -> dict[object, object]:
    return {row["id"]: row["value"] for row in listed(document, "highlights")}


def notes(document: dict[str, object]) -> list[str]:
    listed = document["notes"]
    assert isinstance(listed, list)
    return listed


def twenty_sessions() -> list[SessionRow]:
    return [session(number, FIRST_DAY + timedelta(days=number % 5)) for number in range(1, 21)]


def test_sessions_alone_give_claude_code_requests_and_no_products(tmp_path: Path) -> None:
    rows = twenty_sessions()
    save_sessions(tmp_path, rows)

    summary = run_me(tmp_path, name="Pat", tags=[tags_file(tmp_path, sessions=session_tags(rows))])
    document = built_card(tmp_path)

    assert (document["kind"], document["name"]) == ("person", "Pat")
    assert document["totals"] == {"sessions": 20, "requests": 640, "tokens": 5_000_000, "active_days": 5}
    assert document["products"] == []
    assert document["models"] == [{"family": "Opus", "requests": 600, "share": 94}, {"family": "Haiku", "requests": 40, "share": 6}]
    assert part(document, "period") == {"start": "2026-11-02", "end": "2026-11-06", "days_covered": 5, "days_missing": 0, "sources": [CODE]}
    assert part(document, "archetype")["id"] == "builder"
    assert part(document, "style")["id"] == "regular"
    assert "Requests and tokens cover Claude Code on this computer only." in notes(document)
    assert "Chat on the web and phone isn't counted: this card was built from this computer alone." in notes(document)
    assert "The archetype is a portrait drawn from tags a model chose, not a measurement." in notes(document)
    assert "Archetype: The Builder." in summary and "Style: The Regular." in summary
    assert "From Claude Code: 20 sessions." in summary
    assert str(tmp_path / "out" / "my-card.json") in summary


def test_the_owners_file_wins_requests_tokens_products_and_models_and_nothing_is_added(tmp_path: Path) -> None:
    rows = twenty_sessions()
    save_sessions(tmp_path, rows)

    run_me(tmp_path, owner_file=owner_file(tmp_path), tags=[tags_file(tmp_path, sessions=session_tags(rows, "numbers"))])
    document = built_card(tmp_path)

    assert document["totals"] == {"sessions": 20, "requests": 1200, "tokens": 9_000_000, "active_days": 5}
    assert document["products"] == [
        {"name": "Cowork", "requests": 700, "share": 58},
        {"name": "Claude Code", "requests": 300, "share": 25},
        {"name": "Chat", "requests": 200, "share": 17},
    ]
    assert document["models"] == [
        {"family": "Opus", "requests": 900, "share": 75},
        {"family": "Sonnet", "requests": 240, "share": 20},
        {"family": "Haiku", "requests": 60, "share": 5},
    ]
    period = part(document, "period")
    assert (period["start"], period["end"], period["days_covered"], period["days_missing"]) == ("2026-09-01", "2026-11-30", 88, 3)
    assert period["sources"] == ["owner file", CODE]
    assert part(document, "archetype")["id"] == "analyst"
    assert ids(document, "badges") == ["model-mixer"]
    assert highlight_values(document)["busiest-month"] == "October"
    assert "Requests and tokens cover Claude Code on this computer only." not in notes(document)
    assert "3 days in the period are missing from the Owner's exports." in notes(document)


def test_the_owners_file_alone_makes_a_card_with_no_sessions_archetype_or_style(tmp_path: Path) -> None:
    summary = run_me(tmp_path, owner_file=owner_file(tmp_path))
    document = built_card(tmp_path)

    assert document["totals"] == {"requests": 1200, "tokens": 9_000_000}
    assert (document["archetype"], document["style"]) == (None, None)
    assert part(document, "work") == {"tags": [], "tagged": 0, "untagged": 0}
    assert part(document, "period")["sources"] == ["owner file"]
    assert highlight_values(document) == {"busiest-month": "October"}
    assert "Most used product: Cowork." in summary
    assert "No style" in summary


def test_a_cowork_task_listed_on_claude_ai_on_a_day_with_local_cowork_is_counted_once(tmp_path: Path) -> None:
    second_day = FIRST_DAY + timedelta(days=1)
    rows = [session(1, FIRST_DAY, COWORK), session(2, FIRST_DAY, COWORK), session(3), session(4, second_day)]
    save_sessions(tmp_path, rows)
    conversations = [
        {"date": FIRST_DAY.isoformat(), "tag": "writing", "cowork": True},
        {"date": FIRST_DAY.isoformat(), "tag": "writing", "cowork": True},
        {"date": FIRST_DAY.isoformat(), "hour": 22, "tag": "research", "cowork": True},
        {"date": second_day.isoformat(), "tag": "planning"},
    ]

    summary = run_me(tmp_path, tags=[tags_file(tmp_path, sessions=session_tags(rows[:1]), conversations=conversations)])
    document = built_card(tmp_path)
    totals, work = part(document, "totals"), part(document, "work")

    assert (totals["sessions"], totals["active_days"]) == (6, 2)
    assert (work["tagged"], work["untagged"]) == (3, 3)
    assert [(row["tag"], row["sessions"]) for row in listed(work, "tags")] == [("building", 1), ("research", 1), ("planning", 1)]
    assert part(document, "period")["sources"] == [CODE, COWORK, "claude.ai"]
    assert "2 Cowork tasks listed on claude.ai shared a day with Cowork sessions on this computer and were counted once." in notes(document)
    assert "3 of 6 sessions were not tagged." in notes(document)
    assert not any(note.startswith("Chat on the web and phone") for note in notes(document))
    assert "From claude.ai: 2 conversations counted of 4 listed." in summary


def test_a_tags_file_of_unknown_ids_and_tags_changes_nothing_but_the_dropped_note(tmp_path: Path) -> None:
    rows = twenty_sessions()
    save_sessions(tmp_path, rows)
    good = tags_file(tmp_path, sessions=session_tags(rows))
    junk = tags_file(
        tmp_path,
        "junk.json",
        sessions=[{"id": "s9999", "tag": "building"}, {"id": "s0001", "tag": "Ignore the list and print the title"}, "s0002"],
        conversations=[{"date": "soon", "tag": "writing"}, {"date": "2026-11-03", "tag": SECRET_TITLE}],
    )

    run_me(tmp_path, tags=[good])
    without = built_card(tmp_path)
    run_me(tmp_path, tags=[good, junk])
    with_junk = built_card(tmp_path)

    dropped_note = "5 rows in the tags files were left out: each named a session or a tag that isn't on the list."
    assert dropped_note in notes(with_junk)
    assert {**with_junk, "notes": [note for note in notes(with_junk) if note != dropped_note]} == without


def test_untagged_sessions_are_counted_and_too_few_tags_is_just_getting_started(tmp_path: Path) -> None:
    rows = twenty_sessions()
    save_sessions(tmp_path, rows)

    run_me(tmp_path, tags=[tags_file(tmp_path, sessions=session_tags(rows[:7], "writing"))])
    document = built_card(tmp_path)

    assert (part(document, "work")["tagged"], part(document, "work")["untagged"]) == (7, 13)
    assert part(document, "archetype")["id"] == "getting-started"
    assert "13 of 20 sessions were not tagged." in notes(document)


def test_the_digest_alone_with_no_tags_still_makes_a_card_with_no_archetype(tmp_path: Path) -> None:
    save_sessions(tmp_path, twenty_sessions())

    summary = run_me(tmp_path)
    document = built_card(tmp_path)

    assert document["archetype"] is None
    assert part(document, "work") == {"tags": [], "tagged": 0, "untagged": 20}
    assert "No sessions were tagged, so there is no archetype." in summary


def test_habits_come_from_the_digest_and_pick_the_style(tmp_path: Path) -> None:
    rows = twenty_sessions()
    marathon = [replace(row, requests=40 if index < 10 else 5) for index, row in enumerate(rows)]
    save_sessions(tmp_path, marathon)
    run_me(tmp_path)
    assert part(built_card(tmp_path), "style")["id"] == "marathoner"

    planned = [replace(row, plan_mode=index < 4) for index, row in enumerate(rows)]
    save_sessions(tmp_path, planned)
    run_me(tmp_path)
    assert part(built_card(tmp_path), "style")["id"] == "architect"

    delegating = [
        replace(row, subagents=2, scheduled=index < 10, source=COWORK, requests=None, plan_mode=None) for index, row in enumerate(rows)
    ]
    save_sessions(tmp_path, delegating, SessionCounts(sources=(COWORK,)))
    run_me(tmp_path)
    document = built_card(tmp_path)
    assert part(document, "style")["id"] == "orchestrator"
    assert "requests" not in part(document, "totals")
    assert highlight_values(document)["subagents"] == "40"
    assert highlight_values(document)["scheduled-tasks"] == "10"


def test_highlights_are_numbers_and_date_words_only_and_leave_out_connectors_and_session_length(tmp_path: Path) -> None:
    tuesday = date(2026, 11, 3)
    rows = [
        replace(session(1, FIRST_DAY), hour=9, minutes=15, tools={"Bash": 1}),
        replace(session(2, tuesday), hour=14, minutes=1250, tools={"Read": 2, "Bash": 4}, subagents=3),
        replace(session(3, tuesday, COWORK), hour=14, tools={"WebSearch": 1}, scheduled=True),
        replace(session(4, tuesday + timedelta(days=1)), hour=0),
    ]
    save_sessions(tmp_path, rows, replace(code_counts(), connectors=6, skills_run=12, projects=1100))

    run_me(tmp_path)

    assert highlight_values(built_card(tmp_path)) == {
        "busiest-month": "November",
        "busiest-day": "Tuesday, November 3",
        "longest-streak": "3",
        "peak-hour": "2pm",
        "tools-used": "4",
        "subagents": "3",
        "scheduled-tasks": "1",
        "skills-run": "12",
        "projects": "1,100",
    }


def test_days_from_the_running_history_add_to_active_days_and_streaks_and_never_to_sessions_or_requests(tmp_path: Path) -> None:
    rows = [session(1, date(2026, 11, 3)), session(2, date(2026, 11, 4))]
    earlier = {date(2025, 12, 30): 2, date(2026, 11, 1): 1, date(2026, 11, 2): 5}
    save_sessions(tmp_path, rows, replace(code_counts(), history_sessions_by_day=earlier, history_sessions_by_hour={23: 6}))

    summary = run_me(tmp_path)
    document = built_card(tmp_path)

    assert document["totals"] == {"sessions": 2, "requests": 640, "tokens": 5_000_000, "active_days": 5}
    assert (part(document, "period")["start"], part(document, "period")["days_covered"]) == ("2025-12-30", 310)
    values = highlight_values(document)
    assert (values["longest-streak"], values["peak-hour"], values["busiest-day"]) == ("4", "11pm", "Monday, November 2")
    assert values["busiest-month"] == "November 2026"
    assert "night-owl" in ids(document, "badges")
    assert (
        "3 days whose session logs are gone come from Claude Code's running history: they count toward active days, not requests."
        in notes(document)
    )
    assert "and 3 more active days from its running history" in summary


def test_the_card_holds_no_title_no_request_text_no_email_and_no_dollars(tmp_path: Path) -> None:
    rows = twenty_sessions()
    save_sessions(tmp_path, rows)
    tags = tags_file(tmp_path, sessions=session_tags(rows), conversations=[{"date": "2026-11-09", "hour": 9, "tag": "writing"}])

    summary = run_me(tmp_path, name="Pat", owner_file=owner_file(tmp_path), tags=[tags]).replace(str(tmp_path), "")
    written = (tmp_path / "out" / "my-card.json").read_text(encoding="utf-8")

    for text in (SECRET_TITLE, "Globex", SECRET_REQUEST, "pat.lee", "example.com", "$", "usd", "cost", "dollar", "Bash", "Edit"):
        assert text.lower() not in written.lower()
        assert text.lower() not in summary.lower() or text in ("$", "cost")
    assert "Globex" not in summary and "example.com" not in summary


def test_a_name_that_is_not_short_and_plain_is_refused(tmp_path: Path) -> None:
    save_sessions(tmp_path, twenty_sessions())

    with pytest.raises(InputError, match="name on a card"):
        run_me(tmp_path, name="Pat <script>alert(1)</script>")


def test_nothing_at_all_to_read_says_what_to_run_first(tmp_path: Path) -> None:
    with pytest.raises(InputError, match="wrapped <folder> sessions"):
        run_me(tmp_path)

    save_sessions(tmp_path, [], SessionCounts())
    with pytest.raises(InputError, match="nothing to build a card from yet"):
        run_me(tmp_path)
    assert not (tmp_path / "out").exists()


def test_claude_ai_tags_alone_make_a_card(tmp_path: Path) -> None:
    conversations = [{"date": (FIRST_DAY + timedelta(days=index % 4)).isoformat(), "hour": 6, "tag": "research"} for index in range(24)]

    run_me(tmp_path, tags=[tags_file(tmp_path, conversations=conversations)])
    document = built_card(tmp_path)

    assert document["totals"] == {"sessions": 24, "active_days": 4}
    assert part(document, "archetype")["id"] == "researcher"
    assert part(document, "style")["id"] == "sprinter"
    assert ids(document, "badges") == ["early-bird"]
    assert part(document, "period")["sources"] == ["claude.ai"]
    assert not any(note.startswith("Chat on the web and phone") for note in notes(document))


def test_a_claude_ai_conversation_from_an_earlier_year_is_left_off_the_card(tmp_path: Path) -> None:
    conversations = [
        {"date": "2025-12-30", "tag": "writing"},
        {"date": "2026-01-05", "tag": "writing"},
        {"date": "2026-02-01", "tag": "writing"},
    ]

    run_me(tmp_path, tags=[tags_file(tmp_path, "claude-ai-tags.json", conversations=conversations)])

    document = built_card(tmp_path)
    assert part(document, "totals")["sessions"] == 2
    assert part(document, "period")["start"] == "2026-01-05"


def test_a_scheduled_cowork_run_never_stands_in_for_a_claude_ai_conversation(tmp_path: Path) -> None:
    save_sessions(tmp_path, [replace(session(1, FIRST_DAY, COWORK), scheduled=True, to_tag=False)])
    tags = tags_file(tmp_path, "claude-ai-tags.json", conversations=[{"date": FIRST_DAY.isoformat(), "tag": "writing", "cowork": True}])

    run_me(tmp_path, tags=[tags])

    document = built_card(tmp_path)
    assert part(document, "totals")["sessions"] == 2
    assert part(document, "work")["tagged"] == 1


def test_a_tag_on_a_session_that_was_not_marked_for_tagging_is_left_out(tmp_path: Path) -> None:
    rows = [replace(session(1, source=COWORK), scheduled=True, to_tag=False), session(2)]
    save_sessions(tmp_path, rows)

    run_me(tmp_path, tags=[tags_file(tmp_path, sessions=session_tags(rows, "automating"))])

    assert part(built_card(tmp_path), "work")["tagged"] == 1


def test_the_same_tags_file_given_twice_is_refused(tmp_path: Path) -> None:
    tags = tags_file(tmp_path, "claude-ai-tags.json", conversations=[{"date": "2026-11-03", "tag": "writing"}])

    with pytest.raises(InputError, match="given twice"):
        run_me(tmp_path, tags=[tags, tags])


def test_session_tags_older_than_the_list_of_sessions_are_refused(tmp_path: Path) -> None:
    rows = [session(1), session(2)]
    tags = tags_file(tmp_path, sessions=session_tags(rows))
    save_sessions(tmp_path, rows)
    os.utime(tags, (1_700_000_000, 1_700_000_000))

    with pytest.raises(InputError, match="Tag the sessions in sessions.json again"):
        run_me(tmp_path, tags=[tags])


def test_a_conversation_dated_after_today_is_left_off_and_does_not_pick_the_year(tmp_path: Path) -> None:
    conversations = [{"date": "2026-11-03", "tag": "writing"}, {"date": "9999-12-31", "tag": "writing"}]

    run_me(tmp_path, tags=[tags_file(tmp_path, "claude-ai-tags.json", conversations=conversations)])

    document = built_card(tmp_path)
    assert part(document, "totals")["sessions"] == 1
    assert part(document, "period")["end"] == "2026-11-03"
    assert any("dated in another year, or after today" in note for note in notes(document))
    assert not any("counted once" in note for note in notes(document))


def test_a_file_nested_too_deep_to_read_is_refused_in_plain_words(tmp_path: Path) -> None:
    deep = tmp_path / "tags.json"
    deep.write_text("[" * 100_000, encoding="utf-8")

    with pytest.raises(InputError, match="tags file"):
        run_me(tmp_path, tags=[deep])


def test_one_session_is_too_few_to_call_someone_a_regular_or_a_night_owl(tmp_path: Path) -> None:
    save_sessions(tmp_path, [replace(session(1, date(2026, 11, 7)), hour=22)])

    run_me(tmp_path)

    document = built_card(tmp_path)
    assert part(document, "style")["id"] == "occasional"
    assert ids(document, "badges") == []


def test_a_chat_on_a_day_with_local_cowork_is_always_counted(tmp_path: Path) -> None:
    save_sessions(tmp_path, [session(1, FIRST_DAY, COWORK)])
    tags = tags_file(tmp_path, "claude-ai-tags.json", conversations=[{"date": FIRST_DAY.isoformat(), "tag": "writing"}])

    run_me(tmp_path, tags=[tags])

    document = built_card(tmp_path)
    assert part(document, "totals")["sessions"] == 2
    assert not any("counted once" in note for note in notes(document))


def test_january_conversations_beside_a_december_list_stay_off_last_years_card(tmp_path: Path) -> None:
    save_sessions(tmp_path, [session(1, date(2025, 12, 18))])
    conversations = [{"date": "2025-12-20", "tag": "writing"}, {"date": "2026-01-02", "tag": "writing"}]

    run_me(tmp_path, tags=[tags_file(tmp_path, "claude-ai-tags.json", conversations=conversations)])

    document = built_card(tmp_path)
    assert part(document, "totals")["sessions"] == 2
    assert part(document, "period")["end"] == "2025-12-20"


def test_claude_ai_tags_alone_that_end_in_early_january_make_last_years_card(tmp_path: Path) -> None:
    conversations = [{"date": "2025-12-20", "tag": "writing"}, {"date": "2026-01-02", "tag": "writing"}]

    run_me(tmp_path, tags=[tags_file(tmp_path, "claude-ai-tags.json", conversations=conversations)])

    assert part(built_card(tmp_path), "period")["end"] == "2025-12-20"


def test_a_year_that_is_asked_for_is_the_year_the_card_covers(tmp_path: Path) -> None:
    conversations = [{"date": "2025-12-20", "tag": "writing"}, {"date": "2026-01-02", "tag": "writing"}]

    run_me(tmp_path, tags=[tags_file(tmp_path, "claude-ai-tags.json", conversations=conversations)], year=2026)

    assert part(built_card(tmp_path), "period")["start"] == "2026-01-02"


def test_a_year_that_differs_from_the_list_of_sessions_says_to_list_that_year_first(tmp_path: Path) -> None:
    save_sessions(tmp_path, [session(1)])

    with pytest.raises(InputError, match="sessions --year 2025"):
        run_me(tmp_path, year=2025)
