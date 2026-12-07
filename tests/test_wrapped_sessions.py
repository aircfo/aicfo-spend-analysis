import json
from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from aicfo_spend.errors import InputError
from aicfo_spend.wrapped.sessions import BUILT_IN_TOOLS, COUNTS_FILE_NAME, read_counts, run_sessions, write_sessions
from aicfo_spend.wrapped.shapes import MOST_TAGGED_SESSIONS, SessionRow, read_digest

# Six hours behind UTC, so a session at 03:30 UTC belongs to the evening before.
CENTRAL = timezone(timedelta(hours=-6))
PROJECT = "-Users-pat-acme-books"


def stamp(day: str, clock: str = "15:00:00") -> str:
    return f"{day}T{clock}.000Z"


def typed(text: object, when: str, **more: object) -> dict[str, object]:
    return {"type": "user", "isSidechain": False, "timestamp": when, "message": {"role": "user", "content": text}, **more}


def tool_use(name: str, use_id: str) -> dict[str, object]:
    return {"type": "tool_use", "id": use_id, "name": name, "input": {}}


def reply(
    request_id: str,
    when: str,
    content: list[dict[str, object]] | None = None,
    model: str = "claude-opus-5-5",
    tokens: tuple[int, int, int, int] = (10, 20, 30, 40),
    **more: object,
) -> dict[str, object]:
    usage = dict(zip(("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"), tokens, strict=True))
    message = {"model": model, "usage": usage, "content": content if content is not None else [{"type": "text", "text": "Done."}]}
    return {"type": "assistant", "isSidechain": False, "timestamp": when, "requestId": request_id, "message": message, **more}


def write_lines(path: Path, lines: Sequence[object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join((line if isinstance(line, str) else json.dumps(line)) + "\n" for line in lines), encoding="utf-8")


def code_session(home: Path, name: str, lines: Sequence[object], project: str = PROJECT) -> Path:
    path = home / "projects" / project / f"{name}.jsonl"
    write_lines(path, lines)
    return path


def simple_session(home: Path, name: str, day: str, clock: str = "15:00:00", project: str = PROJECT) -> None:
    code_session(home, name, [typed(f"Tidy the ledger for {name}", stamp(day, clock)), reply(f"req-{name}", stamp(day, clock))], project)


def cowork_record(app: Path, name: str, created: datetime, transcript: Sequence[object] | None = None, **fields: object) -> None:
    folder = app / "local-agent-mode-sessions" / "account-1" / "org-1"
    record = {
        "sessionId": f"local_{name}",
        "createdAt": int(created.timestamp() * 1000),
        "lastActivityAt": int((created + timedelta(minutes=25)).timestamp() * 1000),
        "title": "Draft the board update",
        "initialMessage": "Write the monthly update for the board",
        "emailAddress": "pat.lee@example.com",
        "model": "claude-opus-5-5",
        **fields,
    }
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"local_{name}.json").write_text(json.dumps(record), encoding="utf-8")
    if transcript is not None:
        write_lines(folder / f"local_{name}" / "audit.jsonl", transcript)


def cowork_reply(message_id: str, content: list[dict[str, object]] | None = None, parent: str | None = None) -> dict[str, object]:
    message = {"id": message_id, "model": "claude-opus-5-5", "content": content or [{"type": "text", "text": "Done."}]}
    return {"type": "assistant", "parent_tool_use_id": parent, "message": message}


def digest(folder: Path) -> list[SessionRow]:
    return read_digest(folder / "sessions.json")


def read_sessions(tmp_path: Path, with_app: bool = True) -> tuple[str, list[SessionRow]]:
    summary = write_sessions(tmp_path / "run", tmp_path / "home", tmp_path / "app" if with_app else None, CENTRAL)
    return summary, digest(tmp_path / "run")


