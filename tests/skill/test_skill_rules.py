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
    assert '**Read the page\'s waiting choices first, every time** (Daily refresh step 5, "Reading the tool choices")' in FLAT
    assert "`tool` refuses until `tools-from-page` has run that day" in FLAT
    # Setup stages, "continue setup" and "Any time after stage 1" all start by reading them.
    assert '**and then read the tool choices waiting on the page** (Daily refresh step 5, "Reading the tool choices")' in FLAT
    assert '(Daily refresh steps 1 to 3, then "Reading the tool choices" in step 5), then run `setup`' in FLAT
    assert 'Each starts as a stage does (Daily refresh steps 1 to 3, then "Reading the tool choices" in step 5)' in FLAT


def test_tools_from_page_is_given_every_documents_version_and_runs_even_when_nothing_waits() -> None:
    assert '`tools-from-page "$TOOLS" --version <document>=<version>`, with one `--version` for every document the read returned' in FLAT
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
    assert "this isn't a first store: pin the index's write with the version step 1 noted" in FLAT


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
    assert SKILL[after - 5 : after] == "\n\n   "


def test_opening_a_tab_never_scrolls_the_header_out_of_view() -> None:
    # Setting location.hash makes a browser scroll to the tab's panel, below the header. Only
    # the one fallback inside openTab may set it, and openTab scrolls back to the top after.
    open_tab = PAGE.split("function openTab(id) {")[1].split("\n  }")[0]
    assert "history.pushState" in open_tab and "window.scrollTo(0, 0)" in open_tab
    assert PAGE.count("location.hash =") == 1 and "location.hash = id" in open_tab


def store_step() -> str:
    """Daily refresh step 7, from its heading to step 8's."""
    return SKILL.split("7. **Store the folder.**", 1)[1].split("8. **Update the page**", 1)[0]


def hard_rules() -> str:
    return flat(SKILL.split("## Hard rules", 1)[1].split("## Files", 1)[0])


def test_the_new_file_is_published_and_checked_before_the_index_is_switched_and_the_old_one_removed_last() -> None:
    step = store_step()
    publish = step.index("**(a) Publish the new file, keeping everything else**")
    check = step.index("**(b) Check it arrived whole.**")
    switch = step.index("**(c) Switch the index. This is the moment the folder is stored.**")
    remove = step.index("**(d) Remove the old data file**")
    page = step.index("**(e) Publish the refreshed page:**")
    status = step.index("**(f) Write the status:**")
    assert publish < check < switch < remove < page < status
    assert "The order is what makes a run that dies anywhere harmless" in flat(step)


def test_the_index_is_switched_in_one_write_pinned_to_the_version_the_run_read() -> None:
    step = flat(store_step())
    assert "in **one write, pinned to the version of the index it replaces**" in step
    assert "**note its version**: step 7 pins to it" in FLAT


def test_a_refused_switch_removes_only_this_runs_file_and_writes_nothing_else() -> None:
    step = flat(store_step())
    assert "**(c) is refused because the version moved:** someone else stored meanwhile." in step
    assert "Remove the file (a) published, and only that one, and write nothing else: not the index, not the page." in step
    assert "**The page always wins.**" in step


def test_the_new_file_is_proven_by_the_listings_fingerprint_and_never_read_back() -> None:
    step = flat(store_step())
    assert "The new file's sha256 must equal the `File sha256` line." in step
    assert "**Don't read the file back.**" in step


def test_only_files_the_run_listed_before_the_switch_are_removed_and_never_one_the_index_names() -> None:
    step = flat(store_step())
    assert "only from (b)'s list, never from a newer listing" in step
    assert "**Never remove a file the index names.**" in step


def test_the_data_file_is_fetched_to_disk_and_never_read_inline() -> None:
    assert '**Fetch that file from `$PAGE` to disk** (the tools table, "Fetch a file to disk"), never with an inline read' in FLAT
    assert "**Never `read_file` with `path`**" in FLAT
    assert "in Cowork that means `read_file` with `paths`, never with `path`" in hard_rules()
    # The index is the only thing read from `workspace`: no step lists the collection to rebuild from.
    assert '`unpack "$STORE"`' not in SKILL


