"""The sections of dashboard.json the redesigned page is built from.

The page shows a verdict, what to do about it, and one table per question. It works none of
that out itself: every total, gap, count and sentence here is the engine's, so two tabs can't
disagree and nothing is retyped. Three rules hold throughout:

- Parts add up. Amounts are whole cents, rounded once per cell, and every total is the sum
  of the cells shown, so the spend types and the team table reach the same headline.
- Not set up is never a zero. A number that needs a setup stage that isn't done is None, its
  part lists the stage under "needs", and no action or thing to fix is made from it.
- Sentences are fixed patterns. An agent reads them, and file contents feed them, so a
  sentence takes at most one short plain name from a file (see names.py) and nothing else.

Company-wide tools, the other AI vendors paid through Ramp, count in everything here.
"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from aicfo_spend.assign import (
    REASON_EMPTY_SEAT,
    REASON_KEY_WITH_NO_TEAM,
    REASON_NO_ROSTER_YET,
    REASON_NO_TEAM_ON_PEOPLE_LIST,
    REASON_NOT_TIED_TO_A_KEY,
)
from aicfo_spend.bills import check_bills, read_bills
from aicfo_spend.forecast import Forecast
from aicfo_spend.months import Month
from aicfo_spend.names import (
    OTHER_MODELS,
    OTHER_SEAT_ADMIN,
    OTHER_SMALL_TEAMS,
    SEAT_ADMINS,
    bounded,
    cents_as_dollars,
    cheaper_model_exists,
    counted,
    model_label,
    month_name,
    seat_label,
    short_day,
    short_name,
    vendor_label,
)
from aicfo_spend.other_vendors import COMPANY_WIDE_TOOLS, YEARLY, other_ai_spend
from aicfo_spend.outlook import TOOLS, MonthBuilder, forecast_accuracy, months_ahead, spent_to_date
from aicfo_spend.pace import SCORED_IF_SAVED_BY_DAY, Pace
from aicfo_spend.raw_store import RAMP_API_KEYS, RAMP_PEOPLE, saved_files, snapshot_for
from aicfo_spend.recommendations import (
    BUNDLES,
    CHECK_IN,
    DOWNGRADE,
    MONTHS_NEEDED,
    RECLAIM,
    UPGRADE,
    Outcome,
    Recommendation,
)
from aicfo_spend.recommendations import VENDOR as RECOMMENDATIONS_VENDOR
from aicfo_spend.report import ZERO, MonthSpend
from aicfo_spend.settings import Settings
from aicfo_spend.setup_state import BILLS, RAMP, ROSTER, SEAT_PRICES, USAGE_EXPORT
from aicfo_spend.sources.people import PeopleFileRow
from aicfo_spend.sources.ramp import read_key_spend, read_people
from aicfo_spend.spend_table import PRODUCT_API, PRODUCT_EXTRA_USAGE, PRODUCT_SEATS, PRODUCTS, UNASSIGNED, SpendRow
from aicfo_spend.tool_settings import tools_section
from aicfo_spend.usage import MonthUsage, UsageRow
from aicfo_spend.vendors.anthropic.spend_export import UNREADABLE_EMAIL

Json = dict[str, object]

NOT_ON_A_TEAM = "Not on a team"
KIND_TEAM = "team"
KIND_TOOLS = "company-wide tools"
KIND_NOT_ON_A_TEAM = "not on a team"
TYPE_LABELS = {PRODUCT_SEATS: "Seats", PRODUCT_EXTRA_USAGE: "Extra usage", PRODUCT_API: "API", TOOLS: COMPANY_WIDE_TOOLS}
# "Seats are over", "API is over".
PLURAL_TYPES = frozenset({PRODUCT_SEATS, TOOLS})
PLURAL_LABELS = frozenset({"Seats", COMPANY_WIDE_TOOLS})
# The setup stage each spend type's numbers come from.
TYPE_NEEDS = {PRODUCT_SEATS: SEAT_PRICES, PRODUCT_EXTRA_USAGE: USAGE_EXPORT, PRODUCT_API: RAMP}

# A gap smaller than this reads as "on forecast": the page shows whole dollars.
ON_FORECAST_WITHIN_CENTS = 100
# Below this an action isn't worth someone's time: a key with no owner, one model's extra
# usage, a team past its forecast.
ACTION_FLOOR_CENTS = 10000
# "Most of" the extra usage means half of it or more.
MOSTLY_PERCENT = 50
MOST_PER_RULE = 3
MOST_LISTED = 8
LEAST_USED_SHOWN = 10
# The data is a day behind on a normal morning; older than this, something has stopped.
STALE_AFTER_DAYS = 2
MIN_PEOPLE_TO_NAME = 3

RULE_KEY_NEEDS_OWNER = "api-key-needs-owner"
RULE_MOSTLY_ONE_MODEL = "extra-usage-mostly-one-model"
RULE_TEAM_OVER_FORECAST = "team-over-forecast"

# No forecast is saved for the month, or it holds no amount for this row to be held against.
NO_FORECAST = "no forecast"
# A forecast is saved, and this row's spend is of a kind it doesn't cover.
NOT_IN_FORECAST = "not in forecast"
NOT_SET_UP = "not set up"
# The forecast covers this spend type, and nothing is saved for it this month yet. Nothing
# saved isn't $0 spent, so it's held against nothing until its first download.
NO_DATA_YET = "no data yet"

OWNED = "owned"
NO_OWNER = "no owner"
NEEDS_AN_OWNER = "needs an owner"

# Why spend is on no team, in the order the page lists it: (reason, what it is, what to do).
NOT_ON_A_TEAM_PARTS: tuple[tuple[str, str, str], ...] = (
    (REASON_EMPTY_SEAT, "seats assigned to nobody", "See Savings."),
    (REASON_NO_ROSTER_YET, "seats waiting for the roster", "Set up the seats roster."),
    (REASON_NOT_TIED_TO_A_KEY, "deleted or rotated keys", "Nothing to do."),
    (REASON_KEY_WITH_NO_TEAM, "keys with no team", "Give each a Department tag or an owner in Ramp."),
    (REASON_NO_TEAM_ON_PEOPLE_LIST, "people with no team", "Add them to the people list."),
)


@dataclass(frozen=True)
class Context:
    """What one dashboard build knows, gathered once so every section reads the same numbers."""

    workspace: Path
    settings: Settings
    month: Month
    today: date
    spend: MonthSpend
    previous: MonthSpend
    # This month's and last month's rows with teams named as the page shows them.
    rows: list[SpendRow]
    previous_rows: list[SpendRow]
    pace: Pace
    forecast: Forecast
    usage: MonthUsage
    people_file: list[PeopleFileRow]
    people_names: dict[str, str]
    team_name: Callable[[str], str]
    show_people: bool
    # The setup stages that are done.
    done: frozenset[str]
    # The month's forecast by team, teams named as the page shows them; empty without one.
    forecast_by_team: dict[str, Decimal]
    build_month: MonthBuilder
    # The spend types whose setup stage isn't done and that hold no money anywhere: their
    # numbers are None. A type with money in it always shows it, so the parts still add up.
    not_set_up: frozenset[str]

    def needs(self, *stages: str) -> list[str]:
        return [stage for stage in stages if stage not in self.done]

    @property
    def closed(self) -> bool:
        """The month is over, so nothing in it is "so far" or "on pace" any more."""
        return self.today > self.month.last_day

    @property
    def whole(self) -> bool:
        """Every source saved for the month reaches its last day."""
        reached = [*self.pace.through.values(), *([self.pace.tools.through] if self.pace.tools else [])]
        return bool(reached) and all(day == self.month.last_day for day in reached)

    @property
    def paced(self) -> str:
        return self.paced_for()

    def paced_for(self, plural: bool = False) -> str:
        """ "is on pace for" while the month runs, "ended at" once it's over and counted to its end."""
        if self.closed and self.whole:
            return "ended at"
        return f"{self.was(plural)} on pace for"

    def it_paced(self, several: bool = False) -> str:
        """ "It's on pace for", "They ended at": the same, said of a team or a group of them."""
        if self.closed:
            return f"{'They' if several else 'It'} {self.paced_for(several)}"
        return "They're on pace for" if several else "It's on pace for"

    @property
    def spent_when(self) -> str:
        return f"in {month_name(self.month)}" if self.closed else "so far this month"

    def was(self, plural: bool = False) -> str:
        if self.closed:
            return "were" if plural else "was"
        return "are" if plural else "is"


def cents(amount: Decimal) -> int:
    return int((amount * 100).quantize(Decimal(1), ROUND_HALF_UP))


def shared_evenly(amount: int, count: int) -> int:
    """An amount per head in whole cents, halves rounded up, for a credit as for a cost."""
    return int((Decimal(amount) / count).quantize(Decimal(1), ROUND_HALF_UP))


def percent_of(part: int, whole: int) -> int | None:
    """A whole percent, or None when there's nothing to take a percent of."""
    if whole <= 0:
        return None
    return int((Decimal(part) * 100 / Decimal(whole)).quantize(Decimal(1), ROUND_HALF_UP))


def standing(gap: int | None) -> str:
    if gap is None:
        return NO_FORECAST
    if abs(gap) < ON_FORECAST_WITHIN_CENTS:
        return "on"
    return "over" if gap > 0 else "under"


def page_sections(context: Context) -> Json:
    """Every new top-level section, keyed as dashboard.json names it."""
    types = _spend_types(context)
    teams = _team_rows(context)
    headline = _headline(context, types, teams)
    keys = api_keys(context)
    return {
        "headline": {**headline, "verdict": _verdict(context, headline, types, teams, keys)},
        "actions": _actions(context, teams, keys),
        "teams": _teams_section(context, teams),
        "people": _people_section(context) if context.show_people else None,
        "counts": counts(context),
        "forecast_ahead": _forecast_ahead(context, headline, teams),
        "daily": _daily(context, headline, types),
        "checks": _checks(context),
        "tools_settings": tools_section(context.workspace, context.settings, context.month),
    }


# ---- The spend types and the headline ----


