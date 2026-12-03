"""Carry a workspace to and from the dashboard page's database, so no computer has to hold it.

`pack` writes the workspace as a few small JSON documents: one compressed copy of the
folder, cut into parts that fit a database document, and an index naming them. `unpack`
rebuilds the folder from those documents, byte for byte. Whatever moves the documents in
and out of the database never reads a download, so nothing in one can be retyped wrong.

Only what can't be worked out again is packed: the settings, the roster and its defaults,
the bills, the recommendations, the page's link, each month's frozen plan and the saved
downloads. The copy has to be small enough to replace in one database write, so it keeps
of each download only what something reads:

- old months keep only the downloads a whole-month report reads;
- a download saved again for the same days keeps only its last save, the one every reader picks,
  and an earlier one only when it totals more than every save kept, so the report can still say
  the newest download shrank;
- a spend export from an earlier day of the two newest months keeps each person's extra
  usage and nothing else, which is all the day-by-day view takes from it;
- each month's fullest export, the one usage and the report read, keeps every row and only
  the columns the engine reads, token counts included.
"""

from __future__ import annotations

import base64
import csv
import gzip
import hashlib
import io
import json
import re
import tarfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from aicfo_spend.bills import BILLS_FILE_NAME
from aicfo_spend.errors import InputError
from aicfo_spend.months import Month
from aicfo_spend.pace import PLAN_FILE_NAME
from aicfo_spend.raw_store import (
    CLAUDE_SPEND_EXPORT,
    FILE_NAME,
    MONTH_TO_DATE_SOURCES,
    RAMP_API_KEYS,
    RAMP_PEOPLE,
    RAMP_PROVIDER_TOTALS,
    SavedFile,
    fullest_in_month,
    partner_for,
    saved_files,
    snapshot_for,
)
from aicfo_spend.recommendations import LEDGER_FILE_NAME
from aicfo_spend.settings import SETTINGS_FILE_NAME
from aicfo_spend.sources.ramp import read_key_spend
from aicfo_spend.vendors.anthropic.spend_export import columns_read, read_spend_export, spend_per_person
from aicfo_spend.workspace import DASHBOARD_URL_FILE_NAME, PEOPLE_FILE_NAME, git_repo_containing

COLLECTION = "workspace"
INDEX_FILE_NAME = "index.json"
FORMAT = 1
# The skill's first store writes an index of this format first, only to have a version to pin
# its one write to. Nothing rebuilds from it.
FIRST_STORE_PLACEHOLDER = 0
# A database document holds 256 KiB; base64 is plain ASCII, so this leaves room to spare.
PART_CHARACTERS = 180_000
# One database write holds 1 MiB, and the index and every part have to go in together.
MOST_PARTS = 5

# The skill keeps the roster's defaults for new people here; the engine never reads it.
ROSTER_DEFAULTS_FILE_NAME = "roster.json"
TOP_LEVEL_FILES = (
    SETTINGS_FILE_NAME,
    PEOPLE_FILE_NAME,
    BILLS_FILE_NAME,
    LEDGER_FILE_NAME,
    ROSTER_DEFAULTS_FILE_NAME,
    DASHBOARD_URL_FILE_NAME,
)
# The launcher keeps a downloaded engine in the folder, and may have put it there before unpack runs.
ENGINE_FOLDER = ".engine"
# Far more than a workspace that fits five parts unpacks to; a copy claiming more isn't one.
MOST_UNPACKED_BYTES = 64 * 1024 * 1024
MONTH_LABEL = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
PART_FILE_NAME = re.compile(r"^part-\d{3}\.json$")


@dataclass(frozen=True)
class Packed:
    documents: list[Path]  # the index first, then the parts
    files: int
    left_out: int  # downloads nothing reads: an old month's daily ones, and saves a later save replaced
    cut_down: int  # earlier days' spend exports, kept as each person's extra usage only
    columns_only: int  # each month's fullest spend export, kept with only the columns the engine reads


