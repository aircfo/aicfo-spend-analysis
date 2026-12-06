"""The operator's choices about the company-wide tools: which count, and how each is billed.

The choices live in the settings file, beside each vendor's name in `other_ai_vendors`. This
module writes them there, for the `tool` command and for choices made on the dashboard's
Settings page, and lists them for that page. How a choice changes the numbers is in
`other_vendors`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from aicfo_spend.errors import InputError
from aicfo_spend.months import Month
from aicfo_spend.names import bounded, month_name
from aicfo_spend.other_vendors import YEARLY, charges_due_again, charges_in_force, last_charges
from aicfo_spend.raw_store import RAMP_VENDOR_SPEND, fullest_in_month, saved_files
from aicfo_spend.settings import BILLINGS, SETTINGS_FILE_NAME, Billing, Settings, SettingsError, ToolChoice, load_settings, parse_settings
from aicfo_spend.setup_state import read_roster_record, write_roster_record
from aicfo_spend.sources.ramp import read_vendor_spend
from aicfo_spend.workspace import DASHBOARD_URL_FILE_NAME

Json = dict[str, object]

SECTION_TEXT = (
    "A change here takes effect at the next refresh. It applies from the month that refresh runs in; "
    "months that have ended stay as they were."
)
# A yearly tool is spread from its charges in the saved downloads, and setup may have begun after the last one.
NO_CHARGE_SAVED = (
    "No charge to {name} is saved in the last twelve months, so it counts $0 until one is: save Ramp's spend by "
    "vendor for the month it was charged in."
)
ROW_KEYS = ("vendor", "included", "billing")
# The page's database collection the choices wait in, and where the batch that deletes them is written.
COLLECTION = "tools"
BATCH_FOLDER = "inbox/tools"
RULE_CHECK = "rule-check"
# A document's name that isn't plain can't be put in a write.
DOCUMENT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
# Each tool's choice waits in its own document, named by `document_ids`. The page takes the
# name from dashboard.json and the engine works it out again here, so a choice sitting in
# another tool's document, or in one no tool owns, is never used.
DOCUMENT_PREFIX = "tool-"
MOST_ID_CHARACTERS = 60
NOT_ID_CHARACTERS = re.compile(r"[^a-z0-9]+")
# Where the engine keeps what it has read from the page, in the skill's roster.json, which is stored with the folder.
READ_KEY = "tool_choices_read"
# Whatever short text the database gave: the engine only ever compares it with itself.
VERSION = re.compile(r"^[!-~]{1,200}$")
# A choice is a name and two short values. Anything much bigger isn't one.
MOST_DOCUMENT_BYTES = 2000
# A page can't hold more tools than this, so a longer list isn't one the page wrote.
MOST_ROWS = 200
# A dollar amount in the settings file stays as it was written, digit for digit.
_KEPT_NUMBER = re.compile(r'"\\u0000number:([^"]*)"')


@dataclass(frozen=True)
class Applied:
    """What became of a list of choices from the page: how many changed a tool, and how many were skipped."""

    changed: int
    skipped: int


def set_tool(workspace: Path, vendor: str, month: Month, included: bool | None = None, billing: str | None = None) -> str:
    """Record a choice for one named tool from `month` on, and say what was recorded."""
    settings = load_settings(workspace)
    name = _named(settings, vendor)
    if name is None:
        named = ", ".join(settings.other_ai_vendors) or "none yet"
        raise SettingsError(
            f"{vendor!r} isn't one of the tools settings name ({named}). Add it to other_ai_vendors in "
            f"{SETTINGS_FILE_NAME} first, spelled as Ramp names the payee."
        )
    if included is None and billing is None:
        raise SettingsError("say what to change: --exclude or --include, or --billing monthly or yearly")
    now = settings.tool_choice(name, month)
    chosen = now.billing if billing is None else _known_billing(billing)
    if chosen is None:
        raise SettingsError(f'billing must be "monthly" or "yearly", not {billing!r}')
    wanted = ToolChoice(now.included if included is None else included, chosen, month)
    if (wanted.included, wanted.billing) == (now.included, now.billing):
        return f"{name} is already {_described(wanted)}; nothing changed."
    _write(workspace, settings, name, wanted)
    said = f"{name} is now {_described(wanted)}, from {month_name(month)} on. Months that have ended stay as they were."
    if wanted.included and wanted.billing == YEARLY and name not in charges_in_force(workspace, month, settings):
        said += f" {NO_CHARGE_SAVED.format(name=name)}"
    return said


def apply_rows(workspace: Path, rows: object, month: Month) -> Applied:
    """Record choices given as a list of rows that anyone may have written.

    A row is {"vendor": ..., "included": true or false, "billing": "monthly" or "yearly"}, with
    either choice left out to keep it as it is. A row for a tool settings don't name, with a
    value that isn't one of those, or with anything else in it is skipped and counted, and
    nothing from it is ever shown.
    """
    settings = load_settings(workspace)
    if not isinstance(rows, list) or len(rows) > MOST_ROWS:
        return Applied(0, 1)
    skipped = 0
    choices: list[tuple[str, ToolChoice]] = []
    for row in rows:
        choice = _row_choice(settings, row, month)
        if choice is None or choice[0] in [name for name, _ in choices]:
            skipped += 1
        else:
            choices.append(choice)
    return Applied(_record(workspace, settings, choices, month), skipped)


def _record(workspace: Path, settings: Settings, choices: Sequence[tuple[str, ToolChoice]], month: Month) -> int:
    """Write each choice that differs from the one in force, and say how many did."""
    changed = 0
    for name, wanted in choices:
        now = settings.tool_choice(name, month)
        if (wanted.included, wanted.billing) != (now.included, now.billing):
            _write(workspace, settings, name, wanted)
            settings = load_settings(workspace)
            changed += 1
    return changed


def document_ids(names: Sequence[str]) -> dict[str, str]:
    """The name of each tool's document in the page's `tools` collection, by the tool's name in settings.

    Only lower-case letters, digits and dashes, and never shared by two tools. The page never
    works this out: it uses the `id` each row of `tools_settings` carries.
    """
    ids: dict[str, str] = {}
    for name in names:
        base = DOCUMENT_PREFIX + (NOT_ID_CHARACTERS.sub("-", name.lower()).strip("-")[:MOST_ID_CHARACTERS] or "unnamed")
        chosen, copy = base, 2
        while chosen in ids.values():
            chosen, copy = f"{base}-{copy}", copy + 1
        ids[name] = chosen
    return ids


@dataclass(frozen=True)
class FromPage:
    """What a read of the page's `tools` collection came to: the choices recorded, and the deletes to write."""

    applied: Applied
    waiting: int
    batch: Path | None
    # Documents this folder had already read as they are now: a delete that failed left them on the page.
    already_read: int = 0
    month: Month | None = None


