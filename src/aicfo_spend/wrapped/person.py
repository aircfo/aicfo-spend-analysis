"""Building one person's own card from what their own run has: the digest, the tags and the Owner's file.

Every input is optional, and at least one must give something:

- the digest and its counts (`wrapped sessions` writes both), for sessions on this computer;
- tags files, for the work tag of each of those sessions and of each claude.ai conversation;
- the Owner's file, for exact requests and tokens across every product.

Which source wins:

- Requests, tokens, products and models come from the Owner's file alone when there is one.
  Without it, requests, tokens and models are Claude Code's from this computer, and no
  product rows are shown. The two are never added.
- A session is counted once. A Cowork task can be both on this computer and in the claude.ai
  list, and the two share nothing but a date. So on each day, as many of the conversations
  the tags file marks as Cowork tasks as there are Cowork sessions on this computer that day
  are taken to be those same sessions (the first ones in the tags file) and are left out,
  tag included. A conversation not marked as a Cowork task is a chat, which is never on the
  computer, and is always counted: the first run on real data matched chats against Cowork
  sessions by day alone and left out many real chats.
- Style needs to know when the person was active, so a card from the Owner's file alone has
  no style, where the rules would otherwise call everyone The Occasional.

Nothing from a session reaches the card but counts: the card holds no title, no request text,
no email and no name of a tool, connector, skill or project.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path

from aicfo_spend.errors import InputError
from aicfo_spend.names import MONTH_NAMES
from aicfo_spend.wrapped import card
from aicfo_spend.wrapped.card import Activity, Card, Habits, Highlight, Label, Period, Usage
from aicfo_spend.wrapped.sessions import COUNTS_FILE_NAME, SessionCounts, read_counts
from aicfo_spend.wrapped.shapes import DIGEST_FILE_NAME, Conversation, OwnerFile, SessionRow, Tags, read_digest, read_owner_file, read_tags

CARD_FILE_NAME = "my-card.json"
OUT_FOLDER_NAME = "out"
WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

# The sentences a card's notes are made of. Only numbers are filled in.
NOTE_CHAT_NOT_COUNTED = "Chat on the web and phone isn't counted: this card was built from this computer alone."
NOTE_CHAT_SESSIONS_NOT_COUNTED = "Sessions in Chat on the web and phone aren't counted; requests and tokens cover every product."
NOTE_UNTAGGED = "{untagged} of {sessions} sessions were not tagged."
NOTE_DROPPED = "{dropped} rows in the tags files were left out: each named a session or a tag that isn't on the list."
NOTE_CLAUDE_CODE_ONLY = "Requests and tokens cover Claude Code on this computer only."
NOTE_PORTRAIT = "The archetype is a portrait drawn from tags a model chose, not a measurement."
NOTE_DAYS_MISSING = "{days} days in the period are missing from the Owner's exports."
NOTE_COUNTED_ONCE = (
    "{conversations} Cowork tasks listed on claude.ai shared a day with Cowork sessions on this computer and were counted once."
)
NOTE_HISTORY_DAYS = (
    "{days} days whose session logs are gone come from Claude Code's running history: they count toward active days, not requests."
)

SAME_TAGS_FILE_TWICE = "the same tags file was given twice, which would count its conversations twice. Give each file once"
TAGS_OLDER_THAN_SESSIONS = (
    "{name} was made before the list of sessions was last written, so its tags may belong to other sessions. "
    "Tag the sessions in sessions.json again, then run this again"
)
NOTE_OTHER_YEARS = "{conversations} claude.ai conversations dated in another year, or after today, were left off."

OTHER_YEAR = (
    "the list of sessions in this folder is for {listed}, not {asked}. "
    "Run `aicfo-spend wrapped <folder> sessions --year {asked}` first, tag those sessions, then run this again"
)

NOTHING_TO_READ = (
    "there is nothing to build a card from yet. Run `aicfo-spend wrapped <folder> sessions` first to list the sessions on this computer, "
    "or give a tags file from claude.ai with --tags, or the file from your plan's Owner with --owner-file"
)


def _counted_conversations(conversations: Sequence[Conversation], rows: Sequence[SessionRow]) -> list[Conversation]:
    """The claude.ai conversations that aren't taken to be Cowork sessions already on this computer. See the module's docstring."""
    cowork_left: dict[date, int] = {}
    for row in rows:
        if row.source == card.SOURCE_COWORK_LOCAL and not row.scheduled:
            cowork_left[row.day] = cowork_left.get(row.day, 0) + 1
    counted: list[Conversation] = []
    for conversation in conversations:
        if conversation.cowork and cowork_left.get(conversation.day, 0) > 0:
            cowork_left[conversation.day] -= 1
        else:
            counted.append(conversation)
    return counted


def _activity(rows: Sequence[SessionRow], conversations: Sequence[Conversation], counts: SessionCounts | None) -> Activity:
    by_day: dict[date, int] = {}
    by_hour: dict[int, int] = {}
    for row in rows:
        by_day[row.day] = by_day.get(row.day, 0) + 1
        by_hour[row.hour] = by_hour.get(row.hour, 0) + 1
    for conversation in conversations:
        by_day[conversation.day] = by_day.get(conversation.day, 0) + 1
        if conversation.hour is not None:
            by_hour[conversation.hour] = by_hour.get(conversation.hour, 0) + 1
    if counts is not None:
        for day, sessions in counts.history_sessions_by_day.items():
            by_day[day] = by_day.get(day, 0) + sessions
        for hour, sessions in counts.history_sessions_by_hour.items():
            by_hour[hour] = by_hour.get(hour, 0) + sessions
    return Activity({day: sessions for day, sessions in by_day.items() if sessions > 0}, by_hour)


def _habits(rows: Sequence[SessionRow]) -> Habits:
    measured = [row.requests for row in rows if row.requests is not None]
    with_mode = [row.plan_mode for row in rows if row.plan_mode is not None]
    return Habits(
        measured_sessions=len(measured),
        long_sessions=sum(1 for requests in measured if requests >= card.MARATHON_REQUESTS),
        sessions_with_mode=len(with_mode),
        plan_sessions=sum(1 for planned in with_mode if planned),
        subagents=sum(row.subagents for row in rows),
        scheduled_tasks=sum(1 for row in rows if row.scheduled),
    )


def _usage(owner: OwnerFile) -> Usage:
    by_family: dict[str, int] = {}
    for model, requests in owner.requests_by_model.items():
        family = card.model_family(model)
        by_family[family] = by_family.get(family, 0) + requests
    return Usage(owner.requests, owner.tokens, owner.output_tokens, owner.requests_by_product, by_family)


def _hour_words(hour: int) -> str:
    return f"{hour % 12 or 12}{'am' if hour < 12 else 'pm'}"


def _busiest_month(owner: OwnerFile | None, activity: Activity, one_year: bool) -> str | None:
    """The month with the most requests, where the Owner's file splits them by month; else the month with the most sessions."""
    by_month: dict[tuple[int, int], int] = {}
    periods = owner.periods if owner is not None else ()
    if len(periods) >= 2 and all((period.start.year, period.start.month) == (period.end.year, period.end.month) for period in periods):
        for period in periods:
            in_month = (period.start.year, period.start.month)
            by_month[in_month] = by_month.get(in_month, 0) + period.requests
    else:
        for day, sessions in activity.sessions_by_day.items():
            by_month[(day.year, day.month)] = by_month.get((day.year, day.month), 0) + sessions
    if not by_month or max(by_month.values()) <= 0:
        return None
    year, month = min(by_month, key=lambda key: (-by_month[key], key))
    return MONTH_NAMES[month - 1] if one_year else f"{MONTH_NAMES[month - 1]} {year}"