def test_a_request_is_counted_once_however_many_lines_share_its_id(tmp_path: Path) -> None:
    home = tmp_path / "home"
    code_session(
        home,
        "one",
        [
            typed("Fix the invoice export", stamp("2026-11-03")),
            reply("req-1", stamp("2026-11-03", "15:00:05")),
            reply("req-1", stamp("2026-11-03", "15:00:06"), [tool_use("Bash", "use-1")]),
            reply("req-1", stamp("2026-11-03", "15:00:07"), [tool_use("Edit", "use-2")]),
            reply("req-2", stamp("2026-11-03", "15:10:00"), tokens=(1, 2, 3, 4)),
        ],
    )

    _, rows = read_sessions(tmp_path)
    counts = read_counts(tmp_path / "run" / COUNTS_FILE_NAME)

    assert [row.requests for row in rows] == [2]
    assert rows[0].tools == {"Bash": 1, "Edit": 1}
    assert counts is not None
    assert (counts.requests, counts.tokens, counts.requests_by_family) == (2, 110, {"Opus": 2})


def test_subagent_traffic_adds_requests_to_the_totals_and_never_a_session(tmp_path: Path) -> None:
    home = tmp_path / "home"
    code_session(
        home,
        "main",
        [
            typed("Check the three reports", stamp("2026-11-03")),
            reply("req-1", stamp("2026-11-03"), [tool_use("Agent", "use-1"), tool_use("Task", "use-2")]),
            reply("req-side", stamp("2026-11-03"), [tool_use("Bash", "use-3")], isSidechain=True),
        ],
    )
    subagent = [
        typed("Check report one", stamp("2026-11-03"), isSidechain=True, sessionId="main"),
        reply("req-sub-1", stamp("2026-11-03"), [tool_use("Read", "use-4")], model="claude-haiku-5-5", isSidechain=True),
        reply("req-sub-2", stamp("2026-11-03"), isSidechain=True),
        reply("req-1", stamp("2026-11-03"), isSidechain=True),
    ]
    write_lines(home / "projects" / PROJECT / "main" / "subagents" / "agent-a1.jsonl", subagent)
    write_lines(
        home / "projects" / PROJECT / "main" / "subagents" / "workflows" / "w1" / "agent-a2.jsonl",
        [reply("req-sub-3", stamp("2026-11-03"))],
    )

    _, rows = read_sessions(tmp_path)
    counts = read_counts(tmp_path / "run" / COUNTS_FILE_NAME)

    assert len(rows) == 1
    assert (rows[0].requests, rows[0].subagents, rows[0].tools) == (1, 2, {"Agent": 1, "Task": 1})
    assert counts is not None
    assert (counts.requests, counts.requests_by_family) == (5, {"Opus": 4, "Haiku": 1})


def test_the_title_and_the_first_typed_request_are_taken_and_nothing_the_app_put_in(tmp_path: Path) -> None:
    home = tmp_path / "home"
    tool_result = [{"type": "tool_result", "tool_use_id": "use-0", "content": "rows: 12"}]
    code_session(
        home,
        "one",
        [
            {"type": "ai-title", "aiTitle": "Reconcile the bank feed", "sessionId": "one"},
            typed("<local-command-caveat>Caveat: the messages below came from a command</local-command-caveat>", stamp("2026-11-03")),
            typed("<command-name>/clear</command-name>", stamp("2026-11-03")),
            typed("Injected background for the model", stamp("2026-11-03"), isMeta=True),
            typed(tool_result, stamp("2026-11-03"), toolUseResult={"stdout": "rows: 12"}),
            typed("A task finished", stamp("2026-11-03"), origin={"kind": "task-notification"}),
            typed("A hook said this", stamp("2026-11-03"), promptSource="system"),
            typed(
                [{"type": "text", "text": "Match the October bank lines"}],
                stamp("2026-11-03"),
                promptSource="typed",
                origin={"kind": "human"},
            ),
            reply("req-1", stamp("2026-11-03")),
            typed("And then November", stamp("2026-11-03")),
        ],
    )
    code_session(
        home,
        "two",
        [
            {"type": "ai-title", "aiTitle": "A made title", "sessionId": "two"},
            {"type": "custom-title", "customTitle": "Pat's own title", "sessionId": "two"},
            typed("Second session", stamp("2026-11-04")),
        ],
    )

    _, rows = read_sessions(tmp_path)

    assert [(row.title, row.first_request) for row in rows] == [
        ("Reconcile the bank feed", "Match the October bank lines"),
        ("Pat's own title", "Second session"),
    ]


