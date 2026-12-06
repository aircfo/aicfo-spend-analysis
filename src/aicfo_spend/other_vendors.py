"""Spend with other AI vendors paid through Ramp, beside the Anthropic and OpenAI numbers.

Which vendors count is the company's call, listed in settings as `other_ai_vendors`: Claude
proposes them from Ramp's spend by vendor at setup, and the operator confirms. Ramp's spend
report gives what was paid but not what for or by whom, so this spend goes to no team: it
counts in the headline totals as a group of its own, company-wide tools.

The operator can say two things about each tool, and nothing is guessed for them.

Whether it counts. A tool left out is in no total, forecast or comparison from the month the
choice was made in, on either side. It stays listed with what it was paid, so the choice shows.

How it's billed. Monthly, the default: a month is on pace for the larger of what the vendor
was paid so far and what it was paid in the whole month before, and a forecast is the same
rule on the day it's made. Nothing is scaled up from part of a month. A whole month with
nothing paid ends that: the tool is taken as cancelled and forecast at $0. Yearly: each
charge is spread over the twelve months from the one it was paid in, so every one of those
months counts a twelfth of it, so far, on pace and in the forecast, and a year of them adds
up to the charge once. Two charges in a year, such as seats added part way through, are
each spread, so a month counts a twelfth of both. When a charge's twelve months are up it's
expected again: the month it's due in is on pace for a twelfth until the month ends without
one. What was paid is always shown beside what was counted. Only charges in the saved
downloads can be spread: a yearly tool with none saved in the last twelve months counts $0,
and the dashboard says so.

A choice never reaches back: a month before the one it starts in reads as it did. A month's
forecast is saved once and never changed, so a tool whose billing was changed after the
forecast was saved is left out of that month's comparison, on both sides, and compared again
from the next forecast on.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from aicfo_spend.months import Month
from aicfo_spend.raw_store import RAMP_VENDOR_SPEND, SavedFile, fullest_in_month, saved_files
from aicfo_spend.report import ZERO, dollars
from aicfo_spend.settings import Settings
from aicfo_spend.sources.ramp import read_vendor_spend


@dataclass(frozen=True)
class OtherAiSpend:
    # Each vendor that counts in the month with what the month counts for it, biggest first:
    # what Ramp paid it, or a twelfth of its charge when it's billed yearly. $0 where nothing was.
    vendors: list[tuple[str, Decimal]]
    # The last day the saved spend reaches; None when none is saved for the month.
    through: date | None
    # What Ramp paid each of those vendors in the month, where that differs from what's counted.
    paid: dict[str, Decimal] = field(default_factory=dict)
    # The vendors settings name that the operator has left out of this month.
    left_out: tuple[str, ...] = ()

    @property
    def total(self) -> Decimal:
        return sum((amount for _, amount in self.vendors), ZERO)


COMPANY_WIDE_TOOLS = "Company-wide tools"
CENT = Decimal("0.01")
MONTHS_A_YEARLY_CHARGE_COVERS = 12
YEARLY = "yearly"


@dataclass(frozen=True)
class Charge:
    """What a vendor was paid in a month."""

    amount: Decimal
    month: Month


def other_ai_spend(workspace: Path, month: Month, settings: Settings) -> OtherAiSpend | None:
    """None when settings name no other AI vendors."""
    if not settings.other_ai_vendors:
        return None
    names = settings.tools_counted(month)
    left_out = tuple(name for name in settings.other_ai_vendors if name not in names)
    saved = fullest_in_month(saved_files(workspace, RAMP_VENDOR_SPEND, month), month)
    if saved is None:
        return OtherAiSpend([(name, ZERO) for name in names], None, left_out=left_out)
    paid = _paid(saved, settings)
    in_force = charges_in_force(workspace, month, settings)
    counted: list[tuple[str, Decimal]] = []
    for name in names:
        if settings.tool_choice(name, month).billing == YEARLY:
            counted.append((name, monthly_share(in_force.get(name, ZERO))))
        else:
            counted.append((name, paid[name]))
    differs = {name: paid[name] for name, amount in counted if paid[name] != amount}
    return OtherAiSpend(sorted(counted, key=lambda vendor: -vendor[1]), saved.end, differs, left_out)


@dataclass(frozen=True)
class ToolPace:
    vendor: str
    # What the month counts for the vendor so far: what it was paid, or a twelfth of its
    # charge when it's billed yearly.
    so_far: Decimal
    on_pace: Decimal
    # What the month's saved forecast expected the vendor to cost; None when it had none for
    # it, or had one made under the other kind of billing.
    forecast: Decimal | None = None
    # What's being spread, for a vendor billed yearly: its charges in force, with the one
    # expected again when that's what the month is on pace for. None when there's none.
    yearly_charge: Decimal | None = None
    # What Ramp paid the vendor in the month so far, whatever is counted for it.
    paid: Decimal = ZERO


@dataclass(frozen=True)
class ToolsPace:
    """The month's company-wide tools: each vendor so far and on pace, biggest first."""

    vendors: list[ToolPace] = field(default_factory=list)
    # The last day Ramp's spend by vendor reaches; None when none is saved for the month.
    through: date | None = None

    @property
    def so_far(self) -> Decimal:
        return sum((tool.so_far for tool in self.vendors), ZERO)

    @property
    def on_pace(self) -> Decimal:
        return sum((tool.on_pace for tool in self.vendors), ZERO)

    @property
    def forecast(self) -> Decimal | None:
        """The forecast for the vendors that have one, or None when none does."""
        forecasts = [tool.forecast for tool in self.vendors if tool.forecast is not None]
        return sum(forecasts, ZERO) if forecasts else None

    @property
    def on_pace_with_a_forecast(self) -> Decimal:
        """On pace for the vendors the forecast covered, so the two compare like with like."""
        return sum((tool.on_pace for tool in self.vendors if tool.forecast is not None), ZERO)


