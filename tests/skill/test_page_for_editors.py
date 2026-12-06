"""Settings, the seat roster and the drop panel, run as a viewer would meet them and as an editor would.

The page's own scripts run in Node against a stand-in for Claude's runtime (run_page.js), which
records every read and write of the page's database. So these check who is shown what, what is
read for whom, and exactly what a click writes; they don't check Claude's real database rules,
which the skill proves on the published page.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from demo.acme import build_acme_demo
from tests.skill.page_runner import Json, needs_node, page_of, run_page, shown_in

HOSTILE = '<img src=x onerror="alert(1)">'
SEATS: Json = {
    "pat-lee": {"name": "Pat Lee", "email": "pat.lee@acme.example", "team": "Sales", "anthropic": "standard", "openai": "none"},
    "sam-cho": {"name": "Sam Cho", "email": "sam.cho@acme.example", "team": "Engineering", "anthropic": "premium", "openai": "business"},
}
WAITING_EXPORT: Json = {
    "type": "drop",
    "format": 1,
    "kind": "export",
    "name": "spend-report-2026-11-01-to-2026-11-20.csv",
    "size": 120,
    "parts": 1,
    "dropped_on": "2026-11-21",
    "state": "waiting",
}
EXPORT_FILE: Json = {"name": "spend-report-acme-2026-11-01-to-2026-11-23.csv", "text": "user_email,product,model\n" + "x" * 400}
CURSOR_YEARLY: Json = {"vendor": "Cursor", "included": True, "billing": "yearly"}
NOT_EDITORS = ("viewer", "rejects", "says-false-as-text", "no-answer")


@pytest.fixture(scope="module")
def acme(tmp_path_factory: pytest.TempPathFactory) -> Json:
    loaded: object = json.loads(build_acme_demo(tmp_path_factory.mktemp("demo") / "acme").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


@pytest.fixture(scope="module")
def page(acme: Json, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Acme's page with drop-offs switched on, as the builder writes it once the inbox rule is proven."""
    return page_of(tmp_path_factory.mktemp("on"), acme, drop_offs=True)


@pytest.fixture(scope="module")
def page_without_drop_offs(acme: Json, tmp_path_factory: pytest.TempPathFactory) -> Path:
    return page_of(tmp_path_factory.mktemp("off"), acme, drop_offs=False)


def ops(did: Json, *kinds: str) -> list[Json]:
    done = did["ops"]
    assert isinstance(done, list)
    return [op for op in done if op["op"] in kinds]


def writes(did: Json) -> list[Json]:
    return ops(did, "set", "update", "delete")


def stored_in(op: Json) -> Json:
    """The document a write put in the database."""
    data = op["data"]
    assert isinstance(data, dict)
    return data


def open_fields(did: Json) -> list[str]:
    """The corrections still open on screen when the run ended."""
    fields = did["fields"]
    assert isinstance(fields, list)
    return [str(field) for field in fields]


def hidden(did: Json, element_id: str) -> bool:
    said = did["said"]
    assert isinstance(said, dict)
    return bool(said[element_id]["hidden"])


def editor(**scenario: object) -> Json:
    return {"role": "editor", "seats": SEATS, "inbox": {}, **scenario}


# ---- Who gets Settings, and what is read for whom ----


@needs_node
def test_with_no_claude_runtime_behind_the_page_there_is_no_settings_and_nothing_is_read(page: Path) -> None:
    did = run_page(page)
    shown = shown_in(did)

    assert hidden(did, "tab-page-settings") and hidden(did, "page-settings") and shown["on-pace"].startswith("$")
    assert did["ops"] == [] and did["markup"] == []


@pytest.mark.parametrize("role", NOT_EDITORS)
@needs_node
def test_only_a_plain_yes_from_can_edit_opens_settings_or_reads_the_database(page: Path, role: str) -> None:
    did = run_page(page, {"role": role, "seats": SEATS, "inbox": {"drop-1": WAITING_EXPORT}, "tools": {"tool-cursor": CURSOR_YEARLY}})
    shown = shown_in(did)

    assert hidden(did, "tab-page-settings"), f"the Settings link shows for a viewer whose canEdit {role}"
    assert hidden(did, "drop-panel") and hidden(did, "drop-zone")
    # No collection is read, and the database isn't even asked for.
    assert ops(did, "read") == [] and writes(did) == []
    assert [op["name"] for op in ops(did, "use")] == ["user", "user", "user"]
    assert "Pat Lee" not in "\n".join(shown.values())
    assert shown["tools-body"] == "" and "Pending" not in "\n".join(shown.values())