def take_from_page(
    workspace: Path, documents: Path, month: Month, today: date | None = None, versions: Mapping[str, str] | None = None
) -> FromPage:
    """Record the tool choices stored on the dashboard page, and write the batch that deletes them.

    `documents` is the page's `tools` collection read into a folder, one JSON file per
    document. Every document is a stranger's input: only a small one, in a named tool's own
    document, holding a choice for that tool is used, and nothing from any of them is shown.
    Each document read is listed for deleting once the folder is stored, used or not. A
    document whose own name isn't plain can't be named in a write, so it is counted and left.

    The folder remembers each document it has read: the database version it had, when one
    is given, and its contents. A document met again saying the same thing at the same
    version (or with no version on one side) is not read a second time, so when its delete
    failed it can't undo a choice made since another way. A new version is a new choice,
    even with the same contents, and so are new contents at any version.
    """
    workspace = workspace.expanduser()
    settings = load_settings(workspace)
    source = documents.expanduser()
    if (source / COLLECTION).is_dir():
        source = source / COLLECTION
    if not source.is_dir():
        raise SettingsError(
            f"{source} isn't a folder. Read the page's `{COLLECTION}` collection into one first; "
            "an empty folder is right when nobody has changed a tool on the page."
        )
    target = workspace / BATCH_FOLDER
    if target.resolve() in (source.resolve(), *source.resolve().parents):
        raise SettingsError(f"{source} is inside {target}, which this command clears; read the collection into another folder")
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise SettingsError(
            f"{target} should be a plain folder this command can clear, and it's a link or a file; remove it and run this again"
        )
    for version in (versions or {}).values():
        if VERSION.fullmatch(version) is None:
            raise SettingsError(
                "a --version is a document's name, an equals sign and the version the database gave it, like tool-cursor=12"
            )
    record = read_roster_record(workspace)
    if target.exists():
        # Only an earlier read's batch: written again now, it could delete a choice made since.
        shutil.rmtree(target)
    # The run's own proof that viewers can't write here leaves a document for a moment; it is no choice.
    names = sorted(path.name[: -len(".json")] for path in source.glob("*.json") if path.is_file() and path.name != f"{RULE_CHECK}.json")
    seen_before = _seen(record)
    owners = {identifier: name for name, identifier in document_ids(settings.other_ai_vendors).items()}
    choices: list[tuple[str, ToolChoice]] = []
    deletes: list[Json] = []
    seen_now: dict[str, Seen] = {}
    unusable = already = 0
    for name in names[:MOST_ROWS]:
        if DOCUMENT_NAME.fullmatch(name) is None:
            unusable += 1
            continue
        deletes.append({"op": "delete", "collection": COLLECTION, "doc_id": name})
        row = _stored_row(source / f"{name}.json")
        mark = Seen((versions or {}).get(name), _contents_mark(source / f"{name}.json", row))
        seen_now[name] = mark
        if name in seen_before and mark.same_document_as(seen_before[name]):
            already += 1
            continue
        owner = owners.get(name)
        choice = _row_choice(settings, row, month, owner) if owner is not None else None
        if choice is None:
            unusable += 1
        else:
            choices.append(choice)
    unusable += max(0, len(names) - MOST_ROWS)
    changed = _record(workspace, settings, choices, month)
    # Written after the settings, so a crash between the two reads the choice again, which changes nothing.
    record[READ_KEY] = {
        "on": (today or date.today()).isoformat(),
        "seen": {name: {"version": mark.version, "contents": mark.contents} for name, mark in seen_now.items()},
    }
    write_roster_record(workspace, record)
    batch: Path | None = None
    if deletes:
        target.mkdir(parents=True)
        batch = target / "batch-1.json"
        batch.write_text(json.dumps(deletes, indent=1) + "\n", encoding="utf-8")
    return FromPage(Applied(changed, unusable), len(names), batch, already, month)