def test_unpack_is_given_the_documents_first_and_the_fetched_file() -> None:
    assert 'run_engine.py" "$STORE" unpack "$FOLDER" --file "<the path the fetch reported>"' in SKILL


def test_the_data_files_name_is_kept_out_of_everything_a_viewer_or_a_log_could_show() -> None:
    rules = hard_rules()
    assert "**The data file's name goes nowhere.**" in rules
    for place in (
        "the status",
        "the page's HTML",
        "a summary or message to the operator",
        "a scheduled task's output",
        "a commit",
        "a log",
    ):
        assert place in rules.split("**Never put it in ", 1)[1].split("**", 1)[0], place
    assert "The page's HTML never refers to anything under `d/`." in rules
    assert "which must print 0" in FLAT


def test_the_page_never_refers_to_the_data_file() -> None:
    assert re.search(r"\bd/[A-Za-z0-9_-]{43}\.txt", PAGE) is None
    assert '"d/' not in PAGE and "'d/" not in PAGE


def test_every_run_ends_by_deleting_its_scratch_and_what_the_client_saved() -> None:
    rules = hard_rules()
    assert "**Leave nothing on the computer.** At the end of every run, whether it worked or not" in rules
    assert "every file a fetch or a read of the page saved outside `$RUN`, at the path that call reported" in rules
    assert 'End the summary with "Nothing from this run was left on this computer."' in FLAT
    assert "name the folder it's in, never the data file's own name" in FLAT
    for kept in ("**keep `$FOLDER`**", "Keep `$FOLDER` only", "a working copy kept"):
        assert kept not in FLAT, kept


def test_the_scratch_folder_is_never_under_tmp_in_cowork() -> None:
    assert "**Cowork refuses to publish a file from under `/tmp`**, so never make it there" in FLAT


def test_each_operation_is_given_for_claude_code_and_for_cowork() -> None:
    table = [line for line in SKILL.split("## The page's tools", 1)[1].split("\n- ", 1)[0].splitlines() if line.startswith("| ")]
    assert table[0] == "| Operation | Claude Code | Cowork (the `claude-artifacts` tools) |"
    rows = {cells[0]: (cells[1], cells[2]) for cells in ([cell.strip() for cell in line.strip("|").split("|")] for line in table[2:])}
    expected = {
        "Find an artifact": ("`Artifact` `list`", "`list_artifacts`"),
        "Publish the page": ("`Artifact` publish", "`publish_files`"),
        "Add one file to an artifact, keeping the rest": ("`files`", "`base_version`"),
        "Remove a file from an artifact": ("null", "`remove`"),
        "List an artifact's files with their fingerprints": ("`scope` `files`", "`list_files`"),
        "Fetch a file to disk": ("`out_dir`", "`read_file` with `slug` and `paths`"),
        "Read the database": ("`ArtifactData`", "`db_get`"),
        "Write the database": ("`ArtifactData`", "`db_write` with `ops`"),
        "A write pinned to a version": ("`if_version`", "`ifVersion`"),
        "Several writes that land together or not at all": ("`batch`", "`db_write`"),
        "Read or write as a viewer, for proving a rule": ("`as_level`", "`asLevel`"),
        "Set the database's rules": ("`capabilities`", "`declare_capabilities`"),
        "See the rules in force": ("publish result", "`read_declaration`"),
        "Create a scheduled task": ("scheduler", "`create_trigger`"),
    }
    for operation, (claude_code, cowork) in expected.items():
        assert operation in rows, operation
        assert claude_code in rows[operation][0] and cowork in rows[operation][1], operation
    assert all(both[0] and both[1] for both in rows.values())
    assert "You need the `Artifact` and `ArtifactData` tools" not in SKILL


def test_cowork_declares_all_the_rules_together_after_the_first_publish() -> None:
    assert (
        "`declare_capabilities` with `base_version` and `capabilities`, after the first publish, **always all the rules together**; publishing again keeps them"
        in FLAT
    )


