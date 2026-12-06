#!/usr/bin/env python3
"""Turn the engine's dashboard data into the page to publish.

Usage:
  python3 build_dashboard_page.py <folder> [YYYY-MM]

Reads <folder>/out/<month>/dashboard.json, which `aicfo-spend dashboard` writes, and
writes <folder>/out/<month>/dashboard.html, the page template with that data inside it, so
no number is retyped on the way. Beside it goes aircfo-logo.png, which the page shows and
is published with it. Without a month, it uses the newest month that has dashboard data.
"""

from __future__ import annotations

import html
import json
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path

TEMPLATE = Path(__file__).with_name("dashboard_page.html")
LOGO = Path(__file__).with_name("aircfo-logo.png")
DATA_SLOT = "__DASHBOARD_JSON__"
TITLE_SLOT = "__TITLE__"
DROP_OFFS_SLOT = "__DROP_OFFS__"
ROSTER_FILE_NAME = "roster.json"
RUN_AGAIN = "Run the engine's `dashboard` again, then this."

# The parts the page's script reads and what each one is, as this version's engine writes them.
# The same table is in dashboard_page.html (SECTION_KINDS), and a test keeps the two alike.
PART, PART_OR_NOTHING, LIST, ROWS = "part", "part or nothing", "list", "rows"
SECTION_KINDS: dict[str, str] = {
    "about": PART,
    "headline": PART,
    "teams": PART,
    "spend": PART,
    "savings": PART,
    "counts": PART,
    "checks": PART,
    "forecast_ahead": PART,
    "forecast": PART,
    "seat_types": PART,
    "daily": PART,
    "actions": PART,
    "setup": PART,
    "people_names": PART,
    "usage": PART_OR_NOTHING,
    "people": PART_OR_NOTHING,
    "tools_settings": PART_OR_NOTHING,
    "history": ROWS,
    "notes": LIST,
}


def wrong_sections(dashboard: dict[str, object]) -> list[str]:
    """The parts that are missing or aren't the kind this version's page reads."""

    def fits(name: str, kind: str) -> bool:
        if name not in dashboard:
            return False
        value = dashboard[name]
        if kind in (LIST, ROWS):
            return isinstance(value, list) and (kind == LIST or all(isinstance(row, dict) for row in value))
        return isinstance(value, dict) or (kind == PART_OR_NOTHING and value is None)

    return [name for name, kind in SECTION_KINDS.items() if not fits(name, kind)]


def drop_offs_on(folder: Path) -> bool:
    """Whether the skill has proven the page's inbox rule, which it records in roster.json.

    Anything but a plain `"drop_offs": true` leaves the control off: with no rule, every
    viewer could read a dropped file.
    """
    try:
        roster: object = json.loads((folder / ROSTER_FILE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(roster, dict) and roster.get("drop_offs") is True


def build_page(dashboard: object, template: str, drop_offs: bool = False) -> str:
    """The template with the page title, the data and the drop-offs switch filled in."""
    template = template.replace(DROP_OFFS_SLOT, "yes" if drop_offs else "no")
    head, slot, tail = template.partition(DATA_SLOT)
    if not slot or DATA_SLOT in tail:
        raise SystemExit(f"build_dashboard_page: the template needs exactly one {DATA_SLOT}")
    if not isinstance(dashboard, dict):
        raise SystemExit(f"build_dashboard_page: the dashboard data isn't what the engine writes. {RUN_AGAIN}")
    about = dashboard.get("about")
    company = about.get("company") if isinstance(about, dict) else ""
    title = html.escape(f"{company} AI spend" if isinstance(company, str) and company else "AI spend")
    try:
        # Every "<" in the data becomes <, which JSON reads back as "<", so no value can
        # close the <script> that holds it. A number that isn't one (NaN, Infinity) isn't JSON
        # a browser reads, and half a character can't be written to a file, so both stop here.
        payload = json.dumps(dashboard, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
        payload.encode("utf-8")
    except ValueError:
        raise SystemExit(f"build_dashboard_page: the dashboard data holds a number or a character a page can't show. {RUN_AGAIN}") from None
    return head.replace(TITLE_SLOT, title, 1) + payload + tail


def read_dashboard(source: Path) -> object:
    """The engine's data as it wrote it; anything else stops with what to do about it."""
    try:
        loaded: object = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SystemExit(f"build_dashboard_page: couldn't read {source}. {RUN_AGAIN}") from None
    if not isinstance(loaded, dict):
        raise SystemExit(f"build_dashboard_page: {source} isn't what the engine writes. {RUN_AGAIN}")
    wrong = wrong_sections(loaded)
    if wrong:
        # Data from another version of the engine, or a file something else wrote: the page
        # would draw it with holes, so no page is written from it.
        raise SystemExit(
            f"build_dashboard_page: {source} isn't the dashboard data this version of the page reads "
            f"(missing or not as expected: {', '.join(wrong)}). {RUN_AGAIN}"
        )
    return loaded


def dashboard_data(folder: Path, month: str | None) -> Path:
    if month:
        path = folder / "out" / month / "dashboard.json"
        if not path.is_file():
            raise SystemExit(f"build_dashboard_page: no {path}; run the engine's `dashboard {month}` first")
        return path
    found = sorted((folder / "out").glob("*/dashboard.json"))
    if not found:
        raise SystemExit(f"build_dashboard_page: no dashboard data in {folder / 'out'}; run the engine's `dashboard` first")
    return found[-1]


def main(argv: Sequence[str]) -> int:
    if not 1 <= len(argv) <= 2:
        raise SystemExit(__doc__)
    folder = Path(argv[0]).expanduser()
    source = dashboard_data(folder, argv[1] if len(argv) == 2 else None)
    page = build_page(read_dashboard(source), TEMPLATE.read_text(encoding="utf-8"), drop_offs_on(folder))
    target = source.with_name("dashboard.html")
    target.write_text(page, encoding="utf-8")
    # A file of its own rather than inside the page: Claude reads the whole page before each
    # daily publish, and the logo would be a third of it.
    shutil.copyfile(LOGO, source.with_name(LOGO.name))
    print(f"Wrote {target}, and {LOGO.name} beside it")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