@needs_node
def test_an_editor_gets_settings_with_the_roster_and_the_drop_panel(page: Path) -> None:
    did = run_page(page, editor(inbox={"drop-1": WAITING_EXPORT}))
    shown = shown_in(did)

    assert not hidden(did, "tab-page-settings") and not hidden(did, "drop-panel") and not hidden(did, "drop-zone")
    assert "Pat Lee" in shown["roster-body"] and "Sam Cho" in shown["roster-body"]
    assert "spend-report-2026-11-01-to-2026-11-20.csv" in shown["drop-body"] and "Waiting for the next refresh" in shown["drop-body"]
    assert sorted(str(op["collection"]) for op in ops(did, "read")) == ["inbox", "seats", "tools"]
    assert writes(did) == []


@needs_node
def test_a_seat_row_that_holds_nothing_is_left_out_and_the_rest_of_the_roster_still_loads(page: Path) -> None:
    shown = shown_in(run_page(page, editor(seats={"empty-row": None, "text-row": "seat", "list-row": [1], **SEATS})))

    assert "Pat Lee" in shown["roster-body"] and "Sam Cho" in shown["roster-body"]
    assert "Loading the roster" not in shown["roster-body"]


# ---- Nothing from the database is ever markup ----


@needs_node
def test_a_roster_name_holding_markup_is_shown_as_the_text_it_is(page: Path) -> None:
    seats = {"mallory": {"name": HOSTILE, "email": HOSTILE, "team": HOSTILE, "anthropic": HOSTILE}}
    did = run_page(page, editor(seats=seats, steps=[{"click": "roster-edit"}]))

    assert did["markup"] == []
    assert HOSTILE in shown_in(did)["roster-body"]


@needs_node
def test_a_dropped_files_name_holding_markup_is_shown_as_the_text_it_is(page: Path) -> None:
    drop = {
        **WAITING_EXPORT,
        "name": HOSTILE + ".csv",
        "state": "refused",
        "reason": HOSTILE,
        "kind": HOSTILE,
        "prices": [{"vendor": HOSTILE, "seat_type": HOSTILE, "invoice_usd": "30.00", "settings_usd": "25.00"}],
    }
    did = run_page(page, editor(inbox={"drop-1": drop}))

    assert did["markup"] == []
    assert HOSTILE + ".csv" in shown_in(did)["drop-body"]


@needs_node
def test_no_page_script_writes_markup_at_any_setup_stage(page: Path, page_without_drop_offs: Path) -> None:
    for built in (page, page_without_drop_offs):
        assert run_page(built, editor(steps=[{"click": "roster-edit"}]))["markup"] == []


# ---- The roster: read-only until Edit, and a save writes one field ----


@needs_node
def test_the_roster_has_nothing_to_change_until_edit_roster_is_clicked(page: Path) -> None:
    before = run_page(page, editor())
    after = run_page(page, editor(steps=[{"click": "roster-edit"}]))

    assert open_fields(before) == []
    assert "Claude Standard" not in shown_in(before)["roster-body"] and "Standard" in shown_in(before)["roster-body"]
    assert sorted(open_fields(after)) == [
        "seat-anthropic-pat-lee",
        "seat-anthropic-sam-cho",
        "seat-openai-pat-lee",
        "seat-openai-sam-cho",
    ]
    assert writes(after) == []


@needs_node
def test_saving_a_correction_updates_that_one_field_of_that_one_person(page: Path) -> None:
    did = run_page(
        page,
        editor(
            steps=[
                {"click": "roster-edit"},
                {"set": "seat-anthropic-pat-lee", "value": "premium", "fire": "change"},
                {"click": "roster-save"},
            ]
        ),
    )

    # An update of one field: setting the row would wipe the name, team and the other vendor's seat.
    assert writes(did) == [{"op": "update", "path": "seats/pat-lee", "data": {"anthropic": "premium"}}]
    assert shown_in(did)["roster-status"] == "Saved. The next refresh uses it."
    assert open_fields(did) == []


