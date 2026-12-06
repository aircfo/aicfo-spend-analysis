"""Carry a workspace to and from the dashboard page, so no computer has to hold it.

`pack` writes the workspace as one compressed copy of the folder, in a text file to publish
with the dashboard page under a random name, and a small index for the page's database that names the file and
carries its fingerprints. `unpack` rebuilds the folder from the index and the
fetched file, byte for byte. The file moves by path, out and back to disk, so no download
is ever read or retyped by whatever moves it.

The random name gives each store a new file, for the order a store keeps: keep the old
file, check the new one, swap the index, remove the old one. It is not a privacy measure:
anyone the page is shared with may be able to list and read the file, so the page is
shared only with people who may see names and spend. `pack` and `unpack` print the name
on one line only.

Only what can't be worked out again is packed: the settings, the roster and its defaults,
the bills, the recommendations, the page's link, each month's frozen plan and the saved
downloads. To keep the copy small, it keeps of each download only what something reads:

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
import secrets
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
from aicfo_spend.workspace import DASHBOARD_URL_FILE_NAME, PEOPLE_FILE_NAME, WorkspaceError, git_repo_containing

COLLECTION = "workspace"
INDEX_FILE_NAME = "index.json"
FORMAT = 2
# The skill's first store writes an index of this format first, only to have a version to pin
# its write to. Nothing rebuilds from it.
FIRST_STORE_PLACEHOLDER = 0
# What 1.0.0rc1 wrote: the copy cut into parts, each a database document.
PARTS_FORMAT = 1
# The packed copy is published from this folder, at the path the index names.
FILES_FOLDER = "files"
PUBLISHED_FOLDER = "d"
# 43 characters of the URL-safe alphabet is what 32 random bytes come to.
PUBLISHED_PATH = re.compile(r"^d/[A-Za-z0-9_-]{43}\.txt$")
PUBLISHED_FILE_NAME = re.compile(r"^[A-Za-z0-9_-]{43}\.txt$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
# Cowork's file fetch returns at most 4,194,304 bytes in one call, so a bigger file could be stored but
# never fetched back to rebuild from. This leaves headroom. The file is ASCII: a character is a byte.
MOST_FILE_CHARACTERS = 4_000_000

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
# Far more than a workspace unpacks to; a copy claiming more isn't one.
MOST_UNPACKED_BYTES = 64 * 1024 * 1024
MONTH_LABEL = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


@dataclass(frozen=True)
class Packed:
    index: Path  # the document for the page's database
    file: Path  # the packed copy on this computer, to publish
    published_path: str  # where it is published, which is also what the index names
    file_sha256: str  # of the file's bytes, which is what a listing of the published files shows
    characters: int
    files: int
    left_out: int  # downloads nothing reads: an old month's daily ones, and saves a later save replaced
    cut_down: int  # earlier days' spend exports, kept as each person's extra usage only
    columns_only: int  # each month's fullest spend export, kept with only the columns the engine reads


def pack(workspace: Path, out: Path, today: date) -> Packed:
    """Write the workspace as an index under out/workspace/ and one file under out/files/, replacing an earlier pack's."""
    workspace = workspace.expanduser().resolve()
    if not (workspace / SETTINGS_FILE_NAME).is_file():
        raise InputError(f"{workspace} isn't a workspace; set one up with `aicfo-spend init`")
    kept, left_out, cut_down, columns_only = _files_to_pack(workspace, today)
    archive = _archive(workspace, kept, cut_down, columns_only)
    text = base64.b64encode(archive)
    if len(text) > MOST_FILE_CHARACTERS:
        raise WorkspaceError(
            f"{workspace} packs to a file of {len(text):,} bytes, and the limit is {MOST_FILE_CHARACTERS:,}: a bigger "
            "file could be stored with the page but not fetched back in one piece, so the folder could never be "
            "rebuilt from it. Nothing was written, and the copy stored with the page is as it was, so the dashboard "
            "stays at its last refresh. To fit, remove old months' exports: move the oldest months' folders out of "
            f"{workspace / 'raw'} (those months leave the dashboard's history) and pack again. If the folder holds "
            "only a few months, look there for a file that doesn't belong."
        )

    root = out.expanduser()
    folder = root / COLLECTION
    published = root / FILES_FOLDER / PUBLISHED_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    published.mkdir(parents=True, exist_ok=True)
    for stale in published.iterdir():
        # Only an earlier pack's own file: left there, a publish from this folder would carry both.
        if stale.is_file() and PUBLISHED_FILE_NAME.fullmatch(stale.name):
            stale.unlink()
    # New on every pack, so a store never overwrites the file the stored index still names.
    file = published / f"{secrets.token_urlsafe(32)}.txt"
    file.write_bytes(text)
    published_path = f"{PUBLISHED_FOLDER}/{file.name}"
    file_sha256 = hashlib.sha256(text).hexdigest()
    index: dict[str, object] = {
        "format": FORMAT,
        "packed_on": today.isoformat(),
        "file": published_path,
        "sha256": hashlib.sha256(archive).hexdigest(),
        "file_sha256": file_sha256,
        "characters": len(text),
        "files": len(kept),
    }
    index_path = _write_document(folder / INDEX_FILE_NAME, index)
    return Packed(index_path, file, published_path, file_sha256, len(text), len(kept), left_out, len(cut_down), len(columns_only))