def test_control_characters_are_stripped_and_whitespace_collapsed(tmp_path: Path) -> None:
    home = tmp_path / "home"
    code_session(
        home,
        "one",
        [
            {"type": "ai-title", "aiTitle": "Month\x1b[31m end​\tclose"},
            typed("First line\r\n\r\n   second\x00 line\x07", stamp("2026-11-03")),
        ],
    )

    _, rows = read_sessions(tmp_path)

    assert (rows[0].title, rows[0].first_request) == ("Month [31m end close", "First line second line")


def test_only_built_in_tools_are_named_and_a_connector_is_named_nowhere(tmp_path: Path) -> None:
    home, app = tmp_path / "home", tmp_path / "app"
    uses = [
        tool_use("Bash", "use-1"),
        tool_use("Skill", "use-2"),
        tool_use("mcp__ledgerbox__list_invoices", "use-3"),
        tool_use("mcp__ledgerbox__get_invoice", "use-4"),
        tool_use("mcp__mailroom__search", "use-5"),
        tool_use("SomePluginTool", "use-6"),
    ]
    code_session(home, "one", [typed("Pull the invoices", stamp("2026-11-03")), reply("req-1", stamp("2026-11-03"), uses)])
    cowork_uses = [tool_use("mcp__calendarly__list_events", "use-7"), tool_use("Skill", "use-8"), tool_use("Read", "use-9")]
    cowork_record(app, "a", datetime(2026, 11, 4, 16, tzinfo=timezone.utc), [cowork_reply("msg-1", cowork_uses)])

    _, rows = read_sessions(tmp_path)
    counts = read_counts(tmp_path / "run" / COUNTS_FILE_NAME)
    written = (tmp_path / "run" / "sessions.json").read_text() + (tmp_path / "run" / COUNTS_FILE_NAME).read_text()

    assert [row.tools for row in rows] == [{"Bash": 1, "Skill": 1}, {"Read": 1, "Skill": 1}]
    assert all(tool in BUILT_IN_TOOLS for row in rows for tool in row.tools)
    assert counts is not None
    assert (counts.connectors, counts.skills_run, counts.projects) == (3, 2, 1)
    for name in ("mcp__", "ledgerbox", "mailroom", "calendarly", "SomePluginTool", PROJECT, "example.com"):
        assert name not in written


def test_a_malformed_line_or_an_unreadable_file_is_skipped_and_counted(tmp_path: Path) -> None:
    home, app = tmp_path / "home", tmp_path / "app"
    code_session(
        home,
        "one",
        [
            typed("Fix the export", stamp("2026-11-03")),
            "{not json",
            "[1, 2]",
            "",
            reply("req-1", stamp("2026-11-03")),
            '{"type": "assistant"',
        ],
    )
    (home / "projects" / PROJECT / "broken.jsonl").mkdir()
    (app / "local-agent-mode-sessions" / "account-1" / "org-1").mkdir(parents=True)
    (app / "local-agent-mode-sessions" / "account-1" / "org-1" / "local_bad.json").write_text("{nope", encoding="utf-8")

    summary, rows = read_sessions(tmp_path)

    assert [row.requests for row in rows] == [1]
    assert "Skipped 3 lines and 2 files that could not be read." in summary


def test_a_log_with_no_dated_message_is_not_a_session(tmp_path: Path) -> None:
    code_session(tmp_path / "home", "empty", [{"type": "mode", "mode": "normal"}, {"type": "last-prompt", "lastPrompt": "x"}])

    summary, rows = read_sessions(tmp_path)

    assert rows == []
    assert "No sessions were found on this computer" in summary


def test_days_and_hours_are_in_the_persons_own_time(tmp_path: Path) -> None:
    home, app = tmp_path / "home", tmp_path / "app"
    code_session(home, "late", [typed("Late one", stamp("2026-11-04", "03:30:00")), reply("req-1", stamp("2026-11-04", "04:15:30"))])
    cowork_record(app, "a", datetime(2026, 11, 5, 1, 0, tzinfo=timezone.utc))

    _, rows = read_sessions(tmp_path)

    assert [(row.day, row.hour, row.minutes) for row in rows] == [(date(2026, 11, 3), 21, 45), (date(2026, 11, 4), 19, 25)]


