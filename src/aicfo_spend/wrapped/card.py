"""The card file, and the fixed rules that decide what a card says.

Everything a card can say is in a table here: the work tags, the archetypes, the styles, the
badges and the highlights. A card holds numbers and labels from these tables and one name
given on the command line, so no text from an export, a log or a session can reach it.

Nobody is ranked against anybody: every rule looks at one person's own numbers.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from aicfo_spend.errors import InputError
from aicfo_spend.names import MODEL_FAMILIES, short_name

CARD_FORMAT = 1
KIND_COMPANY = "company"
KIND_PERSON = "person"

# Where a card's numbers came from, as the card prints them.
SOURCE_EXPORT = "usage export"
SOURCE_OWNER_FILE = "owner file"
SOURCE_CLAUDE_CODE = "Claude Code"
SOURCE_COWORK_LOCAL = "Cowork on this computer"
SOURCE_CLAUDE_AI = "claude.ai"
SOURCES = (SOURCE_EXPORT, SOURCE_OWNER_FILE, SOURCE_CLAUDE_CODE, SOURCE_COWORK_LOCAL, SOURCE_CLAUDE_AI)


@dataclass(frozen=True)
class Label:
    """One entry of a fixed table: what the engine calls it, what the card calls it, and its one line."""

    id: str
    name: str
    line: str


# What a session was for. A person's own Claude picks one of these ids for each session,
# and any other answer is dropped.
WORK_TAGS = (
    Label("building", "Building software", "Writing, changing or debugging code, apps, scripts or tools"),
    Label("numbers", "Working with numbers", "Analysing data, models, spreadsheets, reports or the books"),
    Label("writing", "Writing", "Drafting or editing emails, posts, documents or decks"),
    Label("research", "Research", "Looking things up, reading sources, learning a subject"),
    Label("meetings", "Meetings and people", "Preparing for or following up on meetings, calls, hiring and feedback"),
    Label("planning", "Planning", "Strategy, priorities, plans and decisions"),
    Label("automating", "Automating", "Building or setting up something that repeats: skills, scheduled tasks, connectors, workflows"),
    Label("reviewing", "Reviewing", "Checking, critiquing or testing someone's work, including Claude's"),
    Label("design", "Design", "Layouts, visuals, slides and interfaces"),
    Label("other", "Everything else", "Work that fits none of the above"),
)
WORK_TAG_IDS = tuple(tag.id for tag in WORK_TAGS)
WORK_TAG_NAMES = {tag.id: tag.name for tag in WORK_TAGS}

FEWEST_TAGGED_SESSIONS = 20
LEADING_TAG_PERCENT = 35
GETTING_STARTED = Label("getting-started", "Just Getting Started", "The first sessions are in; the pattern comes next")
GENERALIST = Label("generalist", "The Generalist", "No one kind of work leads: Claude gets a bit of everything")
# The archetype for each work tag, when that tag holds the most sessions.
ARCHETYPE_BY_TAG = {
    "building": Label("builder", "The Builder", "Mostly here to make software"),
    "numbers": Label("analyst", "The Analyst", "Mostly here to work the numbers"),
    "writing": Label("wordsmith", "The Wordsmith", "Mostly here to get the words right"),
    "research": Label("researcher", "The Researcher", "Mostly here to find things out"),
    "meetings": Label("chief-of-staff", "The Chief of Staff", "Mostly here to be ready for the room"),
    "planning": Label("strategist", "The Strategist", "Mostly here to decide what happens next"),
    "automating": Label("automator", "The Automator", "Mostly here to make work run itself"),
    "reviewing": Label("editor", "The Editor", "Mostly here to check the work"),
    "design": Label("designer", "The Designer", "Mostly here to make it look right"),
    "other": Label("free-spirit", "The Free Spirit", "Mostly here for everything that fits no box"),
}
ARCHETYPES = (GETTING_STARTED, GENERALIST, *ARCHETYPE_BY_TAG.values())

# The thresholds below are first guesses, to be set against real use in the first trial.
ORCHESTRATOR_LAUNCHES = 50
ARCHITECT_PLAN_PERCENT = 20
MARATHON_REQUESTS = 40
MARATHONER_LONG_PERCENT = 50
# A share of sessions means little over a handful of them.
FEWEST_SESSIONS_FOR_A_SHARE = 10
SPRINTER_SESSIONS_A_DAY = 5
REGULAR_WEEKDAY_PERCENT = 60
ORCHESTRATOR = Label("orchestrator", "The Orchestrator", "Hands work to subagents and scheduled tasks")
ARCHITECT = Label("architect", "The Architect", "Plans first, then builds")
MARATHONER = Label("marathoner", "The Marathoner", "Stays with one session until it's done")
SPRINTER = Label("sprinter", "The Sprinter", "Many short sessions a day")
REGULAR = Label("regular", "The Regular", "Here most working days")
OCCASIONAL = Label("occasional", "The Occasional", "Drops in when there's a reason to")
STYLES = (ORCHESTRATOR, ARCHITECT, MARATHONER, SPRINTER, REGULAR, OCCASIONAL)

MOST_BADGES = 3
DAILY_DRIVER_REQUESTS = 100
MIXER_FAMILIES = 3
MIXER_FAMILY_PERCENT = 5
ONE_MODEL_PERCENT = 95
TOOLBOX_PRODUCTS = 4
LONG_FORM_OUTPUT_TOKENS = 1000
STREAK_DAYS = 14
NIGHT_OWL_PERCENT = 30
NIGHT_HOURS = (21, 22, 23, 0, 1, 2, 3, 4)
EARLY_BIRD_PERCENT = 30
EARLY_HOURS = (5, 6, 7)
WEEKEND_PERCENT = 25
RANGE_TAGS = 5
RANGE_TAG_PERCENT = 10
DAILY_DRIVER = Label("daily-driver", "Daily Driver", "100 or more requests a day, on average")
MODEL_MIXER = Label("model-mixer", "Model Mixer", "Three or more model families in regular use")
ONE_TRUE_MODEL = Label("one-true-model", "One True Model", "One model family for nearly everything")
FULL_TOOLBOX = Label("full-toolbox", "Full Toolbox", "Four or more Claude products used")
LONG_FORM = Label("long-form", "Long-Form", "Long answers: 1,000 or more output tokens a request")
ON_A_STREAK = Label("on-a-streak", "On a Streak", "Active 14 or more days in a row")
NIGHT_OWL = Label("night-owl", "Night Owl", "A good share of the work happens after 9pm")
EARLY_BIRD = Label("early-bird", "Early Bird", "A good share of the work happens before 8am")
WEEKEND_WARRIOR = Label("weekend-warrior", "Weekend Warrior", "A quarter or more of sessions fall on a weekend")
RANGE = Label("range", "Range", "Five or more kinds of work in regular rotation")
# In the order a card shows them; a card takes the first three that fit.
BADGES = (DAILY_DRIVER, MODEL_MIXER, ONE_TRUE_MODEL, FULL_TOOLBOX, LONG_FORM, ON_A_STREAK, NIGHT_OWL, EARLY_BIRD, WEEKEND_WARRIOR, RANGE)

# The highlights a card may carry, and the words beside each number.
HIGHLIGHT_LABELS = {
    "busiest-month": "Busiest month",
    "busiest-day": "Busiest day",
    "longest-streak": "Longest streak, in days",
    "peak-hour": "Peak hour",
    "longest-session": "Longest session, in minutes",
    "tools-used": "Built-in tools used",
    "subagents": "Subagents launched",
    "scheduled-tasks": "Scheduled tasks run",
    "skills-run": "Skills run",
    "connectors-used": "Connectors used",
    "projects": "Projects worked in",
}

# The products claude.ai's export names, as a card may name them. Any other reads "Other".
PRODUCT_CHAT = "Chat"
PRODUCT_COWORK = "Cowork"
PRODUCT_CLAUDE_CODE = "Claude Code"
# Late in 2026 claude.ai began reporting some use under this name, which is neither product alone.
PRODUCT_UNIFIED = "Chat and Cowork unified"
PRODUCT_OTHER = "Other"
KNOWN_PRODUCTS = (
    PRODUCT_CHAT,
    PRODUCT_COWORK,
    PRODUCT_CLAUDE_CODE,
    "Claude in Chrome",
    "Claude Design",
    "Office Agents",
    "Research",
    "Voice Mode",
    "Claude Tag",
)
MOST_PRODUCT_ROWS = 5
FAMILY_OTHER = "Other"
# Largest and newest first, as a card lists them.
FAMILY_NAMES = (*(family.title() for family in reversed(MODEL_FAMILIES)), FAMILY_OTHER)
# A group of people smaller than this could point at one of them, so it joins "Other".
FEWEST_PEOPLE_IN_A_ROW = 3
MIX_OTHER = "Other"

MOST_NOTES = 8
MOST_EXTRAS = 4


# A card made in the first weeks of January is last year's card.
YEAR_END_GRACE_DAYS = 31


def card_year(latest: date, asked: int | None = None) -> int:
    """The calendar year a card covers: the one asked for, or else the year it was a month before the latest day on it.

    So a card made on January 2 covers the year that just ended, not two days of the new one.
    """
    return asked if asked is not None else (latest - timedelta(days=YEAR_END_GRACE_DAYS)).year


def percent(part: int, whole: int) -> int:
    """The part as a whole percent of the whole, halves rounded up; 0 when there is no whole."""
    if whole <= 0:
        return 0
    return (200 * part + whole) // (2 * whole)


def product_name(name: str) -> str:
    return name if name in KNOWN_PRODUCTS else PRODUCT_OTHER


def model_family(model: str) -> str:
    """The model's family as a card names it, going by the family's name anywhere in the model's id."""
    lowered = model.lower()
    for family in MODEL_FAMILIES:
        if family in lowered:
            return family.title()
    return FAMILY_OTHER