NOTHING_REBUILT = "Nothing was rebuilt."


def unpack(documents: Path, folder: Path, file: Path | None) -> int:
    """Rebuild a workspace in an empty folder from the index and the fetched file, and return how many files it wrote.

    The index comes from a database and the file from an artifact, both of which other people can
    reach, so each is checked before it is used and neither is ever quoted in a refusal.
    """
    source = documents.expanduser()
    if (source / COLLECTION).is_dir():
        source = source / COLLECTION
    index_path = source / INDEX_FILE_NAME
    index = _read_document(index_path)
    packed_format = index.get("format")
    # True == 1 in Python, and a database document can hold either.
    if isinstance(packed_format, bool) or not isinstance(packed_format, int):
        raise InputError(f"{index_path} doesn't say what format it is, so it isn't an index pack wrote. {NOTHING_REBUILT}")
    if packed_format == FIRST_STORE_PLACEHOLDER:
        raise InputError(
            f"{index_path} is the placeholder a first store writes before the folder: that store "
            f"didn't finish, so the page holds no folder yet. {NOTHING_REBUILT} Store the folder again from the "
            "setup that made it, or start setup again"
        )
    if packed_format == PARTS_FORMAT:
        raise InputError(f"This page was stored by an earlier version; set up again from stage 1. {NOTHING_REBUILT}")
    if packed_format != FORMAT:
        raise InputError(
            f"{index_path} was packed in a format this version doesn't read. {NOTHING_REBUILT} Update the tool and unpack again"
        )
    published_path = index.get("file")
    if not isinstance(published_path, str) or not PUBLISHED_PATH.fullmatch(published_path):
        raise InputError(
            f"{index_path} doesn't name a file pack wrote, so nothing was fetched from it and it shouldn't be. {NOTHING_REBUILT} "
            "Read the index from the database again"
        )
    fingerprints = (index.get("sha256"), index.get("file_sha256"))
    if not all(isinstance(fingerprint, str) and SHA256.fullmatch(fingerprint) for fingerprint in fingerprints):
        raise InputError(
            f"{index_path} doesn't carry the two fingerprints pack writes. {NOTHING_REBUILT} Read the index from the database again"
        )
    counts = (index.get("characters"), index.get("files"))
    # True == 1 in Python, so a bool would pass for a count of one.
    if any(isinstance(count, bool) or not isinstance(count, int) or count < 1 for count in counts):
        raise InputError(f"{index_path} doesn't carry the two counts pack writes. {NOTHING_REBUILT} Read the index from the database again")
    if file is None:
        raise InputError(
            f"The folder is in a published file, which {index_path} names. {NOTHING_REBUILT} Fetch that file "
            "to this computer and unpack again with --file and the path it was saved at"
        )
    text = _fetched_file(file.expanduser())
    if hashlib.sha256(text).hexdigest() != index.get("file_sha256"):
        raise InputError(
            f"The file given with --file isn't the one {index_path} names: its fingerprint is different, so it was "
            f"cut short, changed, or fetched from another store. {NOTHING_REBUILT} Read the index and fetch the file again"
        )
    if len(text) != index.get("characters"):
        raise InputError(
            f"The file given with --file isn't as long as {index_path} says. {NOTHING_REBUILT} Read the index and fetch the file again"
        )
    try:
        archive = base64.b64decode(text, validate=True)
    except ValueError:
        raise InputError(
            f"The file given with --file isn't what pack wrote. {NOTHING_REBUILT} Read the index and fetch the file again"
        ) from None
    if hashlib.sha256(archive).hexdigest() != index.get("sha256"):
        raise InputError(
            f"The copy in the file given with --file doesn't match {index_path}, so it isn't the copy that was stored. "
            f"{NOTHING_REBUILT} Read the index and fetch the file again"
        )

    target = folder.expanduser().resolve()
    repo = git_repo_containing(target)
    if repo is not None:
        raise InputError(
            f"{target} is inside the git repo at {repo}. A workspace holds a company's spend data, so it has to live outside any repo."
        )
    if target.exists() and (not target.is_dir() or any(path.name != ENGINE_FOLDER for path in target.iterdir())):
        raise InputError(f"{target} already has something in it; unpack into a new or empty folder")

    # Everything is checked before anything is written, so a refused copy leaves no half-built folder.
    files = _checked_files(archive)
    if index.get("files") != len(files):
        raise InputError(f"the packed workspace holds {len(files)} files and its index says a different number. {NOTHING_REBUILT}")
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