def _highlights(
    rows: Sequence[SessionRow], activity: Activity, habits: Habits, counts: SessionCounts | None, owner: OwnerFile | None, one_year: bool
) -> list[Highlight]:
    """The highlights that are known, in the order the card lists them. Every value is made of numbers and date words."""
    values: dict[str, str] = {}
    busiest_month = _busiest_month(owner, activity, one_year)
    if busiest_month is not None:
        values["busiest-month"] = busiest_month
    if activity.sessions > 0:
        by_day = activity.sessions_by_day
        busiest = min(by_day, key=lambda day: (-by_day[day], day))
        values["busiest-day"] = f"{WEEKDAY_NAMES[busiest.weekday()]}, {MONTH_NAMES[busiest.month - 1]} {busiest.day}"
        values["longest-streak"] = f"{activity.longest_streak():,}"
    by_hour = {hour: sessions for hour, sessions in activity.sessions_by_hour.items() if sessions > 0}
    if by_hour:
        values["peak-hour"] = _hour_words(min(by_hour, key=lambda hour: (-by_hour[hour], hour)))
    numbers = {
        "tools-used": len({tool for row in rows for tool, uses in row.tools.items() if uses > 0}),
        "subagents": habits.subagents,
        "scheduled-tasks": habits.scheduled_tasks,
        "skills-run": counts.skills_run if counts else 0,
        "projects": counts.projects if counts else 0,
    }
    values.update({name: f"{number:,}" for name, number in numbers.items() if number > 0})
    return [Highlight(name, values[name]) for name in card.HIGHLIGHT_LABELS if name in values]


