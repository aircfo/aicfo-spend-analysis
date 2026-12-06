"""Where this month is heading: spend so far, the month-end projection, and the two alerts.

This month = seats + usage so far + the last 14 days' average daily usage × days left, plus
any API spend no current key carries, counted as it stands and not projected, plus the
company-wide tools, which follow their own rule (see other_vendors.py).
It's compared with the month's forecast: the one made as of the last day of the month
before, saved the first time the month's pace is checked so it never moves.

The saved forecast is kept in parts, one per spend type (seats, extra usage, API), because
setup is staged: one can be saved from Ramp alone and seats or extra usage set up days later.
A part is added once, when its spend type is first covered, and is never touched again; the
parts already saved stay exactly as they were. Over pace compares only the spend types the
forecast covers, so finishing a stage neither raises a false alert nor hides a true one.

Company-wide tools sit beside the parts, not among them: a part is one of the three spend
types split by team, and the tools are on no team and split by vendor. They follow the same
rule all the same: what each tool was forecast to cost is added once and never changed.

People are told about "the forecast", never "the plan". The saved file is plan.json and the
class is Plan; only the words people read changed.
"""

from __future__ import annotations

import json
import os
import statistics
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from aicfo_spend.assign import seat_rows
from aicfo_spend.daily import SOURCE_OF, DailySeries, daily_usage
from aicfo_spend.errors import InputError
from aicfo_spend.forecast import USAGE_PRODUCTS, forecast_after
from aicfo_spend.months import Month
from aicfo_spend.names import bounded
from aicfo_spend.other_vendors import COMPANY_WIDE_TOOLS, ToolsPace, forecast_as_yearly, other_ai_spend, tools_pace
from aicfo_spend.raw_store import saved_files
from aicfo_spend.report import (
    PRODUCT_HEADINGS,
    ZERO,
    MonthSpend,
    aligned,
    build_month,
    dollars,
    month_directory,
    products_not_set_up,
    untied_so_far,
)
from aicfo_spend.settings import AlertThresholds, Settings
from aicfo_spend.sources.people import read_people_file
from aicfo_spend.spend_table import PRODUCT_API, PRODUCT_EXTRA_USAGE, PRODUCT_SEATS, PRODUCTS, UNASSIGNED

PROJECTION_WINDOW_DAYS = 14
SPIKE_HISTORY_DAYS = 28
# Fewer observed days than this make a median too jumpy to call anything a spike.
SPIKE_MIN_HISTORY_DAYS = 7
PLAN_FILE_NAME = "plan.json"
CENT = Decimal("0.01")
# A sentence names this many tools the forecast leaves out, and counts the rest.
MOST_TOOLS_NAMED = 3
# A forecast is for a month still ahead. One first saved after this day of its month, or a
# part added after it, was made with the month already under way, so it's never scored as a
# forecast. The first week allows for the month's first check falling on a weekend or a day off.
SCORED_IF_SAVED_BY_DAY = 7


@dataclass(frozen=True)
class PlanPart:
    """One spend type's share of a plan, by team, and the day it was added. Never changed after."""

    added_on: date
    by_team: dict[str, Decimal]


@dataclass(frozen=True)
class Plan:
    total: Decimal
    made_as_of: date
    saved_on: date
    # Seats, extra usage and API, so the page can say which of them moved spend off plan.
    by_product: dict[str, Decimal]
    by_team: dict[str, Decimal]
    # The spend types the plan covers, each added once.
    parts: dict[str, PlanPart]
    # What each company-wide tool was forecast to cost, added once like a part. None when the
    # saved forecast holds none yet: it was saved before any could be made.
    other_tools: dict[str, Decimal] | None = None
    other_tools_added_on: date | None = None
    # The tools the forecast took as billed yearly, so each amount is a twelfth of a charge. A
    # tool whose billing is changed after this isn't compared with the amount saved here.
    other_tools_yearly: tuple[str, ...] = ()

    @property
    def covers(self) -> tuple[str, ...]:
        return tuple(product for product in PRODUCTS if product in self.parts)


@dataclass(frozen=True)
class Spike:
    team: str
    first_day: date
    last_day: date
    # The biggest day in the run, and the usual day it's measured against.
    peak: Decimal
    usual: Decimal


def _plan_of(
    parts: dict[str, PlanPart],
    made_as_of: date,
    saved_on: date,
    other_tools: dict[str, Decimal] | None = None,
    other_tools_added_on: date | None = None,
    other_tools_yearly: tuple[str, ...] = (),
) -> Plan:
    by_team: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for part in parts.values():
        for team, amount in part.by_team.items():
            by_team[team] += amount
    by_product = {product: sum(parts[product].by_team.values(), ZERO) for product in PRODUCTS if product in parts}
    return Plan(
        sum(by_product.values(), ZERO),
        made_as_of,
        saved_on,
        by_product,
        dict(by_team),
        parts,
        other_tools,
        other_tools_added_on,
        other_tools_yearly,
    )


