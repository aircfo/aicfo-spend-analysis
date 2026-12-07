"""Build the company card from claude.ai usage exports, and each person's own file for their card.

The card names no person: it holds totals, shares and counts of people. A person's numbers
leave this run only in that person's own file, and only when the Owner asks for those files.
No dollar amount is written anywhere.
"""

from __future__ import annotations

import json
from pathlib import Path

from aicfo_spend.errors import InputError
from aicfo_spend.names import MONTH_NAMES, counted, short_name
from aicfo_spend.vendors.anthropic.spend_export import ExportUsage
from aicfo_spend.wrapped import card
from aicfo_spend.wrapped.exports import Exports, is_person, read_exports, shown_name, tally
from aicfo_spend.wrapped.shapes import OwnerFile, OwnerPeriod, write_owner_file

CARD_FILE_NAME = "company-card.json"
OUT_FOLDER_NAME = "out"
PEOPLE_FOLDER_NAME = "people"
EXTRAS_FILE_NAME = "extras.json"
# Past this a number is no count of anything a company did in a year.
MOST_EXTRA_VALUE = 10**15

# Everything a company card's notes can say. Only numbers are filled in.
NOTE_HOW_COUNTED = "Requests and tokens are as claude.ai's usage export counts them."
NOTE_REACH = "A claude.ai usage export reaches back about 90 days, so earlier use is counted only where an export was saved."
NOTE_DAYS_MISSING = "{days} between the first and last day are in no export, so their use isn't counted."
NOTE_LEFT_OUT = "{files} shared days with the exports counted and were left out, so no day is counted twice."
NOTE_NO_PERSON = "Some use had no person's address beside it: it is in the totals and not in the count of people."


def _settled_products(requests_by_product: dict[str, int]) -> list[card.Count]:
    """The company's products as the card lists them: at most five rows that still add up to every request."""
    settled = card.settle_products(requests_by_product)
    if len(settled) > card.MOST_PRODUCT_ROWS:
        named = sorted((name for name in settled if name != card.PRODUCT_OTHER), key=lambda name: (-settled[name], name))
        kept = named[: card.MOST_PRODUCT_ROWS - 1]
        folded = {name: settled[name] for name in kept}
        folded[card.PRODUCT_OTHER] = sum(settled.values()) - sum(folded.values())
        settled = folded
    return card.counts_with_shares(settled, most=card.MOST_PRODUCT_ROWS)


def _busiest_month(exports: Exports) -> list[card.Highlight]:
    """The month with the most requests, when the exports can tell months apart.

    That takes every chosen file lying within one calendar month, and two or more months.
    Left out when two months tie, and when the exports reach a month of the same name in
    two years, since the card shows the month's name alone.
    """
    requests_by_month: dict[tuple[int, int], int] = {}
    for export in exports.chosen:
        if (export.start.year, export.start.month) != (export.end.year, export.end.month):
            return []
        month = (export.start.year, export.start.month)
        requests_by_month[month] = requests_by_month.get(month, 0) + sum(row.requests for row in export.rows)
    most = max(requests_by_month.values())
    busiest = [month for month, requests in requests_by_month.items() if requests == most]
    one_year_each = len({number for _, number in requests_by_month}) == len(requests_by_month)
    if len(requests_by_month) < 2 or most == 0 or len(busiest) != 1 or not one_year_each:
        return []
    return [card.Highlight("busiest-month", MONTH_NAMES[busiest[0][1] - 1])]


def read_extras(folder: Path) -> list[tuple[str, int]]:
    """The Owner's own lines for the card from extras.json, or none when there is no such file."""
    path = folder / EXTRAS_FILE_NAME
    shape = (
        f'{EXTRAS_FILE_NAME} is a list of up to {card.MOST_EXTRAS} lines like {{"label": "Skills shared", "value": 12}}: '
        "a label of up to four plain words (40 characters at most) and a whole number, 0 or more"
    )
    try:
        listed: object = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        raise InputError(f"{EXTRAS_FILE_NAME} can't be read as JSON. {shape}") from None
    if not isinstance(listed, list) or len(listed) > card.MOST_EXTRAS:
        raise InputError(f"{shape}. Fix it or remove the file")
    extras: list[tuple[str, int]] = []
    for position, line in enumerate(listed, start=1):
        label, value = (
            (line.get("label"), line.get("value")) if isinstance(line, dict) and set(line) == {"label", "value"} else (None, None)
        )
        if not isinstance(label, str) or not label.strip() or short_name(label, "") != label.strip():
            raise InputError(f"line {position} of {EXTRAS_FILE_NAME} has no label the card can show. {shape}")
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= MOST_EXTRA_VALUE:
            raise InputError(f"line {position} of {EXTRAS_FILE_NAME} has a value that isn't a whole number, 0 or more. {shape}")
        extras.append((label.strip(), value))
    return extras


def _rows_by_person(exports: Exports) -> dict[str, list[ExportUsage]]:
    by_person: dict[str, list[ExportUsage]] = {}
    for export in exports.chosen:
        for row in export.rows:
            if is_person(row.email):
                by_person.setdefault(row.email, []).append(row)
    return by_person