@needs_node
def test_undo_changes_writes_nothing(page: Path) -> None:
    did = run_page(
        page,
        editor(
            steps=[
                {"click": "roster-edit"},
                {"set": "seat-anthropic-pat-lee", "value": "premium", "fire": "change"},
                {"click": "roster-undo"},
            ]
        ),
    )

    assert writes(did) == [] and open_fields(did) == []


@needs_node
def test_a_save_the_database_refuses_says_the_row_is_gone_or_access_was_lost(page: Path) -> None:
    did = run_page(
        page,
        editor(
            refuse_writes=True,
            steps=[
                {"click": "roster-edit"},
                {"set": "seat-openai-sam-cho", "value": "none", "fire": "change"},
                {"click": "roster-save"},
            ],
        ),
    )

    assert shown_in(did)["roster-status"] == (
        "Not saved: the row is gone, or you no longer have edit access. Reload the page; if it still fails, "
        "ask whoever shared it for edit access."
    )
    # The correction stays on screen to try again.
    assert "seat-openai-sam-cho" in open_fields(did)


# ---- The drop panel ----


@needs_node
def test_with_the_switch_off_an_editor_is_told_how_to_set_drop_offs_up_and_no_file_is_taken(page_without_drop_offs: Path) -> None:
    did = run_page(page_without_drop_offs, editor(inbox={"drop-1": WAITING_EXPORT}, steps=[{"drop": "drop-zone", "files": [EXPORT_FILE]}]))
    shown = shown_in(did)
    listeners = did["listeners"]
    assert isinstance(listeners, dict)

    assert (
        hidden(did, "drop-zone")
        and not hidden(did, "tab-page-settings")
        and shown["drop-body"].startswith("Dropping files isn't set up for this page yet.")
    )
    assert sorted(str(op["collection"]) for op in ops(did, "read")) == ["seats", "tools"]
    assert writes(did) == []
    # Nothing listens for a file at all: not the box, not the button, not the page around them.
    assert "drop-zone" not in listeners and "drop-input" not in listeners and "drop-choose" not in listeners
    assert "drop" not in listeners["document"]


@needs_node
def test_a_dropped_export_is_stored_as_its_parts_first_and_its_record_last(page: Path) -> None:
    big = {**EXPORT_FILE, "text": "user_email,product,model\n" + "x" * 400_000}
    did = run_page(page, editor(steps=[{"drop": "drop-zone", "files": [big]}]))
    stored = writes(did)

    assert [op["op"] for op in stored] == ["set", "set", "set", "set"]
    assert [str(op["path"]).rpartition(".part-")[2] for op in stored[:3]] == ["001", "002", "003"]
    record = stored[-1]
    assert ".part-" not in str(record["path"]) and str(stored[0]["path"]).startswith(str(record["path"]) + ".part-")
    data = record["data"]
    assert isinstance(data, dict)
    assert (data["type"], data["kind"], data["name"], data["parts"], data["state"], data["size"]) == (
        "drop",
        "export",
        EXPORT_FILE["name"],
        3,
        "waiting",
        400_025,
    )
    assert all(stored_in(op)["type"] == "part" for op in stored[:3])
    assert shown_in(did)["drop-status"] == "Stored 1 file."


@needs_node
def test_a_file_over_three_megabytes_is_turned_away_before_anything_is_stored(page: Path) -> None:
    too_big = {"name": "invoice-november.pdf", "text": "%PDF-1.7 small inside", "size": 3 * 1024 * 1024 + 1}
    did = run_page(page, editor(steps=[{"drop": "drop-zone", "files": [too_big]}]))

    assert writes(did) == []
    assert shown_in(did)["drop-status"] == "invoice-november.pdf is over 3 MB, the most one file can be."