def _spend_types(context: Context) -> list[Json]:
    """Seats, extra usage and API, then company-wide tools when settings name any: so far, on
    pace, the forecast and the gap. A type whose setup stage isn't done has no numbers.

    The saved forecast may cover only some spend types, because setup is staged. A type it
    doesn't cover has no forecast and no gap, and its on-pace amount is given as not in the
    forecast, so nothing is ever held against a forecast that never included it.
    """
    pace = context.pace
    plan = pace.plan
    forecast = plan.by_product if plan is not None else {}
    types: list[Json] = []
    for product in PRODUCTS:
        row: Json = {"type": product, "label": TYPE_LABELS[product], "needs": context.needs(TYPE_NEEDS[product])}
        if product in context.not_set_up:
            types.append(
                {
                    **row,
                    "so_far_cents": None,
                    "on_pace_for_cents": None,
                    "in_forecast": False,
                    "compared_cents": None,
                    "forecast_cents": None,
                    "vs_forecast_cents": None,
                    "vs_forecast_percent": None,
                    "standing": NOT_SET_UP,
                    "not_in_forecast_cents": None,
                }
            )
            continue
        if product in pace.waiting and plan is not None:
            types.append(
                {
                    **row,
                    "so_far_cents": None,
                    "on_pace_for_cents": None,
                    "in_forecast": True,
                    "compared_cents": None,
                    "forecast_cents": None,
                    "vs_forecast_cents": None,
                    "vs_forecast_percent": None,
                    "standing": NO_DATA_YET,
                    "not_in_forecast_cents": 0,
                    # What the forecast holds for it, shown and not yet compared.
                    "waiting_forecast_cents": cents(plan.by_product.get(product, ZERO)),
                }
            )
            continue
        so_far = sum(cents(cells.get(product, ZERO)) for cells in pace.so_far_cells.values())
        on_pace = sum(cents(cells.get(product, ZERO)) for cells in pace.projected_cells.values())
        covered = plan is not None and product in plan.covers
        expected = cents(forecast[product]) if covered else None
        gap = None if expected is None else on_pace - expected
        types.append(
            {
                **row,
                "so_far_cents": so_far,
                "on_pace_for_cents": on_pace,
                "in_forecast": covered,
                "compared_cents": on_pace if covered else None,
                "forecast_cents": expected,
                "vs_forecast_cents": gap,
                "vs_forecast_percent": None if gap is None or expected is None else percent_of(gap, expected),
                "standing": NOT_IN_FORECAST if plan is not None and not covered else standing(gap),
                "not_in_forecast_cents": None if plan is None else (0 if covered else on_pace),
            }
        )
    if pace.tools is not None:
        tools = pace.tools.vendors
        covered_tools = [tool for tool in tools if tool.forecast is not None and plan is not None]
        on_pace = sum(cents(tool.on_pace) for tool in tools)
        compared = sum(cents(tool.on_pace) for tool in covered_tools)
        expected = sum(cents(tool.forecast or ZERO) for tool in covered_tools) if covered_tools else None
        gap = None if expected is None else compared - expected
        types.append(
            {
                "type": TOOLS,
                "label": TYPE_LABELS[TOOLS],
                "needs": [],
                "so_far_cents": sum(cents(tool.so_far) for tool in tools),
                "on_pace_for_cents": on_pace,
                "in_forecast": bool(covered_tools),
                "compared_cents": compared if covered_tools else None,
                "forecast_cents": expected,
                "vs_forecast_cents": gap,
                "vs_forecast_percent": None if gap is None or expected is None else percent_of(gap, expected),
                "standing": NOT_IN_FORECAST if plan is not None and not covered_tools else standing(gap),
                # On pace for the vendors the forecast has no amount for, which the gap leaves out.
                "not_in_forecast_cents": None if plan is None else on_pace - compared,
            }
        )
    return types


def _amount(row: Json, key: str) -> int:
    value = row.get(key)
    return value if isinstance(value, int) else 0


def _headline(context: Context, types: list[Json], teams: list[Json]) -> Json:
    pace, month = context.pace, context.month
    through = min(pace.through.values()) if pace.through else None
    so_far = sum(_amount(row, "so_far_cents") for row in types)
    on_pace = sum(_amount(row, "on_pace_for_cents") for row in types)
    forecast: Json | None = None
    gap: Json | None = None
    if pace.plan is not None:
        # The teams' forecasts and the tools' add up to the forecast; so do the spend types',
        # for every forecast saved since forecasts kept their split.
        total = sum(_amount(row, "forecast_cents") for row in teams)
        # Like against like: on pace for just what the forecast covers.
        compared = sum(_amount(row, "compared_cents") for row in teams)
        if _seats_forecast_on_no_team(context):
            # The team rows leave seats out that month; the company's forecast and gap still hold them.
            seats = [row for row in types if row["type"] == PRODUCT_SEATS]
            total += sum(_amount(row, "forecast_cents") for row in seats)
            compared += sum(_amount(row, "compared_cents") for row in seats)
        difference = compared - total
        left_out = [row for row in types if _amount(row, "not_in_forecast_cents")]
        waiting = [row for row in types if row["standing"] == NO_DATA_YET]
        waiting_cents = sum(_amount(row, "waiting_forecast_cents") for row in waiting)
        compares = [row for row in types if _is_compared(row)]
        late = pace.plan.saved_on > month.first_day.replace(day=SCORED_IF_SAVED_BY_DAY)
        forecast = {
            # The forecast for what the month is compared on. `waiting_cents` more is forecast
            # for spend types with nothing saved this month yet.
            "total_cents": total,
            "made_as_of": pace.plan.made_as_of.isoformat(),
            "saved_on": pace.plan.saved_on.isoformat(),
            # True when it was first saved with the month already under way: it's then a
            # yardstick worked out late, and the words say when it was saved.
            "saved_late": late,
            "made_text": _made_text(context),
            # The spend types it holds an amount for, and those with spend this month that it doesn't.
            "covers": [row["type"] for row in types if row["in_forecast"]],
            # The same as words, for "the forecast for … only": tools it covers only some of read
            # "some company-wide tools". None when it leaves nothing out, so there's nothing to add.
            "covers_text": _type_names([row for row in types if row["in_forecast"]], first_capital=False) if left_out else None,
            "not_covered": [row["type"] for row in left_out],
            "waiting": [row["type"] for row in waiting],
            "waiting_cents": waiting_cents,
            "waiting_text": _waiting_text(context, waiting, waiting_cents),
            "partial": bool(left_out) or bool(waiting),
            "not_covered_text": _not_covered_text(context, left_out, on_pace - compared),
        }
        gap = {
            "cents": difference,
            "percent": percent_of(difference, total),
            "standing": standing(difference) if compares else NO_DATA_YET,
            "compared_cents": compared,
            "not_in_forecast_cents": on_pace - compared,
        }
    last_month = _month_total(context, context.previous)
    employees = employee_count(context)
    # Last month's tools aren't known without its spend by vendor, and then this month's stay
    # out of the comparison too: tools appearing isn't spend going up.
    tools_now = sum(_amount(row, "on_pace_for_cents") for row in types if row["type"] == TOOLS)
    without_tools = last_month is not None and last_month["company_wide_tools_cents"] is None and pace.tools is not None
    against = on_pace - tools_now if without_tools else on_pace
    # A spend type with nothing saved this month yet stays out of last month's side too:
    # a download that hasn't arrived isn't spend going down.
    waiting_types = [row for row in types if row["standing"] == NO_DATA_YET]
    last_compared = (
        0
        if last_month is None
        else _amount(last_month, "total_cents")
        - sum(_amount(last_month, f"{str(row['type']).replace(' ', '_')}_cents") for row in waiting_types)
    )
    left_out_of_both = [str(row["type"]) for row in waiting_types] + ([TOOLS] if without_tools else [])
    return {
        "month": month.label,
        "month_name": month_name(month),
        "through": through.isoformat() if through else None,
        "days_in_month": month.last_day.day,
        "days_left": (month.last_day - through).days if through else None,
        # The month is over; with `whole`, it's counted to its last day and "on pace for" is what it ended at.
        "closed": context.closed,
        "whole": context.whole,
        "so_far_cents": so_far,
        "on_pace_for_cents": on_pace,
        "forecast": forecast,
        "vs_forecast": gap,
        "by_type": types,
        "last_month": last_month,
        "vs_last_month": None
        if last_month is None
        else {
            "cents": against - last_compared,
            "percent": percent_of(against - last_compared, last_compared),
            # Last month's side of the comparison: its total, less any type left out of both sides.
            "last_month_cents": last_compared,
            "without_company_wide_tools": without_tools,
            # Every type left out of both sides, as the page says it beside the change.
            "without": left_out_of_both,
            "without_text": f"without {_listed(left_out_of_both)}" if left_out_of_both else None,
        },
        "per_employee": None
        if not employees
        else {
            "employees": employees,
            "on_pace_for_cents": shared_evenly(on_pace, employees),
            "last_month_cents": None if last_month is None else shared_evenly(_amount(last_month, "total_cents"), employees),
        },
    }


def _is_compared(row: Json) -> bool:
    """Whether a spend type is held against the forecast: covered, and with data this month."""
    return bool(row["in_forecast"]) and row["standing"] != NO_DATA_YET


def _made_text(context: Context) -> str:
    """ "made Sep 30" for a forecast saved as its month began; for one saved later, the day it
    was saved and the day its numbers run to, so it never reads as made before the month."""
    plan = context.pace.plan
    assert plan is not None
    if plan.saved_on > context.month.first_day.replace(day=SCORED_IF_SAVED_BY_DAY):
        return f"saved {short_day(plan.saved_on)} from spend through {short_day(plan.made_as_of)}"
    return f"made {short_day(plan.made_as_of)}"


def _waiting_text(context: Context, waiting: list[Json], amount: int) -> str | None:
    if not waiting:
        return None
    names = " or ".join(_type_names([row], first_capital=False) for row in waiting)
    return (
        f"No {names} is saved for {month_name(context.month)} yet, so the {cents_as_dollars(amount)} forecast for "
        f"{'them' if len(waiting) > 1 else 'it'} isn't compared yet."
    )


def _type_names(rows: list[Json], first_capital: bool) -> str:
    """ "Seats and extra usage", "API": spend types as a sentence names them. Tools the forecast
    covers only some of are "some company-wide tools"."""
    names = []
    for row in rows:
        name = str(row["label"])
        if row["type"] == TOOLS and row["in_forecast"] and _amount(row, "not_in_forecast_cents"):
            name = "some company-wide tools"
        names.append(name if name == "API" else name[0].lower() + name[1:])
    if first_capital and names:
        names[0] = names[0][0].upper() + names[0][1:]
    return _listed(names)


def _not_covered_text(context: Context, left_out: list[Json], amount: int) -> str | None:
    """What the saved forecast leaves out, in one fixed sentence, or None when it covers everything."""
    if not left_out:
        return None
    return (
        f"The forecast doesn't cover {_type_names(left_out, first_capital=False)}, so the {cents_as_dollars(amount)} "
        f"{'spent' if context.closed and context.whole else 'on pace'} there is left out of the comparison."
    )


def _month_total(context: Context, spend: MonthSpend) -> Json | None:
    """A past month's total with its company-wide tools, or None when no usage is saved for it."""
    if not spend.coverage:
        return None
    by_product = {product: sum((row.amount_usd for row in spend.rows if row.product == product), ZERO) for product in PRODUCTS}
    tools = other_ai_spend(context.workspace, spend.month, context.settings)
    # None, not $0, when no spend by vendor is saved for the month.
    tools_cents = sum(cents(amount) for _, amount in tools.vendors) if tools and tools.through else None
    return {
        "month": spend.month.label,
        "total_cents": sum(cents(amount) for amount in by_product.values()) + (tools_cents or 0),
        **{f"{product.replace(' ', '_')}_cents": cents(amount) for product, amount in by_product.items()},
        "company_wide_tools_cents": tools_cents,
        "whole": all(end == spend.month.last_day for _, end in spend.coverage.values())
        and (tools is None or tools.through in (None, spend.month.last_day)),
    }


