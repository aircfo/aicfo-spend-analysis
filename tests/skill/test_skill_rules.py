"""What the skill's steps and its page promise about who can read and write the page's database."""
from __future__ import annotations

import json
import re
from pathlib import Path

SKILL_FOLDER = Path(__file__).resolve().parents[2] / "skills" / "ai-spend-analysis"
SKILL = (SKILL_FOLDER / "SKILL.md").read_text(encoding="utf-8")
PAGE = (SKILL_FOLDER / "scripts" / "dashboard_page.html").read_text(encoding="utf-8")


def published_rules() -> dict[str, tuple[str, str]]:
    """The database rules in the capabilities the skill publishes the page with."""
    found = re.search(r'`(\{"db": \{"rules": .*?"user": \{\}\})`', SKILL, flags=re.DOTALL)
    assert found is not None
    capabilities = json.loads(" ".join(found.group(1).split()))
    return {rule["path"]: (rule["read"], rule["write"]) for rule in capabilities["db"]["rules"]}


def test_the_folder_the_drops_and_the_roster_are_kept_to_people_who_can_edit_the_page() -> None:
    rules = published_rules()

    assert rules == {
        "workspace": ("admin", "admin"),
        "inbox": ("admin", "admin"),
        "seats": ("admin", "admin"),
        "tools": ("admin", "admin"),
        "status": ("view", "admin"),
    }


def test_every_run_proves_all_four_private_collections() -> None:
    assert "prove all four every run,\n   whichever fails first: `workspace`, `inbox`, `seats` and `tools`" in SKILL


def test_tool_choices_are_deleted_only_after_the_folder_is_stored_and_pinned_to_what_was_read() -> None:
    read = SKILL.index("**Then record the tool choices stored on the page**")
    store = SKILL.index("7. **Store the folder.**")
    delete = SKILL.index("then delete the tool choices step 5 recorded")
    assert read < store < delete
    assert "Never write\n   this batch when the folder wasn't stored." in SKILL
    assert "adding to every entry `if_version` with the version step 5 noted" in SKILL


def test_a_missing_tools_rule_drops_what_was_waiting_unread() -> None:
    assert '`tools`: `"refuse_tools": true`' in SKILL
    assert "so drop them all, unread" in SKILL


def test_the_page_asks_for_the_roster_the_tools_and_the_drops_in_one_place_each() -> None:
    """Who gets them is checked by running the page (test_page_for_editors); this keeps a second, ungated read from creeping in."""
    for collection in ("seats", "tools"):
        assert PAGE.count(f'collection("{collection}")') == 1, collection
    assert PAGE.count("collection(DROP_COLLECTION)") == 1


def test_nothing_is_left_of_the_steps_that_moved_an_earlier_versions_folder() -> None:
    for leftover in ("$OLD", "older version", "kept on a computer", "roster doc", "daily refresh in this folder"):
        assert leftover not in SKILL


def test_a_task_or_page_this_version_didnt_make_gets_one_sentence_and_nothing_else() -> None:
    assert "This isn't a dashboard this\n  version of the skill set up, so nothing was done." in SKILL
    assert "Read nothing more,\n  change nothing, delete nothing" in SKILL
