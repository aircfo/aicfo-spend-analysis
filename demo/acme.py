"""Build Acme's workspace: a made-up company's six months of AI spend, run through the real engine.

Usage:
  python3 -m demo.acme <folder>

The public demo dashboard is made from this, so nobody's real numbers are ever on show.
Nothing here writes a dashboard number by hand. It makes the same inputs an operator would
(settings, the seat roster, bills, and one download a day from Ramp and claude.ai), saves them
the way the skill does, and then runs the engine's own pace, recommendations and dashboard
steps in the order the months happened. Every date is fixed and every "random" number comes
from a fixed seed, so the same demo comes out each time and a release can rebuild it.

The story the data tells, so each part of the page has something to show:
- June to October are whole months; November is in progress, seen on the 24th.
- The Support team's customer-facing bot went live on November 3, which pushes November over plan.
- A code-review job ran away on November 17, which shows as a one-day spike for Engineering.
- One API key was deleted in October and one was rotated in November, so some API spend
  isn't tied to a current key. One key has no owner at all.
- In August the seat recommendations ran for the first time. Acme carried out two of them
  then and a third, buying prepaid credits, from October; the page shows what they have saved
  since. More are open today.
"""

from __future__ import annotations

import csv
import io
import json
import random
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from aicfo_spend import recommendations
from aicfo_spend.dashboard import build_dashboard, write_dashboard
from aicfo_spend.errors import UserError
from aicfo_spend.months import Month
from aicfo_spend.pace import pace_of
from aicfo_spend.raw_store import (
    CLAUDE_SPEND_EXPORT,
    RAMP_API_KEYS,
    RAMP_PEOPLE,
    RAMP_PROVIDER_TOTALS,
    RAMP_VENDOR_SPEND,
    save_raw,
)
from aicfo_spend.settings import SETTINGS_FILE_NAME, load_settings
from aicfo_spend.setup_state import ON_THIS_COMPUTER, record_schedule
from aicfo_spend.workspace import PEOPLE_COLUMNS, PEOPLE_FILE_NAME, WorkspaceError, create_workspace

COMPANY = "Acme"
SEED = "acme-demo-1"
# The day the demo is "seen". Late enough in November that the month so far counts toward
# December's forecast (from the 21st) and toward the seat recommendations (from the 14th).
TODAY = date(2026, 11, 24)
FIRST_MONTH = Month(2026, 6)
THIS_MONTH = Month.of(TODAY)
# Downloads are saved daily from here on. The pace needs last month's days for its 14-day
# average and its spike check; older months only need their month-end download.
DAILY_FROM = Month(2026, 10)
# Each morning's refresh downloads the month through the day before.
REFRESH_TIME = time(13, 5, tzinfo=timezone.utc)

DOMAIN = "acme.example"
STANDARD = "standard"
PREMIUM = "premium"
BUSINESS = "business"
SEAT_PRICES = {"anthropic": {STANDARD: 30, PREMIUM: 150}, "openai": {BUSINESS: 30}}
# Seats bought and not yet given to anyone.
EMPTY_SEATS = {"anthropic": {STANDARD: 2, PREMIUM: 0}, "openai": {BUSINESS: 1}}

# The first seat recommendations, and the day two of them were carried out.
FIRST_RECOMMENDATIONS_ON = date(2026, 8, 3)
SEATS_CHANGED_ON = date(2026, 8, 5)
# The day Acme decided to buy its extra usage as prepaid credits, starting with October's.
BUNDLES_DECIDED_ON = date(2026, 9, 28)

SUPPORT_BOT_LAUNCH = date(2026, 11, 3)
REVIEW_JOB_RAN_AWAY_ON = date(2026, 11, 17)


@dataclass(frozen=True)
class Change:
    """From this month on, a person's requests a workday and extra usage a month become these."""

    since: Month
    requests: int
    extra_usd: int