def settle_products(requests_by_product: Mapping[str, int]) -> dict[str, int]:
    """Requests by the product names a card uses.

    Requests reported as "Chat and Cowork unified" are shared between Chat and Cowork in the
    proportion of the person's other Chat and Cowork requests, and count as Chat when there
    are none. Any product the engine doesn't know is added to "Other".
    """
    settled: dict[str, int] = {}
    for name, requests in requests_by_product.items():
        if name != PRODUCT_UNIFIED and requests > 0:
            shown = product_name(name)
            settled[shown] = settled.get(shown, 0) + requests
    unified = requests_by_product.get(PRODUCT_UNIFIED, 0)
    if unified > 0:
        chat, cowork = settled.get(PRODUCT_CHAT, 0), settled.get(PRODUCT_COWORK, 0)
        to_cowork = unified * cowork // (chat + cowork) if chat + cowork else 0
        if to_cowork:
            settled[PRODUCT_COWORK] = cowork + to_cowork
        if unified - to_cowork:
            settled[PRODUCT_CHAT] = chat + unified - to_cowork
    return settled


@dataclass(frozen=True)
class Usage:
    """One person's or one company's requests and tokens over a period, from an export or the Owner's file."""

    requests: int
    tokens: int
    output_tokens: int
    requests_by_product: Mapping[str, int]
    requests_by_family: Mapping[str, int]


