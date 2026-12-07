"""Reading a person's own sessions on their own computer into the digest their Claude tags.

Two places are read, and nothing is sent anywhere:

- Claude Code's session logs, `<claude home>/projects/<project>/<session id>.jsonl`. One file
  directly inside a project folder is one session. The files in the folder beside it
  (`<session id>/subagents/...`) are that session's subagents and are never sessions.
- The desktop app's Cowork records, `<app folder>/local-agent-mode-sessions/*/*/local_<id>.json`,
  one per task, each with an `audit.jsonl` transcript in the folder beside it. Anthropic
  doesn't document this folder, so finding none is said plainly and is never an error.

What is counted, and where:

- A request is one distinct request id among the model's replies (in a Cowork transcript,
  one distinct message id). Several log lines share a request, so tokens are taken once per id.
- A session's own row (`requests`, `tools`, `subagents`, `minutes`) counts its main thread
  only: what the person and Claude did together. Otherwise one subagent launch would make
  any session look like a marathon.
- The Claude Code totals in `session-counts.json` count every request, subagents' included,
  each id once across all files, because that is what an export counts.

The digest (`sessions.json`) is the one file that holds text from sessions: each title and the
start of each first typed request. Connector, skill and project names go in no file at all:
they are counted in memory and only the three counts are written, to `session-counts.json`,
which holds numbers and nothing else.

Days the logs no longer hold. Claude Code deletes old session logs but keeps
`history.jsonl` (the time of every typed prompt, and since 2026 the session it was typed in)
and `stats-cache.json` (sessions per day). They fill in only days on which no session log
starts, and each such day is taken from one of the two so nothing is counted twice:

- From `history.jsonl`: each session there that has no log file counts once, on the day and
  at the hour of its first prompt. A session that has a log file is never counted from
  here. A prompt from before session ids were kept counts only before the first session
  log, one session per project per day. A day with prompts only from a session that began
  on an earlier day counts as one session, so it is still an active day.
- From `stats-cache.json`, only for days before the first session log that `history.jsonl`
  gave nothing for: its session count, with no hours, since it keeps hours as one all-time
  total.

These days add to active days, streaks and hours, and never to sessions, requests or tokens.

Days and hours are the person's own: every time is converted to the computer's time zone.
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timezone, tzinfo
from pathlib import Path

from aicfo_spend.errors import InputError
from aicfo_spend.wrapped.card import FAMILY_NAMES, SOURCE_CLAUDE_CODE, SOURCE_COWORK_LOCAL, card_year, model_family
from aicfo_spend.wrapped.shapes import DIGEST_FILE_NAME, DIGEST_SOURCES, MOST_TAGGED_SESSIONS, SHAPES_FORMAT, SessionRow, write_digest

COUNTS_FILE_NAME = "session-counts.json"
KIND_COUNTS = "wrapped-session-counts"

# The only tool names a digest may hold. Anything else a log names (a connector's tool, a
# tool some plugin added) is counted nowhere by name.
BUILT_IN_TOOLS = frozenset(
    {
        "Agent",
        "Artifact",
        "AskUserQuestion",
        "Bash",
        "BashOutput",
        "CronCreate",
        "Edit",
        "EnterPlanMode",
        "ExitPlanMode",
        "Glob",
        "Grep",
        "KillShell",
        "LS",
        "Monitor",
        "MultiEdit",
        "NotebookEdit",
        "NotebookRead",
        "Read",
        "ScheduleWakeup",
        "SendMessage",
        "Skill",
        "Task",
        "TaskCreate",
        "TaskGet",
        "TaskList",
        "TaskOutput",
        "TaskStop",
        "TaskUpdate",
        "TodoWrite",
        "ToolSearch",
        "WebFetch",
        "WebSearch",
        "Workflow",
        "Write",
    }
)
SUBAGENT_TOOLS = ("Agent", "Task")
PLAN_TOOLS = ("EnterPlanMode", "ExitPlanMode")
SKILL_TOOL = "Skill"
CONNECTOR_PREFIX = "mcp__"
# A reply the app wrote itself, such as an error notice: no model was called.
NO_MODEL = "<synthetic>"
TOKEN_FIELDS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
# A message that opens with a tag like <task-notification> was put there by the app, not typed.
INJECTED_TEXT = re.compile(r"<[A-Za-z][\w-]*[\s>]")
# The desktop app wraps some first requests in markup, such as <scheduled-task name="...">; the words inside are the request.
MARKUP_TAG = re.compile(r"</?[A-Za-z][^<>]{0,300}>")
# Far more than the digest keeps; cut first so a huge pasted message costs nothing to clean.
MOST_CHARACTERS_CLEANED = 4000
SCHEDULED = "scheduled"


@dataclass(frozen=True)
class SessionCounts:
    """The numbers a personal card needs that the digest can't hold. Numbers only: no name of anything."""

    sources: tuple[str, ...] = ()
    # The first and last day a session in the digest started.
    start: date | None = None
    end: date | None = None
    # Claude Code only, subagents included, each request id once.
    requests: int = 0
    tokens: int = 0
    requests_by_family: Mapping[str, int] = field(default_factory=dict)
    # Days no session log starts on, from Claude Code's running history.
    history_sessions_by_day: Mapping[date, int] = field(default_factory=dict)
    history_sessions_by_hour: Mapping[int, int] = field(default_factory=dict)
    connectors: int = 0
    skills_run: int = 0
    projects: int = 0