@dataclass(frozen=True)
class Pace:
    month: Month
    # The last day each usage product's downloads reach.
    through: dict[str, date]
    so_far: dict[str, Decimal]
    projected: dict[str, Decimal]
    plan: Plan | None
    alerts: list[str]
    notes: list[str]
    # The whole company's spend so far and month-end projection for each product.
    so_far_by_product: dict[str, Decimal] = field(default_factory=dict)
    projected_by_product: dict[str, Decimal] = field(default_factory=dict)
    # Each team's month-end projection for the spend types the plan covers, which is what its
    # plan can fairly be compared with. The same as `projected` when the plan covers everything.
    compared: dict[str, Decimal] = field(default_factory=dict)
    # So far and on pace by team and product, each rounded to cents, so a page can add them
    # either way and reach one total.
    so_far_cells: dict[str, dict[str, Decimal]] = field(default_factory=dict)
    projected_cells: dict[str, dict[str, Decimal]] = field(default_factory=dict)
    # Other AI vendors paid through Ramp, on no team; None when settings name none.
    tools: ToolsPace | None = None
    spikes: list[Spike] = field(default_factory=list)
    # Each day's usage across the company, for the days the downloads cover.
    daily: dict[date, Decimal] = field(default_factory=dict)
    # Usage types the forecast covers that have no download saved for the month yet. Nothing
    # saved isn't $0 spent, so they're left out of both sides of the comparison until one is.
    waiting: tuple[str, ...] = ()

    @property
    def ended(self) -> bool:
        """Whether the month is over and counted to its last day, so it reads in the past tense."""
        reached = [*self.through.values(), *([self.tools.through] if self.tools and self.tools.through else [])]
        return bool(reached) and min(reached) >= self.month.last_day

    @property
    def total_so_far(self) -> Decimal:
        return sum(self.so_far.values(), ZERO) + (self.tools.so_far if self.tools else ZERO)

    @property
    def total_projected(self) -> Decimal:
        return sum(self.projected.values(), ZERO) + (self.tools.on_pace if self.tools else ZERO)

    @property
    def compares(self) -> tuple[str, ...]:
        """The spend types the month is held against its forecast on: those the forecast
        covers, less any still waiting for the month's first download."""
        if self.plan is None:
            return ()
        return tuple(product for product in self.plan.covers if product not in self.waiting)

    @property
    def forecast_total(self) -> Decimal | None:
        """The month's forecast for the spend types it's compared on, with the company-wide
        tools it covered, or None without one."""
        if self.plan is None:
            return None
        types = (
            self.plan.total
            if not self.waiting
            else sum((amount for product, amount in self.plan.by_product.items() if product in self.compares), ZERO)
        )
        return types + ((self.tools.forecast if self.tools else None) or ZERO)

    @property
    def projected_against_forecast(self) -> Decimal:
        """On pace for what the forecast is compared on, like against like: the spend types it
        has a part for and the month has a download for, and the tools it has an amount for.
        Anything else is left out, so it can neither read as overspending nor hide it."""
        return sum((amount for product, amount in self.projected_by_product.items() if product in self.compares), ZERO) + (
            self.tools.on_pace_with_a_forecast if self.tools else ZERO
        )

    @property
    def covered_names(self) -> list[str]:
        """What the comparison holds, as a sentence lists it."""
        names = [_product_name(product) for product in self.compares]
        if self.tools is not None and self.tools.forecast is not None:
            # As the page says it: "some" when a tool with spend this month has no forecast.
            partly = any(tool.forecast is None and tool.on_pace for tool in self.tools.vendors)
            names.append("some company-wide tools" if partly else "company-wide tools")
        return names

    @property
    def left_out(self) -> list[tuple[str, Decimal]]:
        """Spend on pace this month that the forecast has no amount for, as (what, on pace):
        a spend type it doesn't cover, every company-wide tool when it holds none of them, or
        each tool named after it was saved."""
        if self.plan is None:
            return []
        out = [
            (_product_name(product), amount)
            for product, amount in self.projected_by_product.items()
            if product not in self.plan.covers and amount
        ]
        if self.tools is not None:
            uncovered = [tool for tool in self.tools.vendors if tool.forecast is None and tool.on_pace]
            if uncovered and self.tools.forecast is None:
                out.append(("company-wide tools", sum((tool.on_pace for tool in uncovered), ZERO)))
            else:
                out += [(bounded(tool.vendor), tool.on_pace) for tool in uncovered[:MOST_TOOLS_NAMED]]
                if len(uncovered) > MOST_TOOLS_NAMED:
                    rest = uncovered[MOST_TOOLS_NAMED:]
                    out.append((f"{len(rest)} more tools", sum((tool.on_pace for tool in rest), ZERO)))
        return out