@dataclass(frozen=True)
class Person:
    name: str
    team: str
    # The Claude seat held today; "" for none.
    claude_seat: str
    # How they use Claude, a key of MIXES; "" for someone who doesn't.
    mix: str = ""
    # Requests on a normal workday, and extra usage a month at October's level.
    requests: int = 0
    extra_usd: int = 0
    changes: tuple[Change, ...] = ()
    chatgpt_seat: bool = False
    email_domain: str = DOMAIN

    @property
    def email(self) -> str:
        return f"{self.name.lower().replace(' ', '.')}@{self.email_domain}"

    def level(self, month: Month) -> tuple[int, int]:
        """Requests a workday and extra usage a month, as they stand in this month."""
        level = (self.requests, self.extra_usd)
        for change in self.changes:
            if change.since <= month:
                level = (change.requests, change.extra_usd)
        return level


# Each way of using Claude, as (product, model, percent of requests), the biggest first.
MIXES: dict[str, tuple[tuple[str, str, int], ...]] = {
    "coder": (
        ("Claude Code", "claude-opus-5-5", 45),
        ("Claude Code", "claude-sonnet-5-5", 30),
        ("Chat", "claude-sonnet-5-5", 15),
        ("Claude Code", "claude-haiku-5-5", 10),
    ),
    "builder": (
        ("Chat", "claude-sonnet-5-5", 40),
        ("Cowork", "claude-sonnet-5-5", 30),
        ("Cowork", "claude-opus-5-5", 20),
        ("Claude in Chrome", "claude-haiku-5-5", 10),
    ),
    "chat": (
        ("Chat", "claude-sonnet-5-5", 65),
        ("Chat", "claude-haiku-5-5", 20),
        ("Claude in Chrome", "claude-sonnet-5-5", 10),
        ("Chat", "claude-opus-5", 5),
    ),
    "analyst": (
        ("Chat", "claude-sonnet-5-5", 45),
        ("Office Agents", "claude-sonnet-5-5", 35),
        ("Cowork", "claude-opus-5-5", 20),
    ),
}

# A request's tokens by product: uncached input, cache reads, cache writes, output.
TOKENS_PER_REQUEST = {
    "Chat": (1500, 3000, 400, 500),
    "Claude Code": (2500, 45000, 4000, 900),
    "Cowork": (2200, 18000, 2500, 800),
    "Claude in Chrome": (3000, 9000, 1200, 400),
    "Office Agents": (2600, 12000, 1500, 700),
}

AUGUST = Month(2026, 8)
SEPTEMBER = Month(2026, 9)
OCTOBER = Month(2026, 10)