def tools_pace(
    workspace: Path,
    month: Month,
    settings: Settings,
    forecast: dict[str, Decimal] | None = None,
    closed: bool = False,
    forecast_yearly: Collection[str] = (),
) -> ToolsPace | None:
    """None when settings name no other AI vendors. `forecast` is the saved forecast's amount
    for each vendor it covered, and `forecast_yearly` the vendors it took as billed yearly.
    `closed` says the month is over, whatever day its last download reaches: nothing more can
    be paid in it, so nothing is projected."""
    if not settings.other_ai_vendors:
        return None
    saved = fullest_in_month(saved_files(workspace, RAMP_VENDOR_SPEND, month), month)
    paid = _paid(saved, settings) if saved else {name: ZERO for name in settings.other_ai_vendors}
    # A month that has ended is on pace for what it was paid, nothing more.
    ended = closed or (saved is not None and saved.end == month.last_day)
    last_month = None if ended else _whole_month(workspace, month.previous_month(), settings)
    in_force = charges_in_force(workspace, month, settings)
    due_again = {} if ended else _charges_in(workspace, _months_back(month, MONTHS_A_YEARLY_CHARGE_COVERS), settings)
    tools: list[ToolPace] = []
    for name in settings.tools_counted(month):
        yearly = settings.tool_choice(name, month).billing == YEARLY
        expected = (forecast or {}).get(name)
        if yearly != (name in forecast_yearly):
            # The forecast was made under the other billing, so the two don't compare.
            expected = None
        if yearly:
            spread = in_force.get(name, ZERO)
            so_far = monthly_share(spread)
            # The year a charge paid for is up: it's expected again until it's paid or the month ends without it.
            renewal = due_again.get(name) if not paid[name] else None
            if renewal is not None:
                spread += renewal.amount
            tools.append(ToolPace(name, so_far, monthly_share(spread), expected, spread or None, paid[name]))
        else:
            on_pace = max(paid[name], (last_month or {}).get(name, ZERO))
            tools.append(ToolPace(name, paid[name], on_pace, expected, None, paid[name]))
    return ToolsPace(sorted(tools, key=lambda tool: (-tool.on_pace, tool.vendor)), saved.end if saved else None)


def tools_forecast(workspace: Path, settings: Settings, as_of: date) -> dict[str, Decimal]:
    """What each vendor that counts is forecast to cost in the month after as_of's, seen on as_of.

    Billed monthly: the last whole month saved by then, or as_of's month so far if that's
    more. Billed yearly: a twelfth of its charges in the twelve months before the one
    forecast; when the year a charge paid for has just run out and it hasn't been paid again
    yet, a twelfth of that charge, since it's expected again. A vendor with nothing saved to
    go on, a yearly one with no charge saved among them, is absent, which is not the same as
    a forecast of $0.
    """
    if not settings.other_ai_vendors:
        return {}
    current = Month.of(as_of)
    target = current.next_month()
    by_then = [saved for saved in saved_files(workspace, RAMP_VENDOR_SPEND, current) if saved.end <= as_of]
    newest = fullest_in_month(by_then, current)
    monthly: dict[str, Decimal] = {}
    if newest is not None and newest.end == current.last_day:
        monthly = _paid(newest, settings)
    else:
        so_far = _paid(newest, settings) if newest else None
        last_month = _whole_month(workspace, current.previous_month(), settings)
        for name in settings.other_ai_vendors:
            known = [amounts[name] for amounts in (so_far, last_month) if amounts is not None]
            if known:
                monthly[name] = max(known)
    # The twelve months before the one forecast: a charge due again in it is still among them.
    in_force = charges_in_force(workspace, current, settings, as_of)
    due_again = charges_due_again(workspace, current, settings, as_of)
    forecast: dict[str, Decimal] = {}
    for name in settings.tools_counted(target):
        if settings.tool_choice(name, target).billing != YEARLY:
            if name in monthly:
                forecast[name] = monthly[name]
        elif name in in_force:
            forecast[name] = monthly_share(in_force[name])
        elif name in due_again:
            forecast[name] = monthly_share(due_again[name].amount)
    return forecast