def pack(workspace: Path, out: Path, today: date) -> Packed:
    """Write the workspace as documents under out/workspace/, replacing what an earlier pack left there."""
    workspace = workspace.expanduser().resolve()
    if not (workspace / SETTINGS_FILE_NAME).is_file():
        raise InputError(f"{workspace} isn't a workspace; set one up with `aicfo-spend init`")
    kept, left_out, cut_down, columns_only = _files_to_pack(workspace, today)
    archive = _archive(workspace, kept, cut_down, columns_only)
    text = base64.b64encode(archive).decode("ascii")
    parts = [text[start : start + PART_CHARACTERS] for start in range(0, len(text), PART_CHARACTERS)]
    if len(parts) > MOST_PARTS:
        raise InputError(
            f"{workspace} packs to {len(parts)} parts, and one database write holds {MOST_PARTS}. "
            "Nothing was written, and the copy stored with the page is as it was, so the dashboard stays at "
            "its last refresh. The size is the two newest months of daily downloads, so it shrinks when a "
            "month ends, and until then each refresh will be refused the same way. Tell whoever runs this, "
            "and report it at github.com/aircfo/aicfo-spend-analysis/issues with the two numbers above and "
            "roughly how many people use Claude; nothing from the company's files is needed."
        )

    folder = out.expanduser() / COLLECTION
    folder.mkdir(parents=True, exist_ok=True)
    for stale in folder.glob("*.json"):
        # Only an earlier pack's own documents: the folder may hold other things.
        if stale.name == INDEX_FILE_NAME or PART_FILE_NAME.fullmatch(stale.name):
            stale.unlink()
    names = [f"part-{number:03d}" for number in range(1, len(parts) + 1)]
    index = {
        "format": FORMAT,
        "packed_on": today.isoformat(),
        "parts": names,
        "sha256": hashlib.sha256(archive).hexdigest(),
        "files": len(kept),
    }
    documents = [_write_document(folder / INDEX_FILE_NAME, index)]
    for name, content in zip(names, parts):
        documents.append(_write_document(folder / f"{name}.json", {"content": content}))
    return Packed(documents, len(kept), left_out, len(cut_down), len(columns_only))


def unpack(documents: Path, folder: Path) -> int:
    """Rebuild a workspace in an empty folder from packed documents, and return how many files it wrote."""
    source = documents.expanduser()
    if (source / COLLECTION).is_dir():
        source = source / COLLECTION
    index = _read_document(source / INDEX_FILE_NAME)
    if index.get("format") == FIRST_STORE_PLACEHOLDER:
        raise InputError(
            f"{source / INDEX_FILE_NAME} is the placeholder a first store writes before the folder: that store "
            "didn't finish, so the page holds no folder yet. Store the folder again from the setup that made it, or start setup again"
        )
    if index.get("format") != FORMAT:
        raise InputError(
            f"{source / INDEX_FILE_NAME} was packed in a format this version doesn't read; update the tool and unpack again"
        )
    names = index.get("parts")
    if not isinstance(names, list) or not names:
        raise InputError(f"{source / INDEX_FILE_NAME} doesn't list any parts; read the workspace from the database again")
    if len(names) > MOST_PARTS:
        raise InputError(f"{source / INDEX_FILE_NAME} lists {len(names)} parts, and pack never writes more than {MOST_PARTS}")
    pieces: list[str] = []
    for name in names:
        if not isinstance(name, str) or not PART_FILE_NAME.fullmatch(f"{name}.json"):
            raise InputError(f"{source / INDEX_FILE_NAME} names a part this tool didn't write: {name!r}")
        content = _read_document(source / f"{name}.json").get("content")
        if not isinstance(content, str):
            raise InputError(f"{source / name}.json has no content; read the workspace from the database again")
        if len(content) > PART_CHARACTERS:
            raise InputError(f"{source / name}.json is longer than any part pack writes")
        pieces.append(content)
    try:
        archive = base64.b64decode("".join(pieces), validate=True)
    except ValueError:
        raise InputError(f"the parts in {source} aren't what pack wrote; read the workspace from the database again") from None
    if hashlib.sha256(archive).hexdigest() != index.get("sha256"):
        raise InputError(
            f"the parts in {source} don't match their index, so a part is missing or from another day; "
            "read the workspace from the database again"
        )

    target = folder.expanduser().resolve()
    repo = git_repo_containing(target)
    if repo is not None:
        raise InputError(
            f"{target} is inside the git repo at {repo}. A workspace holds a company's spend data, "
            "so it has to live outside any repo."
        )
    if target.exists() and (not target.is_dir() or any(path.name != ENGINE_FOLDER for path in target.iterdir())):
        raise InputError(f"{target} already has something in it; unpack into a new or empty folder")

    # Everything is checked before anything is written, so a refused copy leaves no half-built folder.
    files = _checked_files(archive)
    if index.get("files") != len(files):
        raise InputError(f"the packed workspace holds {len(files)} files and its index says {index.get('files')}")
    for name, content in files.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        if name.startswith("raw/"):
            path.chmod(0o444)
    # The folders every later step writes into, so none has to make one first.
    for name in ("raw", "out", "inbox"):
        (target / name).mkdir(exist_ok=True)
    return len(files)