def test_sessions_are_numbered_in_date_order_across_both_places(tmp_path: Path) -> None:
    home, app = tmp_path / "home", tmp_path / "app"
    simple_session(home, "zeta", "2026-11-01")
    simple_session(home, "alpha", "2026-11-05")
    cowork_record(app, "a", datetime(2026, 11, 3, 16, tzinfo=timezone.utc))

    _, rows = read_sessions(tmp_path)

    assert [(row.id, row.source, row.day.day) for row in rows] == [
        ("s0001", "Claude Code", 1),
        ("s0002", "Cowork on this computer", 3),
        ("s0003", "Claude Code", 5),
    ]


def test_plan_mode_is_true_false_or_unknown_as_the_log_shows(tmp_path: Path) -> None:
    home = tmp_path / "home"
    day = "2026-11-0"
    code_session(home, "a", [{"type": "permission-mode", "permissionMode": "plan"}, typed("Plan the migration", stamp(day + "1"))])
    code_session(home, "b", [{"type": "permission-mode", "permissionMode": "auto"}, typed("Just do it", stamp(day + "2"))])
    code_session(home, "c", [typed("An old log", stamp(day + "3"))])
    code_session(home, "d", [typed("Think first", stamp(day + "4")), reply("req-d", stamp(day + "4"), [tool_use("ExitPlanMode", "use-d")])])
    code_session(home, "e", [typed("Planned by the turn", stamp(day + "5"), permissionMode="plan")])

    _, rows = read_sessions(tmp_path)

    assert [row.plan_mode for row in rows] == [True, False, None, True, True]


def test_a_cowork_record_gives_its_title_first_request_schedule_and_main_thread_counts(tmp_path: Path) -> None:
    app = tmp_path / "app"
    transcript: list[object] = [
        {"type": "system", "subtype": "init"},
        cowork_reply("msg-1", [tool_use("Agent", "use-1")]),
        cowork_reply("msg-1", [tool_use("WebSearch", "use-2")]),
        cowork_reply("msg-2"),
        cowork_reply("msg-sub", [tool_use("Grep", "use-3")], parent="use-1"),
    ]
    cowork_record(app, "a", datetime(2026, 11, 3, 16, tzinfo=timezone.utc), transcript, sessionType="scheduled")
    wrapped = '<scheduled-task name="weekly-close" file="/tmp/x">\nRun the weekly close checklist\n</scheduled-task>'
    cowork_record(app, "b", datetime(2026, 11, 4, 16, tzinfo=timezone.utc), initialMessage=wrapped)

    _, rows = read_sessions(tmp_path)
    counts = read_counts(tmp_path / "run" / COUNTS_FILE_NAME)

    assert rows[1].first_request == "Run the weekly close checklist"

    assert (rows[0].title, rows[0].first_request) == ("Draft the board update", "Write the monthly update for the board")
    assert (rows[0].requests, rows[0].subagents, rows[0].scheduled, rows[0].tools) == (2, 1, True, {"Agent": 1, "WebSearch": 1})
    assert (rows[1].requests, rows[1].scheduled, rows[1].plan_mode) == (None, False, None)
    assert counts is not None
    assert (counts.requests, counts.tokens, counts.sources) == (0, 0, ("Cowork on this computer",))