# ---- Teams ----


def _team_rows(context: Context) -> list[Json]:
    """Every group with so far, on pace, the forecast, the gap and last month: teams furthest
    from forecast first, then company-wide tools, then what's on no team.

    A group's forecast holds only the spend types the saved forecast covers, so its gap is
    measured on those alone (`compared_cents`), and the rest of its pace is `not_in_forecast_cents`.
    """
    pace = context.pace
    plan = pace.plan
    covered_types = _types_compared_by_team(context)
    forecast_by_team = _forecast_by_team(context)
    last_month: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for row in context.previous_rows:
        last_month[row.team][row.product] += row.amount_usd

    def against_forecast(on_pace: int, compared: int | None, expected: int | None) -> Json:
        gap = None if compared is None or expected is None else compared - expected
        left_out = None if compared is None else on_pace - compared
        nothing_to_compare = plan is not None and not compared and not expected and bool(left_out)
        # Spend of a kind the forecast covers, in a group it held nothing for: a new team, say.
        # The amount still counts in the company's gap, and the group reads "not in forecast", never "over".
        new_here = plan is not None and bool(compared) and not expected
        return {
            "on_pace_for_cents": on_pace,
            "compared_cents": compared,
            "forecast_cents": expected,
            "vs_forecast_cents": None if nothing_to_compare else gap,
            "vs_forecast_percent": None if gap is None or expected is None or nothing_to_compare else percent_of(gap, expected),
            "standing": NOT_IN_FORECAST if nothing_to_compare or new_here else standing(gap),
            "not_in_forecast_cents": left_out,
        }

    rows: list[Json] = []
    for team in sorted({*pace.projected_cells, *forecast_by_team}):
        so_far_cells = pace.so_far_cells.get(team, {})
        on_pace_cells = pace.projected_cells.get(team, {})
        rows.append(
            {
                "team": NOT_ON_A_TEAM if team == UNASSIGNED else team,
                "kind": KIND_NOT_ON_A_TEAM if team == UNASSIGNED else KIND_TEAM,
                **{
                    f"{product.replace(' ', '_')}_cents": None if product in context.not_set_up else cents(so_far_cells.get(product, ZERO))
                    for product in PRODUCTS
                },
                "company_wide_tools_cents": None,
                "so_far_cents": sum(cents(amount) for amount in so_far_cells.values()),
                **against_forecast(
                    sum(cents(amount) for amount in on_pace_cells.values()),
                    None if plan is None else sum(cents(amount) for product, amount in on_pace_cells.items() if product in covered_types),
                    None if plan is None else cents(forecast_by_team.get(team, ZERO)),
                ),
                "last_month_cents": sum(cents(amount) for amount in last_month[team].values()) if context.previous.coverage else None,
            }
        )
    teams = sorted(
        (row for row in rows if row["kind"] == KIND_TEAM),
        key=lambda row: (-abs(_amount(row, "vs_forecast_cents")), -_amount(row, "on_pace_for_cents"), str(row["team"])),
    )
    pinned: list[Json] = []
    if pace.tools is not None:
        tools = pace.tools.vendors
        covered = [tool for tool in tools if tool.forecast is not None and plan is not None]
        before = other_ai_spend(context.workspace, context.previous.month, context.settings)
        so_far = sum(cents(tool.so_far) for tool in tools)
        pinned.append(
            {
                "team": COMPANY_WIDE_TOOLS,
                "kind": KIND_TOOLS,
                **{f"{product.replace(' ', '_')}_cents": None for product in PRODUCTS},
                "company_wide_tools_cents": so_far,
                "so_far_cents": so_far,
                **against_forecast(
                    sum(cents(tool.on_pace) for tool in tools),
                    None if plan is None else sum(cents(tool.on_pace) for tool in covered),
                    None if plan is None else sum(cents(tool.forecast or ZERO) for tool in covered),
                ),
                "last_month_cents": sum(cents(amount) for _, amount in before.vendors) if before and before.through else None,
            }
        )
    return teams + pinned + [row for row in rows if row["kind"] == KIND_NOT_ON_A_TEAM]


def _forecast_by_team(context: Context) -> dict[str, Decimal]:
    """Each team's forecast for the spend types the month is compared on, teams named as the
    page shows them. The whole saved forecast, unless a type is waiting for its first download."""
    plan = context.pace.plan
    compared = _types_compared_by_team(context)
    if plan is None or tuple(compared) == tuple(plan.covers):
        return context.forecast_by_team
    by_team: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for product in compared:
        for team, amount in plan.parts[product].by_team.items():
            by_team[context.team_name(team)] += amount
    return dict(by_team)


def _seats_forecast_on_no_team(context: Context) -> bool:
    """Whether the month's seats were forecast before anyone knew who held them.

    Seat prices can be set up before the roster. The forecast saved then holds every seat on
    no team, and it's frozen, so once the roster names holders each team's seats would read
    as over a forecast of nothing and "not on a team" as far under. The company's seats still
    compare; they just can't be compared team by team that month.
    """
    plan = context.pace.plan
    if plan is None or PRODUCT_SEATS not in context.pace.compares:
        return False
    forecast_on = {team for team, amount in plan.parts[PRODUCT_SEATS].by_team.items() if amount}
    held_on = {team for team, cells in context.pace.projected_cells.items() if cells.get(PRODUCT_SEATS)}
    return forecast_on == {UNASSIGNED} and bool(held_on - {UNASSIGNED})


def _types_compared_by_team(context: Context) -> tuple[str, ...]:
    """The spend types a team's pace is held against its forecast on: the month's, less seats forecast on no team."""
    compared = tuple(context.pace.compares)
    if _seats_forecast_on_no_team(context):
        return tuple(product for product in compared if product != PRODUCT_SEATS)
    return compared


def _team_words(team: str, otherwise: str) -> tuple[str, bool]:
    """A team as a sentence names it, and whether that's several teams."""
    if team == OTHER_SMALL_TEAMS:
        return "the small teams grouped as Other", True
    return short_name(team, otherwise), False


def _teams_section(context: Context, teams: list[Json]) -> Json:
    def column(key: str) -> int | None:
        values = [row[key] for row in teams if isinstance(row[key], int)]
        return sum(value for value in values if isinstance(value, int)) if values else None

    expected, on_pace = column("forecast_cents"), column("on_pace_for_cents") or 0
    compared = column("compared_cents")
    gap = None if compared is None or expected is None else compared - expected
    total: Json = {
        "so_far_cents": column("so_far_cents") or 0,
        "on_pace_for_cents": on_pace,
        "compared_cents": compared,
        "forecast_cents": expected,
        "vs_forecast_cents": gap,
        "vs_forecast_percent": None if gap is None or expected is None else percent_of(gap, expected),
        "standing": standing(gap),
        "not_in_forecast_cents": None if compared is None else on_pace - compared,
        "last_month_cents": column("last_month_cents"),
    }
    section: Json = {
        "rows": teams,
        "total": total,
        "forecast_made_as_of": context.pace.plan.made_as_of.isoformat() if context.pace.plan else None,
        "previous_month": context.previous.month.label,
        "not_on_a_team": _not_on_a_team(context),
        # Said under the team table when seats can't be compared team by team this month.
        "seats_text": (
            f"Seats were forecast before the roster said who holds them, so for {month_name(context.month)} each team is "
            "compared on its other spend. Seats are compared for the company as a whole, above."
        )
        if _seats_forecast_on_no_team(context)
        else None,
    }
    if context.pace.tools is not None:
        tools = context.pace.tools
        section["company_wide_tools"] = {
            "through": tools.through.isoformat() if tools.through else None,
            # Vendor names are the operator's own, from settings; the list still stops at the top few.
            "vendors": [
                {
                    "vendor": bounded(tool.vendor),
                    "so_far_cents": cents(tool.so_far),
                    "on_pace_for_cents": cents(tool.on_pace),
                    "forecast_cents": None if tool.forecast is None or context.pace.plan is None else cents(tool.forecast),
                    # Set for a tool the operator marked as billed yearly: the charge counted at a twelfth a month.
                    "yearly_charge_cents": None if tool.yearly_charge is None else cents(tool.yearly_charge),
                    # What Ramp paid the vendor this month so far, which for a yearly tool isn't what's counted.
                    "paid_cents": cents(tool.paid),
                }
                for tool in tools.vendors[:MOST_LISTED]
            ],
            "more": max(0, len(tools.vendors) - MOST_LISTED),
            **_tools_left_out(context),
        }
    return section


def _tools_left_out(context: Context) -> Json:
    """The tools the month's saved forecast holds no amount for, which the tools row's forecast and gap leave out.

    It happens when a tool is named, or its billing changed, after the forecast was saved.
    """
    tools = context.pace.tools
    outside = [tool for tool in tools.vendors if tool.forecast is None] if tools is not None and context.pace.plan is not None else []
    names = [short_name(tool.vendor, "one tool") for tool in outside[:MOST_LISTED]]
    amount = sum(cents(tool.on_pace) for tool in outside)
    text = None
    # With nothing on pace for them (never downloaded, say) there's nothing left out to explain.
    if outside and amount:
        listed = _listed(names) + (f" and {len(outside) - MOST_LISTED} more" if len(outside) > MOST_LISTED else "")
        several = len(outside) > 1
        text = (
            f"{listed} {'aren' if several else 'isn'}'t in {month_name(context.month)}'s forecast, so the "
            f"{cents_as_dollars(amount)} {'spent on' if context.closed and context.whole else 'on pace for'} "
            f"{'them' if several else 'it'} is left out of the forecast and the gap."
        )
    return {"not_in_forecast_vendors": [bounded(tool.vendor) for tool in outside[:MOST_LISTED]], "not_in_forecast_text": text}


def _not_on_a_team(context: Context) -> Json | None:
    """What "Not on a team" is made of, by reason, with what to do about each, and one line that says it."""
    by_reason: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for row in context.rows:
        if row.team == UNASSIGNED:
            by_reason[row.reason] += row.amount_usd
    parts: list[Json] = [
        {"reason": reason, "label": label, "cents": cents(by_reason[reason]), "to_do": to_do}
        for reason, label, to_do in NOT_ON_A_TEAM_PARTS
        if cents(by_reason.get(reason, ZERO))
    ]
    if not parts:
        return None
    total = sum(_amount(part, "cents") for part in parts)
    listed = " · ".join(f"{cents_as_dollars(_amount(part, 'cents'))} {part['label']}" for part in parts)
    return {"total_cents": total, "parts": parts, "text": f"{NOT_ON_A_TEAM}: {cents_as_dollars(total)}. {listed}."}