def pace_of(
    workspace: Path,
    settings: Settings,
    month: Month,
    today: date | None = None,
    team_name: Callable[[str], str] | None = None,
) -> Pace:
    """team_name renames teams before anything is added up, so spikes are judged on the teams shown."""
    today = today or date.today()
    notes: list[str] = []
    not_set_up = products_not_set_up(workspace, settings)
    if PRODUCT_EXTRA_USAGE in not_set_up:
        notes.append("extra usage isn't set up yet: no claude.ai spend export is saved, so it's left out")
    people_file = read_people_file(workspace)
    directory = month_directory(workspace, month, people_file, notes)
    seats, seat_notes = seat_rows(month, people_file, settings, directory)
    notes.extend(seat_notes)
    spellings = {team.casefold(): team for team in [*directory.teams.values(), *(row.team for row in seats)]}

    def name_of(team: str) -> str:
        spelled = spellings.setdefault(team.casefold(), team)
        return team_name(spelled) if team_name else spelled

    so_far_cells: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    projected_cells: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))

    def count(team: str, product: str, spent: Decimal, heading_for: Decimal) -> None:
        so_far_cells[team][product] += spent
        projected_cells[team][product] += heading_for

    for row in seats:
        count(name_of(row.team), PRODUCT_SEATS, row.amount_usd, row.amount_usd)

    previous = month.previous_month()
    previous_directory = month_directory(workspace, previous, people_file, [])
    this_month = daily_usage(workspace, month, directory, notes, name_of)
    last_month = daily_usage(workspace, previous, previous_directory, [], name_of)

    through: dict[str, date] = {}
    for product in USAGE_PRODUCTS:
        series = this_month[product]
        if not series.days:
            if product not in not_set_up:
                notes.append(f"no {product} is saved for {month.label} yet, so the projection leaves it out")
            continue
        end = max(series.days)
        through[product] = end
        history = {**last_month[product].days, **series.days}
        window = [day for day in (end - timedelta(days=back) for back in range(PROJECTION_WINDOW_DAYS)) if day in history]
        days_left = (month.last_day - end).days
        for team in {*series.latest, *(team for day in window for team in history[day])}:
            average = sum((history[day].get(team, ZERO) for day in window), ZERO) / len(window)
            count(team, product, series.latest.get(team, ZERO), series.latest.get(team, ZERO) + average * days_left)
    # Counted in full but never projected or checked for spikes: it's mostly spend on keys
    # deleted during the month, which moves out of a team's numbers rather than adding to them.
    untied, untied_notes = untied_so_far(workspace, month)
    notes.extend(untied_notes)
    if untied:
        count(name_of(UNASSIGNED), PRODUCT_API, untied, untied)
    if len(set(through.values())) > 1:
        reached = ", ".join(f"{product} through {end}" for product, end in through.items())
        notes.append(f"the downloads reach different days ({reached}), so spikes are checked up to the earlier one")

    spikes = _spikes(this_month, last_month, through, month, settings.alerts, notes)
    ever_saved = [product for product, source in SOURCE_OF.items() if saved_files(workspace, source)]
    plan, plan_notes = plan_for(workspace, settings, month, ever_saved, today)
    notes.extend(plan_notes)
    # Every amount is rounded once, in its cell, and each total is the sum of its cells, so the
    # team table, the spend types, the alert and the page all reach the same cent.
    rounded_so_far = {team: _cents(cells) for team, cells in so_far_cells.items()}
    rounded_projected = {team: _cents(cells) for team, cells in projected_cells.items()}
    compared: dict[str, Decimal] = {}
    waiting: tuple[str, ...] = ()
    tools_forecast_by_vendor: dict[str, Decimal] | None = None
    tools_forecast_yearly: tuple[str, ...] = ()
    if plan is not None:
        waiting = tuple(
            product
            for product in USAGE_PRODUCTS
            if product in plan.covers and product not in through and not any(cells.get(product) for cells in rounded_projected.values())
        )
        if waiting:
            notes.append(
                f"no {' or '.join(_product_name(product) for product in waiting)} is saved for {month.label} yet, so the "
                "forecast is compared without it until one is"
            )
        compares = [product for product in plan.covers if product not in waiting]
        compared = {
            team: sum((amount for product, amount in cells.items() if product in compares), ZERO)
            for team, cells in rounded_projected.items()
        }
        tools_forecast_by_vendor = plan.other_tools
        tools_forecast_yearly = plan.other_tools_yearly
    daily: dict[date, Decimal] = defaultdict(lambda: ZERO)
    for series in this_month.values():
        for day, by_team in series.days.items():
            daily[day] += sum(by_team.values(), ZERO)
    pace = Pace(
        month,
        through,
        _by_team(rounded_so_far),
        _by_team(rounded_projected),
        plan,
        [_spike_alert(spike) for spike in spikes],
        notes,
        _by_product(rounded_so_far),
        _by_product(rounded_projected),
        compared,
        rounded_so_far,
        rounded_projected,
        tools_pace(
            workspace, month, settings, tools_forecast_by_vendor, closed=month.last_day < today, forecast_yearly=tools_forecast_yearly
        ),
        spikes,
        dict(sorted(daily.items())),
        waiting,
    )
    pace.alerts.extend(_over_pace(pace, settings.alerts))
    return pace