def charges_due_again(workspace: Path, month: Month, settings: Settings, as_of: date | None = None) -> dict[str, Charge]:
    """Each vendor's charge from twelve months before `month`: the year it paid for is up, so it's due again in `month`."""
    return _charges_in(workspace, _months_back(month, MONTHS_A_YEARLY_CHARGE_COVERS), settings, as_of)


def forecast_as_yearly(settings: Settings, month: Month, forecast: Collection[str]) -> list[str]:
    """Which of a month's forecast vendors were taken as billed yearly, to save with the forecast."""
    return sorted(name for name in forecast if settings.tool_choice(name, month).billing == YEARLY)


def monthly_share(yearly_charge: Decimal) -> Decimal:
    return (yearly_charge / MONTHS_A_YEARLY_CHARGE_COVERS).quantize(CENT, ROUND_HALF_UP)


def charges_in_force(workspace: Path, month: Month, settings: Settings, as_of: date | None = None) -> dict[str, Decimal]:
    """Each named vendor's payments in the twelve months ending with `month`, added up, for the vendors paid anything.

    This is what a vendor billed yearly spreads: every charge whose twelve months include
    `month`. A month counts whether or not it's saved to its last day: a payment seen is a
    payment made. `as_of` leaves out downloads that reach past that day, so a forecast
    replayed for an earlier date sees what that date saw.
    """
    total: dict[str, Decimal] = {}
    for charges in _charges_by_month(workspace, month, settings, as_of):
        for name, charge in charges.items():
            total[name] = total.get(name, ZERO) + charge.amount
    return total


def last_charges(workspace: Path, month: Month, settings: Settings) -> dict[str, Charge]:
    """Each named vendor's newest payment in the twelve months ending with `month`, by vendor."""
    found: dict[str, Charge] = {}
    for charges in _charges_by_month(workspace, month, settings, None):
        for name, charge in charges.items():
            found.setdefault(name, charge)
    return found


def _charges_by_month(workspace: Path, month: Month, settings: Settings, as_of: date | None) -> list[dict[str, Charge]]:
    """The payments in each of the twelve months ending with `month`, newest month first."""
    months: list[dict[str, Charge]] = []
    for _ in range(MONTHS_A_YEARLY_CHARGE_COVERS):
        months.append(_charges_in(workspace, month, settings, as_of))
        month = month.previous_month()
    return months


def _charges_in(workspace: Path, month: Month, settings: Settings, as_of: date | None = None) -> dict[str, Charge]:
    saves = [saved for saved in saved_files(workspace, RAMP_VENDOR_SPEND, month) if as_of is None or saved.end <= as_of]
    saved = fullest_in_month(saves, month)
    if saved is None:
        return {}
    return {name: Charge(amount, month) for name, amount in _paid(saved, settings).items() if amount > 0}


def _months_back(month: Month, count: int) -> Month:
    for _ in range(count):
        month = month.previous_month()
    return month


def _whole_month(workspace: Path, month: Month, settings: Settings) -> dict[str, Decimal] | None:
    """What each listed vendor was paid in a month saved to its last day, else None."""
    saved = fullest_in_month(saved_files(workspace, RAMP_VENDOR_SPEND, month), month)
    return _paid(saved, settings) if saved is not None and saved.end == month.last_day else None


def _paid(saved: SavedFile, settings: Settings) -> dict[str, Decimal]:
    paid = read_vendor_spend(saved.path)
    return {name: paid.get(name.lower(), ZERO).quantize(CENT, ROUND_HALF_UP) for name in settings.other_ai_vendors}


def summarize_other_ai_spend(month: Month, spend: OtherAiSpend, teams_total: Decimal) -> str:
    left_out = [f"  Left out by choice: {', '.join(spend.left_out)}"] if spend.left_out else []
    if spend.through is None:
        return "\n".join([f"{COMPANY_WIDE_TOOLS}: no Ramp spend by vendor is saved for {month.label}", *left_out])
    lines = [f"{COMPANY_WIDE_TOOLS}: other AI vendors paid through Ramp, through {spend.through} (on no team; counted in the total below):"]
    for name, amount in spend.vendors:
        line = f"  {name}: {dollars(amount)}"
        if name in spend.paid:
            line += f" (billed yearly, so a twelfth of its charge; {dollars(spend.paid[name])} was paid in {month.label})"
        lines.append(line)
    lines.append(f"  {COMPANY_WIDE_TOOLS}: {dollars(spend.total)}")
    lines.append(f"  All AI spend, the teams above and company-wide tools: {dollars(teams_total + spend.total)}")
    return "\n".join(lines + left_out)