def check_page_was_read(workspace: Path, today: date) -> None:
    """Refuse a choice made by command while one made on the page may still be waiting unread.

    A document on the page carries no time the engine can trust, so the order is kept by
    reading the page first: a choice read before the command is remembered and never read
    again, and one saved on the page afterwards is newer and wins at the next refresh.
    """
    workspace = workspace.expanduser()
    if not (workspace / DASHBOARD_URL_FILE_NAME).is_file():
        return
    read = read_roster_record(workspace).get(READ_KEY)
    if isinstance(read, dict) and read.get("on") == today.isoformat():
        return
    raise InputError(
        "This folder is kept with a dashboard page, where a tool choice may be waiting. Read the page's "
        f"`{COLLECTION}` collection into a folder and run `tools-from-page` on it first, then run this again, "
        "so an older choice from the page can't replace this one."
    )


def waiting_document(workspace: Path, vendor: str) -> str | None:
    """The page document that holds a choice for this tool, when the folder is kept with a page."""
    workspace = workspace.expanduser()
    if not (workspace / DASHBOARD_URL_FILE_NAME).is_file():
        return None
    settings = load_settings(workspace)
    name = _named(settings, vendor)
    return document_ids(settings.other_ai_vendors).get(name) if name is not None else None


def describe_from_page(taken: FromPage) -> str:
    if not taken.waiting:
        return "No tool choices are waiting on the page."
    lines = [describe_applied(taken.applied, taken.month)]
    if taken.already_read:
        count = taken.already_read
        lines.append(
            f"{count} {'was' if count == 1 else 'were'} read by an earlier refresh and {'is' if count == 1 else 'are'} "
            "left as that refresh recorded, so nothing chosen since is undone."
        )
    if taken.batch is not None:
        lines.append(
            "Once the folder is stored, write this batch to the page's database, each delete with the version "
            f"its document had when it was read, so a choice changed since is kept for the next refresh:\n  {taken.batch}"
        )
    return "\n".join(lines)


@dataclass(frozen=True)
class Seen:
    """A page document as a refresh met it: its database version, when given, and its contents."""

    version: str | None
    contents: str

    def same_document_as(self, earlier: Seen) -> bool:
        # It must say the same thing, and where both reads had a version, be at the same one.
        if self.contents != earlier.contents:
            return False
        return self.version is None or earlier.version is None or self.version == earlier.version