PEOPLE: tuple[Person, ...] = (
    # Engineering: the heavy Claude Code users, most of them past what a Premium seat includes.
    Person("Priya Raman", "Engineering", PREMIUM, "coder", 46, 380),
    Person("Tomas Lindqvist", "Engineering", PREMIUM, "coder", 41, 290),
    Person("Amara Okonkwo", "Engineering", PREMIUM, "coder", 38, 240),
    Person("Felix Brandt", "Engineering", PREMIUM, "coder", 33, 160),
    Person("Hana Kobayashi", "Engineering", PREMIUM, "coder", 30, 120),
    Person("Dmitri Volkov", "Engineering", PREMIUM, "coder", 27, 90),
    # Moved from Standard to Premium on August 5, after which her extra usage all but stopped.
    Person("Lucia Ferreira", "Engineering", PREMIUM, "coder", 36, 480, (Change(AUGUST, 36, 30),)),
    Person("Kofi Mensah", "Engineering", PREMIUM, "coder", 24, 60),
    Person("Ingrid Solberg", "Engineering", STANDARD, "coder", 19),
    # On Standard and paying more in extra usage than Premium would cost: an open upgrade.
    Person("Rafael Dominguez", "Engineering", STANDARD, "coder", 22, 60, (Change(SEPTEMBER, 31, 210),)),
    Person("Yuki Tanabe", "Engineering", STANDARD, "coder", 17, 45),
    Person("Soren Halvorsen", "Engineering", STANDARD, "coder", 14),
    Person("Maya Goldberg", "Product", PREMIUM, "builder", 28, 40),
    Person("Arjun Mehta", "Product", STANDARD, "builder", 16),
    Person("Chloe Duval", "Product", STANDARD, "builder", 13),
    # Stopped using Claude in September and still holds the seat: an open reclaim.
    Person("Omar Farouk", "Product", STANDARD, "builder", 9, 0, (Change(SEPTEMBER, 0, 0),)),
    Person("Bianca Russo", "Sales", STANDARD, "chat", 12, chatgpt_seat=True),
    Person("Declan Ashby", "Sales", STANDARD, "chat", 8, chatgpt_seat=True),
    Person("Tessa Vandenberg", "Sales", STANDARD, "chat", 7, chatgpt_seat=True),
    Person("Jamal Whitfield", "Sales", STANDARD, "chat", 10, chatgpt_seat=True),
    Person("Sofia Petrova", "Sales", "", chatgpt_seat=True),
    Person("Nikolai Jansen", "Sales", "", chatgpt_seat=True),
    # Held a Claude seat she never used until it was taken back on August 5.
    Person("Greta Lindholm", "Sales", "", chatgpt_seat=True),
    Person("Isla Macgregor", "Marketing", STANDARD, "builder", 15, chatgpt_seat=True),
    Person("Mateo Vargas", "Marketing", STANDARD, "builder", 21, 35, chatgpt_seat=True),
    Person("Zara Hussain", "Marketing", STANDARD, "chat", 11),
    Person("Quentin Leroy", "Marketing", STANDARD, "chat", 6),
    Person("Naomi Adeyemi", "Support", STANDARD, "builder", 20, 25),
    Person("Pablo Ortega", "Support", STANDARD, "chat", 14),
    Person("Freya Nilsson", "Support", STANDARD, "chat", 12),
    Person("Darius Venn", "Support", STANDARD, "chat", 9),
    Person("Mei Fujita", "Support", STANDARD, "chat", 10),
    # Joined in October.
    Person("Callum Fraser", "Support", STANDARD, "chat", 0, 0, (Change(OCTOBER, 9, 0),)),
    Person("Helena Strauss", "Finance", STANDARD, "analyst", 18),
    Person("Tobias Okoye", "Finance", STANDARD, "analyst", 13),
    Person("Anika Bose", "Finance", STANDARD, "analyst", 8),
    # A few requests a month: someone to check in with before the seat renews.
    Person("Rosalind Pike", "Operations", STANDARD, "chat", 2),
    Person("Emeka Nwosu", "Operations", STANDARD, "analyst", 7),
    Person("Juniper Hale", "Operations", ""),
    # A Premium seat with light use and no extra usage: an open downgrade.
    Person("Eleanor Whitcombe", "Leadership", PREMIUM, "chat", 6),
    Person("Sanjay Kotwal", "Leadership", STANDARD, "chat", 1),
)
# An advisor paid outside Ramp, so only the roster knows her name and team.
ADVISOR = Person("Noor Haddad", "Leadership", STANDARD, "chat", 5)
# Left the company at the end of September. Ramp still lists him, as inactive.
FORMER = Person("Bruno Castellano", "Sales", "")
# Uses Claude through Acme's workspace but is on neither list, so the tool can't place her.
CONTRACTOR = Person("Rae Okafor", "", "", "builder", 4, 6, email_domain="partner.example")

# The Claude seats that were different before the seat changes of August 5.
SEATS_BEFORE_THE_CHANGES = {"Lucia Ferreira": STANDARD, "Greta Lindholm": STANDARD}

# Each month's level against October's, in thousandths: Acme's use of AI is growing.
REQUESTS_LEVEL = {6: 800, 7: 850, 8: 900, 9: 950, 10: 1000, 11: 1050}
EXTRA_USAGE_LEVEL = {6: 550, 7: 650, 8: 780, 9: 880, 10: 1000, 11: 1120}
API_LEVEL = {6: 600, 7: 700, 8: 800, 9: 900, 10: 1000, 11: 1050}


@dataclass(frozen=True)
class ApiKey:
    name: str
    provider: str
    # Dollars a month from each date on, the earliest first.
    rates: tuple[tuple[date, int], ...]
    owner: Person | None = None
    department_tag: str = ""
    cost_category_tag: str = ""
    # Jobs run on workdays; a product customers use runs every day.
    workdays_only: bool = False
    # The last day the key spent and Ramp listed it; after that its spend this month is still
    # in Ramp's total, tied to no key.
    last_day: date | None = None