# ---- API keys ----


def api_keys(context: Context) -> list[Json]:
    """Each key with what it spent this month and in the same days of last month, the change,
    and whether it has an owner. The biggest rise first."""
    covered = context.spend.coverage.get(PRODUCT_API)
    same_days, same_days_through = _keys_last_month(context, covered[1] if covered else None)
    whole: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
    for row in context.previous_rows:
        if row.api_key:
            whole[(row.vendor, row.api_key)] += row.amount_usd
    has_last_month = PRODUCT_API in context.previous.coverage
    keys: list[Json] = []
    for row in context.rows:
        if not row.api_key:
            continue
        spent = cents(row.amount_usd)
        before = cents(same_days[(row.vendor, row.api_key)]) if same_days is not None and (row.vendor, row.api_key) in same_days else None
        keys.append(
            {
                "api_key": bounded(row.api_key),
                "vendor": row.vendor,
                "owner": row.person,
                "team": row.team,
                "total_cents": spent,
                "owner_status": OWNED if row.person else (NEEDS_AN_OWNER if spent >= ACTION_FLOOR_CENTS else NO_OWNER),
                "cost_category": bounded(row.cost_category) if row.cost_category else row.cost_category,
                "last_month_cents": cents(whole[(row.vendor, row.api_key)])
                if has_last_month and (row.vendor, row.api_key) in whole
                else None,
                "last_month_same_days_cents": before,
                "last_month_same_days_through": same_days_through.isoformat() if same_days_through else None,
                # Against the same days of last month. None when no download of last month ends on that day.
                "change_cents": None if same_days is None else spent - (before or 0),
                "new": same_days is not None and before is None,
                # A rise worth pointing at: $100 or more above the same days of last month, on a key that was there then.
                "risen": same_days is not None and before is not None and spent - before >= ACTION_FLOOR_CENTS,
            }
        )
    return sorted(keys, key=lambda key: (-_amount(key, "change_cents"), -_amount(key, "total_cents"), str(key["api_key"])))


def _keys_last_month(context: Context, through: date | None) -> tuple[dict[tuple[str, str], Decimal] | None, date | None]:
    """Each key's spend in last month's download for the same days as this month's, if one was saved."""
    if through is None:
        return None, None
    last = context.previous.month
    same_day = (
        last.last_day
        if through == context.month.last_day
        else min(last.first_day.replace(day=min(through.day, last.last_day.day)), last.last_day)
    )
    matching = [
        saved for saved in saved_files(context.workspace, RAMP_API_KEYS, last) if saved.end == same_day and saved.start == last.first_day
    ]
    if not matching:
        return None, None
    newest = max(matching, key=lambda saved: saved.saved_at)
    spent: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
    for key in read_key_spend(newest.path):
        spent[(key.vendor, key.key_name)] += key.amount_usd
    return dict(spent), same_day


def api_keys_summary(keys: list[Json]) -> Json:
    needing = [key for key in keys if key["owner_status"] == NEEDS_AN_OWNER]
    return {
        "keys": len(keys),
        "with_no_owner": sum(1 for key in keys if key["owner_status"] != OWNED),
        "needing_an_owner": len(needing),
        "needing_an_owner_cents": sum(_amount(key, "total_cents") for key in needing),
        "owner_floor_cents": ACTION_FLOOR_CENTS,
    }


# ---- The verdict ----


def _verdict(context: Context, headline: Json, types: list[Json], teams: list[Json], keys: list[Json]) -> Json:
    """Two to four sentences: the pace against the forecast, which spend types moved, and what's
    behind an overrun. The drivers are also given as data."""
    month = headline["month_name"]
    paced = context.paced
    on_pace = cents_as_dollars(_amount(headline, "on_pace_for_cents"))
    sentences: list[Json] = []
    forecast, gap = headline["forecast"], headline["vs_forecast"]
    if isinstance(forecast, dict) and isinstance(gap, dict) and context.pace.plan is not None:
        expected = cents_as_dollars(_amount(forecast, "total_cents"))
        made = forecast["made_text"]
        # The words say which way, so the percent beside them is never signed.
        share = f" ({abs(gap['percent'])}%)" if isinstance(gap["percent"], int) else ""
        compares = [row for row in types if _is_compared(row)]
        # With a spend type still waiting for data, the amount is the forecast for the rest only.
        of_what = (" for them" if len(compares) > 1 else " for it") if forecast["waiting"] else ""
        against = (
            f"on the {expected} forecast{of_what} {made}"
            if gap["standing"] == "on"
            else f"{cents_as_dollars(abs(_amount(gap, 'cents')))}{share} {gap['standing']} the {expected} forecast{of_what} {made}"
        )
        if not compares:
            # Nothing the forecast covers has data yet, so nothing is held against it.
            sentences.append({"id": "pace", "text": f"{month} {paced} {on_pace}."})
        elif forecast["partial"]:
            # Never the whole month's pace against a forecast for part of it.
            covered = _type_names(compares, first_capital=False)
            compared = cents_as_dollars(_amount(gap, "compared_cents"))
            plural = len(compares) > 1 or any(row["type"] in PLURAL_TYPES for row in compares)
            which = context.paced_for(plural)
            start = (
                f"The forecast covers {covered}, which"
                if not forecast["waiting"]
                else f"Of what the forecast covers, {covered} {'have' if plural else 'has'} data so far, and"
            )
            sentences.append({"id": "pace", "text": f"{month} {paced} {on_pace}. {start} {which} {compared}, {against}."})
        else:
            sentences.append({"id": "pace", "text": f"{month} {paced} {on_pace}, {against}."})
        if forecast["waiting_text"]:
            sentences.append({"id": "waiting", "text": forecast["waiting_text"]})
        if forecast["not_covered_text"]:
            sentences.append({"id": "not-covered", "text": forecast["not_covered_text"]})
    else:
        none = (
            "No forecast was saved for it, so there's nothing to compare it with."
            if context.closed
            else "No forecast is saved for it yet, so there's nothing to compare it with."
        )
        sentences.append({"id": "pace", "text": f"{month} {paced} {on_pace}. {none}"})

    judged = [row for row in types if isinstance(row["vs_forecast_cents"], int)]
    moved = sorted((row for row in judged if row["standing"] in ("over", "under")), key=lambda row: -abs(_amount(row, "vs_forecast_cents")))
    level = [row for row in judged if row["standing"] == "on"]
    parts = [
        f"{row['label']} {context.was(row['type'] in PLURAL_TYPES)} "
        f"{cents_as_dollars(abs(_amount(row, 'vs_forecast_cents')))} {row['standing']}"
        for row in moved
    ]
    if level:
        labels = [str(row["label"]) for row in level]
        # Mid-sentence, only API keeps its capitals.
        names = [labels[0], *(label if label == "API" else label[0].lower() + label[1:] for label in labels[1:])]
        plural = len(level) > 1 or level[0]["type"] in PLURAL_TYPES
        parts.append(f"{_listed(names)} {context.was(plural)} on forecast")
    if parts:
        sentences.append({"id": "types", "text": ". ".join(parts) + "."})

    drivers: Json = {"type": str(moved[0]["type"]) if moved and moved[0]["standing"] == "over" else None, "team": None, "api_key": None}
    named_teams = [row for row in teams if row["kind"] == KIND_TEAM]
    over = [row for row in named_teams if row["standing"] == "over" and _amount(row, "vs_forecast_cents") >= ACTION_FLOOR_CENTS]
    if over:
        team = max(over, key=lambda row: _amount(row, "vs_forecast_cents"))
        drivers["team"] = team["team"]
        name, several = _team_words(str(team["team"]), "one team")
        subject = "The teams furthest over their forecast" if several else "The team furthest over its forecast"
        sentences.append(
            {"id": "team", "text": (f"{subject} {context.was(several)} {name}, by {cents_as_dollars(_amount(team, 'vs_forecast_cents'))}.")}
        )
    # A team the forecast held nothing for is named for what it is, never as "over".
    unforecast = [row for row in named_teams if row["standing"] == NOT_IN_FORECAST and _amount(row, "compared_cents") >= ACTION_FLOOR_CENTS]
    if unforecast:
        team = max(unforecast, key=lambda row: _amount(row, "compared_cents"))
        drivers["team"] = drivers["team"] or team["team"]
        name, several = _team_words(str(team["team"]), "One team")
        sentences.append(
            {
                "id": "team-not-in-forecast",
                "text": (
                    f"{name[0].upper() + name[1:]} {'were' if several else 'was'}n't in the forecast and {context.paced_for(several)} "
                    f"{cents_as_dollars(_amount(team, 'compared_cents'))}."
                ),
            }
        )
    api = next((row for row in types if row["type"] == PRODUCT_API), None)
    risen = [key for key in keys if _amount(key, "change_cents") >= ACTION_FLOOR_CENTS]
    if api is not None and api["standing"] == "over" and risen:
        key = risen[0]
        # The team view names no key: a key's name often names its owner.
        name = short_name(str(key["api_key"]), "one API key") if context.show_people else "one API key"
        drivers["api_key"] = key["api_key"] if context.show_people else None
        sentences.append(
            {
                "id": "api-key",
                "text": (
                    f"The API key whose spend rose most {context.was()} {name}, up {cents_as_dollars(_amount(key, 'change_cents'))} "
                    f"on the same days of {month_name(context.previous.month)}."
                ),
            }
        )
    return {"sentences": sentences, "drivers": drivers}


def _listed(items: list[str]) -> str:
    """ "Seats", "Seats and API", "Seats, API and extra usage"."""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


# ---- Actions ----


def _actions(context: Context, teams: list[Json], keys: list[Json]) -> Json:
    """What to do about the month, from three rules, each listing its biggest few."""
    found: dict[str, list[Json]] = {
        RULE_KEY_NEEDS_OWNER: _keys_needing_owners(context, keys),
        RULE_MOSTLY_ONE_MODEL: _mostly_one_model(context),
        RULE_TEAM_OVER_FORECAST: _teams_over_forecast(context, teams),
    }
    items: list[Json] = []
    for rule, actions in found.items():
        items += [{"rule": rule, "rank": rank, **action} for rank, action in enumerate(actions[:MOST_PER_RULE], start=1)]
    return {
        "items": items,
        # How many more each rule found than it lists.
        "more": {rule: max(0, len(actions) - MOST_PER_RULE) for rule, actions in found.items()},
        "rules": [
            {"rule": RULE_KEY_NEEDS_OWNER, "floor_cents": ACTION_FLOOR_CENTS, "needs": context.needs(RAMP)},
            {
                "rule": RULE_MOSTLY_ONE_MODEL,
                "floor_cents": ACTION_FLOOR_CENTS,
                "share_percent": MOSTLY_PERCENT,
                "needs": context.needs(USAGE_EXPORT),
            },
            {
                "rule": RULE_TEAM_OVER_FORECAST,
                "floor_cents": ACTION_FLOOR_CENTS,
                "over_percent": int(context.settings.alerts.over_pace_percent),
                "needs": context.needs(RAMP),
            },
        ],
    }