def write_counts(counts: SessionCounts, path: Path) -> None:
    document = {
        "format": SHAPES_FORMAT,
        "kind": KIND_COUNTS,
        "sources": list(counts.sources),
        "start": counts.start.isoformat() if counts.start else None,
        "end": counts.end.isoformat() if counts.end else None,
        "claude_code": {"requests": counts.requests, "tokens": counts.tokens, "requests_by_family": dict(counts.requests_by_family)},
        "history_sessions_by_day": {day.isoformat(): sessions for day, sessions in sorted(counts.history_sessions_by_day.items())},
        "history_sessions_by_hour": {str(hour): sessions for hour, sessions in sorted(counts.history_sessions_by_hour.items())},
        "connectors": counts.connectors,
        "skills_run": counts.skills_run,
        "projects": counts.projects,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def _whole(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _day(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def read_counts(path: Path) -> SessionCounts | None:
    """The counts `wrapped sessions` wrote beside the digest, or None when there is no such file."""
    if not path.is_file():
        return None
    unreadable = InputError(f"{path.name} isn't the counts file `wrapped sessions` writes. Run `wrapped sessions` again")
    try:
        document: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        raise unreadable from None
    if not isinstance(document, dict) or document.get("kind") != KIND_COUNTS or document.get("format") != SHAPES_FORMAT:
        raise unreadable
    sources, code = document.get("sources"), document.get("claude_code")
    by_day, by_hour = document.get("history_sessions_by_day"), document.get("history_sessions_by_hour")
    if not isinstance(sources, list) or not isinstance(code, dict) or not isinstance(by_day, dict) or not isinstance(by_hour, dict):
        raise unreadable
    by_family = code.get("requests_by_family")
    numbers = [_whole(code.get("requests")), _whole(code.get("tokens")), *(_whole(document.get(name)) for name in _COUNT_NAMES)]
    if not isinstance(by_family, dict) or any(source not in DIGEST_SOURCES for source in sources):
        raise unreadable
    families: dict[str, int] = {}
    for family, family_requests in by_family.items():
        whole = _whole(family_requests)
        if family not in FAMILY_NAMES or whole is None:
            raise unreadable
        families[family] = whole
    days: dict[date, int] = {}
    for day_text, sessions in by_day.items():
        day, whole = _day(day_text), _whole(sessions)
        if day is None or whole is None:
            raise unreadable
        days[day] = whole
    hours: dict[int, int] = {}
    for hour_text, sessions in by_hour.items():
        whole = _whole(sessions)
        if not isinstance(hour_text, str) or hour_text not in _HOUR_KEYS or whole is None:
            raise unreadable
        hours[int(hour_text)] = whole
    start_text, end_text = document.get("start"), document.get("end")
    start, end = _day(start_text), _day(end_text)
    if (start_text is not None and start is None) or (end_text is not None and end is None):
        raise unreadable
    requests, tokens, connectors, skills_run, projects = numbers
    if requests is None or tokens is None or connectors is None or skills_run is None or projects is None:
        raise unreadable
    return SessionCounts(
        tuple(source for source in DIGEST_SOURCES if source in sources),
        start,
        end,
        requests,
        tokens,
        families,
        days,
        hours,
        connectors,
        skills_run,
        projects,
    )


_HOUR_KEYS = frozenset(str(hour) for hour in range(24))
_COUNT_NAMES = ("connectors", "skills_run", "projects")


@dataclass
class _Tally:
    """What is counted across every file, in memory. The names in the sets are never written anywhere."""

    # Claude Code request id -> (model family, tokens, when it was made).
    requests: dict[str, tuple[str, int, datetime | None]] = field(default_factory=dict)
    tool_uses_seen: set[str] = field(default_factory=set)
    connectors: set[str] = field(default_factory=set)
    projects: set[str] = field(default_factory=set)
    skills_run: int = 0
    skipped_lines: int = 0
    skipped_files: int = 0


@dataclass
class _Thread:
    """One session's main thread: what its own row in the digest counts."""

    requests: set[str] = field(default_factory=set)
    tools: dict[str, int] = field(default_factory=dict)
    subagents: int = 0


@dataclass(frozen=True)
class _Found:
    """One session as read, before it has an id."""

    started: datetime
    source: str
    # Only to keep the order steady when two sessions start in the same instant.
    key: str
    title: str
    first_request: str
    tools: Mapping[str, int]
    requests: int | None
    minutes: int
    plan_mode: bool | None
    subagents: int
    scheduled: bool


def _moment(value: object) -> datetime | None:
    """A time from a log: an ISO string ending in Z, or milliseconds since 1970."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            moment = datetime.fromtimestamp(value / 1000, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
        return moment if 2000 <= moment.year <= 2100 else None
    if isinstance(value, str):
        try:
            # Python 3.10 doesn't read the trailing Z.
            parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        except ValueError:
            return None
        # A year at either end of the calendar can't be moved into another time zone, and no session has one.
        if not 2000 <= parsed.year <= 2100:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


def _clean(text: object) -> str:
    """Text from a session on one line: control and other invisible characters out, whitespace collapsed."""
    if not isinstance(text, str):
        return ""
    visible = "".join(" " if unicodedata.category(character).startswith("C") else character for character in text[:MOST_CHARACTERS_CLEANED])
    return " ".join(visible.split())


def _without_markup(text: object) -> str:
    return _clean(MARKUP_TAG.sub(" ", text[:MOST_CHARACTERS_CLEANED])) if isinstance(text, str) else ""


def _entries(path: Path, tally: _Tally) -> Iterator[dict[str, object]]:
    """Each line of a log that is a JSON object. Any other line, or a file that can't be read, is skipped and counted."""
    try:
        with path.open(encoding="utf-8", errors="replace") as lines:
            for line in lines:
                if not line.strip():
                    continue
                try:
                    entry: object = json.loads(line)
                except (ValueError, RecursionError):
                    tally.skipped_lines += 1
                    continue
                if isinstance(entry, dict):
                    yield entry
                else:
                    tally.skipped_lines += 1
    except OSError:
        tally.skipped_files += 1


def _tokens(usage: object) -> int:
    if not isinstance(usage, dict):
        return 0
    return sum(_whole(usage.get(name)) or 0 for name in TOKEN_FIELDS)


def _count_tool_uses(message: Mapping[str, object], thread: _Thread | None, tally: _Tally) -> None:
    """Count the tools one reply called: built-in ones by name on the main thread, connectors and skills as numbers only."""
    content = message.get("content")
    for item in content if isinstance(content, list) else []:
        if not isinstance(item, dict) or item.get("type") != "tool_use":
            continue
        name, use_id = item.get("name"), item.get("id")
        if not isinstance(name, str):
            continue
        # A reply is logged once per block, and a resumed session can repeat lines.
        if isinstance(use_id, str) and use_id:
            if use_id in tally.tool_uses_seen:
                continue
            tally.tool_uses_seen.add(use_id)
        if name.startswith(CONNECTOR_PREFIX):
            parts = name.split("__")
            tally.connectors.add(parts[1] if len(parts) > 2 else name)
            continue
        if name not in BUILT_IN_TOOLS:
            continue
        if name == SKILL_TOOL:
            tally.skills_run += 1
        if thread is not None:
            thread.tools[name] = thread.tools.get(name, 0) + 1
            if name in SUBAGENT_TOOLS:
                thread.subagents += 1


def _count_code_reply(entry: Mapping[str, object], thread: _Thread | None, tally: _Tally) -> None:
    message = entry.get("message")
    if not isinstance(message, dict):
        return
    model, request_id = message.get("model"), entry.get("requestId")
    if isinstance(request_id, str) and request_id and isinstance(model, str) and model != NO_MODEL:
        tokens = _tokens(message.get("usage"))
        known = tally.requests.get(request_id)
        # Lines that share a request repeat its usage; the largest is the finished count.
        made = known[2] if known and known[2] is not None else _moment(entry.get("timestamp"))
        tally.requests[request_id] = (model_family(model), max(tokens, known[1] if known else 0), made)
        if thread is not None:
            thread.requests.add(request_id)
    _count_tool_uses(message, thread, tally)


def _typed_text(entry: Mapping[str, object]) -> str:
    """The text of a message the person typed, or "" for a tool result or anything the app put in."""
    if entry.get("isMeta") or "toolUseResult" in entry or entry.get("promptSource") == "system":
        return ""
    origin = entry.get("origin")
    if isinstance(origin, dict) and origin.get("kind") != "human":
        return ""
    message = entry.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, list):
        if any(isinstance(item, dict) and item.get("type") == "tool_result" for item in content):
            return ""
        texts = [item.get("text") for item in content if isinstance(item, dict) and item.get("type") == "text"]
        content = " ".join(text for text in texts if isinstance(text, str))
    cleaned = _clean(content)
    return "" if INJECTED_TEXT.match(cleaned) else cleaned


def _minutes(first: datetime, last: datetime) -> int:
    return max(0, int((last - first).total_seconds() // 60))


def _read_code_session(path: Path, tally: _Tally) -> _Found | None:
    """One Claude Code session from its log, or None for a file with no dated message in it."""
    thread = _Thread()
    first: datetime | None = None
    last: datetime | None = None
    given_title = made_title = first_request = ""
    mode_known = planned = False
    for entry in _entries(path, tally):
        kind = entry.get("type")
        if kind == "custom-title":
            given_title = _clean(entry.get("customTitle")) or given_title
        elif kind == "ai-title":
            made_title = _clean(entry.get("aiTitle")) or made_title
        elif kind == "permission-mode":
            mode_known = True
            planned = planned or entry.get("permissionMode") == "plan"
        elif kind == "attachment":
            attachment = entry.get("attachment")
            planned = planned or (isinstance(attachment, dict) and attachment.get("type") in ("plan_mode", "plan_mode_exit"))
        elif kind in ("user", "assistant"):
            if entry.get("isSidechain") is True:
                if kind == "assistant":
                    _count_code_reply(entry, None, tally)
                continue
            moment = _moment(entry.get("timestamp"))
            if moment is not None:
                first = moment if first is None or moment < first else first
                last = moment if last is None or moment > last else last
            if kind == "assistant":
                _count_code_reply(entry, thread, tally)
                continue
            if isinstance(entry.get("permissionMode"), str):
                mode_known = True
                planned = planned or entry.get("permissionMode") == "plan"
            if not first_request:
                first_request = _typed_text(entry)
    if first is None or last is None:
        return None
    planned = planned or any(tool in thread.tools for tool in PLAN_TOOLS)
    return _Found(
        started=first,
        source=SOURCE_CLAUDE_CODE,
        key=path.stem,
        title=given_title or made_title,
        first_request=first_request,
        tools=dict(sorted(thread.tools.items())),
        requests=len(thread.requests),
        minutes=_minutes(first, last),
        plan_mode=True if planned else (False if mode_known else None),
        subagents=thread.subagents,
        scheduled=False,
    )


def _sorted_paths(folder: Path, pattern: str) -> list[Path]:
    try:
        return sorted(folder.glob(pattern))
    except OSError:
        return []


def _read_claude_code(claude_home: Path, tally: _Tally) -> list[_Found]:
    found: list[_Found] = []
    for project in _sorted_paths(claude_home / "projects", "*"):
        if not project.is_dir():
            continue
        for path in _sorted_paths(project, "*.jsonl"):
            session = _read_code_session(path, tally)
            if session is not None:
                found.append(session)
                tally.projects.add(project.name)
        # Subagents' transcripts: their requests are real requests, and they are nobody's session.
        for path in _sorted_paths(project, "*/**/*.jsonl"):
            for entry in _entries(path, tally):
                if entry.get("type") == "assistant":
                    _count_code_reply(entry, None, tally)
    return found


def _read_cowork_transcript(path: Path, tally: _Tally) -> _Thread:
    thread = _Thread()
    for entry in _entries(path, tally):
        message = entry.get("message")
        if entry.get("type") != "assistant" or not isinstance(message, dict):
            continue
        on_main_thread = entry.get("parent_tool_use_id") is None
        message_id, model = message.get("id"), message.get("model")
        if on_main_thread and isinstance(message_id, str) and message_id and model != NO_MODEL:
            thread.requests.add(message_id)
        _count_tool_uses(message, thread if on_main_thread else None, tally)
    return thread


def _read_cowork(claude_app: Path, tally: _Tally) -> list[_Found]:
    found: list[_Found] = []
    for path in _sorted_paths(claude_app / "local-agent-mode-sessions", "*/*/local_*.json"):
        try:
            record: object = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError, RecursionError):
            tally.skipped_files += 1
            continue
        # Only these fields are ever looked at: a record also holds the person's email and more.
        created = _moment(record.get("createdAt")) if isinstance(record, dict) else None
        if not isinstance(record, dict) or created is None:
            tally.skipped_files += 1
            continue
        last_active = _moment(record.get("lastActivityAt")) or created
        transcript = path.with_suffix("") / "audit.jsonl"
        thread = _read_cowork_transcript(transcript, tally) if transcript.is_file() else None
        found.append(
            _Found(
                started=created,
                source=SOURCE_COWORK_LOCAL,
                key=path.stem,
                title=_clean(record.get("title")),
                first_request=_without_markup(record.get("initialMessage")),
                tools=dict(sorted(thread.tools.items())) if thread else {},
                requests=len(thread.requests) if thread else None,
                minutes=_minutes(created, last_active),
                plan_mode=None,
                subagents=thread.subagents if thread else 0,
                scheduled=record.get("sessionType") == SCHEDULED,
            )
        )
    return found


def _days_from_history(
    claude_home: Path, logged: Mapping[str, date], zone: tzinfo | None, tally: _Tally, year: int | None = None
) -> tuple[dict[date, int], dict[int, int]]:
    """Sessions on days no session log starts on, by day and by hour, from Claude Code's two running files.

    `logged` is the day each session that has a log file started. See the module's docstring for the rule.
    With `year`, only that year's days are taken.
    """
    log_days = set(logged.values())
    first_log_day = min(log_days, default=None)
    # A session with no log file -> when its first prompt was typed, and every day it has a prompt on.
    first_prompt: dict[str, datetime] = {}
    prompt_days: dict[str, set[date]] = {}
    # From before ids were kept: (day, project) -> the hour of the first prompt.
    unnamed: dict[tuple[date, str], int] = {}
    history = claude_home / "history.jsonl"
    for entry in _entries(history, tally) if history.is_file() else ():
        moment = _moment(entry.get("timestamp"))
        if moment is None:
            continue
        local = moment.astimezone(zone)
        if year is not None and local.year != year:
            continue
        session, project = entry.get("sessionId"), entry.get("project")
        if isinstance(session, str) and session:
            if session not in logged:
                first_prompt[session] = min(local, first_prompt.get(session, local))
                prompt_days.setdefault(session, set()).add(local.date())
        elif first_log_day is None or local.date() < first_log_day:
            key = (local.date(), project if isinstance(project, str) else "")
            unnamed[key] = min(local.hour, unnamed.get(key, 23))
    by_day: dict[date, int] = {}
    by_hour: dict[int, int] = {}
    starts = [(first.date(), first.hour) for first in first_prompt.values()] + [(day, hour) for (day, _), hour in unnamed.items()]
    for day, hour in starts:
        if day not in log_days:
            by_day[day] = by_day.get(day, 0) + 1
            by_hour[hour] = by_hour.get(hour, 0) + 1
    for days in prompt_days.values():
        for day in days:
            if day not in log_days:
                by_day.setdefault(day, 1)
    try:
        stats: object = json.loads((claude_home / "stats-cache.json").read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError, RecursionError):
        stats = None
    daily = stats.get("dailyActivity") if isinstance(stats, dict) else None
    for row in daily if isinstance(daily, list) else []:
        counted_day = _day(row.get("date")) if isinstance(row, dict) else None
        sessions = _whole(row.get("sessionCount")) if isinstance(row, dict) else None
        in_year = counted_day is not None and (year is None or counted_day.year == year)
        if (
            counted_day is not None
            and in_year
            and sessions
            and counted_day not in by_day
            and (first_log_day is None or counted_day < first_log_day)
        ):
            by_day[counted_day] = sessions
    return by_day, by_hour


def _marked_for_tagging(sessions: list[_Found]) -> set[int]:
    """Which sessions (by position) the person's Claude is asked to tag: all the person started that have any text, or 300 spread evenly."""
    # A scheduled run is the same request again, written once and not typed that day: it shows up in the
    # style, and would crowd what the person did themselves out of the archetype.
    with_text = [index for index, session in enumerate(sessions) if (session.title or session.first_request) and not session.scheduled]
    if len(with_text) <= MOST_TAGGED_SESSIONS:
        return set(with_text)
    return {with_text[pick * len(with_text) // MOST_TAGGED_SESSIONS] for pick in range(MOST_TAGGED_SESSIONS)}


def default_claude_app() -> Path | None:
    """Where the desktop app keeps Cowork records. Only known on a Mac."""
    return Path.home() / "Library" / "Application Support" / "Claude" if sys.platform == "darwin" else None


def _plural(count: int, word: str) -> str:
    return f"{count:,} {word}" if count == 1 else f"{count:,} {word}s"


def write_sessions(folder: Path, claude_home: Path, claude_app: Path | None, zone: tzinfo | None = None, year: int | None = None) -> str:
    """Read both places, write the digest and the counts into `folder`, and return what to tell the person.

    `zone` is the person's time zone; None means the computer's own. `year` is the year to cover; None lets `card_year` choose.
    """
    tally = _Tally()
    sessions = _read_claude_code(claude_home, tally)
    sessions += _read_cowork(claude_app, tally) if claude_app is not None else []
    sessions.sort(key=lambda session: (session.started, session.source, session.key))
    # A card is one calendar year (see `card_year`). A session from any other year is left out.
    this_year = card_year(sessions[-1].started.astimezone(zone).date(), year) if sessions else year
    sessions = [session for session in sessions if session.started.astimezone(zone).year == this_year]
    marked = _marked_for_tagging(sessions)
    rows: list[SessionRow] = []
    for index, session in enumerate(sessions):
        local = session.started.astimezone(zone)
        rows.append(
            SessionRow(
                id=f"s{index + 1:04d}",
                source=session.source,
                day=local.date(),
                hour=local.hour,
                title=session.title,
                first_request=session.first_request,
                tools=session.tools,
                requests=session.requests,
                minutes=session.minutes,
                plan_mode=session.plan_mode,
                subagents=session.subagents,
                scheduled=session.scheduled,
                to_tag=index in marked,
            )
        )
    code_days = [row.day for row in rows if row.source == SOURCE_CLAUDE_CODE]
    cowork_sessions = len(rows) - len(code_days)
    logged = {session.key: row.day for session, row in zip(sessions, rows, strict=True) if row.source == SOURCE_CLAUDE_CODE}
    history_by_day, history_by_hour = _days_from_history(claude_home, logged, zone, tally, this_year)
    by_family: dict[str, int] = {}
    # Requests follow the same one-year rule as the sessions they came from.
    requests = [
        (family, tokens) for family, tokens, made in tally.requests.values() if made is None or made.astimezone(zone).year == this_year
    ]
    for family, _ in requests:
        by_family[family] = by_family.get(family, 0) + 1
    counts = SessionCounts(
        sources=tuple(source for source in DIGEST_SOURCES if any(row.source == source for row in rows)),
        start=min((row.day for row in rows), default=None),
        end=max((row.day for row in rows), default=None),
        requests=len(requests),
        tokens=sum(tokens for _, tokens in requests),
        requests_by_family={family: by_family[family] for family in FAMILY_NAMES if family in by_family},
        history_sessions_by_day=history_by_day,
        history_sessions_by_hour=history_by_hour,
        connectors=len(tally.connectors),
        skills_run=tally.skills_run,
        projects=len(tally.projects),
    )
    digest_path = folder / DIGEST_FILE_NAME
    write_digest(rows, digest_path)
    write_counts(counts, folder / COUNTS_FILE_NAME)

    lines: list[str] = []
    if rows and counts.start is not None and counts.end is not None:
        lines.append(
            f"Found {_plural(len(rows), 'session')}: {len(code_days):,} from {SOURCE_CLAUDE_CODE} and {cowork_sessions:,} from "
            f"{SOURCE_COWORK_LOCAL}, from {counts.start.isoformat()} to {counts.end.isoformat()}."
        )
        lines.append(f"{_plural(len(marked), 'session')} marked for your Claude to tag.")
    else:
        lines.append(
            "No sessions were found on this computer. The list of sessions was written empty; "
            "a card can still be built from claude.ai tags or a file from your plan's Owner."
        )
    if claude_app is None:
        lines.append("Cowork records were not looked for: where the desktop app keeps them is only known on a Mac.")
    elif cowork_sessions == 0:
        lines.append("No Cowork records were found on this computer.")
    if history_by_day:
        lines.append(
            f"{_plural(len(history_by_day), 'day')} whose session logs are gone were added from Claude Code's running history: "
            "they count toward active days, not requests."
        )
    if tally.skipped_lines or tally.skipped_files:
        lines.append(f"Skipped {_plural(tally.skipped_lines, 'line')} and {_plural(tally.skipped_files, 'file')} that could not be read.")
    lines.append(
        f"Wrote {digest_path}. It holds text from your sessions (each title and the start of each first request) and stays on this computer."
    )
    return "\n".join(lines)


def run_sessions(folder: Path, claude_home: Path | None = None, claude_app: Path | None = None, year: int | None = None) -> str:
    """Reads the person's Claude Code logs and desktop Cowork records, writes `<folder>/sessions.json` and returns the summary the CLI prints."""
    return write_sessions(
        folder,
        claude_home if claude_home is not None else Path.home() / ".claude",
        claude_app if claude_app is not None else default_claude_app(),
        year=year,
    )
