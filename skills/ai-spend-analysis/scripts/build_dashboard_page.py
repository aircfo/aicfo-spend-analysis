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
    about = dashboard.get("about") if isinstance(dashboard, dict) else None
    company = about.get("company") if isinstance(about, dict) else ""
    title = html.escape(f"{company} AI spend" if company else "AI spend")
    # Every "<" in the data becomes <, which JSON reads back as "<", so no value can
    # close the <script> that holds it.
    payload = json.dumps(dashboard, ensure_ascii=False).replace("<", "\\u003c")
    return head.replace(TITLE_SLOT, title, 1) + payload + tail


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
    page = build_page(json.loads(source.read_text(encoding="utf-8")), TEMPLATE.read_text(encoding="utf-8"), drop_offs_on(folder))
    target = source.with_name("dashboard.html")
    target.write_text(page, encoding="utf-8")
    # A file of its own rather than inside the page: Claude reads the whole page before each
    # daily publish, and the logo would be a third of it.
    shutil.copyfile(LOGO, source.with_name(LOGO.name))
    print(f"Wrote {target}, and {LOGO.name} beside it")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