def _keys_needing_owners(context: Context, keys: list[Json]) -> list[Json]:
    needing = sorted(
        (key for key in keys if key["owner_status"] == NEEDS_AN_OWNER), key=lambda key: (-_amount(key, "total_cents"), str(key["api_key"]))
    )
    actions: list[Json] = []
    for key in needing:
        placeholder = "this API key"
        name = short_name(str(key["api_key"]), placeholder) if context.show_people else "an API key"
        has_team = key["team"] != UNASSIGNED
        spent = cents_as_dollars(_amount(key, "total_cents"))
        actions.append(
            {
                "title": f"Give {name} an owner and a monthly limit",
                "detail": (
                    f"It spent {spent} {context.spent_when} and has no owner in Ramp."
                    if context.closed
                    else f"It has spent {spent} {context.spent_when} and has no owner in Ramp."
                ),
                "amount_cents": key["total_cents"],
                "amount_label": context.spent_when,
                "who": ("Team leads" if key["team"] == OTHER_SMALL_TEAMS else "Team lead") if has_team else "Ramp admin",
                "team": key["team"] if has_team else None,
                "api_key": key["api_key"] if context.show_people else None,
                # Whether the title names the key. False when its name isn't one a sentence can
                # take, which includes a key that is itself called "this API key".
                "names_the_key": context.show_people and name != placeholder and name.casefold() != placeholder,
            }
        )
    if len(actions) < 2:
        return actions
    # Several keys with the same thing to do are one action, not a list of near-copies.
    total = sum(_amount(action, "amount_cents") for action in actions)
    named = [short_name(str(action["api_key"]), "") for action in actions if action["names_the_key"]]
    which = (
        f"{_listed(named[:MOST_PER_RULE])}{' and others' if len(named) > MOST_PER_RULE else ''}"
        if len(named) == len(actions) or len(named) > MOST_PER_RULE
        else ""
    )
    spent = cents_as_dollars(total)
    who = which or "Together they"
    return [
        {
            "title": f"Give {counted(len(actions), 'API key', 'API keys')} an owner and a monthly limit",
            "detail": (
                f"{who} spent {spent} {context.spent_when} and have no owner in Ramp."
                if context.closed
                else f"{who} have spent {spent} {context.spent_when} and have no owner in Ramp."
            ),
            "amount_cents": total,
            "amount_label": context.spent_when,
            "who": "Ramp admin",
            "team": None,
            "api_key": None,
            # The biggest few by name; `keys` counts them all.
            "api_keys": [action["api_key"] for action in actions[:MOST_LISTED]] if context.show_people else None,
            "keys": len(actions),
            "names_the_key": bool(which),
        }
    ]


def extra_usage_by(rows: list[UsageRow], name_of: Callable[[UsageRow], str]) -> list[tuple[str, int, int]]:
    """Extra usage by name, biggest first, as (name, cents, people who used it)."""
    extra: dict[str, Decimal] = defaultdict(lambda: ZERO)
    people: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        extra[name_of(row)] += row.extra_usd
        if row.requests:
            people[name_of(row)].add(row.person)
    return sorted(((name, cents(amount), len(people[name])) for name, amount in extra.items()), key=lambda item: (-item[1], item[0]))


def _mostly_one_model(context: Context) -> list[Json]:
    usage = context.usage
    if usage.covers is None or context.needs(USAGE_EXPORT):
        return []
    by_model = extra_usage_by(usage.rows, lambda row: model_label(row.model))
    total = sum(amount for _, amount, _ in by_model)
    if total < ACTION_FLOOR_CENTS or not by_model:
        return []
    model, amount, people = by_model[0]
    # In the team view a model or product a person or two used would point at them.
    nameable = context.show_people or people >= MIN_PEOPLE_TO_NAME
    if model == OTHER_MODELS or amount * 100 < MOSTLY_PERCENT * total or not nameable:
        return []
    # "Check the default" only helps when there's a cheaper model to default to, and when
    # people chose between models at all: never for the cheapest model, or the only one in use.
    in_use = {model_label(row.model) for row in usage.rows if row.requests}
    if not cheaper_model_exists(model) or len(in_use) < 2:
        return []
    product, product_amount, product_people = extra_usage_by(usage.rows, lambda row: row.product)[0]
    names_product = product_amount * 100 >= MOSTLY_PERCENT * total and (context.show_people or product_people >= MIN_PEOPLE_TO_NAME)
    product_name = short_name(product, "") if names_product else ""
    return [
        {
            "title": f"Check which model {product_name} uses by default" if product_name else "Check which model people use by default",
            "detail": f"{model} caused {cents_as_dollars(amount)} of the {cents_as_dollars(total)} extra usage {context.spent_when}.",
            "amount_cents": amount,
            "amount_label": "of extra usage",
            "who": "claude.ai admin",
            "model": model,
            "product": product if product_name else None,
            "share_percent": percent_of(amount, total),
        }
    ]


def _teams_over_forecast(context: Context, teams: list[Json]) -> list[Json]:
    over_percent = context.settings.alerts.over_pace_percent
    actions: list[Json] = []
    for row in sorted(
        (row for row in teams if row["kind"] == KIND_TEAM), key=lambda row: (-_amount(row, "vs_forecast_cents"), str(row["team"]))
    ):
        gap, expected = row["vs_forecast_cents"], row["forecast_cents"]
        if not isinstance(gap, int) or not isinstance(expected, int) or gap < ACTION_FLOOR_CENTS:
            continue
        if expected and Decimal(gap) * 100 < over_percent * expected:
            continue
        # The pace for what its forecast covers, which is all of it once every spend type is in the forecast.
        on_pace = cents_as_dollars(_amount(row, "compared_cents"))
        name, several = _team_words(str(row["team"]), "this team")
        its = "their" if several else "its"
        paced = context.it_paced(several)
        start = f"On what {its} forecast covers, {paced[0].lower() + paced[1:]}" if _amount(row, "not_in_forecast_cents") else paced
        detail = (
            (
                f"{start} {on_pace}, {cents_as_dollars(gap)} ({row['vs_forecast_percent']}%) over {its} "
                f"{cents_as_dollars(expected)} forecast."
            )
            if expected
            else (f"{start} {on_pace} and {'were' if several else 'was'}n't in the forecast.")
        )
        actions.append(
            {
                "title": f"Ask {name} what's behind {its} spend",
                "detail": detail,
                "amount_cents": gap,
                "amount_label": f"over {its} forecast" if expected else "not in the forecast",
                "who": "Team leads" if several else "Team lead",
                "team": row["team"],
            }
        )
    return actions


# ---- Counts and people ----


def _ramp_people(context: Context) -> set[str] | None:
    """The active people on Ramp's list for the month, or None when no list is saved."""
    snapshot = snapshot_for(saved_files(context.workspace, RAMP_PEOPLE), context.month)
    if snapshot is None:
        return None
    return {email for email, person in read_people(snapshot.path).items() if person.active}


def employee_count(context: Context) -> int | None:
    employees = _ramp_people(context)
    return None if employees is None else len(employees)


def counts(context: Context) -> Json:
    """The one set of headcounts every tab uses: employees, and each seat type's seats paid
    for, assigned and used."""
    held = Counter((row.vendor, row.seat_type) for row in context.people_file if row.vendor)
    usage = context.usage
    using = {row.person for row in usage.rows if row.requests} if usage.covers else set()
    used = Counter((row.vendor, row.seat_type) for row in context.people_file if row.vendor and row.email in using)
    roster_done = ROSTER in context.done
    seats: list[Json] = []
    for vendor, plans in sorted(context.settings.seats.items()):
        # Only Claude reports use; ChatGPT seats show as assigned, use not reported.
        reported = vendor == "anthropic"
        for seat_type, plan in sorted(plans.items()):
            seats.append(
                {
                    "vendor": vendor,
                    "seat_type": seat_type,
                    "label": seat_label(vendor, seat_type),
                    "price_cents": cents(plan.price_usd),
                    "paid_for": plan.bought,
                    "assigned": held[(vendor, seat_type)] if roster_done else None,
                    "used": used[(vendor, seat_type)] if reported and roster_done and usage.covers else None,
                    "use_reported": reported,
                }
            )

    def column(rows: list[Json], key: str) -> int | None:
        values = [row[key] for row in rows]
        return (
            sum(value for value in values if isinstance(value, int)) if all(isinstance(value, int) for value in values) and values else None
        )

    by_vendor: list[Json] = []
    for vendor in sorted(context.settings.seats):
        rows = [row for row in seats if row["vendor"] == vendor]
        if rows:
            by_vendor.append(
                {
                    "vendor": vendor,
                    "label": vendor_label(vendor),
                    "paid_for": column(rows, "paid_for"),
                    "assigned": column(rows, "assigned"),
                    "used": column(rows, "used"),
                    "use_reported": vendor == "anthropic",
                }
            )
    return {
        "employees": employee_count(context),
        "seats": seats,
        "by_vendor": by_vendor,
        "needs": context.needs(SEAT_PRICES, ROSTER, USAGE_EXPORT),
    }


def _people_section(context: Context) -> Json:
    """Each person's seats, extra usage, API on keys they own, total and requests, biggest first,
    and the seat holders who use their seat least."""
    cells: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    teams: dict[str, str] = {}
    unplaced: dict[str, Decimal] = defaultdict(lambda: ZERO)
    # A person's team is the one their own seats and usage go to; an API key can belong to another.
    for row in sorted(context.rows, key=lambda row: bool(row.api_key)):
        if row.person:
            cells[row.person][row.product] += row.amount_usd
            teams.setdefault(row.person, row.team)
        else:
            unplaced[row.product] += row.amount_usd
    requests = _requests_by_person(context)
    seats: dict[str, list[PeopleFileRow]] = defaultdict(list)
    for held in context.people_file:
        if held.vendor:
            seats[held.email].append(held)
    employees = _ramp_people(context)

    def person_row(person: str) -> Json:
        amounts = {product: cents(cells[person].get(product, ZERO)) for product in PRODUCTS}
        return {
            "person": person,
            "name": context.people_names.get(person, ""),
            "team": NOT_ON_A_TEAM if teams.get(person, UNASSIGNED) == UNASSIGNED else teams[person],
            "seats": [
                {"vendor": held.vendor, "seat_type": held.seat_type, "label": seat_label(held.vendor, held.seat_type)}
                for held in seats.get(person, [])
            ],
            "employee": None if employees is None else person in employees,
            # None, not $0, for a type that isn't set up or has nothing saved for the month yet.
            **{
                f"{product.replace(' ', '_')}_cents": None
                if product in context.not_set_up or product in context.pace.waiting
                else amounts[product]
                for product in PRODUCTS
            },
            "total_cents": sum(amounts.values()),
            "requests": None if requests is None else requests.get(person, 0),
        }

    rows = sorted((person_row(person) for person in {*cells, *seats}), key=lambda row: (-_amount(row, "total_cents"), str(row["person"])))
    totals = [_amount(row, "total_cents") for row in rows]
    section: Json = {
        "rows": rows,
        "count": len(rows),
        # How the list differs from the employee count, so the two never read as a disagreement.
        "employees": None if employees is None else sum(1 for row in rows if row["employee"]),
        "others": None if employees is None else sum(1 for row in rows if not row["employee"]),
        "total_cents": sum(totals),
        "median_total_cents": int(statistics.median_low(totals)) if totals else None,
        # Spend with no person on it: seats assigned to nobody, keys with no owner, deleted keys.
        "not_a_person_cents": sum(cents(amount) for amount in unplaced.values()),
        "least_used": _least_used(context, requests, seats, teams),
    }
    return section