def growing(october_usd: int) -> tuple[tuple[date, int], ...]:
    """A key whose spend follows the company's growth, given its October level."""
    return tuple((date(2026, number, 1), october_usd * level // 1000) for number, level in API_LEVEL.items())


def person_named(name: str) -> Person:
    return next(person for person in PEOPLE if person.name == name)


API_KEYS: tuple[ApiKey, ...] = (
    ApiKey(
        "prod-support-bot",
        "ANTHROPIC",
        ((date(2026, 8, 1), 120), (date(2026, 9, 1), 380), (date(2026, 10, 1), 520), (SUPPORT_BOT_LAUNCH, 1900)),
        department_tag="Support",
        cost_category_tag="Cost of revenue",
    ),
    ApiKey("prod-doc-parser", "ANTHROPIC", growing(640), owner=person_named("Felix Brandt")),
    ApiKey("eng-ci-review", "ANTHROPIC", growing(520), department_tag="Engineering", cost_category_tag="R&D", workdays_only=True),
    ApiKey("data-evals", "ANTHROPIC", growing(310), owner=person_named("Hana Kobayashi"), workdays_only=True),
    # Rotated on November 10: the old key's spend that month is no longer tied to a key.
    ApiKey(
        "marketing-content", "ANTHROPIC", growing(95), owner=person_named("Mateo Vargas"), workdays_only=True, last_day=date(2026, 11, 9)
    ),
    ApiKey("marketing-content-2", "ANTHROPIC", ((date(2026, 11, 10), 100),), owner=person_named("Mateo Vargas"), workdays_only=True),
    # Deleted on October 15.
    ApiKey("old-prototype", "ANTHROPIC", growing(260), owner=person_named("Dmitri Volkov"), last_day=date(2026, 10, 14)),
    # Nobody owns it and it has no tags, so the tool can't say whose it is or what it's for.
    ApiKey("scratch-key", "ANTHROPIC", growing(22)),
    ApiKey("prod-search-embeddings", "OPENAI", growing(410), department_tag="Engineering", cost_category_tag="Cost of revenue"),
    ApiKey("sales-call-notes", "OPENAI", growing(180), owner=person_named("Bianca Russo"), workdays_only=True),
)
# What the keys without a "Cost category" tag in Ramp are for, as the operator set it in settings.
API_COST_CATEGORIES = {
    "prod-doc-parser": "Cost of revenue",
    "data-evals": "R&D",
    "marketing-content": "Sales and marketing",
    "marketing-content-2": "Sales and marketing",
    "old-prototype": "R&D",
    "sales-call-notes": "Sales and marketing",
}
# One-off spend on a key on one day, in dollars.
ONE_OFF_SPEND = {("eng-ci-review", REVIEW_JOB_RAN_AWAY_ON): 240}

# Other AI tools Acme pays for through Ramp, in dollars a month at October's level. The last
# two aren't AI vendors: Ramp's report lists every payee, and the tool reads only those named in settings.
OTHER_AI_VENDORS = ("Cursor", "Perplexity", "Granola")
RAMP_PAYEES = {"Cursor": 480, "Perplexity": 120, "Granola": 96, "Figma": 540, "Amazon Web Services": 6200}


def build_acme_demo(folder: Path) -> Path:
    """Make Acme's workspace in folder and return its dashboard data for November."""
    workspace = folder.expanduser().resolve()
    # The page made from this is public, so nothing already in the folder may end up in it.
    if workspace.exists() and (not workspace.is_dir() or any(workspace.iterdir())):
        raise WorkspaceError(f"{workspace} is already in use, so nothing in it was changed. Build the demo in a new or empty folder.")
    create_workspace(workspace, COMPANY)
    _write_roster_and_settings(workspace, before_the_seat_changes=True)

    month = FIRST_MONTH
    while month <= THIS_MONTH:
        _save_people(workspace, month.first_day)
        # The first check of a month saves its plan, the forecast it will be measured against.
        pace_of(workspace, load_settings(workspace), month, month.first_day)
        if month == AUGUST:
            _carry_out_two_recommendations(workspace)
        if month == OCTOBER:
            _mark_done(workspace, "", recommendations.BUNDLES, BUNDLES_DECIDED_ON, "buying prepaid credits each month")
        _save_downloads(workspace, month)
        month = month.next_month()

    _write_bills(workspace)
    # Acme's morning task runs on a finance laptop; the skill records that when it sets the task up.
    record_schedule(workspace, ON_THIS_COMPUTER, TODAY)
    settings = load_settings(workspace)
    pace = pace_of(workspace, settings, THIS_MONTH, TODAY)
    alerts = workspace / "out" / THIS_MONTH.label / "alerts.txt"
    alerts.write_text("\n".join(pace.alerts or ["No alerts."]) + "\n", encoding="utf-8")
    found, _ = recommendations.find_recommendations(workspace, settings, THIS_MONTH.previous_month(), TODAY)
    ledger, _ = recommendations.add_new(recommendations.read_ledger(workspace), found)
    recommendations.write_ledger(workspace, ledger)
    return write_dashboard(workspace, THIS_MONTH, build_dashboard(workspace, settings, THIS_MONTH, TODAY))


def _carry_out_two_recommendations(workspace: Path) -> None:
    """August: the recommendations run for the first time, and Acme acts on two of them. It moves
    Lucia to Premium and takes back Greta's unused seat, buying one fewer Standard seat."""
    settings = load_settings(workspace)
    found, _ = recommendations.find_recommendations(workspace, settings, AUGUST.previous_month(), FIRST_RECOMMENDATIONS_ON)
    ledger, _ = recommendations.add_new([], found)
    recommendations.write_ledger(workspace, ledger)
    _mark_done(workspace, person_named("Lucia Ferreira").email, recommendations.UPGRADE, SEATS_CHANGED_ON, "moved to Premium")
    _mark_done(
        workspace, person_named("Greta Lindholm").email, recommendations.RECLAIM, SEATS_CHANGED_ON, "seat taken back, one fewer bought"
    )
    _write_roster_and_settings(workspace, before_the_seat_changes=False)


def _mark_done(workspace: Path, person: str, action: str, on: date, note: str) -> None:
    """Mark the open recommendation for this person and action done, as `aicfo-spend decide` does."""
    ledger = recommendations.read_ledger(workspace)
    identifier = next(item.id for item in ledger if (item.person, item.action) == (person, action))
    recommendations.write_ledger(workspace, recommendations.decide(ledger, identifier, recommendations.DONE, on, note))


def _write_roster_and_settings(workspace: Path, before_the_seat_changes: bool) -> None:
    held: dict[str, dict[str, int]] = {vendor: {seat: 0 for seat in seats} for vendor, seats in SEAT_PRICES.items()}
    roster = io.StringIO()
    writer = csv.writer(roster, lineterminator="\n")
    writer.writerow(PEOPLE_COLUMNS)
    for person in (*PEOPLE, ADVISOR):
        # Ramp knows everyone's name and team but the advisor's.
        name, team = (person.name, person.team) if person is ADVISOR else ("", "")
        claude_seat = person.claude_seat
        if before_the_seat_changes:
            claude_seat = SEATS_BEFORE_THE_CHANGES.get(person.name, claude_seat)
            # Not hired yet.
            if person.name == "Callum Fraser":
                claude_seat = ""
        if claude_seat:
            writer.writerow([person.email, name, team, "anthropic", claude_seat])
            held["anthropic"][claude_seat] += 1
        if person.chatgpt_seat:
            writer.writerow([person.email, name, team, "openai", BUSINESS])
            held["openai"][BUSINESS] += 1
    (workspace / PEOPLE_FILE_NAME).write_text(roster.getvalue(), encoding="utf-8")

    settings = {
        "company_name": COMPANY,
        "visibility": "person",
        "seats": {
            vendor: {seat: {"price_usd": price, "bought": held[vendor][seat] + EMPTY_SEATS[vendor][seat]} for seat, price in seats.items()}
            for vendor, seats in SEAT_PRICES.items()
        },
        "alerts": {"spike_multiple": 2, "spike_min_usd": 25, "over_pace_percent": 25},
        "known_changes": [
            {
                "month": "2026-12",
                "team": "Support",
                "product": "api",
                "amount_usd": 400,
                "note": "the support bot opens to every customer",
            }
        ],
        "api_cost_categories": API_COST_CATEGORIES,
        "other_ai_vendors": list(OTHER_AI_VENDORS),
        # Claude seats are billed by the year, so cutting seats saves money from this day.
        "seat_renewals": {"anthropic": "2027-03-01"},
    }
    (workspace / SETTINGS_FILE_NAME).write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")


def _write_bills(workspace: Path) -> None:
    """October's and November's bills, as the operator copies them from the vendors' invoices."""
    settings = load_settings(workspace)

    def seats_bill(vendor: str) -> str:
        return f"{sum((plan.price_usd * plan.bought for plan in settings.seats[vendor].values()), Decimal(0)):.2f}"

    # Anthropic invoices API use after the month ends; it comes to a few dollars more than Ramp's estimate.
    october_api = sum(_key_cents(key, OCTOBER.last_day) for key in API_KEYS if key.provider == "ANTHROPIC")
    lines = [
        "month,vendor,product,amount_usd,months,kind,credit_usd,charge_id,note",
        f"2026-10,anthropic,seats,{seats_bill('anthropic')},1,invoice,,ch_1041,Claude Team seats",
        f"2026-10,openai,seats,{seats_bill('openai')},1,invoice,,ch_1042,ChatGPT Business seats",
        "2026-10,anthropic,extra usage,700,1,credits,1000,ch_1043,prepaid usage credits",
        "2026-10,anthropic,extra usage,700,1,credits,1000,ch_1058,prepaid usage credits",
        f"2026-10,anthropic,api,{_dollars(october_api + 412)},1,invoice,,ch_1066,API invoice for October",
        f"2026-11,anthropic,seats,{seats_bill('anthropic')},1,invoice,,ch_1090,Claude Team seats",
        f"2026-11,openai,seats,{seats_bill('openai')},1,invoice,,ch_1091,ChatGPT Business seats",
        "2026-11,anthropic,extra usage,700,1,credits,1000,ch_1094,prepaid usage credits",
    ]
    (workspace / "bills.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _save_people(workspace: Path, day: date) -> None:
    """Ramp's people list as it stood that day."""
    users = [
        {
            "email": person.email,
            "first_name": person.name.split()[0],
            "last_name": person.name.split()[1],
            "department_name": person.team,
            "is_inactive": person is FORMER and day >= OCTOBER.first_day,
        }
        for person in (*PEOPLE, FORMER)
        if not (person.name == "Callum Fraser" and day < OCTOBER.first_day)
    ]
    content = json.dumps({"users": users, "next_page": None}).encode()
    save_raw(workspace, RAMP_PEOPLE, day, day, content, saved_at=datetime.combine(day, REFRESH_TIME))


def _save_downloads(workspace: Path, month: Month) -> None:
    """The month's downloads: one a day once daily refreshes began, else the month-end one alone."""
    last = min(month.last_day, TODAY - timedelta(days=1))
    days = [last]
    if month >= DAILY_FROM:
        days = [month.first_day + timedelta(days=offset) for offset in range((last - month.first_day).days + 1)]
    usage = _claude_usage_by_day(month)
    for day in days:
        saved_at = datetime.combine(day + timedelta(days=1), REFRESH_TIME)
        for source, content in (
            (RAMP_API_KEYS, _ramp_keys_answer(day)),
            (RAMP_PROVIDER_TOTALS, _ramp_totals_answer(day)),
            (RAMP_VENDOR_SPEND, _ramp_vendor_spend_answer(day)),
            (CLAUDE_SPEND_EXPORT, _spend_export(usage[day.day - 1])),
        ):
            save_raw(workspace, source, month.first_day, day, content, saved_at=saved_at)


def _is_workday(day: date) -> bool:
    return day.weekday() < 5


def _varied(what: str, low: int, high: int) -> int:
    """A number of thousandths between low and high that is always the same for the same thing."""
    return low + int(random.Random(f"{SEED}/{what}").random() * (high - low))


def _dollars(cents: int) -> str:
    return f"{Decimal(cents) / 100:.2f}"


def _key_day_cents(key: ApiKey, day: date) -> int:
    """What a key spent on one day."""
    if day < key.rates[0][0] or (key.last_day is not None and day > key.last_day):
        return 0
    one_off = ONE_OFF_SPEND.get((key.name, day), 0) * 100
    if key.workdays_only and not _is_workday(day):
        return one_off
    monthly_usd = [rate for since, rate in key.rates if since <= day][-1]
    usual_days = 21 if key.workdays_only else 30
    return monthly_usd * 100 * _varied(f"{key.name}/{day}", 800, 1200) // (usual_days * 1000) + one_off


def _key_cents(key: ApiKey, through: date) -> int:
    """A key's spend from the 1st of the month through this day."""
    return sum(_key_day_cents(key, date(through.year, through.month, number)) for number in range(1, through.day + 1))


def _ramp_keys_answer(through: date) -> bytes:
    """Ramp's per-key API spend for the month so far: only the keys the vendor still has."""
    keys: list[dict[str, object]] = []
    for key in API_KEYS:
        if key.last_day is not None and through > key.last_day:
            continue
        tags = [{"key": "Department", "value": key.department_tag}] if key.department_tag else []
        if key.cost_category_tag:
            tags.append({"key": "Cost category", "value": key.cost_category_tag})
        owner = key.owner
        keys.append(
            {
                "name": key.name,
                "external_id": f"apikey_{key.name}",
                "provider": key.provider,
                "status": "active",
                "tags": tags,
                "owner": {"email": owner.email, "first_name": owner.name.split()[0], "last_name": owner.name.split()[1]} if owner else None,
                "estimated_cost": {"currency": "USD", "value": _key_cents(key, through)},
            }
        )
    return json.dumps({"page": {"next": None}, "data": keys}).encode()


def _ramp_totals_answer(through: date) -> bytes:
    """Ramp's own total for each vendor, which still counts keys deleted during the month."""
    totals: dict[str, int] = {}
    for key in API_KEYS:
        totals[key.provider] = totals.get(key.provider, 0) + _key_cents(key, through)
    # Ramp gives dollars with decimals. They're written out by hand because json can only
    # write such a number from a float, and money never passes through one.
    rows = ", ".join(
        f'{{"period_start_at": null, "period_end_at": null, "provider": "{provider}", "model": null, "total_cost": {_dollars(cents)}}}'
        for provider, cents in sorted(totals.items())
    )
    return f'{{"cost": {{"effective_start_at": null, "effective_end_at": null, "data": [{rows}]}}, "usage": null}}'.encode()


def _ramp_vendor_spend_answer(through: date) -> bytes:
    """Ramp's spend by payee for the month so far. Each subscription is charged once, early in the month."""
    rows = []
    for position, (payee, october_usd) in enumerate(RAMP_PAYEES.items()):
        charged_on = 2 + position * 3
        if through.day < charged_on:
            continue
        cents = october_usd * 100 * API_LEVEL[through.month] // 1000
        payee_cell = f'{{"cell_type": "PAYEE", "name": "{payee}", "uuid": "00000000-0000-0000-0000-000000000000"}}'
        amount_cell = f'{{"cell_type": "AMOUNT", "amount": {_dollars(cents)}, "currency": "USD"}}'
        rows.append(
            f'{{"cells": [{{"cell_data": {payee_cell}, "column_key": "PAYEE"}}, '
            f'{{"cell_data": {amount_cell}, "column_key": "AMOUNT"}}], "metadata": null}}'
        )
    table = f'{{"data": [{", ".join(rows)}], "page": {{"next": null}}}}'
    return f'{{"response": {{"dataset": "spend", "table": {table}}}}}'.encode()


@dataclass
class UseSoFar:
    """One person's use of one product and model, from the 1st of the month."""

    requests: int = 0
    uncached_input: int = 0
    cache_reads: int = 0
    cache_writes: int = 0
    output: int = 0
    extra_cents: int = 0


ExportRows = dict[tuple[str, str, str], UseSoFar]  # (email, product, model) -> use so far


def _claude_usage_by_day(month: Month) -> list[ExportRows]:
    """What the claude.ai spend export would show on each day of the month, the 1st first."""
    days = [date(month.year, month.number, number) for number in range(1, month.last_day.day + 1)]
    by_day: list[ExportRows] = [{} for _ in days]
    for person in (*PEOPLE, ADVISOR, CONTRACTOR):
        requests_a_workday, extra_usd = person.level(month)
        if not person.mix or not requests_a_workday:
            continue
        email = person.email
        mix = MIXES[person.mix]
        daily_requests = [
            requests_a_workday
            * REQUESTS_LEVEL[month.number]
            * (1000 if _is_workday(day) else 150)
            * _varied(f"{email}/{day}", 600, 1400)
            // 10**9
            for day in days
        ]
        month_requests = sum(daily_requests)
        extra_cents = extra_usd * 100 * EXTRA_USAGE_LEVEL[month.number] // 1000
        # Extra usage lands on the two things the person uses most, mostly the first.
        extra_share = {0: extra_cents * 70 // 100, 1: extra_cents - extra_cents * 70 // 100}
        so_far = [UseSoFar() for _ in mix]
        requests_so_far = 0
        for index, day in enumerate(days):
            requests_so_far += daily_requests[index]
            split = _split(daily_requests[index], [percent for _, _, percent in mix], f"{email}/{day}")
            for position, (product, model, _) in enumerate(mix):
                requests = split[position]
                size = _varied(f"{email}/{day}/{product}/{model}", 700, 1300)
                uncached, cache_reads, cache_writes, output = TOKENS_PER_REQUEST[product]
                use = so_far[position]
                use.requests += requests
                use.uncached_input += requests * uncached * size // 1000
                use.cache_reads += requests * cache_reads * size // 1000
                use.cache_writes += requests * cache_writes * size // 1000
                use.output += requests * output * size // 1000
                # Spread by requests, so a month's extra usage builds up as the month's use does.
                if month_requests:
                    use.extra_cents = extra_share.get(position, 0) * requests_so_far // month_requests
                if use.requests:
                    by_day[index][(email, product, model)] = UseSoFar(
                        use.requests, use.uncached_input, use.cache_reads, use.cache_writes, use.output, use.extra_cents
                    )
    return by_day


def _split(count: int, percents: list[int], what: str) -> list[int]:
    """Share a day's requests out by percent. What rounding leaves over goes out one request at
    a time, by chance weighted the same way, so a small share still gets a request now and then."""
    shares = [count * percent // 100 for percent in percents]
    for spare in range(count - sum(shares)):
        drawn = _varied(f"{what}/spare/{spare}", 0, 100)
        position = 0
        while drawn >= percents[position]:
            drawn -= percents[position]
            position += 1
        shares[position] += 1
    return shares


EXPORT_COLUMNS = (
    "user_email",
    "account_uuid",
    "product",
    "model",
    "total_requests",
    "total_prompt_tokens",
    "total_completion_tokens",
    "total_net_spend_usd",
    "total_gross_spend_usd",
    "user_id",
    "total_uncached_input_tokens",
    "total_cache_read_tokens",
    "total_cache_write_5m_tokens",
    "total_cache_write_1h_tokens",
    "total_web_search_count",
)


def _spend_export(rows: ExportRows) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(EXPORT_COLUMNS)
    for (email, product, model), use in sorted(rows.items()):
        spend = _dollars(use.extra_cents)
        writer.writerow(
            [
                email,
                "",
                product,
                model,
                use.requests,
                use.uncached_input + use.cache_reads + use.cache_writes,
                use.output,
                spend,
                spend,
                "",
                use.uncached_input,
                use.cache_reads,
                use.cache_writes,
                0,
                0,
            ]
        )
    return buffer.getvalue().encode()


def main(argv: Sequence[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    try:
        path = build_acme_demo(Path(argv[0]))
    except UserError as error:
        print(f"Couldn't build the demo: {error}")
        return 1
    print(f"Wrote {path}")
    print(f"To make the page: python3 skills/ai-spend-analysis/scripts/build_dashboard_page.py {path.parents[2]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