def _checked_files(archive: bytes) -> dict[str, bytes]:
    """The files in a packed copy, refusing anything pack wouldn't have written.

    The copy comes from a shared database, so it's read as something a stranger may have made.
    """
    not_a_copy = InputError("the packed workspace isn't a copy pack made; read the workspace from the database again")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(archive)) as compressed:
            plain = compressed.read(MOST_UNPACKED_BYTES + 1)
    except (OSError, EOFError, zlib.error):
        raise not_a_copy from None
    if len(plain) > MOST_UNPACKED_BYTES:
        raise InputError("the packed workspace unpacks to far more than a workspace holds, so it wasn't unpacked")
    files: dict[str, bytes] = {}
    claimed = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(plain), mode="r:") as tar:
            for member in tar.getmembers():
                # A sparse file can claim any size in a few bytes, and pack never writes one.
                if not member.isfile() or member.sparse is not None or not _is_packable(member.name) or member.name in files:
                    raise InputError(f"the packed workspace holds something that doesn't belong in one: {member.name!r}")
                claimed += member.size
                if claimed > MOST_UNPACKED_BYTES:
                    raise InputError("the packed workspace unpacks to far more than a workspace holds, so it wasn't unpacked")
                reader = tar.extractfile(member)
                if reader is None:
                    raise InputError(f"the packed workspace's {member.name} can't be read")
                files[member.name] = reader.read()
    except tarfile.TarError:
        raise not_a_copy from None
    if SETTINGS_FILE_NAME not in files:
        raise InputError(f"the packed workspace has no {SETTINGS_FILE_NAME}, so it isn't a workspace")
    return files


def _files_to_pack(workspace: Path, today: date) -> tuple[list[str], int, set[str], set[str]]:
    """The files to pack, how many downloads were left out, and which exports to cut down.

    Two sets of exports come back: the earlier days' ones, kept as each person's spend, and
    each month's fullest, kept with every row and only the columns the engine reads.
    """
    kept = [name for name in TOP_LEVEL_FILES if (workspace / name).is_file()]
    kept += sorted(
        path.relative_to(workspace).as_posix()
        for path in (workspace / "out").glob(f"*/{PLAN_FILE_NAME}")
        if MONTH_LABEL.fullmatch(path.parent.name)
    )
    downloads = {source: saved_files(workspace, source) for source in (*MONTH_TO_DATE_SOURCES, RAMP_PEOPLE)}
    keep = _downloads_to_keep(downloads, today)
    every = [saved.path for files in downloads.values() for saved in files]
    for path in every:
        name = path.relative_to(workspace).as_posix()
        if not _is_packable(name):
            raise InputError(
                f"{workspace / name} is in a folder that isn't a month, so it can't be packed. "
                f"Move {path.parent} out of {workspace / 'raw'} and pack again."
            )
    kept += sorted(path.relative_to(workspace).as_posix() for path in every if path in keep)
    exports = downloads[CLAUDE_SPEND_EXPORT]
    whole = {fullest.path for month in {Month.of(saved.start) for saved in exports} if (fullest := fullest_in_month(exports, month))}
    cut_down = {saved.path.relative_to(workspace).as_posix() for saved in exports if saved.path in keep and saved.path not in whole}
    columns_only = {saved.path.relative_to(workspace).as_posix() for saved in exports if saved.path in keep and saved.path in whole}
    return kept, len(every) - len(keep), cut_down, columns_only


def _downloads_to_keep(downloads: dict[str, list[SavedFile]], today: date) -> set[Path]:
    """From the month being refreshed and the one before, each day's last save; from older months, only what a whole-month report reads.

    The day-by-day view and the spike check look back four weeks, which never reaches past
    the month before. An older month is only ever read whole. Where the same days were saved
    twice, every reader takes the later save, so the earlier one is never read again.
    """
    refreshed = Month.of(today - timedelta(days=1))
    recent_from = refreshed.previous_month().first_day
    keep = {saved.path for saved in downloads[RAMP_PEOPLE] if saved.start >= recent_from}
    for source in MONTH_TO_DATE_SOURCES:
        last_save: dict[tuple[date, date], SavedFile] = {}
        for saved in downloads[source]:
            current = last_save.get((saved.start, saved.end))
            if saved.start >= recent_from and (current is None or saved.saved_at > current.saved_at):
                last_save[(saved.start, saved.end)] = saved
        keep |= {saved.path for saved in last_save.values()}
        keep |= _largest_left_out(source, [saved for saved in downloads[source] if saved.start >= recent_from], keep)

    older = sorted({Month.of(saved.start) for files in downloads.values() for saved in files if saved.start < recent_from})
    for month in older:
        for source in MONTH_TO_DATE_SOURCES:
            fullest = fullest_in_month(downloads[source], month)
            if fullest is not None:
                keep.add(fullest.path)
        keys = fullest_in_month(downloads[RAMP_API_KEYS], month)
        if keys is not None:
            # Untied API spend is Ramp's total for exactly the days the keys cover.
            totals = partner_for(keys, [saved for saved in downloads[RAMP_PROVIDER_TOTALS] if Month.of(saved.start) == month])
            if totals is not None:
                keep.add(totals.path)
        people = snapshot_for(downloads[RAMP_PEOPLE], month)
        if people is not None:
            keep.add(people.path)
    return keep