@needs_node
def test_a_pdf_in_name_only_is_turned_away(page: Path) -> None:
    fake = {"name": "invoice-november.pdf", "text": "MZ this is not a PDF"}
    real = {"name": "invoice-november.pdf", "text": "%PDF-1.7 the real thing"}

    turned_away = run_page(page, editor(steps=[{"pick": "drop-input", "files": [fake]}]))
    stored = run_page(page, editor(steps=[{"pick": "drop-input", "files": [real]}]))

    assert writes(turned_away) == []
    assert shown_in(turned_away)["drop-status"] == "invoice-november.pdf isn't a PDF inside. Save the invoice as a PDF and drop that."
    assert [op["op"] for op in writes(stored)] == ["set", "set"]
    assert stored_in(writes(stored)[-1])["kind"] == "invoice"


@pytest.mark.parametrize(
    "name, problem",
    [
        ("spend-report-2026-02-01-to-2026-02-30.csv", "is named for days that aren't on the calendar."),
        ("spend-report-2026-13-01-to-2026-13-09.csv", "is named for days that aren't on the calendar."),
        ("spend-report-2026-11-20-to-2026-11-01.csv", "is named for days that aren't on the calendar."),
        ("spend-report-2026-11-05-to-2026-11-20.csv", "has to start on a month's 1st and stay within that month."),
        ("spend-report.csv", "isn't named for the days it covers."),
        ("notes.txt", "isn't a CSV or a PDF."),
    ],
)
@needs_node
def test_an_export_named_for_days_that_cant_be_is_turned_away(page: Path, name: str, problem: str) -> None:
    did = run_page(page, editor(steps=[{"drop": "drop-zone", "files": [{"name": name, "text": "a,b\n1,2\n"}]}]))

    assert writes(did) == []
    assert problem in shown_in(did)["drop-status"]


@needs_node
def test_a_store_the_database_refuses_takes_back_what_it_wrote_and_says_why(page: Path) -> None:
    did = run_page(page, editor(refuse_writes=True, steps=[{"drop": "drop-zone", "files": [EXPORT_FILE]}]))

    assert shown_in(did)["drop-status"].endswith("You can open this page but can't add files to it. Ask whoever shared it for edit access.")
    assert not [op for op in writes(did) if op["op"] == "set" and ".part-" not in str(op["path"])]


@needs_node
def test_removing_a_waiting_file_deletes_its_record_before_its_parts(page: Path) -> None:
    did = run_page(
        page,
        editor(
            inbox={"drop-1": WAITING_EXPORT, "drop-1.part-001": {"type": "part", "content": "eA=="}},
            steps=[{"click": {"within": "drop-body", "text": "Remove"}}],
        ),
    )

    assert [(op["op"], op["path"]) for op in writes(did)] == [("delete", "inbox/drop-1"), ("delete", "inbox/drop-1.part-001")]
    assert shown_in(did)["drop-status"] == "Removed."


# ---- Tools: which company-wide tools count, and how each is billed ----


@needs_node
def test_an_editor_sees_each_tool_with_what_was_paid_and_nothing_to_change_until_edit(page: Path) -> None:
    did = run_page(page, editor())
    shown = shown_in(did)

    assert not hidden(did, "tools-panel") and not hidden(did, "tools-edit") and hidden(did, "tools-save")
    assert shown["tools-body"].splitlines()[1:] == [
        "Cursor | Paid this month: $504 | Last paid: $504 in Nov | Counted: Included | Billing: Monthly",
        "Perplexity | Paid this month: $126 | Last paid: $126 in Nov | Counted: Included | Billing: Monthly",
        "Granola | Paid this month: $101 | Last paid: $101 in Nov | Counted: Included | Billing: Monthly",
    ]
    assert shown["tools-text"].startswith("A change here takes effect at the next refresh.")
    assert not [field for field in open_fields(did) if field.startswith("tool-")]
    assert writes(did) == []


@needs_node
def test_changing_a_tool_writes_nothing_until_save_is_pressed(page: Path) -> None:
    did = run_page(
        page,
        editor(
            steps=[
                {"click": "tools-edit"},
                {"tick": "tool-included-tool-granola", "on": False},
                {"set": "tool-billing-tool-cursor", "value": "yearly", "fire": "change"},
            ]
        ),
    )

    assert writes(did) == []
    assert "tool-included-tool-granola" in open_fields(did) and "tool-billing-tool-cursor" in open_fields(did)
    assert not hidden(did, "tools-save") and shown_in(did)["tools-undo"] == "Undo changes"