def _seen(record: Mapping[str, object]) -> dict[str, Seen]:
    read = record.get(READ_KEY)
    seen = read.get("seen") if isinstance(read, dict) else None
    if not isinstance(seen, dict):
        return {}
    found: dict[str, Seen] = {}
    for name, mark in seen.items():
        if not isinstance(name, str) or not isinstance(mark, dict):
            continue
        version, contents = mark.get("version"), mark.get("contents")
        if isinstance(contents, str) and (version is None or isinstance(version, str)):
            found[name] = Seen(version, contents)
    return found


def _contents_mark(path: Path, row: object | None) -> str:
    """A fingerprint of what the document says: of its JSON, however it was laid out, else of its bytes."""
    try:
        told = path.read_bytes() if row is None else json.dumps(row, sort_keys=True, separators=(",", ":")).encode("utf-8")
    except (OSError, ValueError, RecursionError):
        return "unread"
    return "sha256:" + hashlib.sha256(told).hexdigest()


def _stored_row(path: Path) -> object | None:
    """A stored document's body, or None when it's too big to be a choice or isn't JSON."""
    try:
        if path.stat().st_size > MOST_DOCUMENT_BYTES:
            return None
        row: object = json.loads(path.read_text(encoding="utf-8"))
    # Brackets nested a thousand deep are still under the size limit, and run Python out of stack.
    except (OSError, ValueError, RecursionError):
        return None
    return row


def describe_applied(applied: Applied, month: Month | None = None) -> str:
    recorded = f"{applied.changed} tool {'choice' if applied.changed == 1 else 'choices'} recorded"
    if applied.changed and month is not None:
        recorded += f", from {month_name(month)} on"
    parts = [recorded]
    if applied.skipped:
        parts.append(
            f"{applied.skipped} skipped because {'it' if applied.skipped == 1 else 'they'} didn't name a tool "
            "in settings or held something other than included and billing"
        )
    return "; ".join(parts) + "."


def tools_section(workspace: Path, settings: Settings, month: Month) -> Json | None:
    """Every named tool with its choices and what it was last paid, for the page's Settings. None when none is named."""
    if not settings.other_ai_vendors:
        return None
    saved = fullest_in_month(saved_files(workspace, RAMP_VENDOR_SPEND, month), month)
    paid = read_vendor_spend(saved.path) if saved is not None else {}
    charges = last_charges(workspace, month, settings)
    in_force = charges_in_force(workspace, month, settings)
    # A yearly charge whose twelve months have just run out is expected again, as the teams table counts it.
    due_again = charges_due_again(workspace, month, settings)
    ids = document_ids(settings.other_ai_vendors)
    rows: list[Json] = []
    for name in settings.other_ai_vendors:
        choice = settings.tool_choice(name, month)
        charge = charges.get(name)
        spread = in_force.get(name)
        if choice.billing == YEARLY and spread is None and name in due_again:
            charge, spread = due_again[name], due_again[name].amount
        yearly = choice.billing == YEARLY and spread is not None
        rows.append(
            {
                "vendor": bounded(name),
                # The document in the page's `tools` collection a choice for this tool is saved to.
                "id": ids[name],
                "included": choice.included,
                "billing": choice.billing,
                # None when no spend by vendor is saved for the month, which isn't the same as $0.
                "paid_this_month_cents": _cents(paid.get(name.lower(), Decimal(0))) if saved is not None else None,
                "last_paid_cents": _cents(charge.amount) if charge else None,
                "last_paid_month": charge.month.label if charge else None,
                # What's being spread at a twelfth a month: every charge in the last twelve months. Set only for a tool billed yearly.
                "yearly_charge_cents": _cents(spread) if yearly and spread is not None else None,
                # A choice recorded for a later month than this page shows: a refresh on the 1st still
                # shows the month just ended, and a choice never reaches back into it.
                "later": _later_choice(settings, name, month),
            }
        )
    return {"rows": rows, "billings": list(BILLINGS), "text": SECTION_TEXT}


