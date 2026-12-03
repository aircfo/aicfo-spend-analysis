"""Load and check a workspace's settings file, aicfo-spend.json.

The file is JSON rather than TOML because Python 3.10, the oldest version the
tool supports, can't read TOML without an add-on package.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

from aicfo_spend.errors import UserError
from aicfo_spend.months import Month

SETTINGS_FILE_NAME = "aicfo-spend.json"

Visibility = Literal["team", "person"]
VISIBILITIES: tuple[Visibility, ...] = ("team", "person")

TOP_LEVEL_KEYS = (
    "company_name", "visibility", "seats", "alerts", "known_changes", "api_cost_categories", "other_ai_vendors",
    "seat_renewals",
)
KNOWN_CHANGE_KEYS = ("month", "team", "product", "amount_usd", "note")
# The usage products a known change can move; seats follow the people file instead.
KNOWN_CHANGE_PRODUCTS = ("extra usage", "api")
SEAT_PLAN_KEYS = ("price_usd", "bought")
ALERT_KEYS = ("spike_multiple", "spike_min_usd", "over_pace_percent")

Billing = Literal["monthly", "yearly"]
BILLINGS: tuple[Billing, ...] = ("monthly", "yearly")
TOOL_CHOICE_KEYS = ("included", "billing", "from")
TOOL_KEYS = ("name", *TOOL_CHOICE_KEYS, "earlier")


class SettingsError(UserError):
    """A problem with the settings file."""


@dataclass(frozen=True)
class SeatPlan:
    price_usd: Decimal
    bought: int


@dataclass(frozen=True)
class AlertThresholds:
    spike_multiple: Decimal = Decimal("2")
    spike_min_usd: Decimal = Decimal("25")
    over_pace_percent: Decimal = Decimal("25")


@dataclass(frozen=True)
class KnownChange:
    """Something the operator expects that history can't show, like a new project's API key."""

    month: Month
    team: str
    product: str
    # Negative for a cut, such as a key being retired.
    amount_usd: Decimal
    note: str


@dataclass(frozen=True)
class ToolChoice:
    """What the operator chose for one company-wide tool: whether it counts, and how it's billed."""

    included: bool = True
    # "yearly" spreads each charge over the twelve months from the one it was paid in.
    billing: Billing = "monthly"
    # The first month the choice applies to; None for every month. A choice never reaches
    # back before the month it was made in, so a month that has ended reads as it did.
    start: Month | None = None


@dataclass(frozen=True)
class Settings:
    company_name: str = ""
    visibility: Visibility = "person"
    # vendor -> seat type -> plan, e.g. seats["anthropic"]["premium"]
    seats: Mapping[str, Mapping[str, SeatPlan]] = field(default_factory=dict)
    alerts: AlertThresholds = field(default_factory=AlertThresholds)
    known_changes: tuple[KnownChange, ...] = ()
    # API key name, in lower case -> what its spend is for. A "Cost category" tag on the key in Ramp wins.
    api_cost_categories: Mapping[str, str] = field(default_factory=dict)
    # Other AI vendors paid through Ramp, named as Ramp names the payee, such as "Cursor".
    other_ai_vendors: tuple[str, ...] = ()
    # Vendor name -> the choices made for it, for the vendors that have any. A vendor with
    # none counts in every month and is billed monthly.
    tool_choices: Mapping[str, tuple[ToolChoice, ...]] = field(default_factory=dict)
    # vendor -> the day its seats next renew, when the operator knows it; a seat cut on yearly
    # billing saves money only from then.
    seat_renewals: Mapping[str, date] = field(default_factory=dict)

    def tool_choice(self, vendor: str, month: Month) -> ToolChoice:
        """The choice in force for a vendor in a month: the newest one that had begun by then."""
        begun = [choice for choice in self.tool_choices.get(vendor, ()) if choice.start is None or choice.start <= month]
        if not begun:
            return ToolChoice()
        # A choice for every month is the oldest there can be.
        return max(begun, key=lambda choice: (choice.start is not None, choice.start or month))

    def tools_counted(self, month: Month) -> tuple[str, ...]:
        """The vendors whose spend counts in a month, in the order settings name them."""
        return tuple(name for name in self.other_ai_vendors if self.tool_choice(name, month).included)