@needs_node
def test_saving_writes_only_the_tools_that_changed_with_their_name_and_two_choices(page: Path) -> None:
    did = run_page(
        page,
        editor(
            steps=[
                {"click": "tools-edit"},
                {"tick": "tool-included-tool-granola", "on": False},
                {"set": "tool-billing-tool-cursor", "value": "yearly", "fire": "change"},
                {"click": "tools-save"},
            ]
        ),
    )
    shown = shown_in(did)

    assert [(op["op"], op["path"], op["data"]) for op in writes(did)] == [
        ("set", "tools/tool-granola", {"vendor": "Granola", "included": False, "billing": "monthly"}),
        ("set", "tools/tool-cursor", {"vendor": "Cursor", "included": True, "billing": "yearly"}),
    ]
    assert shown["tools-status"] == "Saved. The next refresh applies it."
    # What was saved reads back as waiting, and the fields are gone again.
    assert shown["tools-body"].splitlines()[1:] == [
        "CursorPending until the next refresh | Paid this month: $504 | Last paid: $504 in Nov | Counted: Included | Billing: Yearly",
        "Perplexity | Paid this month: $126 | Last paid: $126 in Nov | Counted: Included | Billing: Monthly",
        "GranolaPending until the next refresh | Paid this month: $101 | Last paid: $101 in Nov | Counted: Left out | Billing: Monthly",
    ]
    assert not [field for field in open_fields(did) if field.startswith("tool-")]


@needs_node
def test_a_choice_put_back_to_what_it_was_is_not_a_change(page: Path) -> None:
    did = run_page(
        page,
        editor(
            steps=[
                {"click": "tools-edit"},
                {"tick": "tool-included-tool-granola", "on": False},
                {"tick": "tool-included-tool-granola", "on": True},
                {"click": "tools-save"},
            ]
        ),
    )

    assert writes(did) == [] and shown_in(did)["tools-undo"] == "Done"


@needs_node
def test_stored_tool_rows_that_arent_one_of_the_choices_are_ignored_and_never_shown(page: Path) -> None:
    stored: Json = {
        "tool-cursor": {"vendor": "Cursor", "included": "yes", "billing": HOSTILE},
        # Another tool's choice under this tool's document, and a tool the page was never given.
        "tool-granola-2": {"vendor": "Perplexity", "included": False, "billing": "yearly"},
        "tool-evil": {"vendor": HOSTILE, "included": False, "billing": "yearly"},
        "tool-granola": {"vendor": "Granola", "included": False, "billing": "yearly", "note": HOSTILE},
        "junk": "not a row at all",
    }
    did = run_page(
        page,
        editor(
            tools=stored,
            steps=[
                {"click": "tools-edit"},
                # A field made to hold something that isn't offered changes nothing.
                {"set": "tool-billing-tool-cursor", "value": HOSTILE, "fire": "change"},
                {"click": "tools-save"},
            ],
        ),
    )
    shown = shown_in(did)

    assert did["markup"] == [] and "onerror" not in "\n".join(shown.values())
    assert writes(did) == []
    lines = shown["tools-body"].splitlines()[1:]
    assert lines[0].startswith("Cursor | ") and lines[1].startswith("Perplexity | ")
    assert lines[2].startswith("GranolaPending until the next refresh | ")


@needs_node
def test_a_refused_tool_save_says_what_to_do_and_keeps_the_change_on_screen(page: Path) -> None:
    did = run_page(
        page,
        editor(
            refuse_writes=True,
            steps=[
                {"click": "tools-edit"},
                {"tick": "tool-included-tool-cursor", "on": False},
                {"click": "tools-save"},
            ],
        ),
    )

    assert shown_in(did)["tools-status"] == (
        "Not saved: you no longer have edit access. Reload the page; if it still fails, ask whoever shared it for edit access."
    )
    assert "tool-included-tool-cursor" in open_fields(did) and not hidden(did, "tools-save")


