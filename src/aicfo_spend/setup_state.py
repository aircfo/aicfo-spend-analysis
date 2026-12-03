"""Which setup stages a workspace has finished, worked out from what's in the folder.

Setup runs in stages, each ending in a dashboard, and only the first is needed. Nobody ticks
a stage off: it's done when the folder holds what the stage puts there, so the checklist on
the dashboard can't drift from the numbers beside it. The one stage that leaves nothing of
its own in the folder is the daily refresh, a task kept by Claude's scheduler, so the skill
records it here when it creates or confirms that task. Every word here is fixed, and none
of it comes from a file's contents, so the checklist is safe on a shared page in either view.
"""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from aicfo_spend.bills import read_bills
from aicfo_spend.errors import InputError
from aicfo_spend.raw_store import CLAUDE_SPEND_EXPORT, RAMP_API_KEYS, RAMP_PEOPLE, saved_files
from aicfo_spend.settings import SETTINGS_FILE_NAME, Settings
from aicfo_spend.sources.people import read_people_file

RAMP = "ramp"
USAGE_EXPORT = "usage_export"
SEAT_PRICES = "seat_prices"
ROSTER = "roster"
BILLS = "bills"
SCHEDULE = "schedule"

# In the order setup offers them: (id, label, what this adds). Only the first is required.
STAGES: tuple[tuple[str, str, str], ...] = (
    (RAMP, "Ramp", "API spend by key, person and team, with this month's pace."),
    (USAGE_EXPORT, "Claude usage export", "Each person's extra usage, and who uses Claude and how much."),
    (SEAT_PRICES, "Seat prices", "What seats cost each month, so the totals cover the whole AI bill."),
    (ROSTER, "Teams and seats", "Who holds which seat, so seat costs land on the right team and unused seats show up."),
    (BILLS, "Bills", "A check of these numbers against what Anthropic and OpenAI charged."),
    (SCHEDULE, "Daily refresh", "Fresh numbers every day without asking, and alerts the day spend spikes."),
)
LABELS = {stage_id: label for stage_id, label, _ in STAGES}
# The stages a folder shows by what it holds; the daily refresh is recorded instead.
FOLDER_STAGES = (RAMP, USAGE_EXPORT, SEAT_PRICES, ROSTER)

# The daily refresh is a task in Claude's scheduler, which the engine can't see. The skill says
# where it runs, and it's kept in the skill's own roster.json, which is already packed with the
# folder, so a cloud run reads it too.
ROSTER_FILE_NAME = "roster.json"
SCHEDULE_KEY = "daily_refresh"
ON_THIS_COMPUTER = "computer"
IN_THE_CLOUD = "cloud"
NOT_SCHEDULED = "none"
SCHEDULE_PLACES = (ON_THIS_COMPUTER, IN_THE_CLOUD)


@dataclass(frozen=True)
class Stage:
    id: str
    label: str
    done: bool
    adds: str


def setup_stages(workspace: Path, settings: Settings, today: date) -> list[Stage]:
    """Every stage in order, each done or not as the folder stands on `today`."""
    done = done_stages(workspace, settings, today)
    return [Stage(stage_id, label, stage_id in done, adds) for stage_id, label, adds in STAGES]


def done_stages(workspace: Path, settings: Settings, today: date) -> set[str]:
    """`today` is unused now that no stage depends on the day; it stays so callers needn't change."""
    done = set(folder_stages_done(workspace, settings))
    if read_bills(workspace, settings):
        done.add(BILLS)
    if scheduled_where(workspace) is not None:
        done.add(SCHEDULE)
    return done


def folder_stages_done(workspace: Path, settings: Settings) -> list[str]:
    """The done stages that the folder's own contents show, in order."""
    priced = {(vendor, seat_type) for vendor, plans in settings.seats.items() for seat_type in plans}
    checks = {
        RAMP: bool(saved_files(workspace, RAMP_API_KEYS)) and bool(saved_files(workspace, RAMP_PEOPLE)),
        USAGE_EXPORT: bool(saved_files(workspace, CLAUDE_SPEND_EXPORT)),
        SEAT_PRICES: bool(priced),
        # A seat settings don't price costs nothing in any report, so it isn't a roster yet.
        ROSTER: any((row.vendor, row.seat_type) in priced for row in read_people_file(workspace)),
    }
    return [stage_id for stage_id in FOLDER_STAGES if checks[stage_id]]