def load_settings(workspace: Path) -> Settings:
    path = workspace / SETTINGS_FILE_NAME
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise SettingsError(
            f"no settings file at {path}. Run `aicfo-spend init {workspace}` to create one."
        ) from None
    try:
        # Dollar amounts stay exact: 25.10 is read as Decimal("25.10"), never a float.
        raw: object = json.loads(text, parse_float=Decimal)
    except json.JSONDecodeError as error:
        raise SettingsError(
            f"{path} isn't valid JSON (line {error.lineno}, column {error.colno}): {error.msg}"
        ) from None
    return parse_settings(raw)


def parse_settings(raw: object) -> Settings:
    top = _object(raw, "the settings file")
    _reject_unknown_keys(top, TOP_LEVEL_KEYS, "the settings file")
    tools = _other_ai_vendors(top.get("other_ai_vendors", []))
    return Settings(
        company_name=_text(top.get("company_name", ""), "company_name"),
        visibility=_visibility(top.get("visibility", "person")),
        seats=_seats(top.get("seats", {})),
        alerts=_alerts(top.get("alerts", {})),
        known_changes=_known_changes(top.get("known_changes", [])),
        api_cost_categories={
            key.strip().lower(): _text(category, f"api_cost_categories.{key}").strip()
            for key, category in _object(top.get("api_cost_categories", {}), "api_cost_categories").items()
        },
        other_ai_vendors=tuple(name for name, _ in tools),
        tool_choices={name: choices for name, choices in tools if choices},
        seat_renewals=_seat_renewals(top.get("seat_renewals", {})),
    )


def _seat_renewals(value: object) -> dict[str, date]:
    renewals: dict[str, date] = {}
    for vendor, day in _object(value, "seat_renewals").items():
        where = f"seat_renewals.{vendor}"
        try:
            renewals[vendor.strip().lower()] = date.fromisoformat(_text(day, where))
        except ValueError:
            raise SettingsError(f"{where} must be the day the seats renew, like 2027-03-01, not {day!r}") from None
    return renewals


def _other_ai_vendors(value: object) -> list[tuple[str, tuple[ToolChoice, ...]]]:
    """Each vendor named, with the choices made for it. An item is a name, or an object with
    the name and what was chosen: {"name": "Cursor", "billing": "yearly", "from": "2026-11"}."""
    if not isinstance(value, list):
        raise SettingsError('other_ai_vendors must be a list of vendor names, like ["Cursor", "Perplexity"]')
    tools: list[tuple[str, tuple[ToolChoice, ...]]] = []
    for number, item in enumerate(value, start=1):
        where = f"other_ai_vendors item {number}"
        if isinstance(item, dict):
            fields = _object(item, where)
            _reject_unknown_keys(fields, TOOL_KEYS, where)
            name = _text(fields.get("name"), f"{where}.name").strip()
            earlier = fields.get("earlier", [])
            if not isinstance(earlier, list):
                raise SettingsError(f"{where}.earlier must be a list of the choices made before, like [ {{ ... }} ]")
            choices = [_tool_choice(fields, where)]
            for position, before in enumerate(earlier, start=1):
                before_where = f"{where}.earlier item {position}"
                before_fields = _object(before, before_where)
                _reject_unknown_keys(before_fields, TOOL_CHOICE_KEYS, before_where)
                choices.append(_tool_choice(before_fields, before_where))
            starts = [choice.start for choice in choices]
            if len(set(starts)) != len(starts):
                raise SettingsError(f"{where} has two choices that start in the same month; keep one for each month")
            tools.append((name, tuple(choices)))
        else:
            tools.append((_text(item, where).strip(), ()))
    names = [name for name, _ in tools]
    if any(name.lower() in ("anthropic", "openai") for name in names):
        raise SettingsError("other_ai_vendors is for vendors besides Anthropic and OpenAI, which the tool already reads")
    seen: set[str] = set()
    for name in names:
        # Ramp's payees are matched whatever their case, so two spellings would count one vendor twice.
        if name.casefold() in seen:
            raise SettingsError(f"other_ai_vendors lists {name!r} twice; list each vendor once")
        seen.add(name.casefold())
    return tools


def _tool_choice(fields: Mapping[str, object], where: str) -> ToolChoice:
    included = fields.get("included", True)
    if not isinstance(included, bool):
        raise SettingsError(f"{where}.included must be true or false, without quotes")
    billing = fields.get("billing", "monthly")
    start: Month | None = None
    if "from" in fields:
        month_text = _text(fields["from"], f"{where}.from")
        try:
            start = Month.parse(month_text)
        except UserError:
            raise SettingsError(f"{where}.from must be a month like 2026-11, not {month_text!r}") from None
    for known in BILLINGS:
        if billing == known:
            return ToolChoice(included, known, start)
    raise SettingsError(f'{where}.billing must be "monthly" or "yearly", not {billing!r}')