def _largest_left_out(source: str, recent: list[SavedFile], keep: set[Path]) -> set[Path]:
    """A save about to be left out that totals more than every save kept for its month.

    The report warns when the newest download totals less than an earlier one, which usually
    means it was cut short. Leaving the larger save out would silence that, so the largest
    one stays. Only the two sources the report checks this way are read.
    """
    total_of = _TOTAL_OF.get(source)
    if total_of is None:
        return set()
    extra: set[Path] = set()
    for month in {Month.of(saved.start) for saved in recent}:
        in_month = [saved for saved in recent if Month.of(saved.start) == month]
        totals: dict[Path, Decimal] = {}
        for saved in in_month:
            try:
                totals[saved.path] = total_of(saved.path)
            except (InputError, UnicodeDecodeError, csv.Error, ValueError):
                # A file put there by hand, unchecked: whoever reads it next says what is wrong with it.
                continue
        most_kept = max((total for path, total in totals.items() if path in keep), default=None)
        left_out = [saved for saved in in_month if saved.path not in keep and saved.path in totals]
        largest = max(left_out, key=lambda saved: (totals[saved.path], saved.saved_at), default=None)
        if largest is not None and (most_kept is None or totals[largest.path] > most_kept):
            extra.add(largest.path)
    return extra


def _export_total(path: Path) -> Decimal:
    return sum((usage.amount_usd for usage in read_spend_export(path)), Decimal(0))


def _keys_total(path: Path) -> Decimal:
    return sum((key.amount_usd for key in read_key_spend(path)), Decimal(0))


_TOTAL_OF: dict[str, Callable[[Path], Decimal]] = {CLAUDE_SPEND_EXPORT: _export_total, RAMP_API_KEYS: _keys_total}


def _archive(workspace: Path, names: list[str], cut_down: set[str], columns_only: set[str]) -> bytes:
    """A gzipped tar of the named files that comes out the same for the same files, whenever it's made."""
    plain = io.BytesIO()
    with tarfile.open(fileobj=plain, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name in names:
            content = (workspace / name).read_bytes()
            if name in cut_down:
                content = _per_person(content, name)
            elif name in columns_only:
                content = _columns_read(content)
            member = tarfile.TarInfo(name)
            member.size = len(content)
            member.mode = 0o644
            tar.addfile(member, io.BytesIO(content))
    if len(plain.getvalue()) > MOST_UNPACKED_BYTES:
        raise InputError(
            f"{workspace} holds more than {MOST_UNPACKED_BYTES // (1024 * 1024)} MB of downloads to pack, far more than "
            "a workspace should. Nothing was written. Look in its raw folder for a file that doesn't belong."
        )
    return gzip.compress(plain.getvalue(), mtime=0)


def _per_person(content: bytes, name: str) -> bytes:
    try:
        return spend_per_person(content.decode("utf-8-sig"), name).encode()
    except (InputError, UnicodeDecodeError, csv.Error):
        # A file that was put there by hand, unchecked: whoever reads it next says what is wrong with it.
        return content


def _columns_read(content: bytes) -> bytes:
    try:
        text = content.decode("utf-8-sig")
        cut = columns_read(text)
    except (UnicodeDecodeError, csv.Error):
        # A file that was put there by hand, unchecked: whoever reads it next says what is wrong with it.
        return content
    # An export with nothing to drop stays as its own bytes, so packing a rebuilt folder changes nothing.
    return content if cut == text else cut.encode()


def _is_packable(name: str) -> bool:
    if name in TOP_LEVEL_FILES:
        return True
    parts = name.split("/")
    if len(parts) != 3 or not MONTH_LABEL.fullmatch(parts[1]):
        return False
    if parts[0] == "out":
        return parts[2] == PLAN_FILE_NAME
    return parts[0] == "raw" and FILE_NAME.fullmatch(parts[2]) is not None


def _write_document(path: Path, document: dict[str, object]) -> Path:
    path.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    return path


def _read_document(path: Path) -> dict[str, object]:
    if not path.is_file():
        raise InputError(f"{path} is missing; read the whole `{COLLECTION}` collection from the database and unpack again")
    try:
        document: object = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        raise InputError(f"{path} isn't a JSON document; read the workspace from the database again") from None
    if not isinstance(document, dict):
        raise InputError(f"{path} isn't a JSON document; read the workspace from the database again")
    return document