def setup_problems(workspace: Path, settings: Settings) -> list[str]:
    """What stands in a stage's way, in fixed words. A roster seat with no price stops every
    report, so the checklist says so rather than ticking the roster as done."""
    priced = {(vendor, seat_type) for vendor, plans in settings.seats.items() for seat_type in plans}
    held = {(row.vendor, row.seat_type) for row in read_people_file(workspace) if row.vendor}
    unpriced = len(held - priced)
    if not unpriced:
        return []
    kinds = "1 seat type on the roster has" if unpriced == 1 else f"{unpriced} seat types on the roster have"
    return [
        f"{kinds} no price in {SETTINGS_FILE_NAME}, so reports and the dashboard stop until that's fixed. "
        "Add the price in settings, or change the seat on the roster; `report` names each one."
    ]


def scheduled_where(workspace: Path) -> str | None:
    """Where the recorded daily refresh runs, or None when none is recorded. A roster.json that
    can't be read records nothing: the checklist then says the stage isn't done, which is safe."""
    try:
        document: object = json.loads((workspace / ROSTER_FILE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    record = document.get(SCHEDULE_KEY) if isinstance(document, dict) else None
    where = record.get("runs") if isinstance(record, dict) else None
    return where if isinstance(where, str) and where in SCHEDULE_PLACES else None


def describe_schedule(workspace: Path) -> str:
    """The record in fixed words, for a run to check before it refreshes: two schedulers must never refresh one page."""
    where = scheduled_where(workspace)
    if where is None:
        return "Daily refresh: none recorded."
    return f"Daily refresh: recorded as running {'on a computer' if where == ON_THIS_COMPUTER else 'in the cloud'} ({where})."


def record_schedule(workspace: Path, where: str, today: date) -> str:
    """Record where the daily refresh runs, or that none does, keeping everything else roster.json holds."""
    if where not in (*SCHEDULE_PLACES, NOT_SCHEDULED):
        raise InputError(f"say where the daily refresh runs: {ON_THIS_COMPUTER}, {IN_THE_CLOUD} or {NOT_SCHEDULED}, not {where!r}")
    document = read_roster_record(workspace)
    if where == NOT_SCHEDULED:
        document.pop(SCHEDULE_KEY, None)
    else:
        document[SCHEDULE_KEY] = {"runs": where, "recorded_on": today.isoformat()}
    write_roster_record(workspace, document)
    if where == NOT_SCHEDULED:
        return "Recorded: no daily refresh is scheduled. Setup and the dashboard show that stage as not done."
    place = "on this computer" if where == ON_THIS_COMPUTER else "in the cloud"
    return f"Recorded: a daily refresh runs {place}. Setup and the dashboard show that stage as done."


def read_roster_record(workspace: Path) -> dict[str, object]:
    """Everything roster.json holds, to change one part of and write back. Empty when there is no file yet."""
    path = workspace / ROSTER_FILE_NAME
    if not path.exists():
        return {}
    try:
        document: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        document = None
    if not isinstance(document, dict):
        raise InputError(f"{path} can't be read as the skill wrote it, so nothing was recorded. Fix or remove it, then run this again.")
    return document


def write_roster_record(workspace: Path, document: dict[str, object]) -> None:
    # Written beside the final name, then renamed, so a crash can't leave half a file.
    path = workspace / ROSTER_FILE_NAME
    partial = path.with_suffix(".json.partial")
    partial.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    os.replace(partial, path)


def describe_setup(stages: Sequence[Stage], problems: Sequence[str] = ()) -> str:
    lines = ["Setup, by stage:"]
    lines += [f"  [{'done' if stage.done else '    '}] {stage.label}: {stage.adds}" for stage in stages]
    lines += [f"To fix: {problem}" for problem in problems]
    waiting = [stage for stage in stages if not stage.done]
    if not waiting:
        lines.append("Every stage is done.")
    elif waiting[0].id == RAMP:
        lines.append("Next: save Ramp's API spend and people list. Nothing shows until that's done.")
    else:
        lines.append(f"Next: {waiting[0].label}. Each stage after Ramp is optional, and the dashboard works without it.")
    return "\n".join(lines)
