#!/usr/bin/env python3
"""Write the engine's people.csv from the seats roster people edit.

Usage:
  python3 roster_to_people.py <folder> <seat roster rows> [--compare <claude.ai spend export>]

The roster is the seat roster in the dashboard page's Settings, one row per person: name, email, team, and a
seat per vendor. <seat roster rows> is the folder ArtifactData's `list` saves them into with
`out_dir`, one file per person, as it comes:

  {"name": "Pat Lee", "email": "pat@acme.com", "team": "Sales", "anthropic": "standard", "openai": "none"}

It can also be one JSON file of rows: {"rows": [{"name", "email", "team", "seats": {...}}]}.

This writes <folder>/people.csv: one row per seat held. The rows are read as something
anyone with edit access may have written: a row that isn't a plain email, name and team is
left out and counted when it holds no seat (a name or team that isn't plain is left blank, and the seat kept), and
no value from such a row is printed. A seat type the settings file doesn't price, or a
seat on a row without a plain email, refuses the write, naming at most who holds it and never
the value, and people.csv stays as it was. Name and team are written only where the engine can't get them from
Ramp's newest people list: for someone Ramp doesn't know, or a team that differs from
Ramp's. That way a team changed in Ramp still flows through for everyone else.

With --compare, it also lists who the roster gives a Claude seat but the export doesn't
show using Claude, and who the export shows but the roster lacks. The export lists everyone
who used Claude in its period, $0 included, so no member list is needed.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

NO_SEAT = {"", "no account", "none", "no seat"}
# Every other field of a seat roster row is a vendor's seat.
ROW_FIELDS = {"name", "email", "team"}
PEOPLE_COLUMNS = ("email", "name", "team", "vendor", "seat_type")

# The rows come from the page's database, where anyone with edit access can write anything,
# and what this script writes and prints is read by the engine and by an agent. So a row
# counts only if it looks like a roster row: a plain email (the same shape the engine holds a
# spend export's to), and a name and a team that are a few plain words. Anything else is left
# out and counted, and nothing from it is ever printed.
EMAIL = re.compile(r"^[A-Za-z0-9._%+'-]{1,64}@[A-Za-z0-9-]{1,63}(\.[A-Za-z0-9-]{1,63}){1,8}$")
MOST_EMAIL_CHARACTERS = 100
MOST_NAME_CHARACTERS = 60
MOST_NAME_WORDS = 5
MOST_TEAM_CHARACTERS = 40
MOST_TEAM_WORDS = 4
NAME_PUNCTUATION = set(" .'-")
TEAM_PUNCTUATION = set(" .'-&/")
# An agent reads these lines, so a list of people stops here.
MOST_LISTED = 10

NOT_A_PERSON = "aren't a person with a plain email address"
ODD_NAME = "have a name or a team that isn't a few plain words; their seats were kept and that name or team left blank"
TWICE = "repeat someone already on the roster"


class RosterError(Exception):
    """Something in the roster to fix before people.csv can be written."""


def is_email(value: str) -> bool:
    return len(value) <= MOST_EMAIL_CHARACTERS and EMAIL.fullmatch(value) is not None


def is_plain(value: str, most_characters: int, most_words: int, punctuation: set[str]) -> bool:
    """True for a few words of letters and digits; an empty value is plain too."""
    if len(value) > most_characters or len(value.split()) > most_words:
        return False
    return all(character.isalnum() or character in punctuation for character in value)


def _holds_a_seat(row: dict[object, object]) -> bool:
    seats = row.get("seats")
    return isinstance(seats, dict) and any(_text(value).lower() not in NO_SEAT for value in seats.values())


def people_rows(
    roster: object, priced: dict[str, set[str]], ramp_people: dict[str, tuple[str, str]]
) -> tuple[list[dict[str, str]], list[str]]:
    """people.csv's rows, and a plain summary of what they hold and what was left out.

    priced maps each vendor to the seat types settings has prices for; ramp_people maps a
    lowercase email to (name, team) from Ramp's newest people list. A team Ramp already has
    is taken as it is; any other has to be a few plain words.
    """
    rows = roster.get("rows") if isinstance(roster, dict) else None
    if not isinstance(rows, list):
        raise RosterError('the roster file should hold {"rows": [ ... ]}')
    ramp_teams = {team.casefold() for _, team in ramp_people.values() if team}
    left_out: Counter[str] = Counter()
    unpriced: list[str] = []
    seats_nobody_holds = 0
    out: list[dict[str, str]] = []
    held: Counter[tuple[str, str]] = Counter()
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            left_out[NOT_A_PERSON] += 1
            continue
        email, name, team = (_text(row.get(field)) for field in ("email", "name", "team"))
        email = email.lower()
        if not is_email(email):
            if _holds_a_seat(row):
                seats_nobody_holds += 1
            else:
                left_out[NOT_A_PERSON] += 1
            continue
        if email in seen:
            left_out[TWICE] += 1
            continue
        seen.add(email)
        # The seat is what costs money, so it's kept: only the odd words are dropped. Blank, a
        # name or team falls back to Ramp's, or to Unassigned for someone Ramp doesn't know.
        team_is_plain = team.casefold() in ramp_teams or is_plain(team, MOST_TEAM_CHARACTERS, MOST_TEAM_WORDS, TEAM_PUNCTUATION)
        name_is_plain = is_plain(name, MOST_NAME_CHARACTERS, MOST_NAME_WORDS, NAME_PUNCTUATION)
        if not team_is_plain or not name_is_plain:
            left_out[ODD_NAME] += 1
            team = team if team_is_plain else ""
            name = name if name_is_plain else ""
        listed_seats = row.get("seats")
        seats = listed_seats if isinstance(listed_seats, dict) else {}
        for vendor, value in sorted(seats.items(), key=lambda item: str(item[0])):
            seat = _text(value).lower()
            if seat in NO_SEAT:
                continue
            vendor = str(vendor).strip().lower()
            if seat not in priced.get(vendor, set()):
                if email not in unpriced:
                    unpriced.append(email)
                continue
            in_ramp = email in ramp_people
            ramp_team = ramp_people[email][1] if in_ramp else ""
            out.append({
                "email": email,
                "name": "" if in_ramp else name,
                "team": "" if in_ramp and team.casefold() == ramp_team.casefold() else team,
                "vendor": vendor,
                "seat_type": seat,
            })
            held[(vendor, seat)] += 1
    if seats_nobody_holds:
        # Dropping the row would drop its seat, and the seat would then read as bought and empty.
        raise RosterError(
            f"people.csv was left as it was: {seats_nobody_holds} roster rows hold a seat but have no plain email address. "
            "Fix or remove them on the page's roster"
        )
    if unpriced:
        # Writing people.csv without these seats would show them as bought and held by nobody,
        # which is a finding about a real person. So nothing is written, and the last file stands.
        known = "; ".join(f"{vendor} {', '.join(sorted(types))}" for vendor, types in sorted(priced.items()) if types) or "none yet"
        raise RosterError(
            f"people.csv was left as it was: the roster gives {_first_few(sorted(unpriced))} a seat type settings don't price. "
            f"Settings price: {known}. Fix the seat on the page's roster, or price that seat type in settings"
        )
    summary = [f"{vendor} {seat}: {count} held" for (vendor, seat), count in sorted(held.items())]
    missing = sorted({row["email"] for row in out if row["email"] not in ramp_people})
    if missing:
        summary.append(f"not in Ramp, so their name and team come from the roster: {_first_few(missing)}")
    for why, count in sorted(left_out.items()):
        fix = "Fix them on the page's roster." if why == ODD_NAME else "Nothing from them was read; fix or remove them on the page's roster."
        summary.append(f"LEFT OUT {count} roster rows that {why}. {fix}")
    return out, summary


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def compare_with_export(roster: object, export_emails: set[str]) -> list[str]:
    """Lines naming roster people with a Claude seat the export doesn't show, and export people the roster lacks."""
    rows = roster.get("rows") if isinstance(roster, dict) else None
    with_seat: set[str] = set()
    on_roster: set[str] = set()
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        email = _text(row.get("email")).lower()
        if not is_email(email):
            continue  # people_rows counts it as left out; it's never printed
        on_roster.add(email)
        listed_seats = row.get("seats")
        seats = listed_seats if isinstance(listed_seats, dict) else {}
        if _text(seats.get("anthropic")).lower() not in NO_SEAT:
            with_seat.add(email)
    lines = []
    idle = sorted(with_seat - export_emails)
    if idle:
        lines.append(f"Claude seat on the roster, but not in the export: {_first_few(idle)}")
    missing = sorted(export_emails - on_roster)
    if missing:
        lines.append(f"In the export, but not on the roster: {_first_few(missing)}")
    return lines or ["The roster's Claude seats match the export."]


