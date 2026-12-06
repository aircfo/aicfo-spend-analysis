#!/usr/bin/env python3
"""Turn a card file into the page that shows the card and saves it as a picture.

Usage:
  python3 build_card_page.py <card.json> [--out <page.html>]

Reads a card file the engine's `wrapped` command wrote (company-card.json or my-card.json)
and writes one HTML file beside it, with the same name ending in .html: the page template
with the card's data inside it, so no number is retyped on the way. The page needs nothing
else: no font, picture or script is fetched from anywhere.
"""

from __future__ import annotations

import html
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path

TEMPLATE = Path(__file__).with_name("card_page.html")
DATA_SLOT = "__CARD_JSON__"
TITLE_SLOT = "__TITLE__"
CARD_FORMAT = 1
KIND_COMPANY = "company"
KIND_PERSON = "person"
RUN_AGAIN = "Run the engine's `wrapped` command again, then this."

# The parts the page's script reads and what each one is, as this version's engine writes them.
# The same tables are in card_page.html (PART_KINDS), and a test keeps the two alike.
TEXT, PART, PART_OR_NOTHING, LIST, ROWS = "text", "part", "part or nothing", "list", "rows"
SHARED_PARTS: dict[str, str] = {
    "name": TEXT,
    "period": PART,
    "totals": PART,
    "products": ROWS,
    "models": ROWS,
    "badges": ROWS,
    "highlights": ROWS,
    "notes": LIST,
}
PARTS_BY_KIND: dict[str, dict[str, str]] = {
    KIND_PERSON: {"work": PART, "archetype": PART_OR_NOTHING, "style": PART_OR_NOTHING},
    KIND_COMPANY: {"product_mix": ROWS, "extras": ROWS},
}
ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def refuse(reason: str) -> SystemExit:
    """The exit that stops the script with exit code 1 and one plain line saying why and what to do."""
    return SystemExit(f"build_card_page: {reason} {RUN_AGAIN}")


def fits(value: object, kind: str) -> bool:
    if kind == TEXT:
        return isinstance(value, str)
    if kind == LIST:
        return isinstance(value, list) and all(isinstance(item, str) for item in value)
    if kind == ROWS:
        return isinstance(value, list) and all(isinstance(row, dict) for row in value)
    return isinstance(value, dict) or (kind == PART_OR_NOTHING and value is None)


def parts_for(kind: str) -> dict[str, str]:
    return {**SHARED_PARTS, **PARTS_BY_KIND[kind]}


def wrong_parts(card: dict[str, object]) -> list[str]:
    """The parts that are missing or aren't the kind this version's page reads, for a card of a known kind."""
    wrong = [name for name, kind in parts_for(str(card["kind"])).items() if name not in card or not fits(card[name], kind)]
    period = card.get("period")
    if isinstance(period, dict):
        # The page prints these two days on the card, so anything that isn't a day stops here.
        wrong += [f"period.{end}" for end in ("start", "end") if not (isinstance(period.get(end), str) and ISO_DAY.fullmatch(period[end]))]
    return wrong


def checked_card(card: object, source: str = "the card file") -> dict[str, object]:
    """The card if it is what this version of the engine writes; anything else stops with what to do about it."""
    if not isinstance(card, dict):
        raise refuse(f"{source} isn't a card the engine writes.")
    # `1.0` and `True` equal 1 in Python, and neither is what the engine writes.
    if type(card.get("format")) is not int or card.get("format") != CARD_FORMAT:
        raise refuse(f"{source} isn't a card this version of the page reads (its format isn't {CARD_FORMAT}).")
    if card.get("kind") not in (KIND_COMPANY, KIND_PERSON):
        raise refuse(f"{source} is a card for neither a {KIND_COMPANY} nor a {KIND_PERSON}.")
    wrong = wrong_parts(card)
    if wrong:
        # A card from another version of the engine, or a file something else wrote: the page
        # would draw it with holes, so no page is written from it.
        raise refuse(f"{source} isn't the card this version of the page reads (missing or not as expected: {', '.join(wrong)}).")
    return card


def page_title(card: dict[str, object]) -> str:
    name = card.get("name")
    return f"{name}: a year with Claude" if isinstance(name, str) and name.strip() else "A year with Claude"


def page_from(card: object, template: str, source: str = "the card file") -> str:
    """The template with the page title and the card's data filled in."""
    head, slot, tail = template.partition(DATA_SLOT)
    if not slot or DATA_SLOT in tail:
        raise SystemExit(f"build_card_page: the template needs exactly one {DATA_SLOT}")
    checked = checked_card(card, source)
    try:
        # Every "<" in the data becomes <, which JSON reads back as "<", so no value can
        # close the <script> that holds it or open a tag of its own. A number that isn't one
        # (NaN, Infinity) isn't JSON a browser reads, and half a character can't be written to
        # a file, so both stop here.
        payload = json.dumps(checked, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
        payload.encode("utf-8")
    except ValueError:
        raise refuse(f"{source} holds a number or a character a page can't show.") from None
    return head.replace(TITLE_SLOT, html.escape(page_title(checked)), 1) + payload + tail


def read_card(card_path: Path) -> object:
    try:
        loaded: object = json.loads(card_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        raise refuse(f"couldn't read {card_path} as a card file.") from None
    return loaded


def build_page(card_path: Path, out_path: Path | None = None) -> Path:
    """Write the page for this card file, beside it unless told where, and say where it went."""
    target = out_path if out_path is not None else card_path.with_suffix(".html")
    page = page_from(read_card(card_path), TEMPLATE.read_text(encoding="utf-8"), str(card_path))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(page, encoding="utf-8")
    return target


def main(argv: Sequence[str]) -> int:
    arguments = list(argv)
    out_path: Path | None = None
    if "--out" in arguments:
        at = arguments.index("--out")
        if at + 1 >= len(arguments):
            raise SystemExit(__doc__)
        out_path = Path(arguments[at + 1]).expanduser()
        del arguments[at : at + 2]
    if len(arguments) != 1 or arguments[0].startswith("--"):
        raise SystemExit(__doc__)
    target = build_page(Path(arguments[0]).expanduser(), out_path)
    print(f"Wrote {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