@dataclass(frozen=True)
class Activity:
    """When a person was active, in their own time: sessions started on each day and in each hour of the day."""

    sessions_by_day: Mapping[date, int]
    sessions_by_hour: Mapping[int, int]

    @property
    def sessions(self) -> int:
        return sum(self.sessions_by_day.values())

    @property
    def active_days(self) -> int:
        return sum(1 for count in self.sessions_by_day.values() if count > 0)

    def longest_streak(self) -> int:
        longest = run = 0
        previous: date | None = None
        for day in sorted(day for day, count in self.sessions_by_day.items() if count > 0):
            run = run + 1 if previous is not None and day - previous == timedelta(days=1) else 1
            longest = max(longest, run)
            previous = day
        return longest


@dataclass(frozen=True)
class Habits:
    """How a person's sessions ran, counted from the sessions whose detail is on their computer."""

    # Sessions whose length in requests is known, and how many of those ran long.
    measured_sessions: int = 0
    long_sessions: int = 0
    # Sessions where it is known whether plan mode was used, and how many used it.
    sessions_with_mode: int = 0
    plan_sessions: int = 0
    subagents: int = 0
    scheduled_tasks: int = 0


def archetype_for(sessions_by_tag: Mapping[str, int]) -> Label | None:
    """The archetype for these tagged sessions, or None when nothing was tagged.

    A tie for the most sessions goes to the tag listed first in WORK_TAGS.
    """
    counts = {tag: sessions_by_tag.get(tag, 0) for tag in WORK_TAG_IDS}
    tagged = sum(counts.values())
    if tagged == 0:
        return None
    if tagged < FEWEST_TAGGED_SESSIONS:
        return GETTING_STARTED
    leading = max(WORK_TAG_IDS, key=lambda tag: counts[tag])
    if percent(counts[leading], tagged) < LEADING_TAG_PERCENT:
        return GENERALIST
    return ARCHETYPE_BY_TAG[leading]


