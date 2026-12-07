"""Choose which claude.ai usage exports to count, and add them up.

An export holds totals for the days it covers and no dates inside, so the days come from
the file's name, and two exports that share a day can't be summed. This picks the files
that cover the most days with no day shared, says which it left out, and counts the days
no chosen file covers.
"""

from __future__ import annotations

import csv
import io
import re
from bisect import bisect_left
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from aicfo_spend.errors import InputError
from aicfo_spend.vendors.anthropic.spend_export import (
    EMAIL,
    MOST_EMAIL_CHARACTERS,
    USAGE_COLUMNS,
    ExportUsage,
    clean_spend_export,
    parse_export_usage,
)

EXPORTS_FOLDER_NAME = "exports"
# The days an export covers, as claude.ai ends its file's name. Nothing may follow them,
# so a browser's second copy, "... (1).csv", is refused and never read as a second export.
DAYS_IN_NAME = re.compile(r"(\d{4}-\d{2}-\d{2})(?:-to-|_to_)(\d{4}-\d{2}-\d{2})\.csv$", re.IGNORECASE)
NAME_PATTERN = "<anything>-<start>-to-<end>.csv, with dates like 2026-10-01"
NAME_EXAMPLE = "spend-report-acme-2026-10-01-to-2026-10-28.csv"
MOST_SHOWN_NAME_CHARACTERS = 120


@dataclass(frozen=True)
class DatedFile:
    """An export file and the days its name says it covers, both ends included."""

    path: Path
    start: date
    end: date

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


@dataclass(frozen=True)
class ReadExport:
    """A chosen export: its days, and every row in it."""

    path: Path
    start: date
    end: date
    rows: Sequence[ExportUsage]


@dataclass(frozen=True)
class Exports:
    """The exports a card is built from, and the ones left out because they share a day with those."""

    chosen: Sequence[ReadExport]
    left_out: Sequence[DatedFile]
    start: date
    end: date
    days_covered: int
    # Days between the first chosen start and the last chosen end that no chosen file covers.
    days_missing: int


@dataclass(frozen=True)
class Tally:
    """Requests and tokens added up over some rows, by the product and model names the export gives."""

    requests: int
    # Everything a model read or wrote: uncached input, cache reads, cache writes and output.
    tokens: int
    output_tokens: int
    requests_by_product: dict[str, int]
    requests_by_model: dict[str, int]


def shown_name(path: Path) -> str:
    """A file's name as a message may show it: nothing unprintable, and not past a line's length."""
    printable = "".join(character if character.isprintable() else "?" for character in path.name)
    return printable if len(printable) <= MOST_SHOWN_NAME_CHARACTERS else printable[: MOST_SHOWN_NAME_CHARACTERS - 1] + "…"


def is_person(email: str) -> bool:
    """Whether an export row's email is a person's address.

    The reader replaces an address it can't read with a label in brackets, and claude.ai puts
    one where a row has no person behind it. Those rows count for the company, not as people.
    """
    return len(email) <= MOST_EMAIL_CHARACTERS and EMAIL.fullmatch(email) is not None


def tally(rows: Iterable[ExportUsage]) -> Tally:
    requests = tokens = output_tokens = 0
    by_product: dict[str, int] = {}
    by_model: dict[str, int] = {}
    for row in rows:
        requests += row.requests
        tokens += row.uncached_input_tokens + row.cache_read_tokens + row.cache_write_tokens + row.output_tokens
        output_tokens += row.output_tokens
        if row.requests > 0:
            by_product[row.product] = by_product.get(row.product, 0) + row.requests
            by_model[row.model] = by_model.get(row.model, 0) + row.requests
    return Tally(requests, tokens, output_tokens, by_product, by_model)


def _where_exports_go(folder: Path) -> str:
    return (
        f"Download the usage export from claude.ai, put it in {folder / EXPORTS_FOLDER_NAME}, "
        f"and keep the name claude.ai gave it, which ends in the days it covers: {NAME_PATTERN} (for example {NAME_EXAMPLE})"
    )


