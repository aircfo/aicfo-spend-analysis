"""Runs a built dashboard page's scripts in Node (run_page.js) and hands back what they did.

Without Node the tests that need it are skipped on a person's computer and fail in CI: a green run there must
mean the page was checked. The checks on the data handed to the page still run either way.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

import build_dashboard_page as builder

RUN_PAGE = Path(__file__).with_name("run_page.js")
NODE = shutil.which("node")
NO_NODE = "Node isn't installed, so the page's own script wasn't run and what the page shows wasn't checked"
needs_node = pytest.mark.skipif(NODE is None and not os.environ.get("CI"), reason=NO_NODE)

Shown = dict[str, str]
Json = dict[str, object]


def page_of(folder: Path, dashboard: object, drop_offs: bool = False) -> Path:
    """The page built from this data, as the builder writes it."""
    folder.mkdir(parents=True, exist_ok=True)
    page = folder / "dashboard.html"
    page.write_text(builder.build_page(dashboard, builder.TEMPLATE.read_text(encoding="utf-8"), drop_offs), encoding="utf-8")
    return page


def run_page(page: Path, scenario: Json | None = None) -> Json:
    """Everything the page's scripts did: what they said, read, wrote and listen for."""
    assert NODE is not None, NO_NODE
    command = [NODE, str(RUN_PAGE), str(page)]
    if scenario is not None:
        told = page.with_name("scenario.json")
        told.write_text(json.dumps(scenario), encoding="utf-8")
        command.append(str(told))
    ran = subprocess.run(command, capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stderr
    did: object = json.loads(ran.stdout)
    assert isinstance(did, dict)
    return did


def shown_in(did: Json, damaged: bool = False) -> Shown:
    """What ended up in each element a script looked up, by the element's id. Hidden ones read as empty.

    Unless the test damaged the data on purpose, a page that says part of it couldn't be
    drawn fails here: the engine's own data must never be read as broken.
    """
    said = did["said"]
    assert isinstance(said, dict)
    shown = {str(name): "" if element["hidden"] else str(element["text"]) for name, element in said.items()}
    if not damaged:
        assert shown.get("not-drawn", "") == "", shown["not-drawn"]
    return shown


def shown_by(page: Path, damaged: bool = False) -> Shown:
    return shown_in(run_page(page), damaged)