def plan_for(workspace: Path, settings: Settings, month: Month, needed: Iterable[str], today: date) -> tuple[Plan | None, list[str]]:
    """The month's saved plan, with any part that can be added now, and notes on what it lacks.

    `needed` is the usage products with any download saved. A plan is first saved once at
    least one of them has a complete month of history to forecast from; a workspace with no
    usage download has no plan yet, since one saved then would be seats alone.

    Each spend type is a part of the plan. A part is added the first time it can be made: a
    usage product once a complete month of it is saved from before the month, seats once a
    seat is priced. A part already saved is never made again, so revised downloads and later
    setup stages can't move it. A usage product still without history is left out, and over
    pace is checked on the parts the plan does cover. Once the month has ended nothing is
    added, so a closed month's plan is what its last check left.
    """
    path = workspace / "out" / month.label / PLAN_FILE_NAME
    saved = read_plan(path) if path.exists() else None
    needed = list(needed)
    if saved is not None and month.last_day < today:
        return saved, _plan_notes(saved, month, needed, set())
    if saved is None and month.first_day > today:
        return None, [f"no forecast saved yet: {month.label} hasn't started, so over pace isn't checked"]
    if saved is None and month.last_day < today:
        # A forecast is for a month still ahead: one worked out after the month ended would be hindsight.
        return None, [f"no forecast was saved for {month.label} while it ran, and one isn't made for a month that has ended"]
    if saved is None and not needed:
        return None, ["no forecast saved yet: no usage is saved, so over pace isn't checked"]
    made_as_of = month.previous_month().last_day
    forecast = forecast_after(workspace, settings, made_as_of)
    available = [product for product in USAGE_PRODUCTS if product in needed and forecast.history[product]]
    if PRODUCT_SEATS not in forecast.not_set_up:
        available.append(PRODUCT_SEATS)
    parts = dict(saved.parts) if saved is not None else {}
    added = {
        product: PlanPart(today, {team: amounts[product] for team, amounts in sorted(forecast.by_team.items()) if amounts[product]})
        for product in available
        if product not in parts
    }
    without_history = {product for product in needed if product not in parts and product not in added}
    if saved is None:
        usage = [product for product in added if product in USAGE_PRODUCTS]
        if not usage:
            return None, [
                f"no forecast saved yet: no complete month of {' or '.join(product for product in USAGE_PRODUCTS if product in needed)} "
                f"is saved before {made_as_of}, so over pace isn't checked"
            ]
        if not any(sum(added[product].by_team.values(), ZERO) for product in usage):
            # A month that saved as $0 gives nothing to compare with: every dollar would read as over plan.
            return None, [
                f"no forecast saved yet: {made_as_of:%Y-%m} was saved with no spend in it, so there's nothing to compare "
                f"{month.label} with and over pace isn't checked"
            ]
    # The tools are added once too, the first time any of them has something to forecast from.
    other_tools = saved.other_tools if saved is not None else None
    other_tools_added_on = saved.other_tools_added_on if saved is not None else None
    other_tools_yearly = saved.other_tools_yearly if saved is not None else ()
    tools_added = False
    if other_tools is None and forecast.other_tools:
        other_tools, other_tools_added_on, tools_added = dict(forecast.other_tools), today, True
        other_tools_yearly = tuple(forecast_as_yearly(settings, month, other_tools))
    if not added and not tools_added:
        assert saved is not None
        return saved, _plan_notes(saved, month, needed, without_history)
    parts.update(added)
    plan = _plan_of(
        parts, made_as_of, saved.saved_on if saved is not None else today, other_tools, other_tools_added_on, other_tools_yearly
    )
    document: dict[str, object] = {
        "month": month.label,
        "made_as_of": made_as_of.isoformat(),
        "saved_on": plan.saved_on.isoformat(),
        "total_usd": f"{plan.total:f}",
        "by_team": {team: f"{amount:f}" for team, amount in sorted(plan.by_team.items())},
        "by_product": {product: f"{amount:f}" for product, amount in plan.by_product.items()},
        "parts": {
            product: {
                "added_on": part.added_on.isoformat(),
                "by_team": {team: f"{amount:f}" for team, amount in sorted(part.by_team.items())},
            }
            for product, part in plan.parts.items()
        },
    }
    if other_tools is not None and other_tools_added_on is not None:
        # Beside total_usd and the parts, not inside them: the tools are on no team.
        document["other_ai_tools"] = {
            "added_on": other_tools_added_on.isoformat(),
            "by_vendor": {vendor: f"{amount:f}" for vendor, amount in sorted(other_tools.items())},
            # The vendors whose amount is a twelfth of a charge billed yearly.
            "yearly": list(other_tools_yearly),
        }
    path.parent.mkdir(parents=True, exist_ok=True)
    # Written beside the final name, then renamed, so a crash can't leave half a plan.
    partial = path.with_suffix(".json.partial")
    partial.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    os.replace(partial, path)
    return plan, _plan_notes(plan, month, needed, without_history)