def _later_choice(settings: Settings, name: str, month: Month) -> Json | None:
    later = [choice for choice in settings.tool_choices.get(name, ()) if choice.start is not None and choice.start > month]
    if not later:
        return None
    newest = max(later, key=lambda choice: choice.start or month)
    now = settings.tool_choice(name, month)
    if (newest.included, newest.billing) == (now.included, now.billing) or newest.start is None:
        return None
    return {
        "included": newest.included,
        "billing": newest.billing,
        "from": newest.start.label,
        "text": f"From {month_name(newest.start)}: {_described(newest)}.",
    }


def _cents(amount: Decimal) -> int:
    return int((amount * 100).quantize(Decimal(1), ROUND_HALF_UP))


def _named(settings: Settings, vendor: object) -> str | None:
    if not isinstance(vendor, str):
        return None
    for name in settings.other_ai_vendors:
        if name.casefold() == vendor.strip().casefold():
            return name
    return None


def _known_billing(value: object) -> Billing | None:
    for known in BILLINGS:
        if value == known:
            return known
    return None


def _described(choice: ToolChoice) -> str:
    counted = "counted in the analysis" if choice.included else "left out of the analysis"
    return f"{counted} and billed {choice.billing}"


def _row_choice(settings: Settings, row: object, month: Month, owner: str | None = None) -> tuple[str, ToolChoice] | None:
    """The choice a row holds, or None when it isn't one. With `owner`, the row must be that tool's own."""
    if not isinstance(row, dict) or any(key not in ROW_KEYS for key in row):
        return None
    vendor = row.get("vendor")
    if owner is not None:
        # The page writes the name as dashboard.json showed it, which is cut short when it's long.
        name = owner if isinstance(vendor, str) and vendor in (owner, bounded(owner)) else None
    else:
        name = _named(settings, vendor)
    if name is None:
        return None
    now = settings.tool_choice(name, month)
    included = row.get("included", now.included)
    billing = _known_billing(row.get("billing", now.billing))
    if not isinstance(included, bool) or billing is None:
        return None
    return name, ToolChoice(included, billing, month)


def _write(workspace: Path, settings: Settings, name: str, wanted: ToolChoice) -> None:
    """Put the choice first for its tool, keeping the ones before it so earlier months read as they did."""
    path = workspace / SETTINGS_FILE_NAME
    original = path.read_text(encoding="utf-8")
    document: object = json.loads(original, parse_float=_KeptNumber)
    if not isinstance(document, dict):
        raise SettingsError(f"{path} must be a JSON object, like {{ ... }}")
    earlier = [choice for choice in settings.tool_choices.get(name, ()) if choice.start != wanted.start]
    # A tool that counted and was billed monthly before needs no record of it: that's what no choice means.
    earlier = [choice for choice in earlier if choice.start is not None or choice != ToolChoice()]
    item: Json = {"name": name, **_choice_fields(wanted)}
    if earlier:
        item["earlier"] = [_choice_fields(choice) for choice in earlier]
    vendors = document.get("other_ai_vendors", [])
    assert isinstance(vendors, list)
    document["other_ai_vendors"] = [item if _entry_name(entry) == name else entry for entry in vendors]
    # Written the way the file was: its own indent, and its accented letters as letters when it has any.
    indented = re.search(r"^\{\s*\n([ \t]+)\S", original)
    text = json.dumps(document, indent=indented.group(1) if indented else 2, ensure_ascii=original.isascii(), default=_keep_number) + "\n"
    text = _KEPT_NUMBER.sub(lambda match: match.group(1), text)
    # Written beside the final name, then renamed, so a crash can't leave half a settings file.
    # Checked before it replaces the file, so a mistake here can never leave settings the next command can't read.
    parse_settings(json.loads(text, parse_float=Decimal))
    partial = path.with_suffix(".json.partial")
    partial.write_text(text, encoding="utf-8")
    os.replace(partial, path)


def _entry_name(entry: object) -> str:
    named = entry.get("name") if isinstance(entry, dict) else entry
    return named.strip() if isinstance(named, str) else ""


def _choice_fields(choice: ToolChoice) -> Json:
    fields: Json = {"included": choice.included, "billing": choice.billing}
    if choice.start is not None:
        fields["from"] = choice.start.label
    return fields


class _KeptNumber:
    """A number with a decimal point from the settings file, held as its own text so it's written back unchanged."""

    def __init__(self, text: str) -> None:
        self.text = text


def _keep_number(value: object) -> str:
    if isinstance(value, _KeptNumber):
        return f"\x00number:{value.text}"
    raise TypeError(f"can't write {type(value).__name__} to the settings file")
