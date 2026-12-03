"""Read the claude.ai spend export: each person's extra usage beyond their seat, and their usage."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from aicfo_spend.errors import InputError


@dataclass(frozen=True)
class ExtraUsage:
    email: str
    model: str
    amount_usd: Decimal


def read_spend_export(path: Path) -> list[ExtraUsage]:
    return parse_spend_export(path.read_text(encoding="utf-8-sig"), path.name)


def parse_spend_export(text: str, label: str) -> list[ExtraUsage]:
    """Net spend per person and model, as v0.3.0 counts it. Rows that spent nothing are left out."""
    usage: list[ExtraUsage] = []
    for line_number, record in enumerate(csv.DictReader(io.StringIO(text)), start=2):
        amount = _spend(record, f"{label} line {line_number}")
        if amount == 0:
            continue
        usage.append(
            ExtraUsage(
                email=(record.get("user_email") or "").strip().lower(),
                model=(record.get("model") or "").strip(),
                amount_usd=amount,
            )
        )
    return usage


PERSON_SPEND_COLUMNS = ("user_email", "model", "total_net_spend_usd")


def spend_per_person(text: str, label: str) -> str:
    """The export cut down to each person's extra usage, which is all an earlier day's download is read for.

    The day-by-day view takes one day's export from the next, person by person, and reads
    nothing else from them, so a copy that has to stay small keeps only that. Reading the
    result gives every person the same total as reading the export, and cutting it down a
    second time changes nothing.
    """
    by_person: dict[str, list[ExtraUsage]] = {}
    for usage in parse_spend_export(text, label):
        by_person.setdefault(usage.email, []).append(usage)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(PERSON_SPEND_COLUMNS)
    for email, rows in by_person.items():
        total = sum((usage.amount_usd for usage in rows), Decimal(0))
        # A total a reader would skip or refuse (zero, or past what one row may hold) stays as its rows.
        if total != 0 and FINEST_SPEND_DIGITS <= total.adjusted() < MOST_SPEND_DIGITS:
            writer.writerow((email, "", str(total)))
        else:
            writer.writerows((email, usage.model, str(usage.amount_usd)) for usage in rows)
    return out.getvalue()


# Older exports had only the spend columns; these came later.
USAGE_COLUMNS = ("total_requests", "total_uncached_input_tokens", "total_cache_read_tokens", "total_completion_tokens")
# Every column anything here reads, token counts included. claude.ai's export carries more
# (account and user ids, gross spend, channel ids, whether someone is still a member), and
# nothing reads those. A test holds this list to the columns the readers below name.
READ_COLUMNS = (
    "user_email",
    "product",
    "model",
    "total_requests",
    "total_net_spend_usd",
    "total_uncached_input_tokens",
    "total_cache_read_tokens",
    "total_cache_write_5m_tokens",
    "total_cache_write_1h_tokens",
    "total_completion_tokens",
)


def columns_read(text: str) -> str:
    """The export with only the columns the engine reads, in the order and with the values it came with.

    The copy stored with the dashboard page keeps this in place of the whole export, so it
    carries nothing no report uses. Every reader gets the same rows from the result as from
    the export. No column is added: an export without one of the columns stays without it.
    An export that already holds nothing else comes back exactly as it was, so cutting a
    file a second time changes nothing.
    """
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return text
    kept = [position for position, column in enumerate(rows[0]) if column in READ_COLUMNS]
    if not kept or len(kept) == len(rows[0]):
        return text
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    for row in rows:
        # A short row is missing its last cells, so the ones it has keep their places.
        writer.writerow([row[position] for position in kept if position < len(row)])
    return out.getvalue()


@dataclass(frozen=True)
class ExportUsage:
    """One person's use of one product and model over the export's days, $0 extra usage included."""

    email: str
    product: str
    model: str
    requests: int
    uncached_input_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    output_tokens: int
    extra_usd: Decimal


def read_export_usage(path: Path) -> tuple[list[ExportUsage], bool]:
    """Every row of the export, and whether it has the usage columns at all."""
    return parse_export_usage(path.read_text(encoding="utf-8-sig"), path.name)


def parse_export_usage(text: str, label: str) -> tuple[list[ExportUsage], bool]:
    reader = csv.DictReader(io.StringIO(text))
    has_usage = all(column in (reader.fieldnames or []) for column in USAGE_COLUMNS)
    rows: list[ExportUsage] = []
    for line_number, record in enumerate(reader, start=2):
        where = f"{label} line {line_number}"
        rows.append(
            ExportUsage(
                email=(record.get("user_email") or "").strip().lower(),
                product=(record.get("product") or "").strip(),
                model=(record.get("model") or "").strip(),
                requests=_count(record, "total_requests", where),
                uncached_input_tokens=_count(record, "total_uncached_input_tokens", where),
                cache_read_tokens=_count(record, "total_cache_read_tokens", where),
                cache_write_tokens=_count(record, "total_cache_write_5m_tokens", where)
                + _count(record, "total_cache_write_1h_tokens", where),
                output_tokens=_count(record, "total_completion_tokens", where),
                extra_usd=_spend(record, where),
            )
        )
    return rows, has_usage


# No company's month comes near these, and a number past them can stall or break the arithmetic
# that follows: turning 1e999999999 into a whole number never finishes.
MOST_SPEND_DIGITS = 9
MOST_COUNT_DIGITS = 15
FINEST_SPEND_DIGITS = -12

# What the export's text columns hold in practice: an email address, and a short product or
# model name such as "Claude Code" or "claude-opus-4-1". Reports print these, and an agent
# reads the reports, so anything else in one of them is replaced where the file comes in.
# The email is held to plain ASCII with no spaces, and no tighter: the lists that print one
# are short, and an address replaced here can't be matched to its person's seat, which
# would make someone who uses Claude look as if they don't.
EMAIL = re.compile(r"^[A-Za-z0-9._%+'-]{1,64}@[A-Za-z0-9-]{1,63}(\.[A-Za-z0-9-]{1,63}){1,8}$")
MOST_EMAIL_CHARACTERS = 100
# claude.ai puts a label in brackets, a word or two, where a row has no person behind it.
NO_PERSON = re.compile(r"^\([A-Za-z]{1,20}( [A-Za-z]{1,20}){0,2}\)$")
# Up to six words: claude.ai names a product "Chat and Cowork unified", and at three words that
# became "(other)" and hid a large share of a company's use. The 40 characters overall, and
# the plain alphabet, are what keep a sentence out; the word count only has to fit real names.
MOST_NAME_WORDS = 6
NAME = re.compile(r"^[A-Za-z0-9._:/()-]{1,40}( [A-Za-z0-9._:/()-]{1,40}){0,%d}$" % (MOST_NAME_WORDS - 1))
MOST_NAME_CHARACTERS = 40
NAME_COLUMNS = ("product", "model")
# What stands in for a value that isn't one of those. Each passes its own column's rule.
UNREADABLE_EMAIL = "(unreadable address)"
OTHER_NAME = "(other)"


def clean_spend_export(text: str, label: str) -> str:
    """The export as it's safe to save: refused if a later command couldn't read it, its odd text replaced.

    Run where a file comes in, so one that saves can never break a report, and so nothing but
    an email address or a short name reaches what the reports print. A number that can't be
    read refuses the file, in words that name the line and never quote it. An email or a name
    that isn't plain doesn't: one odd address shouldn't cost a company its month, so that
    value alone is replaced and the row's numbers stay. A file with nothing to replace comes
    back exactly as it was.
    """
    if "\x00" in text:
        raise InputError(f"{label} holds a character no spend export has (a NUL); export it from claude.ai again")
    parse_spend_export(text, label)
    parse_export_usage(text, label)
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return text
    header = rows[0]
    replaced = False
    for row in rows[1:]:
        for position, column in enumerate(header):
            if position >= len(row):
                break
            value = row[position].strip()
            if not value:
                continue
            if column == "user_email" and not _is_email(value) and not NO_PERSON.fullmatch(value):
                row[position], replaced = UNREADABLE_EMAIL, True
            elif column in NAME_COLUMNS and not _is_name(value):
                row[position], replaced = OTHER_NAME, True
    if not replaced:
        return text
    cleaned = io.StringIO()
    csv.writer(cleaned, lineterminator="\n").writerows(rows)
    return cleaned.getvalue()


def _is_name(name: str) -> bool:
    return len(name) <= MOST_NAME_CHARACTERS and "//" not in name and NAME.fullmatch(name) is not None


def _is_email(email: str) -> bool:
    return len(email) <= MOST_EMAIL_CHARACTERS and EMAIL.fullmatch(email) is not None


def _number(record: dict[str, str], column: str) -> Decimal | None:
    """A column's value as a number, zero when blank; None for anything that isn't a finite number."""
    raw = record.get(column)
    text = raw.strip() if isinstance(raw, str) else ""
    try:
        number = Decimal(text or "0")
    except (ArithmeticError, ValueError):
        return None
    return number if number.is_finite() else None


def _count(record: dict[str, str], column: str, where: str) -> int:
    number = _number(record, column)
    if number is None or number < 0 or number.adjusted() >= MOST_COUNT_DIGITS or number != number.to_integral_value():
        raise InputError(f"{where} has a {column} that isn't a count: a whole number, 0 or more, with at most {MOST_COUNT_DIGITS} digits")
    return int(number)


def _spend(record: dict[str, str], where: str) -> Decimal:
    amount = _number(record, "total_net_spend_usd")
    if amount is None:
        raise InputError(f"{where} has a spend that isn't a number")
    if amount == 0:
        # Zero can be written with any exponent, and 0e-999999999 printed in full is a gigabyte of zeros.
        return Decimal(0)
    if not FINEST_SPEND_DIGITS <= amount.adjusted() < MOST_SPEND_DIGITS:
        raise InputError(f"{where} has a spend that isn't a number of dollars a company could spend in a month")
    return amount
