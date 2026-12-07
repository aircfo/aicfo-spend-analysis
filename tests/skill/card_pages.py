"""Made-up cards, the card page builder, and a way to run a built card page's script in Node (card_run_page.js).

The builder is loaded from its file: the Wrapped skill's scripts run as plain files, and
their folder isn't one the type checkers are told to look in.

Without Node the tests that need it are skipped on a person's computer and fail in CI: a green
run there must mean the page was checked.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from types import ModuleType

import pytest

from aicfo_spend.wrapped import card as rules
from aicfo_spend.wrapped.card import Card, Count, Highlight, Period, card_document

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "ai-wrapped" / "scripts"
RUN_PAGE = Path(__file__).with_name("card_run_page.js")
NODE = shutil.which("node")
NO_NODE = "Node isn't installed, so the card page's own script wasn't run and what the card shows wasn't checked"
needs_node = pytest.mark.skipif(NODE is None and not os.environ.get("CI"), reason=NO_NODE)

Json = dict[str, object]


def load_builder() -> ModuleType:
    spec = importlib.util.spec_from_file_location("build_card_page", SCRIPTS / "build_card_page.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builder = load_builder()

PERIOD = Period(date(2026, 4, 14), date(2026, 12, 4), days_covered=223, days_missing=12, sources=(rules.SOURCE_CLAUDE_CODE,))


def person_card() -> Json:
    """Pat Lee's card, as the engine writes one: every part a personal card can hold."""
    return card_document(
        Card(
            kind=rules.KIND_PERSON,
            name="Pat Lee",
            period=PERIOD,
            totals={"sessions": 412, "requests": 18250, "tokens": 96_400_000, "active_days": 142},
            products=[Count("Claude Code", 12000, 66), Count("Cowork", 4250, 23), Count("Chat", 2000, 11)],
            models=[Count("Opus", 11000, 60), Count("Sonnet", 6250, 34), Count("Haiku", 1000, 5)],
            work=[Count("building", 190, 48), Count("automating", 96, 24), Count("numbers", 60, 15), Count("writing", 50, 13)],
            tagged_sessions=396,
            untagged_sessions=16,
            archetype=rules.ARCHETYPE_BY_TAG["building"],
            style=rules.ORCHESTRATOR,
            badges=[rules.DAILY_DRIVER, rules.ON_A_STREAK, rules.NIGHT_OWL],
            highlights=[
                Highlight("busiest-month", "October"),
                Highlight("longest-streak", "23"),
                Highlight("peak-hour", "9pm"),
                Highlight("subagents", "1,280"),
            ],
            notes=("Sessions older than 30 days were counted from running totals.", "16 sessions weren't tagged."),
        )
    )


def company_card() -> Json:
    """Acme's card, as the engine writes one: every part a company card can hold."""
    return card_document(
        Card(
            kind=rules.KIND_COMPANY,
            name="Acme",
            period=PERIOD,
            totals={"requests": 1_204_300, "tokens": 5_300_000_000, "people_active": 42},
            products=[Count("Cowork", 610000, 51), Count("Claude Code", 400000, 33), Count("Chat", 180000, 15), Count("Other", 14300, 1)],
            models=[Count("Opus", 700000, 58), Count("Sonnet", 420000, 35), Count("Haiku", 84300, 7)],
            product_mix=[("Cowork", 21), ("Claude Code", 12), ("Chat", 6), ("Other", 3)],
            highlights=[Highlight("busiest-month", "October")],
            extras=[("Skills shared", 37), ("Scheduled tasks", 112)],
            notes=("12 days in the period had no export.",),
        )
    )


def empty_card(kind: str) -> Json:
    """A card with a period and nothing else: every list empty and no totals."""
    return card_document(Card(kind=kind, name="", period=Period(date(2026, 11, 1), date(2026, 11, 30), 30, 0, ()), totals={}))


def page_of(folder: Path, card: object) -> Path:
    """The page built from this card, written where the builder puts it."""
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / "my-card.json"
    source.write_text(json.dumps(card), encoding="utf-8")
    built: object = builder.build_page(source)
    assert isinstance(built, Path)
    return built


def run_page(page: Path, saving: str = "") -> Json:
    """Everything the page's script did: the card it drew, what it said and what it saved."""
    assert NODE is not None, NO_NODE
    ran = subprocess.run([NODE, str(RUN_PAGE), str(page), saving], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stderr
    did: object = json.loads(ran.stdout)
    assert isinstance(did, dict)
    return did


def every_node(node: object) -> Iterator[Json]:
    assert isinstance(node, dict)
    yield node
    children = node["children"]
    assert isinstance(children, list)
    for child in children:
        yield from every_node(child)


def parts_of(card: object, part: str) -> list[Json]:
    """The groups the page drew for one part of the card, in the order it drew them."""
    found: list[Json] = []
    for node in every_node(card):
        attributes = node["attributes"]
        assert isinstance(attributes, dict)
        if attributes.get("data-part") == part:
            found.append(node)
    return found


def texts_in(node: object) -> list[str]:
    """Every run of words under this node, in the order drawn."""
    return [str(each["text"]) for each in every_node(node) if each["tag"] == "text"]


def words_of(card: object, part: str) -> list[str]:
    return [text for group in parts_of(card, part) for text in texts_in(group)]