def _plan_notes(plan: Plan, month: Month, needed: list[str], without_history: set[str]) -> list[str]:
    """What a reader should know about a plan in parts: what joined it late, and what it doesn't cover."""
    notes = []
    late = [product for product, part in plan.parts.items() if part.added_on != plan.saved_on]
    for product in late:
        notes.append(
            f"the forecast for {month.label} gained {product} on {plan.parts[product].added_on}, once it was set up; "
            f"the rest is as saved on {plan.saved_on}"
        )
    missing = [product for product in needed if product not in plan.parts]
    if missing:
        names = " and ".join(missing)
        why = (
            f"no complete month of it is saved from before {month.label}"
            if any(product in without_history for product in missing)
            else f"it wasn't set up before {month.label} ended"
        )
        notes.append(
            f"the forecast for {month.label} doesn't cover {names}: {why}. "
            f"Over pace is checked on {_listed(plan.covers)}, which it does cover"
        )
    return notes


def _product_name(product: str) -> str:
    return PRODUCT_HEADINGS[product] if product == PRODUCT_API else product


def _listed(products: Iterable[str]) -> str:
    return _joined([_product_name(product) for product in products])


def _joined(names: list[str]) -> str:
    if not names:
        return "nothing"
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _by_team(cells: dict[str, dict[str, Decimal]]) -> dict[str, Decimal]:
    return {team: sum(amounts.values(), ZERO) for team, amounts in cells.items()}


def _by_product(cells: dict[str, dict[str, Decimal]]) -> dict[str, Decimal]:
    totals: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for amounts in cells.values():
        for product, amount in amounts.items():
            totals[product] += amount
    return dict(totals)


def whole_percent(part: Decimal, whole: Decimal) -> str:
    """ "37": a whole percent, halves rounded up, as the page rounds them."""
    return f"{(part / whole * 100).quantize(Decimal(1), ROUND_HALF_UP)}"


def describe_pace(pace: Pace) -> str:
    so_far_total, projected_total = pace.total_so_far, pace.total_projected
    reached = f" through {min(pace.through.values())}" if pace.through else ""
    # A month counted to its last day has no pace left: it ended at what was spent.
    ended = pace.ended
    lines = [
        f"{pace.month.label}{reached}: ended at {dollars(projected_total)}"
        if ended
        else f"{pace.month.label}{reached}: {dollars(so_far_total)} so far, on pace for {dollars(projected_total)}"
    ]
    if not pace.projected:
        lines = [f"{pace.month.label}: nothing is saved for this month yet, so there's no pace to show."]
        if pace.notes:
            lines += ["", "Notes:", *(f"  - {note}" for note in pace.notes)]
        return "\n".join(lines)
    forecast_total = pace.forecast_total
    if pace.plan is not None and forecast_total is not None:
        left_out = pace.left_out
        whole = not left_out and not pace.waiting and set(pace.compares) == set(PRODUCTS)
        covers = "" if whole else f" for {_joined(pace.covered_names)}"
        lines.append(f"Forecast: {dollars(forecast_total)}{covers} (made as of {pace.plan.made_as_of}, saved {pace.plan.saved_on})")
        if not whole:
            # The one number to hold against the forecast, so the total above is never read against it.
            lines.append(f"{'Spent on' if ended else 'On pace for'} what the forecast covers: {dollars(pace.projected_against_forecast)}")
        if left_out:
            lines.append(
                "Not in the forecast: "
                + "; ".join(
                    f"{name}, {dollars(amount)}" if ended else f"{name}, on pace for {dollars(amount)}" for name, amount in left_out
                )
            )
        if pace.waiting:
            lines.append(f"Not compared yet: {_listed(pace.waiting)}, with nothing saved for {pace.month.label}")
    lines.append("")
    teams = sorted((team for team in pace.projected if team != UNASSIGNED), key=lambda team: -pace.projected[team])
    if UNASSIGNED in pace.projected:
        teams.append(UNASSIGNED)
    if ended:
        table = [["Team", "Ended at"]]
        table += [[team, dollars(pace.projected[team])] for team in teams]
        if pace.tools is not None:
            table.append([COMPANY_WIDE_TOOLS, dollars(pace.tools.on_pace)])
        table.append(["Total", dollars(projected_total)])
    else:
        table = [["Team", "So far", "On pace for"]]
        table += [[team, dollars(pace.so_far.get(team, ZERO)), dollars(pace.projected[team])] for team in teams]
        if pace.tools is not None:
            table.append([COMPANY_WIDE_TOOLS, dollars(pace.tools.so_far), dollars(pace.tools.on_pace)])
        table.append(["Total", dollars(so_far_total), dollars(projected_total)])
    lines += aligned(table)
    lines += ["", "Alerts (drafts, not sent):" if pace.alerts else "No alerts."]
    lines += [f"  - {alert}" for alert in pace.alerts]
    if pace.notes:
        lines += ["", "Notes:", *(f"  - {note}" for note in pace.notes)]
    return "\n".join(lines)


