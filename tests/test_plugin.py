"""The repo installs as one Claude plugin: the engine and its skills, released together."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import aicfo_spend

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "ai-spend-analysis"
SKILLS = sorted(path for path in (ROOT / "skills").iterdir() if path.is_dir())


def manifest(name: str) -> dict[str, object]:
    loaded = json.loads((ROOT / ".claude-plugin" / name).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def listed_plugin() -> dict[str, object]:
    listed = manifest("marketplace.json")["plugins"]
    assert isinstance(listed, list) and len(listed) == 1
    plugin = listed[0]
    assert isinstance(plugin, dict)
    return plugin


def test_the_plugin_and_the_engine_share_one_version() -> None:
    assert manifest("plugin.json")["version"] == aicfo_spend.__version__


def test_an_install_gets_the_release_of_that_version_not_the_default_branch() -> None:
    plugin = listed_plugin()

    assert plugin["name"] == manifest("plugin.json")["name"]
    # The full https address, not a "github" source: Claude Code clones those over SSH, which
    # fails on any computer without a GitHub SSH key.
    assert plugin["source"] == {
        "source": "url",
        "url": "https://github.com/aircfo/aicfo-spend-analysis.git",
        "ref": f"v{aicfo_spend.__version__}",
    }


def skill_name(skill: Path) -> str:
    front_matter = (skill / "SKILL.md").read_text(encoding="utf-8").split("---")[1]
    name = re.search(r"^name:\s*(\S+)$", front_matter, re.MULTILINE)
    assert name is not None
    return name.group(1)


def test_the_plugin_ships_the_spend_skill_and_the_wrapped_skill() -> None:
    assert [skill.name for skill in SKILLS] == ["ai-spend-analysis", "ai-wrapped"]


def test_the_plugin_is_named_for_its_first_skill() -> None:
    assert skill_name(SKILL) == SKILL.name == manifest("plugin.json")["name"]


@pytest.mark.parametrize("skill", SKILLS, ids=lambda skill: skill.name)
def test_every_skill_is_named_for_its_folder(skill: Path) -> None:
    assert skill_name(skill) == skill.name


@pytest.mark.parametrize("skill", SKILLS, ids=lambda skill: skill.name)
def test_every_file_a_skill_lists_ships_with_it(skill: Path) -> None:
    files_table = (skill / "SKILL.md").read_text(encoding="utf-8").split("## Files", 1)[1]

    listed = re.findall(r"^\| `([^`]+)` \|", files_table, re.MULTILINE)

    assert listed
    assert [path for path in listed if not (skill / path).is_file()] == []