def test_a_refusal_that_looks_like_not_found_counts_only_when_the_owner_can_read_the_document() -> None:
    assert '**In Cowork a refusal can look like "not found".**' in FLAT
    assert "Count those as refused, but only because your own read finds the document" in FLAT


def test_nothing_is_left_of_storing_the_folder_in_parts() -> None:
    for leftover in (
        "parts first",
        "stored part",
        "in part",
        "parts than",
        "parts `pack`",
        "part-",
        "five parts",
        "one `ArtifactData` `batch`: a `set`",
    ):
        assert leftover not in FLAT, leftover


def test_a_page_stored_another_way_is_left_alone_and_nothing_is_moved_over() -> None:
    assert (
        "**Its `format` is anything but 0 or 2:** an earlier version of this skill stored the folder another way, and nothing is moved over from it."
        in FLAT
    )


def test_the_morning_task_is_made_with_the_downloads_folder_and_only_with_a_yes() -> None:
    assert "**The folder has to be attached when the task is created; it can't be added to a task afterwards.**" in FLAT
    assert "**Never create a scheduled task without the operator's yes**" in FLAT
    assert "don't ask a second time and don't export" in FLAT
    assert "The morning task can't read the Downloads folder, so nothing was refreshed." in FLAT


def test_a_second_store_in_one_session_gets_its_own_folders_and_never_rolls_back_past_the_last_store() -> None:
    assert "**Every store gets a `$STORE-new` and a `$PROOF` of its own**" in FLAT
    step = flat(store_step())
    assert "write back the index this write replaced" in step
    assert "**Never write back an index from before an earlier store of this session: the file it names is gone.**" in step
    assert "makes a new `$STORE-new` and a new `$PROOF` for each store, pins (c) to the version its last proof noted" in step


def test_cowork_is_told_what_its_tools_need_that_claude_codes_dont() -> None:
    assert "**Cowork's tools take the artifact's `slug`, not its link.**" in FLAT
    assert "Call `list_files` before any `publish_files` that changes an artifact, and pass `base_version`" in FLAT
    assert "**In Cowork, every write to a document that already exists needs `ifVersion`**, deletes included" in FLAT
    assert "never read it into the conversation to get past that" in FLAT


def test_the_operator_is_told_that_anyone_the_page_is_shared_with_may_read_the_folder() -> None:
    assert "anyone the page is shared with may be able to read that file through Claude's tools, names and spend included" in FLAT
    assert "Never say or imply that only editors can read the folder, or that the file's name keeps it private." in FLAT
    assert "where only the page's owner and people they give edit access can read it" not in FLAT
    assert "$DATA" not in SKILL


def test_a_store_stops_on_a_public_page_where_the_tools_can_tell() -> None:
    step = flat(store_step())
    assert step.index("**First check who the page is open to**, before every store, where the tools can tell you.") < step.index(
        "**(a) Publish the new file"
    )
    assert "`owner`, `users` and `org` carry on; **`public` stops the store.**" in step
    assert (
        "**A run nobody is watching can't check**: it carries on, and says in its summary that it couldn't check whether the page is public."
        in step
    )
    assert "needs `shared_live` with that value on every `publish_files` and `declare_capabilities`" in step
    rules = hard_rules()
    assert "**Nothing is stored on a page known to be public.**" in rules
    assert "a run nobody is watching can't check and says so in its summary" in rules
    assert "A public page stores nothing" not in SKILL


def test_a_public_page_that_already_holds_a_folder_is_said_to_be_open_now() -> None:
    step = flat(store_step())
    assert (
        "so the copy of the company's data already stored with it is open to them now. Nothing new was stored and nothing was removed."
        in step
    )
    assert "Making the page private again, in its Share menu, is what closes it" in step
    assert '"The page is open to anyone with the link, and so is the company data stored with it. Nothing new was stored.' in step
    assert "**On a public page,** store nothing, remove nothing and don't update the page." in step


