"""Past next month: three months ahead, what's been spent so far this quarter and year, and
how past forecasts did.

- The two months after next are next month held level, plus the known changes dated in them,
  each staying on from its month. No trend is carried forward: API spend moves in steps, and
  a trend drawn from one step would compound it.
- Spent so far counts the whole months saved since the quarter or the year began, plus this
  month so far.
- Forecast accuracy counts only forecasts that were really saved for their month, each scored
  on the spend types it covers. A replay never counts, so a new company sees none until its
  first forecast month has ended.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from aicfo_spend.errors import UserError
from aicfo_spend.forecast import USAGE_PRODUCTS, Forecast
from aicfo_spend.months import Month
from aicfo_spend.other_vendors import other_ai_spend, tools_pace
from aicfo_spend.pace import saved_forecast
from aicfo_spend.report import ZERO, MonthSpend
from aicfo_spend.settings import Settings
from aicfo_spend.spend_table import PRODUCTS

MONTHS_AHEAD = 3
ACCURACY_MONTHS = 6
# The fourth spend type's name wherever amounts are keyed by type.
TOOLS = "company-wide tools"

MonthBuilder = Callable[[Month], MonthSpend]


@dataclass(frozen=True)
class MonthAhead:
    month: Month
    # Seats, extra usage, API and company-wide tools, in dollars.
    by_type: dict[str, Decimal]
    # The known changes dated in this month, which it and every later month include.
    known_changes: Decimal

    @property
    def total(self) -> Decimal:
        return sum(self.by_type.values(), ZERO)


@dataclass(frozen=True)
class SpentToDate:
    # The first month counted, which is later than the period's start when nothing is saved before it.
    first: Month
    months: int
    total: Decimal


@dataclass(frozen=True)
class Scored:
    month: Month
    forecast: Decimal
    actual: Decimal
    made_as_of_label: str
    # Whether company-wide tools are in both numbers; they are when the forecast held them and
    # the month's spend by vendor is saved whole.
    with_tools: bool
    # The spend types both numbers hold: the ones the saved forecast covers.
    covers: tuple[str, ...] = PRODUCTS
    # Whether the month had spend of a type the forecast doesn't cover, which neither number holds.
    partial: bool = False


def months_ahead(forecast: Forecast, settings: Settings) -> list[MonthAhead]:
    """Next month as forecast, then two more: level, plus known changes from their month on."""
    by_type = {product: sum((amounts[product] for amounts in forecast.by_team.values()), ZERO) for product in PRODUCTS}
    if settings.other_ai_vendors:
        by_type[TOOLS] = sum(forecast.other_tools.values(), ZERO)
    first_changes = sum((change.amount_usd for _, change in forecast.known_changes), ZERO)
    ahead = [MonthAhead(forecast.month, by_type, first_changes)]
    while len(ahead) < MONTHS_AHEAD:
        month = ahead[-1].month.next_month()
        changed = dict(ahead[-1].by_type)
        added = ZERO
        for change in settings.known_changes:
            if change.month == month:
                changed[change.product] += change.amount_usd
                added += change.amount_usd
        ahead.append(MonthAhead(month, changed, added))
    return ahead


def spent_to_date(
    workspace: Path, settings: Settings, month: Month, so_far: Decimal, since: Month, build: MonthBuilder
) -> SpentToDate:
    """Whole months saved from `since` up to the month before `month`, plus `month` so far."""
    total, months, first = so_far, 1, month
    earlier = month.previous_month()
    while earlier >= since:
        try:
            spend = build(earlier)
        except UserError:
            # An old month that can't be read is left out here; the report for it says what's wrong.
            break
        if not spend.coverage:
            break
        tools = other_ai_spend(workspace, earlier, settings)
        total += sum((row.amount_usd for row in spend.rows), ZERO) + (tools.total if tools else ZERO)
        months, first = months + 1, earlier
        earlier = earlier.previous_month()
    return SpentToDate(first, months, total)


def forecast_accuracy(workspace: Path, settings: Settings, month: Month, build: MonthBuilder) -> list[Scored]:
    """The months before `month`, oldest first, that ended with a forecast saved for them.

    A saved forecast may cover only some spend types, because setup is staged. Each is scored
    like against like: its amount for the types it covers, against what was spent on those
    types. A month counts once every usage type its forecast covers is saved to the month's
    last day; a covered type saved only in part would read as a miss that says nothing.
    """
    scored: list[Scored] = []
    earlier = month
    for _ in range(ACCURACY_MONTHS):
        earlier = earlier.previous_month()
        try:
            plan = saved_forecast(workspace, earlier)
            if plan is None:
                continue
            spend = build(earlier)
        except UserError:
            continue
        covers = plan.covers
        usage_covered = [product for product in covers if product in USAGE_PRODUCTS]
        whole = all(product in spend.coverage and spend.coverage[product][1] == earlier.last_day for product in usage_covered)
        if not covers or not whole or plan.total <= 0:
            continue
        forecast = plan.total
        actual = sum((row.amount_usd for row in spend.rows if row.product in covers), ZERO)
        partial = any(row.amount_usd for row in spend.rows if row.product not in covers)
        tools = tools_pace(workspace, earlier, settings, plan.other_tools)
        with_tools = bool(plan.other_tools) and tools is not None and tools.through == earlier.last_day
        if with_tools and tools is not None:
            forecast += tools.forecast or ZERO
            actual += sum((tool.so_far for tool in tools.vendors if tool.forecast is not None), ZERO)
        scored.append(Scored(earlier, forecast, actual, plan.made_as_of.isoformat(), with_tools, covers, partial))
    return list(reversed(scored))