def _first_few(emails: list[str]) -> str:
    listed = ", ".join(emails[:MOST_LISTED])
    return listed if len(emails) <= MOST_LISTED else f"{listed}, and {len(emails) - MOST_LISTED} more"


def export_emails(path: Path) -> set[str]:
    with path.open(encoding="utf-8-sig", newline="") as export:
        return {
            row["user_email"].strip().lower()
            for row in csv.DictReader(export)
            if (row.get("user_email") or "").strip()
        }


def priced_seats(folder: Path) -> dict[str, set[str]]:
    settings = json.loads((folder / "aicfo-spend.json").read_text(encoding="utf-8"))
    seats = settings.get("seats") if isinstance(settings, dict) else None
    if not isinstance(seats, dict):
        return {}
    return {
        str(vendor).lower(): {str(seat).lower() for seat in plans}
        for vendor, plans in seats.items()
        if isinstance(plans, dict)
    }


def read_roster(path: Path) -> object:
    """The roster's rows, from the seat roster's download folder or from one rows file."""
    if not path.exists():
        raise RosterError(
            f"there are no seat roster rows at {path}. Read the page's seats collection into that folder first; "
            "if nobody has set up the seats roster yet, skip this step and leave people.csv as it is"
        )
    if not path.is_dir():
        return json.loads(path.read_text(encoding="utf-8"))
    # ArtifactData saves a collection's files under a folder named for it.
    folder = path / "seats" if (path / "seats").is_dir() else path
    rows: list[object] = []
    for person in sorted(folder.glob("*.json")):
        try:
            fields = json.loads(person.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
            fields = None
        if not isinstance(fields, dict):
            rows.append(fields)  # people_rows names the row that isn't a person
            continue
        seats = {key: value for key, value in fields.items() if key not in ROW_FIELDS}
        rows.append({"name": fields.get("name", ""), "email": fields.get("email", ""), "team": fields.get("team", ""),
                     "seats": seats})
    return {"rows": rows}


@dataclass(frozen=True)
class RampUser:
    email: str
    name: str
    team: str
    active: bool


def ramp_users(folder: Path) -> list[RampUser]:
    """Everyone on Ramp's newest saved people list, emails in lowercase."""
    snapshots = sorted((folder / "raw").glob("*/ramp-people_*.json"), key=lambda path: path.name)
    if not snapshots:
        return []
    document = json.loads(snapshots[-1].read_text(encoding="utf-8-sig"))
    users: list[RampUser] = []
    for user in document.get("users", []) if isinstance(document, dict) else []:
        if not isinstance(user, dict) or not isinstance(user.get("email"), str):
            continue
        name = " ".join(str(user.get(part) or "").strip() for part in ("first_name", "last_name")).strip()
        team = str(user.get("department_name") or "").strip()
        users.append(RampUser(user["email"].strip().lower(), name, team, not user.get("is_inactive")))
    return users


def newest_ramp_people(folder: Path) -> dict[str, tuple[str, str]]:
    """Ramp's newest saved people list, as lowercase email -> (name, team)."""
    return {user.email: (user.name, user.team) for user in ramp_users(folder)}


def write_people_csv(folder: Path, rows: list[dict[str, str]]) -> Path:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=PEOPLE_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    path = folder / "people.csv"
    # Written beside the final name, then renamed, so the engine never reads half a file.
    partial = path.with_suffix(".csv.partial")
    partial.write_text(buffer.getvalue(), encoding="utf-8")
    os.replace(partial, path)
    return path


def main(argv: Sequence[str]) -> int:
    if len(argv) not in (2, 4) or (len(argv) == 4 and argv[2] != "--compare"):
        raise SystemExit(__doc__)
    folder, roster_file = Path(argv[0]).expanduser(), Path(argv[1]).expanduser()
    try:
        roster = read_roster(roster_file)
        rows, summary = people_rows(roster, priced_seats(folder), newest_ramp_people(folder))
    except RosterError as error:
        raise SystemExit(f"roster_to_people: {error}") from None
    path = write_people_csv(folder, rows)
    print(f"Wrote {path} ({len(rows)} seats)")
    for line in summary:
        print(f"  {line}")
    if len(argv) == 4:
        for line in compare_with_export(roster, export_emails(Path(argv[3]).expanduser())):
            print(f"  {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