def test_only_a_person_may_drop_months_to_make_the_folder_fit() -> None:
    step = flat(store_step())
    assert "**A run nobody is watching** changes nothing and stores nothing." in step
    assert "The stored folder has grown past what can be stored with the page." in step
    assert "**Only on their yes,** naming the months, move those months' folders out of `$FOLDER/raw/`" in step
    assert "those months would leave the dashboard's history" in step
    assert '**This is the one exception to "never delete a download".**' in step
    assert "where it says to report it" not in step
    assert "**Never delete a download.** The one exception is a person's yes" in hard_rules()


def test_a_rebuild_that_fails_reads_the_index_again_before_calling_the_folder_unreadable() -> None:
    assert "**First read the index once more.**" in FLAT
    assert "**Its version or its `file` changed:** start again from step 1 with new, empty folders, once." in FLAT
    assert "**if it is refused because the version moved, don't write it again**" in FLAT


def test_the_data_file_is_republished_only_by_a_run_that_packed_it() -> None:
    assert (
        "**After this step's publish, in a run that stored** (step 7): if it's gone, publish it again at once from that store's `$STORE-new/files`"
        in FLAT
    )
    assert "**After step 2's publish that put the rules back,** nothing is packed yet" in FLAT


def test_the_security_overview_says_who_may_read_the_stored_folder() -> None:
    overview = flat((SKILL_FOLDER / "references" / "security-overview.md").read_text(encoding="utf-8"))
    assert "**Anyone the page is shared with may be able to read that file, names and spend included.**" in overview
    assert "has not been tested with a second account" in overview
    assert "**So share the page only with people who may see all of that.**" in overview
    assert "**The file's name does not keep it private.**" in overview
    assert "**Nothing is stored on a page the refresh knows is public, but it can't always know.**" in overview
    assert "making the page private again is what closes it" in overview
    for claim in ("unguessable", "protected by", "Not yet verified", "being settled"):
        assert claim not in overview, claim


def test_the_morning_task_is_always_created_with_the_downloads_folder_named() -> None:
    assert (
        "**the Downloads folder's absolute path in `folders`, always**: a folder connected to this conversation does not carry over to the task"
        in FLAT
    )
    assert "the task gets the folders connected to this conversation" not in FLAT
    assert "**read `create_trigger`'s result for the task's folders.**" in FLAT
    assert "say plainly that you couldn't confirm the folder is attached" in FLAT
    assert "Its folders can't be seen from here, so ask the operator to open the task in the desktop app" in FLAT


def test_a_time_the_operator_names_is_scheduled_exactly() -> None:
    assert "If they name one, schedule exactly that time: never move it by a minute" in FLAT
    assert "Only when they name none, suggest a morning time and ask." in FLAT


def test_chrome_is_checked_again_in_the_same_conversation_before_a_new_one_is_asked_for() -> None:
    assert "**check again in this same conversation**" in FLAT
    assert (
        "Only if they still aren't there after that, say that Claude in Chrome has to be connected in the app and that a new conversation is needed."
        in FLAT
    )
    assert "Mention once that stage 2 will need Chrome open and signed in to claude.ai" in FLAT


def test_downloads_access_is_asked_for_once_and_a_suffixed_export_is_saved_as_downloaded() -> None:
    assert "**Ask once for access to that folder, to read and to delete together**" in FLAT
    assert "the morning task (stage 6) uses the same folder" in FLAT
    assert "pass it to `save` as it was downloaded, never renamed" in FLAT
    assert "delete them only on their yes; a run nobody is watching leaves them" in FLAT


def test_a_bills_amount_is_before_tax_and_a_charge_the_check_doesnt_compare_gets_no_row() -> None:
    assert (
        "`amount_usd` is the charge **before tax**, because the check compares it with seats bought times a before-tax price. Put the tax in `note`."
        in FLAT
    )
    assert "gets no row, and no `kind` of its own. Name it to the operator in the summary as something to look at." in FLAT


def test_stages_in_one_sitting_share_a_scratch_folder_and_an_unattended_run_always_cleans_up() -> None:
    assert (
        "**Stages done in one sitting with a person may share one `$RUN`**: it is cleaned up when the sitting ends or the person stops, not after every reply. A run nobody is watching always cleans up at its end."
        in FLAT
    )
    assert "for a run nobody is watching, always at its end" in hard_rules()
