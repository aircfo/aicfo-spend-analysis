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


def flat(text: str) -> str:
    return " ".join(text.split())


FLAT = flat(SKILL)


def test_the_page_is_read_before_any_tool_command_and_in_every_session_a_person_may_change_a_tool() -> None:
    assert "**Read the page's waiting choices first, every time** (Daily refresh step 5, \"Reading the tool choices\")" in FLAT
    assert "`tool` refuses until `tools-from-page` has run that day" in FLAT
    # Setup stages, "continue setup" and "Any time after stage 1" all start by reading them.
    assert "**and then read the tool choices waiting on the page** (Daily refresh step 5, \"Reading the tool choices\")" in FLAT
    assert "(Daily refresh steps 1 to 3, then \"Reading the tool choices\" in step 5), then run `setup`" in FLAT
    assert "Each starts as a stage does (Daily refresh steps 1 to 3, then \"Reading the tool choices\" in step 5)" in FLAT


def test_tools_from_page_is_given_every_documents_version_and_runs_even_when_nothing_waits() -> None:
    assert "`tools-from-page \"$TOOLS\" --version <document>=<version>`, with one `--version` for every document the read returned" in FLAT
    assert "run it even when the read returned nothing" in FLAT
    assert "a document it has already applied, saying the same thing at that version, is left alone" in FLAT
    assert "pass the version exactly as the read gave it" in FLAT


def test_a_session_with_a_person_reads_the_tool_choices_even_before_settings_name_a_tool() -> None:
    assert "At the start of a session with a person there, do it even when settings name no tool yet" in FLAT


def test_after_a_tool_command_the_choice_that_was_waiting_for_that_tool_is_deleted_pinned() -> None:
    assert "the delete is pinned with `if_version`, the version the read noted" in FLAT
    assert "ask which of the two they want" in FLAT


def test_a_choice_read_on_the_1st_is_said_to_start_with_the_new_month() -> None:
    assert "on the 1st, when the run refreshes the month just ended, a choice read that morning starts with the new month" in FLAT
    assert "never say the choice was applied to the month shown" in FLAT


def test_every_engine_command_is_written_for_the_launcher_and_listed() -> None:
    assert "aicfo-spend tool" not in SKILL
    assert "`inbox-refuse`, `tool`, `tools-from-page`; each has `--help`" in FLAT


def test_setup_proves_all_four_private_collections_before_the_first_store() -> None:
    assert "for all four: `workspace`, `inbox`, `seats` and `tools`). If any of it goes another way, stop" in FLAT


def test_a_status_flag_this_run_didnt_clear_is_written_again() -> None:
    assert "keeping any of the three the status step 2 read still held that this run didn't clear" in FLAT
    assert "the version the last of those updates returned" in FLAT


def test_the_roster_read_is_kept_until_the_step_that_adds_new_people_has_read_it() -> None:
    assert "and delete `seats-read` once it has run" in FLAT
    assert "unless Daily refresh step 4's People item is adding new people in this run" in FLAT


def test_an_empty_database_alone_never_makes_a_page_this_versions() -> None:
    assert "An empty `workspace` alone proves nothing, because a page an earlier version made has one too" in FLAT
    assert "this isn't a first store: pin each `set` with the version noted for that document" in FLAT


def test_a_page_is_known_as_this_versions_by_something_no_earlier_page_has() -> None:
    marker = 'id="tab-page-settings"'
    assert marker in (SKILL_FOLDER / "scripts" / "dashboard_page.html").read_text(encoding="utf-8")
    assert f"its source has the Settings tab (`{marker}`), which no page an earlier version made has" in FLAT
    assert "The version in the line at its foot isn't enough" in FLAT


def test_adding_a_vendor_saves_its_spend_before_the_numbers_are_run() -> None:
    assert "**Then save their spend, before running the numbers:**" in FLAT


def test_marking_the_drops_and_deleting_tool_choices_follow_every_store_not_only_the_first() -> None:
    first_store = SKILL.index("- **The first store**")
    after = SKILL.index("**Only once the folder is stored,** mark the drops")
    assert first_store < after
    # It is its own paragraph of step 7, not part of the first-store bullet.
    assert SKILL[after - 5:after] == "\n\n   "


def test_opening_a_tab_never_scrolls_the_header_out_of_view() -> None:
    # Setting location.hash makes a browser scroll to the tab's panel, below the header. Only
    # the one fallback inside openTab may set it, and openTab scrolls back to the top after.
    open_tab = PAGE.split("function openTab(id) {")[1].split("\n  }")[0]
    assert "history.pushState" in open_tab and "window.scrollTo(0, 0)" in open_tab
    assert PAGE.count("location.hash =") == 1 and "location.hash = id" in open_tab