@needs_node
def test_when_the_stored_choices_cant_be_read_the_tools_still_show_and_cant_be_changed(page: Path) -> None:
    did = run_page(page, editor(refuse_reads=["tools"]))
    shown = shown_in(did)

    assert shown["tools-status"].startswith("The saved choices didn't load, so they can't be changed yet.")
    assert hidden(did, "tools-edit") and not hidden(did, "tools-retry")
    assert shown["tools-body"].splitlines()[1].startswith("Cursor | Paid this month: $504")
    # The roster is its own block and carries on.
    assert "Pat Lee" in shown["roster-body"]


@needs_node
def test_with_no_tools_named_in_settings_there_is_no_tools_section_and_nothing_is_read_for_it(acme: Json, tmp_path: Path) -> None:
    did = run_page(page_of(tmp_path, {**acme, "tools_settings": None}, drop_offs=True), editor())

    assert shown_in(did)["tools-body"] == ""
    assert "tools" not in [op["collection"] for op in ops(did, "read")]


def with_tools(acme: Json, rows: list[Json]) -> Json:
    section = acme["tools_settings"]
    assert isinstance(section, dict)
    return {**acme, "tools_settings": {**section, "rows": rows}}


def tool_row(vendor: str, identifier: object, **more: object) -> Json:
    return {
        "vendor": vendor,
        "id": identifier,
        "included": True,
        "billing": "monthly",
        "paid_this_month_cents": 100,
        "last_paid_cents": 100,
        "last_paid_month": "2026-11",
        "yearly_charge_cents": None,
        "later": None,
        **more,
    }


@needs_node
def test_a_tool_is_saved_to_the_document_the_engine_named_even_when_its_name_was_cut_short(acme: Json, tmp_path: Path) -> None:
    shown_name = "Northwind Assistant Platform Platform Platform Platform Platform Platform Pla…"
    data = with_tools(acme, [tool_row(shown_name, "tool-northwind-assistant-platform")])
    did = run_page(
        page_of(tmp_path, data, drop_offs=True),
        editor(
            steps=[
                {"click": "tools-edit"},
                {"tick": "tool-included-tool-northwind-assistant-platform", "on": False},
                {"click": "tools-save"},
            ]
        ),
    )

    assert [(op["path"], op["data"]) for op in writes(did)] == [
        ("tools/tool-northwind-assistant-platform", {"vendor": shown_name, "included": False, "billing": "monthly"}),
    ]


@needs_node
def test_a_tool_row_without_a_plain_document_name_of_its_own_is_left_out(acme: Json, tmp_path: Path) -> None:
    data = with_tools(
        acme,
        [
            tool_row("Cursor", "tool-cursor"),
            tool_row("Granola", "tool-cursor"),  # another tool's document
            tool_row("Perplexity", "tools/../workspace/index"),
            tool_row("Wispr", "tool-" + "w" * 90),
            tool_row("Unnamed", None),
        ],
    )
    did = run_page(page_of(tmp_path, data, drop_offs=True), editor(steps=[{"click": "tools-edit"}]))

    lines = shown_in(did)["tools-body"].splitlines()[1:]
    assert len(lines) == 1 and lines[0].startswith("Cursor")
    assert [field for field in open_fields(did) if field.startswith("tool-")] == ["tool-included-tool-cursor", "tool-billing-tool-cursor"]


@needs_node
def test_a_choice_recorded_for_next_month_is_said_and_is_not_pending(acme: Json, tmp_path: Path) -> None:
    later: Json = {
        "included": False,
        "billing": "monthly",
        "from": "2026-12",
        "text": "From December: left out of the analysis and billed monthly.",
    }
    data = with_tools(acme, [tool_row("Granola", "tool-granola", later=later)])
    did = run_page(page_of(tmp_path, data, drop_offs=True), editor(steps=[{"click": "tools-edit"}]))
    shown = shown_in(did)

    line = shown["tools-body"].splitlines()[1]
    assert line.startswith("GranolaFrom December: left out of the analysis and billed monthly.")
    assert "Pending" not in line
    # Edit opens on what the next refresh will use, so saving unchanged writes nothing.
    assert writes(did) == []