def dated_files(folder: Path) -> list[DatedFile]:
    """Every .csv in the folder's exports/, with the days its name gives. Other kinds of file are ignored."""
    exports_folder = folder / EXPORTS_FOLDER_NAME
    paths = sorted(path for path in exports_folder.glob("*") if path.is_file() and path.suffix.lower() == ".csv")
    if not paths:
        raise InputError(f"there are no usage exports to read. {_where_exports_go(folder)}")
    files: list[DatedFile] = []
    for path in paths:
        match = DAYS_IN_NAME.search(path.name)
        if match is None:
            raise InputError(
                f"{shown_name(path)} in {EXPORTS_FOLDER_NAME}/ doesn't end in the days it covers, and an export has no dates inside. "
                f"Rename it to {NAME_PATTERN} (for example {NAME_EXAMPLE}), or remove it if it is a second copy"
            )
        try:
            start, end = date.fromisoformat(match.group(1)), date.fromisoformat(match.group(2))
        except ValueError:
            raise InputError(f"{shown_name(path)} in {EXPORTS_FOLDER_NAME}/ has a date in its name that doesn't exist; rename it") from None
        if end < start:
            raise InputError(f"{shown_name(path)} in {EXPORTS_FOLDER_NAME}/ ends ({end}) before it starts ({start}); rename it")
        files.append(DatedFile(path, start, end))
    return files


def choose(files: Sequence[DatedFile]) -> tuple[list[DatedFile], list[DatedFile]]:
    """The files to count and the files to leave out, each in order of the days they cover.

    The chosen files cover the most days with no day shared. Between two sets that cover the
    same number of days, the one with fewer files wins, then the one whose files start
    earliest; file names settle anything still tied, so the same folder always gives the
    same answer.
    """
    ordered = sorted(files, key=lambda file: (file.end, file.start, file.path.name))
    ends = [file.end for file in ordered]

    def rank(picked: tuple[int, ...]) -> tuple[int, int, tuple[date, ...], tuple[str, ...]]:
        # Smallest is best. `picked` is in order of end, and no two picked files share a
        # day, so it is in order of start too.
        return (
            -sum(ordered[index].days for index in picked),
            len(picked),
            tuple(ordered[index].start for index in picked),
            tuple(ordered[index].path.name for index in picked),
        )

    # best[count] is the best set among the first `count` files. Adding one later file to
    # two sets keeps the better of them better, which is what lets each step build on the last.
    best: list[tuple[int, ...]] = [()]
    for index, file in enumerate(ordered):
        # A file that ends on the day this one starts shares that day, so only earlier ends fit.
        fits_after = bisect_left(ends, file.start)
        best.append(min(best[index], (*best[fits_after], index), key=rank))
    picked = set(best[-1])
    by_days = sorted(range(len(ordered)), key=lambda index: (ordered[index].start, ordered[index].end, ordered[index].path.name))
    return [ordered[index] for index in by_days if index in picked], [ordered[index] for index in by_days if index not in picked]


def read_export(file: DatedFile) -> ReadExport:
    """One export's rows, with its emails, products and models cleaned the way the spend analysis cleans them."""
    name = shown_name(file.path)
    try:
        text = file.path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise InputError(f"{name} isn't UTF-8 text, so it isn't a claude.ai usage export; remove it or export it again") from None
    except OSError:
        raise InputError(f"{name} can't be opened; check that you may read it") from None
    try:
        header = next(csv.reader(io.StringIO(text)), [])
        missing = [column for column in ("user_email", *USAGE_COLUMNS) if column not in header]
        if missing:
            raise InputError(
                f"{name} has no usage in it: it is missing the columns {missing}. "
                "Download the usage export from claude.ai again, or remove this file"
            )
        rows, _ = parse_export_usage(clean_spend_export(text, name), name)
    except csv.Error:
        raise InputError(f"{name} isn't a CSV file this tool can read; is it the claude.ai usage export?") from None
    return ReadExport(file.path, file.start, file.end, tuple(rows))


def read_exports(folder: Path) -> Exports:
    """Choose among the folder's exports and read the chosen ones. A file left out is never opened."""
    if not folder.is_dir():
        raise InputError(f"there is no folder at {folder}. Make it, then: {_where_exports_go(folder)}")
    chosen, left_out = choose(dated_files(folder))
    start, end = chosen[0].start, chosen[-1].end
    days_covered = sum(file.days for file in chosen)
    return Exports(
        chosen=tuple(read_export(file) for file in chosen),
        left_out=tuple(left_out),
        start=start,
        end=end,
        days_covered=days_covered,
        days_missing=(end - start).days + 1 - days_covered,
    )