def _object(value: object, where: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise SettingsError(f"{where} must be a JSON object, like {{ ... }}")
    return {str(key): item for key, item in value.items()}


def _reject_unknown_keys(values: Mapping[str, object], allowed: tuple[str, ...], where: str) -> None:
    unknown = sorted(set(values) - set(allowed))
    if unknown:
        raise SettingsError(
            f"{where} has unexpected keys {unknown}; the keys it can have are {list(allowed)}"
        )


def _text(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise SettingsError(f"{where} must be text in quotes")
    return value


def _visibility(value: object) -> Visibility:
    for visibility in VISIBILITIES:
        if value == visibility:
            return visibility
    raise SettingsError(f'visibility must be "team" or "person", not {value!r}')


def _money(value: object, where: str) -> Decimal:
    # bool is a subclass of int in Python, so true/false must be ruled out first.
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        raise SettingsError(f"{where} must be a dollar amount, like 25 or 25.00")
    amount = Decimal(value)
    if amount < 0:
        raise SettingsError(f"{where} can't be negative")
    return amount


def _positive(value: object, where: str) -> Decimal:
    amount = _money(value, where)
    if amount == 0:
        raise SettingsError(f"{where} must be more than 0")
    return amount


def _seat_count(value: object, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise SettingsError(f"{where} must be a whole number of seats, 0 or more")
    return value


def _seats(value: object) -> dict[str, dict[str, SeatPlan]]:
    # Names are matched without regard to case, so "Anthropic" in settings meets "anthropic" in people.csv.
    seats: dict[str, dict[str, SeatPlan]] = {}
    for vendor, plans in _object(value, "seats").items():
        where_vendor = f"seats.{vendor}"
        vendor_plans = seats.setdefault(vendor.strip().lower(), {})
        for seat_type, plan in _object(plans, where_vendor).items():
            where = f"{where_vendor}.{seat_type}"
            fields = _object(plan, where)
            _reject_unknown_keys(fields, SEAT_PLAN_KEYS, where)
            if "price_usd" not in fields or "bought" not in fields:
                raise SettingsError(f"{where} needs both price_usd and bought")
            vendor_plans[seat_type.strip().lower()] = SeatPlan(
                price_usd=_money(fields["price_usd"], f"{where}.price_usd"),
                bought=_seat_count(fields["bought"], f"{where}.bought"),
            )
    return seats


def _alerts(value: object) -> AlertThresholds:
    fields = _object(value, "alerts")
    _reject_unknown_keys(fields, ALERT_KEYS, "alerts")
    defaults = AlertThresholds()
    return AlertThresholds(
        spike_multiple=_positive(fields.get("spike_multiple", defaults.spike_multiple), "alerts.spike_multiple"),
        spike_min_usd=_money(fields.get("spike_min_usd", defaults.spike_min_usd), "alerts.spike_min_usd"),
        over_pace_percent=_positive(
            fields.get("over_pace_percent", defaults.over_pace_percent), "alerts.over_pace_percent"
        ),
    )


def _known_changes(value: object) -> tuple[KnownChange, ...]:
    if not isinstance(value, list):
        raise SettingsError("known_changes must be a list, like [ { ... } ]")
    changes = []
    for number, item in enumerate(value, start=1):
        where = f"known_changes item {number}"
        fields = _object(item, where)
        _reject_unknown_keys(fields, KNOWN_CHANGE_KEYS, where)
        month_text = _text(fields.get("month"), f"{where}.month")
        try:
            month = Month.parse(month_text)
        except UserError:
            raise SettingsError(f"{where}.month must be a month like 2026-11, not {month_text!r}") from None
        product = fields.get("product")
        if product not in KNOWN_CHANGE_PRODUCTS:
            raise SettingsError(f'{where}.product must be "api" or "extra usage", not {product!r}')
        amount = fields.get("amount_usd")
        # bool is a subclass of int in Python, so true/false must be ruled out first.
        if isinstance(amount, bool) or not isinstance(amount, (int, Decimal)):
            raise SettingsError(f"{where}.amount_usd must be a dollar amount, like 300 or -120.50")
        changes.append(KnownChange(
            month=month,
            team=_text(fields.get("team"), f"{where}.team").strip(),
            product=str(product),
            amount_usd=Decimal(amount),
            note=_text(fields.get("note", ""), f"{where}.note"),
        ))
    return tuple(changes)
