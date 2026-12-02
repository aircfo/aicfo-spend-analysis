"""Which setup stages a workspace has finished, worked out from what's in the folder.

Setup runs in stages, each ending in a dashboard, and only the first is needed. Nobody ticks
a stage off: it's done when the folder holds what the stage puts there, so the checklist on
the dashboard can't drift from the numbers beside it. Every word here is fixed, and none of
it comes from a file's contents, so the checklist is safe on a shared page in either view.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from aicfo_spend.bills import read_bills
from aicfo_spend.raw_store import CLAUDE_SPEND_EXPORT, RAMP_API_KEYS, RAMP_PEOPLE, saved_files
from aicfo_spend.settings import Settings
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
# The stages whose inputs next month's forecast is built from. A month's plan records which
# of them were done when it was saved, so finishing one later doesn't read as overspending.
FORECAST_STAGES = (RAMP, USAGE_EXPORT, SEAT_PRICES, ROSTER)

# A refresh that runs by itself leaves a download most days; one run by hand now and then doesn't.
SCHEDULE_WINDOW_DAYS = 7
SCHEDULE_DAYS_NEEDED = 3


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
    done = set(forecast_stages_done(workspace, settings))
    if read_bills(workspace, settings):
        done.add(BILLS)
    if _refreshed_most_days([saved.saved_at for saved in saved_files(workspace, RAMP_API_KEYS)], today):
        done.add(SCHEDULE)
    return done


def forecast_stages_done(workspace: Path, settings: Settings) -> list[str]:
    """The done stages that feed the forecast, in order. None of them depends on the day."""
    checks = {
        RAMP: bool(saved_files(workspace, RAMP_API_KEYS)) and bool(saved_files(workspace, RAMP_PEOPLE)),
        USAGE_EXPORT: bool(saved_files(workspace, CLAUDE_SPEND_EXPORT)),
        SEAT_PRICES: any(plans for plans in settings.seats.values()),
        ROSTER: any(row.vendor for row in read_people_file(workspace)),
    }
    return [stage_id for stage_id in FORECAST_STAGES if checks[stage_id]]


def _refreshed_most_days(saved_at: Sequence[str], today: date) -> bool:
    """Whether Ramp's API spend was saved on at least 3 of the 7 days ending today.

    Nothing in the folder records a schedule, so this reads what one leaves behind. It takes
    a few days to show after the schedule is made, and it stops showing if the refresh stops.
    """
    window = {(today - timedelta(days=back)).strftime("%Y%m%d") for back in range(SCHEDULE_WINDOW_DAYS)}
    return len({stamp[:8] for stamp in saved_at} & window) >= SCHEDULE_DAYS_NEEDED


def describe_setup(stages: Sequence[Stage]) -> str:
    lines = ["Setup, by stage:"]
    lines += [f"  [{'done' if stage.done else '    '}] {stage.label}: {stage.adds}" for stage in stages]
    waiting = [stage for stage in stages if not stage.done]
    if not waiting:
        lines.append("Every stage is done.")
    elif waiting[0].id == RAMP:
        lines.append("Next: save Ramp's API spend and people list. Nothing shows until that's done.")
    else:
        lines.append(f"Next: {waiting[0].label}. Each stage after Ramp is optional, and the dashboard works without it.")
    return "\n".join(lines)