def _requests_by_person(context: Context) -> dict[str, int] | None:
    if context.usage.covers is None:
        return None
    requests: dict[str, int] = defaultdict(int)
    for row in context.usage.rows:
        requests[row.person] += row.requests
    return dict(requests)


def _least_used(context: Context, requests: dict[str, int] | None, seats: dict[str, list[PeopleFileRow]], teams: dict[str, str]) -> Json:
    """Seat holders, fewest requests first. A ChatGPT seat reports no use, so its holder comes
    last, as "not reported" and not as zero."""
    needs = context.needs(ROSTER, USAGE_EXPORT)
    if needs or requests is None:
        return {"needs": needs, "rows": [], "seat_holders": None, "more": None}
    extra: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for row in context.usage.rows:
        extra[row.person] += row.extra_usd
    rows: list[Json] = []
    for person, held in seats.items():
        reports = any(seat.vendor == "anthropic" for seat in held)
        rows.append(
            {
                "person": person,
                "name": context.people_names.get(person, ""),
                "team": NOT_ON_A_TEAM if teams.get(person, UNASSIGNED) == UNASSIGNED else teams[person],
                "seats": [
                    {"vendor": seat.vendor, "seat_type": seat.seat_type, "label": seat_label(seat.vendor, seat.seat_type)} for seat in held
                ],
                "requests": requests.get(person, 0) if reports else None,
                "extra_usage_cents": cents(extra[person]) if reports else None,
            }
        )
    rows.sort(key=lambda row: (row["requests"] is None, _amount(row, "requests"), str(row["person"])))
    return {"needs": [], "rows": rows[:LEAST_USED_SHOWN], "seat_holders": len(rows), "more": max(0, len(rows) - LEAST_USED_SHOWN)}


# ---- Savings ----

SAVING_TITLES = {
    UPGRADE: "Move {who} to Premium",
    DOWNGRADE: "Move {who} to Standard",
    RECLAIM: "Reclaim the seat {who} holds",
    CHECK_IN: "Check in with {who}",
    BUNDLES: "Buy extra usage as prepaid credits",
}
SAVING_DETAILS = {
    UPGRADE: "Extra usage has cost more than Premium's higher price. Premium includes 5 times the usage, so this is the most it could save.",
    DOWNGRADE: "No extra usage in the months read, and use that a Standard seat covers.",
    RECLAIM: "No requests in the last two months read. It saves money once fewer seats are paid for; on yearly billing, at renewal.",
    CHECK_IN: "Few requests in the months read. Reclaim the seat if it isn't needed.",
    BUNDLES: "Extra usage is steady enough to buy ahead at the bundle price.",
}
DONE_TITLES = {UPGRADE: "Upgrade", DOWNGRADE: "Downgrade", RECLAIM: "Reclaim", BUNDLES: "Prepaid credits"}


def _saving_detail(action: str, months: list[Json]) -> str:
    """Why, with the months and numbers it rests on, so the reader can check it."""
    labels = [month_name(Month.parse(str(row["month"])))[:3] for row in months]
    if not labels or action not in (DOWNGRADE, RECLAIM, CHECK_IN):
        return SAVING_DETAILS[action]
    span = labels[0] if len(labels) == 1 else f"{labels[0]}–{labels[-1]}"
    if action == DOWNGRADE:
        return f"No extra usage in {span}, and use that a Standard seat covers."
    if action == RECLAIM:
        return f"No requests in {' or '.join(labels[-2:])}. It saves money once fewer seats are paid for; on yearly billing, at renewal."
    requests = _listed([f"{_amount(row, 'requests'):,}" for row in months])
    return f"{requests} requests in {span}. Reclaim the seat if it isn't needed."


def _who(context: Context, person: str) -> str:
    """The person's name as a sentence may show it, else plain words. An address never passes as a name."""
    return short_name(context.people_names.get(person, ""), "this person")


def savings_extras(
    context: Context,
    open_items: list[Recommendation],
    history: Callable[[str], list[Json]],
    results: list[Outcome],
    not_ready: str,
    months_saved: int,
) -> Json:
    """Real savings apart from check-ins, with seats assigned to nobody counted, the total a month
    and a year, what's already been saved and since when, and when seats renew."""
    needs = _savings_needs(context, not_ready, months_saved)
    prices = {(vendor, seat_type): plan.price_usd for vendor, plans in context.settings.seats.items() for seat_type, plan in plans.items()}
    opportunities: list[Json] = []
    check_ins: list[Json] = []
    for item in open_items:
        if item.person and not context.show_people:
            continue
        entry: Json = {
            "kind": item.action,
            "title": SAVING_TITLES[item.action].format(who=_who(context, item.person)),
            "detail": _saving_detail(item.action, history(item.person)),
            "who": "Manager" if item.action == CHECK_IN else SEAT_ADMINS.get(item.vendor, OTHER_SEAT_ADMIN),
            "person": item.person,
            "name": context.people_names.get(item.person, ""),
            "from_seat": item.from_seat,
            "to_seat": item.to_seat,
            "months": history(item.person),
        }
        if item.action == CHECK_IN or item.monthly_usd is None:
            price = prices.get((item.vendor, item.from_seat))
            check_ins.append({**entry, "seat_price_cents": None if price is None else cents(price)})
        else:
            opportunities.append({**entry, "monthly_cents": cents(item.monthly_usd), "at_most": item.action == UPGRADE})
    unassigned = _unassigned_seats(context)
    if unassigned is not None:
        seats = _amount(unassigned, "seats")
        vendors = {str(row["vendor"]) for row in _rows(unassigned["by_seat_type"])}
        opportunities.append(
            {
                "kind": "drop unassigned seats",
                "title": f"Drop {counted(seats, 'unassigned seat', 'unassigned seats')}",
                "detail": "Nobody is assigned to them, and they're paid for every month. It saves money once fewer seats are paid for; on yearly billing, at renewal.",
                "who": SEAT_ADMINS.get(next(iter(vendors)), OTHER_SEAT_ADMIN) if len(vendors) == 1 else OTHER_SEAT_ADMIN,
                "person": "",
                "name": "",
                "from_seat": "",
                "to_seat": "",
                "months": [],
                "monthly_cents": unassigned["monthly_cents"],
                "at_most": False,
            }
        )
    opportunities.sort(key=lambda entry: (-_amount(entry, "monthly_cents"), str(entry["kind"]), str(entry["person"])))
    monthly = sum(_amount(entry, "monthly_cents") for entry in opportunities)
    yearly = int((Decimal(monthly) / 100).quantize(Decimal(1), ROUND_HALF_UP)) * 12 * 100
    return {
        "needs": needs,
        "opportunities": opportunities,
        "check_ins": sorted(check_ins, key=lambda entry: str(entry["person"])),
        "unassigned_seats": unassigned,
        "monthly_cents": monthly,
        # Twelve times the monthly figure as the page shows it, in whole dollars, so the two
        # agree on sight: $327 a month reads $3,924. It's a rate, not a promise: seat cuts on
        # yearly billing only save from renewal.
        "yearly_cents": yearly,
        "yearly_label": "at a yearly rate",
        "yearly_text": f"{cents_as_dollars(yearly)} at a yearly rate",
        # True when the total includes an upgrade, whose saving is the most it could be.
        "at_most": any(entry["at_most"] for entry in opportunities),
        "already_made": [
            {
                "kind": result.recommendation.action,
                "title": DONE_TITLES.get(result.recommendation.action, "Change"),
                "person": result.recommendation.person if context.show_people else "",
                "name": context.people_names.get(result.recommendation.person, "") if context.show_people else "",
                "since": result.recommendation.decided_on.isoformat()[:7] if result.recommendation.decided_on else None,
                "saved_cents": cents(result.saved_usd),
                "months": result.months,
                "estimated": result.recommendation.action == BUNDLES,
                "holding": not result.problem or result.recommendation.action == BUNDLES,
            }
            for result in results
            # The team view keeps only what names no one, as it does for open savings.
            if context.show_people or not result.recommendation.person
        ],
        "renewals": [
            {
                "vendor": vendor,
                "label": vendor_label(vendor),
                "date": day.isoformat(),
                "text": f"{vendor_label(vendor)} seats renew {short_day(day)}, {day.year}: seat cuts on yearly billing take effect then.",
            }
            for vendor, day in sorted(context.settings.seat_renewals.items())
        ],
    }


def _savings_needs(context: Context, not_ready: str, months_saved: int) -> list[str]:
    """The setup stage `savings.not_ready` is waiting on, so the two never disagree: empty when
    the seat rules can run, and when all they lack is a second month of the export."""
    if not not_ready:
        return []
    if USAGE_EXPORT not in context.done:
        return [USAGE_EXPORT]
    if months_saved < MONTHS_NEEDED:
        return []
    if not context.settings.seats.get(RECOMMENDATIONS_VENDOR):
        return [SEAT_PRICES]
    return [ROSTER]


def _rows(value: object) -> list[Json]:
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _unassigned_seats(context: Context) -> Json | None:
    """Seats paid for and assigned to nobody, once there's a roster to say so; None before that,
    and None when every seat is assigned."""
    if context.needs(SEAT_PRICES, ROSTER):
        return None
    held = Counter((row.vendor, row.seat_type) for row in context.people_file if row.vendor)
    by_seat_type: list[Json] = []
    for vendor, plans in sorted(context.settings.seats.items()):
        for seat_type, plan in sorted(plans.items()):
            spare = plan.bought - held[(vendor, seat_type)]
            if spare > 0:
                by_seat_type.append(
                    {
                        "vendor": vendor,
                        "seat_type": seat_type,
                        "label": seat_label(vendor, seat_type),
                        "seats": spare,
                        "monthly_cents": cents(plan.price_usd * spare),
                    }
                )
    if not by_seat_type:
        return None
    return {
        "seats": sum(_amount(row, "seats") for row in by_seat_type),
        "monthly_cents": sum(_amount(row, "monthly_cents") for row in by_seat_type),
        "by_seat_type": by_seat_type,
    }