def _spikes(
    this_month: dict[str, DailySeries],
    last_month: dict[str, DailySeries],
    through: dict[str, date],
    month: Month,
    thresholds: AlertThresholds,
    notes: list[str],
) -> list[Spike]:
    """A team's day over the spike multiple of its 28-day median and at least the minimum above it.

    Only observed days count, on both sides: a day spread evenly over a gap between
    downloads is an average, so it can neither be a spike nor set what normal looks like.
    """
    if not through:
        return []
    checked_through = min(through.values())
    combined: dict[date, dict[str, Decimal]] = {}
    observed: set[date] = set()
    for series_by_product in (last_month, this_month):
        days = {day for series in series_by_product.values() for day in series.days}
        for day in days:
            covering = [series for series in series_by_product.values() if day in series.days]
            if all(day in series.observed for series in covering):
                observed.add(day)
            combined_day = combined.setdefault(day, {})
            for series in covering:
                for team, amount in series.days[day].items():
                    combined_day[team] = combined_day.get(team, ZERO) + amount

    month_days = [day for day in combined if Month.of(day) == month and day <= checked_through]
    spread = sum(1 for day in month_days if day not in observed)
    if spread:
        notes.append(
            f"{spread} of {len(month_days)} days this month are spread evenly between downloads saved days apart; "
            "spikes are only checked on days with a download the day before"
        )

    spike_days: dict[str, list[tuple[date, Decimal, Decimal]]] = defaultdict(list)
    for day in sorted(month_days):
        if day not in observed:
            continue
        for team, amount in combined[day].items():
            earlier = (day - timedelta(days=back) for back in range(1, SPIKE_HISTORY_DAYS + 1))
            history = [combined[earlier_day].get(team, ZERO) for earlier_day in earlier if earlier_day in observed]
            if len(history) < SPIKE_MIN_HISTORY_DAYS:
                continue
            median = statistics.median(history)
            if amount > thresholds.spike_multiple * median and amount - median >= thresholds.spike_min_usd:
                spike_days[team].append((day, amount, median))

    spikes: list[Spike] = []
    for team, team_days in sorted(spike_days.items()):
        for run in _consecutive(team_days):
            first_day, _, median = run[0]
            spikes.append(Spike(team, first_day, run[-1][0], max(amount for _, amount, _ in run), median))
    return spikes


def _spike_alert(spike: Spike) -> str:
    usual = f"against a usual day of {dollars(spike.usual)}"
    if spike.first_day == spike.last_day:
        return f"Spike: {spike.team} spent {dollars(spike.peak)} on {spike.first_day}, {usual}."
    return f"Spike: {spike.team} spent up to {dollars(spike.peak)} a day from {spike.first_day} to {spike.last_day}, {usual}."


def _consecutive(days: list[tuple[date, Decimal, Decimal]]) -> list[list[tuple[date, Decimal, Decimal]]]:
    runs: list[list[tuple[date, Decimal, Decimal]]] = []
    for entry in days:
        if runs and entry[0] - runs[-1][-1][0] == timedelta(days=1):
            runs[-1].append(entry)
        else:
            runs.append([entry])
    return runs


def _over_pace(pace: Pace, thresholds: AlertThresholds) -> list[str]:
    """Over pace is judged on what the forecast covers, like against like: its spend types, and
    the company-wide tools it has an amount for. Spend the forecast doesn't cover can neither
    raise the alert nor hide it."""
    plan, forecast_total, compared = pace.plan, pace.forecast_total, pace.projected_against_forecast
    if plan is None or forecast_total is None or forecast_total <= 0:
        return []
    if compared < forecast_total * (1 + thresholds.over_pace_percent / 100):
        return []
    over = whole_percent(compared - forecast_total, forecast_total)
    left_out = pace.left_out
    # Once the month is counted to its last day there's no pace: it ended over its forecast.
    opening = f"Over forecast: {pace.month.label} ended at" if pace.ended else f"Over pace: {pace.month.label} is on pace for"
    if not left_out and not pace.waiting:
        return [f"{opening} {dollars(compared)}, {over}% above the {dollars(forecast_total)} forecast for it made as of {plan.made_as_of}."]
    alert = (
        f"{opening} {dollars(compared)} of {_joined(pace.covered_names)}, {over}% above the "
        f"{dollars(forecast_total)} forecast for it made as of {plan.made_as_of}."
    )
    if left_out:
        amount = sum((on_pace for _, on_pace in left_out), ZERO)
        alert += (
            f" The forecast doesn't cover {_joined([name for name, _ in left_out])}, so the {dollars(amount)} "
            f"{'spent' if pace.ended else 'on pace'} there isn't counted on either side."
        )
    if pace.waiting:
        alert += (
            f" No {' or '.join(_product_name(product) for product in pace.waiting)} is saved for the month yet, so that isn't compared."
        )
    return [alert]


@dataclass(frozen=True)
class ForecastScore:
    """A saved forecast and what was spent on the same things, like against like."""

    forecast: Decimal
    # What was spent on the spend types in `covers`, with `tools_actual` when `with_tools`.
    actual: Decimal
    covers: tuple[str, ...]
    # Whether company-wide tools are in both numbers: the forecast held them at the month's
    # start and the month's spend by vendor is saved to its last day.
    with_tools: bool
    tools_actual: Decimal
    # Whether the month had spend the two numbers leave out.
    partial: bool
    # Saved with its month already under way, so it isn't a forecast to be scored as one.
    late: bool
    # The tools in both numbers: the ones the forecast has an amount for under the billing it was made with.
    tools_compared: tuple[str, ...] = ()
    # Whether every tool that counted in the month is among them.
    all_tools: bool = True