def _notes(
    *,
    owner: OwnerFile | None,
    has_claude_ai: bool,
    has_sessions: bool,
    sessions: int,
    untagged: int,
    dropped: int,
    shows_claude_code_requests: bool,
    archetype: Label | None,
    counted_once: int,
    other_years: int,
    history_days: int,
) -> list[str]:
    notes: list[str] = []
    if not has_claude_ai and has_sessions:
        notes.append(NOTE_CHAT_SESSIONS_NOT_COUNTED if owner is not None else NOTE_CHAT_NOT_COUNTED)
    if untagged > 0:
        notes.append(NOTE_UNTAGGED.format(untagged=f"{untagged:,}", sessions=f"{sessions:,}"))
    if dropped > 0:
        notes.append(NOTE_DROPPED.format(dropped=f"{dropped:,}"))
    if shows_claude_code_requests:
        notes.append(NOTE_CLAUDE_CODE_ONLY)
    if archetype is not None:
        notes.append(NOTE_PORTRAIT)
    if owner is not None and owner.days_missing > 0:
        notes.append(NOTE_DAYS_MISSING.format(days=f"{owner.days_missing:,}"))
    if counted_once > 0:
        notes.append(NOTE_COUNTED_ONCE.format(conversations=f"{counted_once:,}"))
    if other_years > 0:
        notes.append(NOTE_OTHER_YEARS.format(conversations=f"{other_years:,}"))
    if history_days > 0:
        notes.append(NOTE_HISTORY_DAYS.format(days=f"{history_days:,}"))
    return notes[: card.MOST_NOTES]


def _summary(built: Card, path: Path, by_source: Mapping[str, str]) -> str:
    lines = ["Built your card" + (f", {built.name.strip()}." if built.name.strip() else ".")]
    lines.append(f"Covers {built.period.start.isoformat()} to {built.period.end.isoformat()}.")
    totals = [f"{built.totals[name]:,} {name.replace('_', ' ')}" for name in card.TOTAL_NAMES if name in built.totals]
    if totals:
        lines.append("Totals: " + ", ".join(totals) + ".")
    for source in built.period.sources:
        lines.append(f"From {source}: {by_source[source]}.")
    if built.archetype is not None:
        lines.append(f"Archetype: {built.archetype.name}. {built.archetype.line}.")
    elif built.products:
        lines.append(f"No sessions were tagged, so there is no archetype. Most used product: {built.products[0].name}.")
    else:
        lines.append("No sessions were tagged, so there is no archetype.")
    lines.append(f"Style: {built.style.name}. {built.style.line}." if built.style else "No style: that needs sessions or conversations.")
    lines.append("Badges: " + ", ".join(badge.name for badge in built.badges) + "." if built.badges else "No badges this time.")
    if built.untagged_sessions:
        lines.append(f"{built.untagged_sessions:,} of {built.totals.get('sessions', 0):,} sessions were not tagged.")
    lines.append(f"Wrote {path}.")
    return "\n".join(lines)