def build_company_card(exports: Exports, name: str, extras: list[tuple[str, int]]) -> card.Card:
    every_row = [row for export in exports.chosen for row in export.rows]
    company = tally(every_row)
    people = {email: tally(rows) for email, rows in _rows_by_person(exports).items()}
    leading = [card.leading_product(person.requests_by_product) for person in people.values()]
    requests_by_family: dict[str, int] = {}
    for model, requests in company.requests_by_model.items():
        family = card.model_family(model)
        requests_by_family[family] = requests_by_family.get(family, 0) + requests

    notes = [NOTE_HOW_COUNTED]
    if exports.days_missing:
        notes.append(NOTE_DAYS_MISSING.format(days=counted(exports.days_missing, "day", "days")))
    if exports.left_out:
        notes.append(NOTE_LEFT_OUT.format(files=counted(len(exports.left_out), "export file", "export files")))
    if any(row.requests > 0 and not is_person(row.email) for row in every_row):
        notes.append(NOTE_NO_PERSON)
    notes.append(NOTE_REACH)

    return card.Card(
        kind=card.KIND_COMPANY,
        name=name,
        period=card.Period(exports.start, exports.end, exports.days_covered, exports.days_missing, (card.SOURCE_EXPORT,)),
        totals={
            "requests": company.requests,
            "tokens": company.tokens,
            "people_active": sum(1 for person in people.values() if person.requests > 0),
        },
        products=_settled_products(company.requests_by_product),
        models=card.counts_with_shares(requests_by_family, order=card.FAMILY_NAMES),
        product_mix=card.product_mix([product for product in leading if product is not None]),
        # Every badge rule is a threshold for one person's use, so none is given to a company in this version.
        badges=(),
        highlights=_busiest_month(exports),
        extras=extras,
        notes=notes,
    )


def owner_files(exports: Exports) -> list[OwnerFile]:
    """One file's worth of numbers for each person in the chosen exports, holding that person's rows and no one else's."""
    files: list[OwnerFile] = []
    for email, rows in sorted(_rows_by_person(exports).items()):
        person = tally(rows)
        periods = [
            OwnerPeriod(export.start, export.end, sum(row.requests for row in export.rows if row.email == email))
            for export in exports.chosen
        ]
        files.append(
            OwnerFile(
                email=email,
                start=exports.start,
                end=exports.end,
                days_covered=exports.days_covered,
                days_missing=exports.days_missing,
                requests=person.requests,
                tokens=person.tokens,
                output_tokens=person.output_tokens,
                requests_by_product=person.requests_by_product,
                requests_by_model=person.requests_by_model,
                periods=periods,
            )
        )
    return files


def _write_people_files(exports: Exports, people_folder: Path) -> int:
    files = owner_files(exports)
    for owner_file in files:
        # The reader's rule for an address already keeps these out; a file's name is the last place to find out it didn't.
        if "/" in owner_file.email or "\\" in owner_file.email:
            raise InputError("an email address in the exports can't be used as a file's name, so no people files were written")
    if people_folder.is_dir():
        # A person who is in no export any more must not keep a file from an earlier run.
        for stale in people_folder.glob("*.json"):
            stale.unlink()
    for owner_file in files:
        write_owner_file(owner_file, people_folder / f"{owner_file.email}.json")
    return len(files)


def run_company(folder: Path, name: str = "", people_files: bool = False) -> str:
    """Builds <folder>/out/company-card.json (and the people files when asked); returns the plain-words summary the CLI prints."""
    exports = read_exports(folder)
    company_card = build_company_card(exports, name, read_extras(folder))
    # Checked before anything is written, so a name the card refuses leaves the folder as it was.
    card.card_document(company_card)
    out_folder = folder / OUT_FOLDER_NAME
    card_path = out_folder / CARD_FILE_NAME
    card.write_card(company_card, card_path)

    lines = [f"Usage exports counted ({len(exports.chosen)}):"]
    lines += [f"  {shown_name(export.path)}: {export.start} to {export.end}" for export in exports.chosen]
    if exports.left_out:
        lines.append(f"Left out, because they share days with those ({len(exports.left_out)}):")
        lines += [f"  {shown_name(file.path)}: {file.start} to {file.end}" for file in exports.left_out]
    lines.append(
        f"{exports.start} to {exports.end}: {counted(exports.days_covered, 'day', 'days')} covered, "
        f"{counted(exports.days_missing, 'day', 'days')} in between with no export."
    )
    totals = company_card.totals
    lines.append(
        f"{totals['requests']:,} requests and {totals['tokens']:,} tokens from "
        f"{counted(totals['people_active'], 'person', 'people')} with at least one request."
    )
    lines.append(f"Company card written to {card_path}")
    if people_files:
        people_folder = out_folder / PEOPLE_FOLDER_NAME
        written = _write_people_files(exports, people_folder)
        lines.append(
            f"{counted(written, 'person file', 'people files')} written to {people_folder}, each named for its person's email. "
            "Each holds one person's own numbers: give it to that person and nobody else."
        )
    else:
        # Files from an earlier run no longer match this card's exports, and each is one person's numbers left lying about.
        stale = sorted((out_folder / PEOPLE_FOLDER_NAME).glob("*.json"))
        for left_over in stale:
            left_over.unlink()
        if stale:
            lines.append(
                f"Removed {counted(len(stale), 'person file', 'people files')} an earlier run wrote. Ask for them again with --people-files."
            )
    return "\n".join(lines)