# ---- Usage ----


def usage_extras(context: Context, product_rows: list[UsageRow], model_rows: list[UsageRow]) -> Json:
    """Requests, extra usage and what it mostly came from, models under their friendly names, and
    each team's cost per active person. The product and model rows are the ones the view may name."""
    usage = context.usage
    requests = sum(row.requests for row in usage.rows)
    extra = sum(cents_by for _, cents_by, _ in extra_usage_by(usage.rows, lambda row: row.person))
    models: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for row in model_rows:
        models[model_label(row.model)][0] += row.requests
    for label, amount, _ in extra_usage_by(model_rows, lambda row: model_label(row.model)):
        models[label][1] = amount
    model_requests = sum(found[0] for found in models.values())

    def biggest(rows: list[UsageRow], name_of: Callable[[UsageRow], str], key: str) -> Json | None:
        """The biggest source of extra usage, if the view may name it. `rows` are the ones it
        may; when the real biggest is among those left out, there's none to give: naming the
        runner-up as what the extra usage mostly came from would be wrong."""
        ranked, overall = extra_usage_by(rows, name_of), extra_usage_by(usage.rows, name_of)
        if not ranked or not ranked[0][1] or ranked[0][0] == OTHER_MODELS or ranked[0][0] != overall[0][0]:
            return None
        return {key: ranked[0][0], "extra_usage_cents": ranked[0][1], "percent": percent_of(ranked[0][1], extra)}

    active: dict[str, set[str]] = defaultdict(set)
    team_requests: dict[str, int] = defaultdict(int)
    team_extra: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for row in usage.rows:
        team = context.team_name(row.team)
        team_requests[team] += row.requests
        team_extra[team] += row.extra_usd
        if row.requests:
            active[team].add(row.person)
    holders: dict[str, set[str]] = defaultdict(set)
    for person, team in usage.seat_holders.items():
        holders[context.team_name(team)].add(person)
    seats_priced = not context.needs(SEAT_PRICES)
    teams: list[Json] = []
    for team in sorted({*team_requests, *holders}, key=lambda team: (team == UNASSIGNED, -team_requests.get(team, 0), team)):
        people = len(active[team])
        cells = context.pace.so_far_cells.get(team, {})
        # Seats plus extra usage: what the team's use of Claude and ChatGPT seats cost, without its API keys.
        cost = cents(cells.get(PRODUCT_SEATS, ZERO)) + cents(cells.get(PRODUCT_EXTRA_USAGE, ZERO)) if seats_priced else None
        on_a_team = team != UNASSIGNED
        teams.append(
            {
                "team": team if on_a_team else NOT_ON_A_TEAM,
                "kind": KIND_TEAM if on_a_team else KIND_NOT_ON_A_TEAM,
                "seat_holders": len(holders[team]),
                "active_seat_holders": len(holders[team] & active[team]),
                "active_people": people,
                "requests": team_requests.get(team, 0),
                "requests_per_active_person": team_requests.get(team, 0) // people if people else None,
                "extra_usage_cents": cents(team_extra[team]),
                "cost_cents": cost if on_a_team else None,
                "cost_per_active_person_cents": cost // people if cost is not None and people and on_a_team else None,
            }
        )
    claude = [row for row in _rows(counts(context)["seats"]) if row["vendor"] == "anthropic"]
    return {
        "requests": requests,
        "active_people": len({row.person for row in usage.rows if row.requests}),
        "extra_usage_cents": extra,
        "seats": {
            key: (sum(_amount(row, key) for row in claude) if claude and all(isinstance(row[key], int) for row in claude) else None)
            for key in ("paid_for", "assigned", "used")
        },
        "mostly": {
            "product": biggest(product_rows, lambda row: row.product, "product"),
            "model": biggest(model_rows, lambda row: model_label(row.model), "label"),
        },
        # Models under the engine's own names; anything it doesn't know is "Other models", last.
        "models": [
            {"label": label, "requests": found[0], "share_percent": percent_of(found[0], model_requests), "extra_usage_cents": found[1]}
            for label, found in sorted(models.items(), key=lambda item: (item[0] == OTHER_MODELS, -item[1][0], item[0]))
        ],
        "teams": teams,
    }


# ---- The forecast ahead ----