def _fetched_file(path: Path) -> bytes:
    """The fetched file's bytes, refusing one too big to be a copy before reading it."""
    try:
        if not path.is_file():
            raise InputError(f"There is no file at the path given with --file. {NOTHING_REBUILT} Fetch the file and unpack again")
        if path.stat().st_size > MOST_FILE_CHARACTERS:
            raise InputError(f"The file given with --file is far bigger than any copy pack writes. {NOTHING_REBUILT}")
        return path.read_bytes()
    except OSError:
        raise InputError(f"The file given with --file can't be read. {NOTHING_REBUILT}") from None


def _checked_files(archive: bytes) -> dict[str, bytes]:
    """The files in a packed copy, refusing anything pack wouldn't have written.

    The copy comes from a published file other people can reach, so it's read as something a stranger may have made.
    """
    not_a_copy = InputError(f"the packed workspace isn't a copy pack made. {NOTHING_REBUILT} Read the index and fetch the file again")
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
                    raise InputError(f"the packed workspace holds something that doesn't belong in one. {NOTHING_REBUILT}")
                claimed += member.size
                if claimed > MOST_UNPACKED_BYTES:
                    raise InputError("the packed workspace unpacks to far more than a workspace holds, so it wasn't unpacked")
                reader = tar.extractfile(member)
                if reader is None:
                    raise InputError(f"a file in the packed workspace can't be read. {NOTHING_REBUILT}")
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
        raise InputError(
            f"{path} is missing. {NOTHING_REBUILT} Read the `{COLLECTION}` collection's index from the database into that folder and unpack again"
        )
    try:
        document: object = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        raise InputError(f"{path} isn't a JSON document. {NOTHING_REBUILT} Read the index from the database again") from None
    if not isinstance(document, dict):
        raise InputError(f"{path} isn't a JSON document. {NOTHING_REBUILT} Read the index from the database again")
    return document
