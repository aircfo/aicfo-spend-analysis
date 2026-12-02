"""Spend with other AI vendors paid through Ramp, beside the Anthropic and OpenAI numbers.

Which vendors count is the company's call, listed in settings as `other_ai_vendors`: Claude
proposes them from Ramp's spend by vendor at setup, and the operator confirms. Ramp's spend
report gives what was paid but not what for or by whom, so this spend goes to no team: it
counts in the headline totals as a group of its own, company-wide tools.

These are mostly subscriptions charged once a month, so a month is on pace for the larger
of what a vendor was paid so far and what it was paid in the whole month before, and a
forecast is the same rule on the day it's made. Nothing is scaled up from part of a month.
"""

from __future__ import annotations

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
    # Each vendor named in settings with what Ramp paid it, biggest first; $0 where nothing was paid.
    vendors: list[tuple[str, Decimal]]
    # The last day the saved spend reaches; None when none is saved for the month.
    through: date | None

    @property
    def total(self) -> Decimal:
        return sum((amount for _, amount in self.vendors), ZERO)


def other_ai_spend(workspace: Path, month: Month, settings: Settings) -> OtherAiSpend | None:
    """None when settings name no other AI vendors."""
    if not settings.other_ai_vendors:
        return None
    saved = fullest_in_month(saved_files(workspace, RAMP_VENDOR_SPEND, month), month)
    if saved is None:
        return OtherAiSpend([(name, ZERO) for name in settings.other_ai_vendors], None)
    paid = read_vendor_spend(saved.path)
    vendors = [(name, paid.get(name.lower(), ZERO)) for name in settings.other_ai_vendors]
    return OtherAiSpend(sorted(vendors, key=lambda vendor: -vendor[1]), saved.end)


COMPANY_WIDE_TOOLS = "Company-wide tools"
CENT = Decimal("0.01")


@dataclass(frozen=True)
class ToolPace:
    vendor: str
    so_far: Decimal
    on_pace: Decimal
    # What the month's saved forecast expected the vendor to cost; None when it had none for it.
    forecast: Decimal | None = None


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
    workspace: Path, month: Month, settings: Settings, forecast: dict[str, Decimal] | None = None, closed: bool = False
) -> ToolsPace | None:
    """None when settings name no other AI vendors. `forecast` is the saved forecast's amount
    for each vendor it covered. `closed` says the month is over, whatever day its last
    download reaches: nothing more can be paid in it, so nothing is projected."""
    if not settings.other_ai_vendors:
        return None
    saved = fullest_in_month(saved_files(workspace, RAMP_VENDOR_SPEND, month), month)
    so_far = _paid(saved, settings) if saved else {name: ZERO for name in settings.other_ai_vendors}
    # A month that has ended is on pace for what it was paid, nothing more.
    ended = closed or (saved is not None and saved.end == month.last_day)
    last_month = None if ended else _whole_month(workspace, month.previous_month(), settings)
    tools = [
        ToolPace(name, so_far[name], max(so_far[name], (last_month or {}).get(name, ZERO)), (forecast or {}).get(name))
        for name in settings.other_ai_vendors
    ]
    return ToolsPace(sorted(tools, key=lambda tool: (-tool.on_pace, tool.vendor)), saved.end if saved else None)


def tools_forecast(workspace: Path, settings: Settings, as_of: date) -> dict[str, Decimal]:
    """What each listed vendor is forecast to cost in the month after as_of's, seen on as_of:
    the last whole month saved by then, or as_of's month so far if that's more. A vendor with
    nothing saved to go on is absent, which is not the same as a forecast of $0."""
    if not settings.other_ai_vendors:
        return {}
    current = Month.of(as_of)
    by_then = [saved for saved in saved_files(workspace, RAMP_VENDOR_SPEND, current) if saved.end <= as_of]
    newest = fullest_in_month(by_then, current)
    if newest is not None and newest.end == current.last_day:
        return _paid(newest, settings)
    so_far = _paid(newest, settings) if newest else None
    last_month = _whole_month(workspace, current.previous_month(), settings)
    forecast: dict[str, Decimal] = {}
    for name in settings.other_ai_vendors:
        known = [amounts[name] for amounts in (so_far, last_month) if amounts is not None]
        if known:
            forecast[name] = max(known)
    return forecast


def _whole_month(workspace: Path, month: Month, settings: Settings) -> dict[str, Decimal] | None:
    """What each listed vendor was paid in a month saved to its last day, else None."""
    saved = fullest_in_month(saved_files(workspace, RAMP_VENDOR_SPEND, month), month)
    return _paid(saved, settings) if saved is not None and saved.end == month.last_day else None


def _paid(saved: SavedFile, settings: Settings) -> dict[str, Decimal]:
    paid = read_vendor_spend(saved.path)
    return {name: paid.get(name.lower(), ZERO).quantize(CENT, ROUND_HALF_UP) for name in settings.other_ai_vendors}


def summarize_other_ai_spend(month: Month, spend: OtherAiSpend, teams_total: Decimal) -> str:
    if spend.through is None:
        return f"{COMPANY_WIDE_TOOLS}: no Ramp spend by vendor is saved for {month.label}"
    lines = [f"{COMPANY_WIDE_TOOLS}: other AI vendors paid through Ramp, through {spend.through} (on no team; counted in the total below):"]
    lines += [f"  {name}: {dollars(amount)}" for name, amount in spend.vendors]
    lines.append(f"  {COMPANY_WIDE_TOOLS}: {dollars(spend.total)}")
    lines.append(f"  All AI spend, the teams above and company-wide tools: {dollars(teams_total + spend.total)}")
    return "\n".join(lines)