def weekdays_between(start: date, end: date) -> int:
    return sum(1 for offset in range((end - start).days + 1) if (start + timedelta(days=offset)).weekday() < 5)


def style_for(habits: Habits, activity: Activity, start: date, end: date) -> Label:
    """How this person works with Claude. The first rule that fits wins."""
    if habits.subagents + habits.scheduled_tasks >= ORCHESTRATOR_LAUNCHES:
        return ORCHESTRATOR
    if (
        habits.sessions_with_mode >= FEWEST_SESSIONS_FOR_A_SHARE
        and percent(habits.plan_sessions, habits.sessions_with_mode) >= ARCHITECT_PLAN_PERCENT
    ):
        return ARCHITECT
    if (
        habits.measured_sessions >= FEWEST_SESSIONS_FOR_A_SHARE
        and percent(habits.long_sessions, habits.measured_sessions) >= MARATHONER_LONG_PERCENT
    ):
        return MARATHONER
    busy_days = sorted(count for count in activity.sessions_by_day.values() if count > 0)
    # The middle day, the lower of the two when the count is even: a typical active day.
    # A handful of sessions says nothing yet about how someone works.
    enough = activity.sessions >= FEWEST_SESSIONS_FOR_A_SHARE
    if enough and busy_days and busy_days[(len(busy_days) - 1) // 2] >= SPRINTER_SESSIONS_A_DAY:
        return SPRINTER
    active_weekdays = sum(1 for day, count in activity.sessions_by_day.items() if count > 0 and day.weekday() < 5 and start <= day <= end)
    if enough and percent(active_weekdays, weekdays_between(start, end)) >= REGULAR_WEEKDAY_PERCENT:
        return REGULAR
    return OCCASIONAL


def badges_for(
    usage: Usage | None,
    activity: Activity | None,
    sessions_by_tag: Mapping[str, int],
    days_covered: int,
) -> list[Label]:
    """The first three badges that fit, in the order BADGES lists them.

    `usage` is None when there is no export or Owner's file, and `activity` when no session's
    time is known; the badges that need one are then left out.
    """
    earned: set[str] = set()
    if usage is not None and usage.requests > 0:
        products = settle_products(usage.requests_by_product)
        family_shares = [percent(requests, usage.requests) for requests in usage.requests_by_family.values()]
        if days_covered > 0 and usage.requests >= DAILY_DRIVER_REQUESTS * days_covered:
            earned.add(DAILY_DRIVER.id)
        if sum(1 for share in family_shares if share >= MIXER_FAMILY_PERCENT) >= MIXER_FAMILIES:
            earned.add(MODEL_MIXER.id)
        if any(share >= ONE_MODEL_PERCENT for share in family_shares):
            earned.add(ONE_TRUE_MODEL.id)
        if len(products) >= TOOLBOX_PRODUCTS:
            earned.add(FULL_TOOLBOX.id)
        if usage.output_tokens >= LONG_FORM_OUTPUT_TOKENS * usage.requests:
            earned.add(LONG_FORM.id)
    if activity is not None and activity.sessions >= FEWEST_SESSIONS_FOR_A_SHARE:
        by_hour = activity.sessions_by_hour
        timed = sum(by_hour.values())
        weekend = sum(count for day, count in activity.sessions_by_day.items() if day.weekday() >= 5)
        if activity.longest_streak() >= STREAK_DAYS:
            earned.add(ON_A_STREAK.id)
        if percent(sum(by_hour.get(hour, 0) for hour in NIGHT_HOURS), timed) >= NIGHT_OWL_PERCENT:
            earned.add(NIGHT_OWL.id)
        if percent(sum(by_hour.get(hour, 0) for hour in EARLY_HOURS), timed) >= EARLY_BIRD_PERCENT:
            earned.add(EARLY_BIRD.id)
        if percent(weekend, activity.sessions) >= WEEKEND_PERCENT:
            earned.add(WEEKEND_WARRIOR.id)
    tagged = sum(sessions_by_tag.get(tag, 0) for tag in WORK_TAG_IDS)
    if sum(1 for tag in WORK_TAG_IDS if tagged and percent(sessions_by_tag.get(tag, 0), tagged) >= RANGE_TAG_PERCENT) >= RANGE_TAGS:
        earned.add(RANGE.id)
    return [badge for badge in BADGES if badge.id in earned][:MOST_BADGES]


def leading_product(requests_by_product: Mapping[str, int]) -> str | None:
    """The product a person used most, or None for someone with no requests. A tie goes to the name first in the alphabet."""
    settled = settle_products(requests_by_product)
    if not settled:
        return None
    return min(settled, key=lambda name: (-settled[name], name))


def product_mix(leading_products: Sequence[str]) -> list[tuple[str, int]]:
    """How many people used each product most, largest first, with any group under 3 people folded into "Other".

    "Other" holds at least 3 people too: while it holds fewer, the smallest named group joins it.
    """
    counts: dict[str, int] = {}
    for name in leading_products:
        counts[name] = counts.get(name, 0) + 1
    other = counts.pop(MIX_OTHER, 0)
    for name in [name for name, people in counts.items() if people < FEWEST_PEOPLE_IN_A_ROW]:
        other += counts.pop(name)
    while 0 < other < FEWEST_PEOPLE_IN_A_ROW and counts:
        smallest = min(counts, key=lambda name: (counts[name], name))
        other += counts.pop(smallest)
    rows = sorted(counts.items(), key=lambda row: (-row[1], row[0]))
    return [*rows, (MIX_OTHER, other)] if other else rows


@dataclass(frozen=True)
class Period:
    start: date
    end: date
    days_covered: int
    days_missing: int
    sources: tuple[str, ...]


@dataclass(frozen=True)
class Count:
    """One row of a breakdown: a name from a fixed table, how many, and its whole-percent share."""

    name: str
    count: int
    share: int


def counts_with_shares(count_by_name: Mapping[str, int], order: Sequence[str] | None = None, most: int | None = None) -> list[Count]:
    """Rows largest first (ties in `order`, else by name), each with its share of the whole, zero rows left out."""
    whole = sum(count for count in count_by_name.values() if count > 0)
    position = {name: index for index, name in enumerate(order or ())}
    names = sorted(
        (name for name, count in count_by_name.items() if count > 0), key=lambda name: (-count_by_name[name], position.get(name, 0), name)
    )
    return [Count(name, count_by_name[name], percent(count_by_name[name], whole)) for name in names[:most]]


@dataclass(frozen=True)
class Highlight:
    id: str
    value: str


@dataclass(frozen=True)
class Card:
    """Everything one card shows. `write_card` is the only thing that turns it into a file."""

    kind: str
    name: str
    period: Period
    # `sessions`, `requests`, `tokens`, `people_active`, `active_days`: only the ones that are known.
    totals: Mapping[str, int]
    products: Sequence[Count] = ()
    models: Sequence[Count] = ()
    work: Sequence[Count] = ()
    tagged_sessions: int = 0
    untagged_sessions: int = 0
    archetype: Label | None = None
    style: Label | None = None
    product_mix: Sequence[tuple[str, int]] = ()
    badges: Sequence[Label] = ()
    highlights: Sequence[Highlight] = ()
    extras: Sequence[tuple[str, int]] = ()
    notes: Sequence[str] = field(default_factory=tuple)


TOTAL_NAMES = ("sessions", "requests", "tokens", "people_active", "active_days")


def _label(label: Label) -> dict[str, str]:
    return {"id": label.id, "name": label.name, "line": label.line}


def _rows(rows: Sequence[Count], count_name: str) -> list[dict[str, object]]:
    return [{"name": row.name, count_name: row.count, "share": row.share} for row in rows]


def card_document(card: Card) -> dict[str, object]:
    """The card as the JSON the card file holds, refusing anything a card may not say."""
    if card.kind not in (KIND_COMPANY, KIND_PERSON):
        raise InputError(f"a card is for a {KIND_COMPANY} or a {KIND_PERSON}, not {card.kind!r}")
    if card.name and short_name(card.name, "") != card.name.strip():
        raise InputError("the name on a card is up to four plain words of 40 characters at most; leave --name out to show none")
    unknown_sources = [source for source in card.period.sources if source not in SOURCES]
    unknown_totals = [name for name in card.totals if name not in TOTAL_NAMES]
    unknown_highlights = [highlight.id for highlight in card.highlights if highlight.id not in HIGHLIGHT_LABELS]
    if unknown_sources or unknown_totals or unknown_highlights:
        raise InputError(f"a card can't hold {', '.join(map(repr, [*unknown_sources, *unknown_totals, *unknown_highlights]))}")
    if any(short_name(label, "") != label for label, _ in card.extras):
        raise InputError("each extra's label is up to four plain words of 40 characters at most")
    if any(row.name not in WORK_TAG_IDS for row in card.work):
        raise InputError("a card's kinds of work come from the engine's own list of work tags")
    if len(card.badges) > MOST_BADGES or len(card.extras) > MOST_EXTRAS or len(card.notes) > MOST_NOTES:
        raise InputError(f"a card holds at most {MOST_BADGES} badges, {MOST_EXTRAS} extras and {MOST_NOTES} notes")
    document: dict[str, object] = {
        "format": CARD_FORMAT,
        "kind": card.kind,
        "name": card.name.strip(),
        "period": {
            "start": card.period.start.isoformat(),
            "end": card.period.end.isoformat(),
            "days_covered": card.period.days_covered,
            "days_missing": card.period.days_missing,
            "sources": list(card.period.sources),
        },
        "totals": {name: card.totals[name] for name in TOTAL_NAMES if name in card.totals},
        "products": _rows(card.products, "requests"),
        "models": [{"family": row.name, "requests": row.count, "share": row.share} for row in card.models],
        "badges": [_label(badge) for badge in card.badges],
        "highlights": [{"id": item.id, "label": HIGHLIGHT_LABELS[item.id], "value": item.value} for item in card.highlights],
        "notes": list(card.notes),
    }
    if card.kind == KIND_PERSON:
        document["work"] = {
            "tags": [{"tag": row.name, "name": WORK_TAG_NAMES[row.name], "sessions": row.count, "share": row.share} for row in card.work],
            "tagged": card.tagged_sessions,
            "untagged": card.untagged_sessions,
        }
        document["archetype"] = _label(card.archetype) if card.archetype else None
        document["style"] = _label(card.style) if card.style else None
    else:
        document["product_mix"] = [{"name": name, "people": people} for name, people in card.product_mix]
        document["extras"] = [{"label": label, "value": value} for label, value in card.extras]
    return document


def write_card(card: Card, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(card_document(card), indent=2) + "\n", encoding="utf-8")