def score_saved_forecast(workspace: Path, settings: Settings, plan: Plan, actual: MonthSpend) -> ForecastScore:
    """A month's saved forecast against what was spent, for `report` and the page alike.

    Only what the forecast held by the first week of its month counts: a part or the tools
    added later were worked out with the month's own spend in sight, so they're left out of
    both numbers. A forecast first saved later than that is marked late.
    """
    month = actual.month
    by_day = month.first_day.replace(day=SCORED_IF_SAVED_BY_DAY)
    late = plan.saved_on > by_day
    covers = plan.covers
    forecast = plan.total
    if not late:
        covers = tuple(product for product in plan.covers if plan.parts[product].added_on <= by_day)
        forecast = sum((plan.by_product[product] for product in covers), ZERO)
    spent = sum((row.amount_usd for row in actual.rows if row.product in covers), ZERO)
    partial = any(row.amount_usd for row in actual.rows if row.product not in covers)
    tools = tools_pace(workspace, month, settings, plan.other_tools, closed=True, forecast_yearly=plan.other_tools_yearly)
    tools_in_time = late or plan.other_tools_added_on is None or plan.other_tools_added_on <= by_day
    # A tool whose billing was changed after the forecast was saved has no amount to compare, so it's in neither number.
    compared = tuple(tool.vendor for tool in tools.vendors if tool.forecast is not None) if tools is not None else ()
    with_tools = bool(plan.other_tools) and tools_in_time and tools is not None and tools.through == month.last_day and bool(compared)
    tools_actual = ZERO
    if tools is not None and with_tools:
        forecast += tools.forecast or ZERO
        tools_actual = sum((tool.so_far for tool in tools.vendors if tool.forecast is not None), ZERO)
        partial = partial or any(tool.so_far for tool in tools.vendors if tool.forecast is None)
    elif tools is not None:
        partial = partial or bool(tools.so_far)
    return ForecastScore(
        forecast,
        spent + tools_actual,
        covers,
        with_tools,
        tools_actual,
        partial,
        late,
        compared if with_tools else (),
        tools is None or len(compared) == len(tools.vendors),
    )


def saved_forecast(workspace: Path, month: Month) -> Plan | None:
    """The forecast saved for a month, or None when none was. It only reads: nothing is saved or added."""
    path = workspace / "out" / month.label / PLAN_FILE_NAME
    return read_plan(path) if path.exists() else None


def read_plan(path: Path) -> Plan:
    problem = (
        f"{path} isn't a saved forecast the tool wrote. Nothing was changed. With the operator there, remove that "
        "one file and run this again, which saves a new forecast built from the downloads saved by then; "
        "a run nobody is watching leaves it and reports this"
    )
    try:
        document: object = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise InputError(problem) from None
    if not isinstance(document, dict):
        raise InputError(problem)
    fields = [document.get(key) for key in ("total_usd", "made_as_of", "saved_on")]
    if not all(isinstance(value, str) for value in fields):
        raise InputError(problem)
    total_text, made_text, saved_text = (str(value) for value in fields)
    products = document.get("by_product", {})
    teams = document.get("by_team", {})
    if not all(isinstance(part, dict) and all(isinstance(value, str) for value in part.values()) for part in (products, teams)):
        raise InputError(problem)
    tools = document.get("other_ai_tools")
    by_vendor = tools.get("by_vendor") if isinstance(tools, dict) else None
    tools_added_text = tools.get("added_on") if isinstance(tools, dict) else None
    if tools is not None and not (
        isinstance(by_vendor, dict) and isinstance(tools_added_text, str) and all(isinstance(value, str) for value in by_vendor.values())
    ):
        raise InputError(problem)
    try:
        made_as_of, saved_on = date.fromisoformat(made_text), date.fromisoformat(saved_text)
        other_tools = {str(vendor): Decimal(value) for vendor, value in by_vendor.items()} if isinstance(by_vendor, dict) else None
        other_tools_added_on = date.fromisoformat(tools_added_text) if isinstance(tools_added_text, str) else None
        # The total is read only to refuse a file whose total isn't a number: the parts give the amounts.
        Decimal(total_text)
        listed = document.get("parts")
        # Only the spend types the tool knows: a part's name is printed in notes and alerts.
        if not isinstance(listed, dict) or not listed or any(product not in PRODUCTS for product in listed):
            raise InputError(problem)
        parts: dict[str, PlanPart] = {}
        for product in PRODUCTS:
            part = listed.get(product)
            if part is None:
                continue
            by_team = part.get("by_team") if isinstance(part, dict) else None
            added_on = part.get("added_on") if isinstance(part, dict) else None
            if (
                not isinstance(by_team, dict)
                or not isinstance(added_on, str)
                or not all(isinstance(value, str) for value in by_team.values())
            ):
                raise InputError(problem)
            parts[product] = PlanPart(date.fromisoformat(added_on), {str(team): Decimal(value) for team, value in by_team.items()})
        # The totals are worked out from the parts, so the file can't say one thing in two places.
        yearly = tools.get("yearly", []) if isinstance(tools, dict) else []
        if not isinstance(yearly, list) or not all(isinstance(vendor, str) and vendor in (other_tools or {}) for vendor in yearly):
            raise InputError(problem)
        amounts = [amount for part in parts.values() for amount in part.by_team.values()] + list((other_tools or {}).values())
        # "NaN" and "Infinity" read as numbers, and every sum they touch then fails or lies.
        if not all(amount.is_finite() for amount in amounts):
            raise InputError(problem)
        return _plan_of(parts, made_as_of, saved_on, other_tools, other_tools_added_on, tuple(str(vendor) for vendor in yearly))
    except (InvalidOperation, ValueError):
        raise InputError(problem) from None