def _forecast_ahead(context: Context, headline: Json, teams: list[Json]) -> Json:
    """Three months by spend type, the yearly rate, spent so far this quarter and year, each
    group's change into next month, and how past forecasts did."""
    forecast, settings, month = context.forecast, context.settings, context.month
    months: list[Json] = []
    # With no whole month to project from there's no forecast yet, and a row of $0 would read as one.
    for ahead in months_ahead(forecast, settings) if forecast.ready else []:
        amounts = {kind: cents(amount) for kind, amount in ahead.by_type.items()}
        months.append(
            {
                "month": ahead.month.label,
                # None, not $0, for a type that isn't set up or has nothing saved for the month yet.
                **{
                    f"{product.replace(' ', '_')}_cents": None
                    if product in context.not_set_up or product in context.pace.waiting
                    else amounts[product]
                    for product in PRODUCTS
                },
                "company_wide_tools_cents": amounts.get(TOOLS),
                "total_cents": sum(amounts.values()),
                "known_changes_cents": cents(ahead.known_changes),
            }
        )
    next_total = _amount(months[0], "total_cents") if months else None
    on_pace = _amount(headline, "on_pace_for_cents")
    so_far = Decimal(_amount(headline, "so_far_cents")) / 100
    quarter = Month(month.year, 3 * ((month.number - 1) // 3) + 1)
    to_date: Json = {}
    for period, since in (("quarter", quarter), ("year", Month(month.year, 1))):
        spent = spent_to_date(context.workspace, settings, month, so_far, since, context.build_month)
        to_date[period] = {
            "from": spent.first.label,
            "through": headline["through"],
            "months": spent.months,
            "total_cents": cents(spent.total),
        }
    scored = forecast_accuracy(context.workspace, settings, month, context.build_month)
    waiting_on = [TYPE_LABELS[product] for product in PRODUCTS if product in context.not_set_up]
    return {
        "made_as_of": forecast.as_of.isoformat(),
        # The same as `forecast.ready`: false until a whole month with spend in it is saved.
        "ready": forecast.ready,
        "months": months,
        "three_month_total_cents": sum(_amount(row, "total_cents") for row in months) if months else None,
        "yearly_rate_cents": None if next_total is None else next_total * 12,
        # None too while a spend type has nothing saved this month: the pace then holds less than the forecast does.
        "vs_this_month": None
        if next_total is None or any(row["standing"] == NO_DATA_YET for row in _rows(headline.get("by_type")))
        else {
            "cents": next_total - on_pace,
            "percent": percent_of(next_total - on_pace, on_pace),
        },
        "lead_text": None if next_total is None else _ahead_lead(context, headline, next_total),
        # A forecast made before every stage is done holds only part of what the company will spend.
        "not_set_up_text": _ahead_leaves_out(waiting_on) if months else None,
        "to_date": to_date,
        "by_team": _next_month_by_team(context, teams) if months else [],
        # Empty until a month with a forecast saved at its start has ended.
        "accuracy": [
            {
                "month": score.month.label,
                "forecast_cents": cents(score.forecast),
                "actual_cents": cents(score.actual),
                "difference_cents": cents(score.actual) - cents(score.forecast),
                # "on" within a dollar, as everywhere a figure is set against its forecast.
                "standing": standing(cents(score.actual) - cents(score.forecast)),
                "percent": percent_of(cents(score.actual) - cents(score.forecast), cents(score.forecast)),
                "made_as_of": score.made_as_of_label,
                "with_company_wide_tools": score.with_tools,
                # The spend types both numbers hold, and whether that leaves out any the month had spend in.
                "covers": [*score.covers, *([TOOLS] if score.with_tools else [])],
                "partial": score.partial,
            }
            for score in scored
        ],
        "method": _method(context) if months else [],
    }


def _ahead_leaves_out(labels: list[str]) -> str | None:
    """Which spend types the months ahead can't hold yet, because their setup stage isn't done."""
    if not labels:
        return None
    names = [label if label == "API" or not index else label.lower() for index, label in enumerate(labels)]
    one = len(labels) == 1 and labels[0] not in PLURAL_LABELS
    return f"{_listed(names)} {'isn' if one else 'aren'}'t set up yet, so the months ahead leave {'it' if one else 'them'} out."


def _ahead_lead(context: Context, headline: Json, next_total: int) -> str:
    """Next month's forecast in one sentence: against this month's pace, and against what was
    forecast for this month, so a month already running over doesn't read as calm."""
    following = month_name(context.month.next_month())
    this = month_name(context.month)
    on_pace = _amount(headline, "on_pace_for_cents")
    move = next_total - on_pace
    share = percent_of(move, on_pace)
    paced = f"what {this} ended at" if context.closed and context.whole else f"{this}'s pace"
    waiting = [row for row in _rows(headline.get("by_type")) if row["standing"] == NO_DATA_YET]
    if waiting:
        # This month's pace is missing a type the forecast holds, so the two aren't set side by side.
        return (
            f"{following} is forecast at {cents_as_dollars(next_total)}. No {_type_names(waiting, first_capital=False)} "
            f"is saved for {this} yet, so that isn't compared with {paced}."
        )
    if abs(move) < ON_FORECAST_WITHIN_CENTS or share == 0:
        against_pace = f"level with {paced}"
    else:
        against_pace = (
            f"{cents_as_dollars(abs(move))}{'' if share is None else f' ({abs(share)}%)'} {'above' if move > 0 else 'below'} {paced}"
        )
    text = f"{following} is forecast at {cents_as_dollars(next_total)}, {against_pace}"
    saved = headline.get("forecast")
    gap = headline.get("vs_forecast")
    # Only a forecast that held all of this month's spend is a fair second yardstick.
    if isinstance(saved, dict) and isinstance(gap, dict) and not saved.get("partial") and gap.get("standing") in ("over", "under"):
        was = _amount(saved, "total_cents")
        beyond = next_total - was
        beyond_share = percent_of(beyond, was)
        if abs(beyond) >= ON_FORECAST_WITHIN_CENTS:
            text += (
                f", and {cents_as_dollars(abs(beyond))}{'' if beyond_share is None else f' ({abs(beyond_share)}%)'} "
                f"{'above' if beyond > 0 else 'below'} what was forecast for {this}"
            )
    return text + "."


def _next_month_by_team(context: Context, teams: list[Json]) -> list[Json]:
    forecast = context.forecast
    by_team: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for team, amounts in forecast.by_team.items():
        for amount in amounts.values():
            by_team[context.team_name(team)] += Decimal(cents(amount))
    changes: dict[str, list[Json]] = defaultdict(list)
    for team, change in forecast.known_changes:
        changes[context.team_name(team)].append(
            {
                "product": change.product,
                "amount_cents": cents(change.amount_usd),
                # The operator's own words, which may name someone: the team view leaves them out.
                "note": bounded(change.note) if context.show_people else "",
            }
        )
    this_month = {(str(row["team"]), str(row["kind"])): _amount(row, "on_pace_for_cents") for row in teams}
    names = {(NOT_ON_A_TEAM, KIND_NOT_ON_A_TEAM) if team == UNASSIGNED else (team, KIND_TEAM) for team in by_team} | set(this_month)
    rows: list[Json] = []
    for name, kind in names:
        if kind == KIND_TOOLS:
            ahead = sum(cents(amount) for amount in forecast.other_tools.values())
        else:
            ahead = int(by_team.get(UNASSIGNED if kind == KIND_NOT_ON_A_TEAM else name, ZERO))
        now = this_month.get((name, kind), 0)
        known = changes.get(UNASSIGNED if kind == KIND_NOT_ON_A_TEAM else name, []) if kind != KIND_TOOLS else []
        rows.append(
            {
                "team": name,
                "kind": kind,
                "this_month_on_pace_cents": now,
                "next_month_cents": ahead,
                "change_cents": ahead - now,
                "change_percent": percent_of(ahead - now, now),
                "known_changes": known[:MOST_PER_RULE],
                "known_changes_more": max(0, len(known) - MOST_PER_RULE),
                "known_changes_cents": sum(_amount(change, "amount_cents") for change in known),
            }
        )
    order = {KIND_TEAM: 0, KIND_TOOLS: 1, KIND_NOT_ON_A_TEAM: 2}
    return sorted(rows, key=lambda row: (order[str(row["kind"])], -abs(_amount(row, "change_cents")), str(row["team"])))


def _method(context: Context) -> list[str]:
    """How the forecast is made, in the engine's own sentences."""
    forecast = context.forecast
    lines = [] if PRODUCT_SEATS in context.not_set_up else ["Seats are counted at today's roster and prices."]
    for product, label in ((PRODUCT_EXTRA_USAGE, "Extra usage"), (PRODUCT_API, "API")):
        months = forecast.history.get(product, [])
        if not months:
            continue
        names = _listed([month_name(month) for month in months])
        rule = "is each team's average over" if product == PRODUCT_EXTRA_USAGE else "is each team's spend on current keys in"
        line = f"{label} {rule} {names}"
        if product in forecast.run_rate:
            line += f", with {month_name(months[-1])} counted through {short_day(forecast.run_rate[product])} and scaled to a whole month"
        lines.append(line + ".")
    if context.settings.other_ai_vendors:
        lines.append("Company-wide tools are what each was paid in the last whole month, or this month so far if that's more.")
        lines.append("A tool with nothing paid in a whole month is taken as cancelled and forecast at $0.")
        if any(
            context.settings.tool_choice(name, forecast.month).billing == YEARLY for name in context.settings.tools_counted(forecast.month)
        ):
            lines.append(
                "A tool marked as billed yearly in Settings counts a twelfth of its charge each month for twelve months, "
                "so a year holds the charge once."
            )
        left_out = [name for name in context.settings.other_ai_vendors if name not in context.settings.tools_counted(forecast.month)]
        if left_out:
            lines.append(f"{counted(len(left_out), 'tool is', 'tools are')} left out by choice in Settings and counted nowhere.")
    if forecast.known_changes:
        lines.append("Known changes are added on top.")
    lines.append("The two months after are held level, with known changes added from their month on.")
    return lines


# ---- Day by day ----


def _daily(context: Context, headline: Json, types: list[Json]) -> Json:
    """Each day's usage and the running total, for the chart of the month against its forecast.

    The running total starts from what isn't built up day by day (seats, company-wide tools,
    and spend that moved off a deleted key) so that it ends on the headline's spent so far.
    """
    pace = context.pace
    days = [(day, cents(amount)) for day, amount in pace.daily.items()]
    so_far = _amount(headline, "so_far_cents")
    running = so_far - sum(amount for _, amount in days)
    starts_at = running
    points: list[Json] = []
    for day, amount in days:
        running += amount
        points.append({"day": day.isoformat(), "usage_cents": amount, "total_cents": running})
    forecast = headline["forecast"]
    fixed = [row for row in types if row["type"] in (PRODUCT_SEATS, TOOLS)]
    return {
        "starts_at_cents": starts_at,
        "ends_at_cents": so_far,
        "days": points,
        # The forecast as a line: seats and tools from the 1st, usage building evenly to the month's end.
        # None with no forecast, and with one that covers only part of the month's spend: a line for
        # part of the spend against a running total of all of it would always read as overspending.
        "forecast_line": None
        if not isinstance(forecast, dict) or forecast["partial"]
        else {
            "starts_at_cents": sum(_amount(row, "forecast_cents") for row in fixed),
            "ends_at_cents": forecast["total_cents"],
        },
        "spikes": [
            {
                "team": spike.team,
                "from": spike.first_day.isoformat(),
                "to": spike.last_day.isoformat(),
                "peak_cents": cents(spike.peak),
                "usual_cents": cents(spike.usual),
            }
            for spike in pace.spikes
        ],
    }


# ---- Data checks ----


def _checks(context: Context) -> Json:
    """The day the data runs through, the bill check as counts, and things to fix in fixed words."""
    pace, month = context.pace, context.month
    through = min(pace.through.values()) if pace.through else None
    to_fix: list[Json] = []
    # Choices the operator made that change what's counted: nothing to fix, but worth seeing.
    to_note: list[Json] = []

    def fix(identifier: str, text: str, count: int, amount: int | None = None) -> None:
        to_fix.append({"id": identifier, "text": text, "count": count, "cents": amount})

    no_team_keys = [row for row in context.rows if row.reason == REASON_KEY_WITH_NO_TEAM]
    if no_team_keys:
        fix(
            "keys-with-no-team",
            f"{counted(len(no_team_keys), 'API key has', 'API keys have')} no team: give each a Department tag or an owner in Ramp.",
            len(no_team_keys),
            sum(cents(row.amount_usd) for row in no_team_keys),
        )
    no_team_people = {row.person for row in context.rows if row.reason == REASON_NO_TEAM_ON_PEOPLE_LIST and row.person}
    if no_team_people:
        fix(
            "people-with-no-team",
            f"{counted(len(no_team_people), 'person with spend is', 'people with spend are')} on no team: add them to the people list.",
            len(no_team_people),
            sum(cents(row.amount_usd) for row in context.rows if row.reason == REASON_NO_TEAM_ON_PEOPLE_LIST),
        )
    held = Counter((row.vendor, row.seat_type) for row in context.people_file if row.vendor)
    over_assigned = sum(
        1
        for vendor, plans in context.settings.seats.items()
        for seat_type, plan in plans.items()
        if held[(vendor, seat_type)] > plan.bought
    )
    if over_assigned:
        fix(
            "more-seats-assigned-than-paid-for",
            f"{counted(over_assigned, 'seat type has', 'seat types have')} more seats on the roster than settings say are paid for: check which is right.",
            over_assigned,
        )
    if len(set(pace.through.values())) > 1:
        fix(
            "downloads-reach-different-days",
            "The API spend and the usage export reach different days: the totals mix the two, and spikes are checked up to the earlier one.",
            1,
        )
    if context.spend.untied_unknown:
        fix("no-ramp-totals", "Ramp's totals by vendor aren't saved beside the keys, so spend on deleted keys isn't counted.", 1)
    if context.usage.covers and any(row.person == UNREADABLE_EMAIL and row.requests for row in context.usage.rows):
        fix("unreadable-addresses", "The usage export has an address the tool couldn't read, so some use has no name on it.", 1)
    if _ramp_people(context) is None:
        fix("no-people-list", "No Ramp people list is saved, so people are placed on teams from the roster alone.", 1)
    behind = (min(context.today, month.last_day) - through).days if through else None
    if through is not None and behind is not None and behind > STALE_AFTER_DAYS and context.today <= month.last_day:
        fix(
            "data-behind",
            f"The data stops at {short_day(through)}, {behind} days before this page was made: check the daily refresh and Ramp's sign-in.",
            behind,
        )

    reached = [*pace.through.values(), *([pace.tools.through] if pace.tools and pace.tools.through else [])]
    if context.closed and reached and not context.whole:
        fix(
            "month-not-saved-to-its-end",
            f"{month_name(month)} is over, and its data stops at {short_day(min(reached))}: save the month to its last day so its totals are final.",
            1,
        )
    left_out = [name for name in context.settings.other_ai_vendors if name not in context.settings.tools_counted(month)]
    for name in left_out[:MOST_LISTED]:
        to_note.append({"id": "tool-left-out", "text": f"{short_name(name, 'One tool')} is left out by choice."})
    if pace.tools is not None:
        nothing_to_spread = [
            tool.vendor
            for tool in pace.tools.vendors
            if context.settings.tool_choice(tool.vendor, month).billing == YEARLY and tool.yearly_charge is None
        ]
        for name in nothing_to_spread[:MOST_LISTED]:
            fix(
                "yearly-tool-with-no-charge-saved",
                f"{short_name(name, 'One tool')} is billed yearly and no charge to it is saved in the last twelve months, so it "
                "counts $0: save Ramp's spend by vendor for the month it was charged in.",
                1,
            )
    bills = _bill_counts(context)
    off = sum(_amount(row, "off") for row in _rows(bills["months"]))
    if off:
        fix(
            "bills-off",
            f"{counted(off, 'bill does', 'bills do')}n't match what was counted: check the seats paid for and their prices in settings.",
            off,
        )
    return {
        "made_on": context.today.isoformat(),
        "data_through": through.isoformat() if through else None,
        "through_by_source": {
            **{TYPE_LABELS[product]: day.isoformat() for product, day in sorted(pace.through.items())},
            **({COMPANY_WIDE_TOOLS: pace.tools.through.isoformat() if pace.tools.through else None} if pace.tools else {}),
        },
        "days_left": (month.last_day - through).days if through else None,
        "days_behind": behind,
        "bills": bills,
        "to_fix": to_fix,
        "to_note": to_note,
    }


def _bill_counts(context: Context) -> Json:
    needs = context.needs(BILLS)
    months: list[Json] = []
    if not needs:
        bills = read_bills(context.workspace, context.settings)
        for spend in (context.previous, context.spend):
            checks = check_bills(spend, bills, context.settings)
            if checks:
                months.append(
                    {
                        "month": spend.month.label,
                        "checked": len(checks),
                        "match": sum(1 for check in checks if check.ties is True),
                        "off": sum(1 for check in checks if check.ties is False),
                        # Lines setup hasn't reached, each with the engine's reason in `bills[].lines[].not_checked`.
                        "not_checked": sum(1 for check in checks if check.not_checked),
                        # Prepaid credits, or a month not yet counted to its end.
                        "not_judged": sum(1 for check in checks if check.ties is None and not check.not_checked),
                    }
                )
    return {"needs": needs, "months": months}