def run_me(folder: Path, name: str = "", owner_file: Path | None = None, tags: Sequence[Path] = (), year: int | None = None) -> str:
    """Reads `<folder>/sessions.json` if present, the tags files and the Owner's file; writes `<folder>/out/my-card.json`; returns the summary."""
    digest_path = folder / DIGEST_FILE_NAME
    rows = read_digest(digest_path) if digest_path.is_file() else []
    counts = read_counts(folder / COUNTS_FILE_NAME) if digest_path.is_file() else None
    if len({path.resolve() for path in tags}) < len(tags):
        raise InputError(SAME_TAGS_FILE_TWICE)
    # Only the sessions marked for tagging take a tag: a scheduled run tagged anyway must not reach the archetype.
    to_tag = [row.id for row in rows if row.to_tag]
    for path in tags:
        # Session ids are positions in the list, so tags made for an earlier list would land on other sessions.
        if digest_path.is_file() and path.is_file() and path.stat().st_mtime < digest_path.stat().st_mtime:
            if read_tags([path], to_tag).tag_by_session:
                raise InputError(TAGS_OLDER_THAN_SESSIONS.format(name=path.name))
    read = read_tags(list(tags), to_tag) if tags else Tags({}, (), 0)
    owner = read_owner_file(owner_file) if owner_file is not None else None

    # A card is one calendar year: a conversation listed from any other year is left out.
    # A date after today is a mistake in the tags file, and must not pick the year for everything else.
    listed = [found for found in read.conversations if found.day <= date.today()]
    latest = [conversation.day for conversation in listed] + ([owner.end] if owner else [])
    if rows:
        # The list of sessions was already cut to one year, and the rest of the card follows it.
        this_year: int | None = rows[-1].day.year
        if year is not None and year != this_year:
            raise InputError(OTHER_YEAR.format(asked=year, listed=this_year))
    else:
        this_year = card.card_year(max(latest), year) if latest else year
    in_year = [found for found in listed if found.day.year == this_year]
    conversations = _counted_conversations(in_year, rows)
    activity = _activity(rows, conversations, counts)
    if owner is None and activity.sessions == 0:
        raise InputError(NOTHING_TO_READ)

    sessions = len(rows) + len(conversations)
    sessions_by_tag: dict[str, int] = {}
    for tag in [*read.tag_by_session.values(), *(conversation.tag for conversation in conversations)]:
        sessions_by_tag[tag] = sessions_by_tag.get(tag, 0) + 1
    tagged = sum(sessions_by_tag.values())

    code_sessions = sum(1 for row in rows if row.source == card.SOURCE_CLAUDE_CODE)
    cowork_sessions = len(rows) - code_sessions
    history_days = len(counts.history_sessions_by_day) if counts else 0
    by_source: dict[str, str] = {}
    if owner is not None:
        by_source[card.SOURCE_OWNER_FILE] = f"{owner.requests:,} requests and {owner.tokens:,} tokens, every product included"
    if code_sessions or history_days:
        by_source[card.SOURCE_CLAUDE_CODE] = f"{code_sessions:,} sessions" + (
            f", and {history_days:,} more active days from its running history" if history_days else ""
        )
    if cowork_sessions:
        by_source[card.SOURCE_COWORK_LOCAL] = f"{cowork_sessions:,} sessions"
    if read.conversations:
        by_source[card.SOURCE_CLAUDE_AI] = f"{len(conversations):,} conversations counted of {len(read.conversations):,} listed"

    days = sorted(activity.sessions_by_day)
    start = min([*days[:1], *([owner.start] if owner else [])])
    end = max([*days[-1:], *([owner.end] if owner else [])])
    period = Period(
        start=start,
        end=end,
        days_covered=owner.days_covered if owner else (end - start).days + 1,
        days_missing=owner.days_missing if owner else 0,
        sources=tuple(source for source in card.SOURCES if source in by_source),
    )

    usage = _usage(owner) if owner is not None else None
    totals: dict[str, int] = {}
    if activity.sessions > 0:
        totals["sessions"] = sessions
        totals["active_days"] = activity.active_days
    shows_claude_code_requests = usage is None and counts is not None and code_sessions > 0
    family_requests: Mapping[str, int] = {}
    if usage is not None:
        totals["requests"], totals["tokens"] = usage.requests, usage.tokens
        family_requests = usage.requests_by_family
    elif counts is not None and shows_claude_code_requests:
        totals["requests"], totals["tokens"] = counts.requests, counts.tokens
        family_requests = counts.requests_by_family

    habits = _habits(rows)
    archetype = card.archetype_for(sessions_by_tag)
    built = Card(
        kind=card.KIND_PERSON,
        name=name,
        period=period,
        totals=totals,
        products=card.counts_with_shares(card.settle_products(usage.requests_by_product), most=card.MOST_PRODUCT_ROWS) if usage else (),
        models=card.counts_with_shares(family_requests, order=card.FAMILY_NAMES),
        work=card.counts_with_shares(sessions_by_tag, order=card.WORK_TAG_IDS),
        tagged_sessions=tagged,
        untagged_sessions=sessions - tagged,
        archetype=archetype,
        style=card.style_for(habits, activity, days[0], days[-1]) if activity.sessions > 0 else None,
        badges=card.badges_for(usage, activity if activity.sessions > 0 else None, sessions_by_tag, period.days_covered),
        highlights=_highlights(rows, activity, habits, counts, owner, one_year=start.year == end.year),
        notes=_notes(
            owner=owner,
            has_claude_ai=bool(read.conversations),
            has_sessions=activity.sessions > 0,
            sessions=sessions,
            untagged=sessions - tagged,
            dropped=read.dropped,
            shows_claude_code_requests=shows_claude_code_requests,
            archetype=archetype,
            counted_once=len(in_year) - len(conversations),
            other_years=len(read.conversations) - len(in_year),
            history_days=history_days,
        ),
    )
    path = folder / OUT_FOLDER_NAME / CARD_FILE_NAME
    card.write_card(built, path)
    return _summary(built, path, by_source)