def _cents(amounts: dict[str, Decimal]) -> dict[str, Decimal]:
    return {team: amount.quantize(CENT, ROUND_HALF_UP) for team, amount in amounts.items()}


def describe_forecast_check(workspace: Path, settings: Settings, actual: MonthSpend) -> str | None:
    """For a month that has ended: how far its forecast was from what happened, beside how far
    doing nothing (calling it last month's total) would have been. None without a last month to
    compare with, since then neither has a footing.

    The forecast is the plan saved at the month's start when there is one, else a replay of it
    with today's downloads, which says so because downloads may have been revised since.
    """
    previous = build_month(workspace, actual.month.previous_month(), settings)
    if not previous.coverage:
        return None
    # A month saved only in part reads as a big miss that says nothing about the method.
    partial = [
        f"{product} for {spend.month.label} is saved only through {end}"
        for spend in (actual, previous)
        for product, (_, end) in sorted(spend.coverage.items())
        if end < spend.month.last_day
    ]
    if partial:
        return (
            f"How the forecast did for {actual.month.label}: not scored, because {'; '.join(partial)}. Save those months whole to score it."
        )
    plan = saved_forecast(workspace, actual.month)
    covered: tuple[str, ...] = PRODUCTS
    tools_actual = tools_naive = ZERO
    if plan is not None:
        score = score_saved_forecast(workspace, settings, plan, actual)
        covered = score.covers
        forecast_total, tools_actual = score.forecast, score.tools_actual
        source = f"the forecast saved on {plan.saved_on}"
        tools_name = "company-wide tools" if score.all_tools else "some company-wide tools"
        held = [*(_product_name(product) for product in covered), *([tools_name] if score.with_tools else [])]
        if set(covered) != set(PRODUCTS) or score.with_tools:
            # Scored on what the forecast held at the month's start, like against like.
            source += (
                f", for {_joined(held)}" if score.with_tools and set(covered) == set(PRODUCTS) else f", which covers {_joined(held)} only"
            )
        if score.late:
            source += f"; it was saved with {actual.month.label} already under way, so this isn't a true test of it"
        if score.with_tools:
            before = other_ai_spend(workspace, previous.month, settings)
            # Last month's payments to the same tools, so doing nothing is measured on what the forecast is.
            tools_naive = sum((amount for name, amount in before.vendors if name in score.tools_compared), ZERO) if before else ZERO
    else:
        replay = forecast_after(workspace, settings, previous.month.last_day)
        forecast_total = sum((sum(amounts.values(), ZERO) for amounts in replay.by_team.values()), ZERO)
        source = "replayed with today's downloads, as no forecast was saved"
        if settings.other_ai_vendors:
            source += "; company-wide tools are left out"
    actual_total = sum((row.amount_usd for row in actual.rows if row.product in covered), ZERO) + tools_actual
    naive_total = sum((row.amount_usd for row in previous.rows if row.product in covered), ZERO) + tools_naive
    if not actual_total:
        return None
    forecast_miss, naive_miss = abs(actual_total - forecast_total), abs(actual_total - naive_total)
    if abs(forecast_total - naive_total) < 1:
        verdict = "The forecast was the same as doing nothing, as it is while only one month of history is saved."
    elif forecast_miss < naive_miss:
        verdict = "The forecast did better than doing nothing."
    else:
        verdict = "Doing nothing did better, so the forecast method needs a look."
    return "\n".join(
        [
            f"How the forecast did for {actual.month.label}:",
            f"  forecast {dollars(forecast_total)} ({source}); actual {dollars(actual_total)}, {off_forecast(actual_total, forecast_total)}",
            f"  doing nothing, calling it {previous.month.label}'s {dollars(naive_total)}: actual was {off_forecast(actual_total, naive_total)}",
            f"  {verdict}",
        ]
    )


def off_forecast(actual: Decimal, forecast: Decimal) -> str:
    """How far what was spent came from a forecast, as a share of the forecast: the one way every printout and the page say it."""
    gap = actual - forecast
    if not forecast or forecast < 0:
        return f"{dollars(abs(gap))} {'over' if gap >= 0 else 'under'} it"
    percent = whole_percent(abs(gap), forecast)
    if not gap.quantize(CENT, ROUND_HALF_UP):
        return "on it"
    return f"{dollars(abs(gap))} ({percent}%) {'over' if gap > 0 else 'under'} it"