def test_at_most_300_sessions_are_marked_for_tagging_spread_evenly_in_date_order(tmp_path: Path) -> None:
    home = tmp_path / "home"
    start = date(2026, 1, 1)
    for number in range(2 * MOST_TAGGED_SESSIONS + 50):
        simple_session(home, f"n{number:04d}", (start + timedelta(days=number // 3)).isoformat(), f"{10 + number % 3}:00:00")
    code_session(home, "silent", [reply("req-silent", stamp("2026-01-02", "23:00:00"))])

    summary, rows = read_sessions(tmp_path)
    marked = [index for index, row in enumerate(rows) if row.to_tag]
    gaps = {later - earlier for earlier, later in zip(marked, marked[1:], strict=False)}

    assert len(rows) == 2 * MOST_TAGGED_SESSIONS + 51
    assert len(marked) == MOST_TAGGED_SESSIONS
    assert marked[0] == 0 and marked[-1] >= len(rows) - 4
    assert gaps <= {2, 3, 4}
    assert "300 sessions marked for your Claude to tag." in summary


def test_every_session_is_marked_when_there_are_few_except_one_with_no_text(tmp_path: Path) -> None:
    home = tmp_path / "home"
    simple_session(home, "one", "2026-11-03")
    code_session(home, "silent", [reply("req-silent", stamp("2026-11-04"))])

    _, rows = read_sessions(tmp_path)

    assert [(row.first_request != "", row.to_tag) for row in rows] == [(True, True), (False, False)]


def history_line(day: str, clock: str, session: str | None = None, project: str = "/Users/pat/acme") -> dict[str, object]:
    when = datetime.fromisoformat(f"{day}T{clock}+00:00")
    line: dict[str, object] = {"display": "a typed prompt", "timestamp": int(when.timestamp() * 1000), "project": project}
    return {**line, "sessionId": session} if session else line


def test_days_no_log_starts_on_come_from_the_running_files_and_each_from_one_only(tmp_path: Path) -> None:
    home = tmp_path / "home"
    simple_session(home, "kept-early", "2026-10-20")
    simple_session(home, "kept", "2026-11-03")
    history: list[object] = [
        # Before the first log: two sessions on one day, one of them back the day after.
        history_line("2026-10-01", "15:00:00", "old-1"),
        history_line("2026-10-01", "16:30:00", "old-1"),
        history_line("2026-10-01", "20:00:00", "old-2"),
        history_line("2026-10-02", "15:00:00", "old-2"),
        # From before session ids were kept: one session per project per day.
        history_line("2026-09-15", "14:00:00"),
        history_line("2026-09-15", "18:00:00"),
        # Between two logs, on a day no log starts on: a session whose log is gone, and one whose log is kept.
        history_line("2026-10-28", "02:00:00", "gone"),
        history_line("2026-10-28", "15:00:00", "kept-early"),
        history_line("2026-10-29", "15:00:00"),
        # On a day a log starts on, the logs are what count.
        history_line("2026-11-03", "15:00:00", "kept"),
        history_line("2026-11-03", "16:00:00", "gone-too"),
        "not json",
    ]
    write_lines(home / "history.jsonl", history)
    stats = {
        "dailyActivity": [
            {"date": "2026-08-10", "messageCount": 40, "sessionCount": 4, "toolCallCount": 9},
            {"date": "2026-10-01", "messageCount": 90, "sessionCount": 7, "toolCallCount": 9},
            {"date": "2026-10-25", "messageCount": 90, "sessionCount": 5, "toolCallCount": 9},
            {"date": "2026-11-03", "messageCount": 90, "sessionCount": 5, "toolCallCount": 9},
            {"date": "nonsense", "sessionCount": 5},
        ],
        "hourCounts": {"9": 400},
    }
    (home / "stats-cache.json").write_text(json.dumps(stats), encoding="utf-8")

    summary, rows = read_sessions(tmp_path)
    counts = read_counts(tmp_path / "run" / COUNTS_FILE_NAME)

    assert len(rows) == 2
    assert counts is not None
    assert counts.history_sessions_by_day == {
        date(2026, 8, 10): 4,
        date(2026, 9, 15): 1,
        date(2026, 10, 1): 2,
        date(2026, 10, 2): 1,
        # Six hours behind UTC, 02:00 on the 28th is the evening of the 27th.
        date(2026, 10, 27): 1,
    }
    assert counts.history_sessions_by_hour == {8: 1, 9: 1, 14: 1, 20: 1}
    assert counts.requests == 2
    assert "5 days whose session logs are gone" in summary


def test_no_cowork_folder_is_fine_and_said_plainly(tmp_path: Path) -> None:
    simple_session(tmp_path / "home", "one", "2026-11-03")

    summary, rows = read_sessions(tmp_path)
    unlooked, _ = read_sessions(tmp_path, with_app=False)

    assert len(rows) == 1
    assert "No Cowork records were found on this computer." in summary
    assert "Cowork records were not looked for" in unlooked


def test_nothing_anywhere_still_writes_an_empty_digest_and_says_so(tmp_path: Path) -> None:
    summary = run_sessions(tmp_path / "run", tmp_path / "no-home", tmp_path / "no-app")

    assert digest(tmp_path / "run") == []
    assert read_counts(tmp_path / "run" / COUNTS_FILE_NAME) is not None
    assert "No sessions were found on this computer" in summary
    assert "stays on this computer" in summary


def test_the_summary_says_what_was_found_where_it_went_and_that_it_stays_here(tmp_path: Path) -> None:
    home, app = tmp_path / "home", tmp_path / "app"
    simple_session(home, "one", "2026-11-03")
    simple_session(home, "two", "2026-11-20")
    cowork_record(app, "a", datetime(2026, 11, 10, 16, tzinfo=timezone.utc))

    summary, _ = read_sessions(tmp_path)

    assert "Found 3 sessions: 2 from Claude Code and 1 from Cowork on this computer, from 2026-11-03 to 2026-11-20." in summary
    assert "3 sessions marked for your Claude to tag." in summary
    assert str(tmp_path / "run" / "sessions.json") in summary
    assert "holds text from your sessions" in summary and "stays on this computer" in summary


def test_the_counts_file_is_refused_when_it_is_not_one_and_absent_is_none(tmp_path: Path) -> None:
    path = tmp_path / COUNTS_FILE_NAME
    assert read_counts(path) is None

    for text in ("{nope", json.dumps({"format": 1, "kind": "wrapped-tags"}), json.dumps({"format": 1, "kind": "wrapped-session-counts"})):
        path.write_text(text, encoding="utf-8")
        with pytest.raises(InputError, match="Run `wrapped sessions` again"):
            read_counts(path)


def test_a_scheduled_run_is_listed_and_never_marked_for_tagging(tmp_path: Path) -> None:
    app = tmp_path / "app"
    cowork_record(app, "a", datetime(2026, 11, 3, 16, tzinfo=timezone.utc), sessionType="scheduled")
    cowork_record(app, "b", datetime(2026, 11, 4, 16, tzinfo=timezone.utc))

    _, rows = read_sessions(tmp_path)

    assert [(row.scheduled, row.to_tag) for row in rows] == [(True, False), (False, True)]


def test_only_the_latest_years_sessions_and_history_days_are_taken(tmp_path: Path) -> None:
    home = tmp_path / "home"
    simple_session(home, "old", "2025-12-20")
    simple_session(home, "new", "2026-02-05")
    write_lines(
        home / "history.jsonl", [history_line("2025-11-02", "15:00:00", "gone-last-year"), history_line("2026-02-08", "15:00:00", "gone")]
    )

    _, rows = read_sessions(tmp_path)
    counts = read_counts(tmp_path / "run" / COUNTS_FILE_NAME)

    assert [row.day for row in rows] == [date(2026, 2, 5)]
    assert counts is not None
    assert list(counts.history_sessions_by_day) == [date(2026, 2, 8)]


def test_requests_made_in_an_earlier_year_are_left_out_with_their_sessions(tmp_path: Path) -> None:
    home = tmp_path / "home"
    code_session(home, "old", [typed("Close the books", stamp("2025-12-20")), reply("req-old", stamp("2025-12-20", "15:01:00"))])
    code_session(home, "new", [typed("Open the year", stamp("2026-02-05")), reply("req-new", stamp("2026-02-05", "15:01:00"))])

    read_sessions(tmp_path)
    counts = read_counts(tmp_path / "run" / COUNTS_FILE_NAME)

    assert counts is not None
    assert counts.requests == 1


def test_a_log_line_dated_at_the_edge_of_the_calendar_is_not_a_time(tmp_path: Path) -> None:
    home = tmp_path / "home"
    code_session(home, "odd", [typed("Hello", "0001-01-01T00:00:00Z"), typed("Hello again", stamp("2026-11-03"))])

    _, rows = read_sessions(tmp_path)

    assert [row.day for row in rows] == [date(2026, 11, 3)]


def test_a_list_made_in_early_january_covers_the_year_that_just_ended(tmp_path: Path) -> None:
    home = tmp_path / "home"
    simple_session(home, "december", "2026-12-18")
    simple_session(home, "january", "2027-01-02")

    _, rows = read_sessions(tmp_path)

    assert [row.day for row in rows] == [date(2026, 12, 18)]


def test_a_year_that_is_asked_for_is_the_year_listed(tmp_path: Path) -> None:
    home = tmp_path / "home"
    simple_session(home, "last-year", "2025-06-10")
    simple_session(home, "this-year", "2026-06-10")

    write_sessions(tmp_path / "run", home, None, CENTRAL, year=2025)

    assert [row.day for row in digest(tmp_path / "run")] == [date(2025, 6, 10)]
