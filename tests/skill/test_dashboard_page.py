"""The shipped dashboard page, built for real workspaces: what can be checked without a browser.

The page's script draws everything, so these tests read the built file: the data inside it, what
is hidden until the script or the viewer's rights say otherwise, and that nothing from the data
can become markup.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import build_dashboard_page as builder
import pytest

from demo.acme import build_acme_demo
from tests import test_page_data as workspaces

TEMPLATE = builder.TEMPLATE.read_text(encoding="utf-8")
DATA_OPENS = '<script type="application/json" id="spend-data">'
HOSTILE = '<img src=x onerror="alert(1)">"\'&</script><script>alert(1)</script>'
TABS = ("overview", "spend", "forecast", "savings", "usage", "page-settings")
# claude.ai keeps these link names for itself, so no tab may use one.
RESERVED_LINK_NAMES = ("settings", "sidebar", "customize", "upgrade", "downloads")

Json = dict[str, object]


def embedded(page: str) -> object:
    start = page.index(DATA_OPENS) + len(DATA_OPENS)
    return json.loads(page[start : page.index("</script>", start)])


def around_the_data(page: str) -> str:
    """The page with the embedded data cut out: the template's own markup, styles and script."""
    start = page.index(DATA_OPENS) + len(DATA_OPENS)
    return page[:start] + page[page.index("</script>", start) :]


def opening_tag(page: str, element_id: str) -> str:
    found = re.search(rf'<[a-z0-9]+ [^>]*\bid="{re.escape(element_id)}"[^>]*>', page)
    assert found, f"the page has no element with id {element_id}"
    return found.group(0)


def stages(dashboard: object) -> dict[str, bool]:
    assert isinstance(dashboard, dict)
    setup = dashboard["setup"]
    assert isinstance(setup, dict)
    return {stage["id"]: stage["done"] for stage in setup["stages"]}


@pytest.fixture(scope="module")
def acme(tmp_path_factory: pytest.TempPathFactory) -> Json:
    loaded: object = json.loads(build_acme_demo(tmp_path_factory.mktemp("demo") / "acme").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


@pytest.fixture
def ramp_only(tmp_path: Path) -> Json:
    return workspaces.built(tmp_path, *workspaces.LADDER["ramp only"])


@pytest.fixture
def mid_setup(tmp_path: Path) -> Json:
    return workspaces.built(tmp_path, *workspaces.LADDER["seat prices"])


def test_the_acme_page_holds_the_engines_data_unchanged_and_no_empty_slot(acme: Json) -> None:
    page = builder.build_page(acme, TEMPLATE)

    assert embedded(page) == acme
    assert not re.findall(r"__[A-Z_]+__", around_the_data(page))
    assert "<title>Acme AI spend</title>" in page


def test_the_acme_page_is_built_from_the_keys_the_new_page_reads(acme: Json) -> None:
    for key in ("headline", "actions", "teams", "people", "counts", "savings", "forecast_ahead", "daily", "checks", "usage", "setup"):
        assert acme.get(key), f"the demo has nothing under {key}"
    assert all(stages(acme).values())


def test_a_ramp_only_page_carries_the_setup_stages_that_arent_done(ramp_only: Json) -> None:
    page = builder.build_page(ramp_only, TEMPLATE)

    done = stages(embedded(page))
    assert done["ramp"] is True
    assert [stage for stage, finished in done.items() if not finished] == ["usage_export", "seat_prices", "roster", "bills", "schedule"]
    assert not re.findall(r"__[A-Z_]+__", around_the_data(page))


def test_a_mid_setup_page_carries_what_is_done_and_what_is_next(mid_setup: Json) -> None:
    page = builder.build_page(mid_setup, TEMPLATE)

    done = stages(embedded(page))
    assert (done["ramp"], done["usage_export"], done["seat_prices"], done["roster"]) == (True, True, True, False)
    assert embedded(page) == mid_setup


def test_the_setup_checklist_and_everything_for_editors_start_hidden() -> None:
    for element_id in ("setup-panel", "tab-page-settings", "page-settings", "drop-panel", "drop-zone", "no-data", "not-drawn"):
        assert " hidden" in opening_tag(TEMPLATE, element_id), f"{element_id} would show before the page knows it should"
    assert "Ask Claude to continue setup" in TEMPLATE


def test_the_tabs_are_overview_spend_forecast_savings_usage_with_settings_last() -> None:
    assert re.findall(r'role="tab" id="tab-([a-z-]+)"', TEMPLATE) == list(TABS)
    for tab in TABS:
        assert 'role="tabpanel"' in opening_tag(TEMPLATE, tab)
        assert tab not in RESERVED_LINK_NAMES


def test_settings_holds_the_drop_panel_and_the_roster() -> None:
    start = TEMPLATE.index('id="page-settings"')
    settings = TEMPLATE[start : TEMPLATE.index("</main>", start)]

    assert 'id="drop-panel"' in settings
    assert "Files for the Next Refresh" in settings
    assert 'id="roster-panel"' in settings
    assert "Corrections only" in settings
    assert "This doesn't change anyone's real seat." in settings
    assert 'id="roster-edit"' in settings


def test_settings_opens_only_after_the_viewer_is_known_to_be_an_editor() -> None:
    script = TEMPLATE[TEMPLATE.index("</script>", TEMPLATE.index(DATA_OPENS)) :]
    shows = [match.start() for match in re.finditer(r'byId\("tab-page-settings"\)\.hidden = false', script)]

    assert shows, "nothing ever shows the Settings link"
    for position in shows:
        before = script[:position]
        assert before.rfind("canEdit()") > before.rfind("async function start()"), "Settings would show before the edit check"


def test_no_value_is_ever_written_as_markup() -> None:
    for unsafe in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "setHTMLUnsafe",
        "setHTML",
        "parseHTMLUnsafe",
        "DOMParser",
        "document.write",
        "createContextualFragment",
        "srcdoc",
        "eval(",
        "new Function",
    ):
        assert unsafe not in TEMPLATE, f"the page uses {unsafe}"


def test_hostile_names_stay_inside_the_data_as_text(acme: Json) -> None:
    hostile: Json = json.loads(json.dumps(acme))
    about = hostile["about"]
    teams = hostile["teams"]
    spend = hostile["spend"]
    usage = hostile["usage"]
    ahead = hostile["forecast_ahead"]
    assert (
        isinstance(about, dict)
        and isinstance(teams, dict)
        and isinstance(spend, dict)
        and isinstance(usage, dict)
        and isinstance(ahead, dict)
    )
    about["company"] = HOSTILE
    teams["rows"][0]["team"] = HOSTILE
    spend["api_keys"][0]["api_key"] = HOSTILE
    usage["models"][0]["label"] = HOSTILE
    ahead["by_team"][0]["known_changes"] = [{"amount_cents": 100, "note": HOSTILE}]

    page = builder.build_page(hostile, TEMPLATE)

    assert embedded(page) == hostile
    assert page.count("</script>") == TEMPLATE.count("</script>")
    assert page.count("<script") == TEMPLATE.count("<script")
    assert "<img src=x" not in page
    assert "<title>&lt;img src=x onerror=&quot;alert(1)&quot;&gt;" in page
    start = page.index(DATA_OPENS) + len(DATA_OPENS)
    assert "<" not in page[start : page.index("</script>", start)]


def test_a_hostile_name_cannot_turn_the_drop_control_on(acme: Json) -> None:
    hostile: Json = json.loads(json.dumps(acme))
    teams = hostile["teams"]
    assert isinstance(teams, dict)
    teams["rows"][0]["team"] = f'{builder.DROP_OFFS_SLOT}" data-ready="yes'

    page = builder.build_page(hostile, TEMPLATE)

    assert around_the_data(page).count('data-ready="no"') == 1
    assert 'data-ready="no"' in opening_tag(page, "drop-panel")
    assert 'data-ready="yes"' not in around_the_data(page)


def test_the_switch_turns_the_drop_control_on_only_when_the_builder_says_so(acme: Json) -> None:
    assert 'data-ready="yes"' in opening_tag(builder.build_page(acme, TEMPLATE, drop_offs=True), "drop-panel")
    assert 'data-ready="no"' in opening_tag(builder.build_page(acme, TEMPLATE), "drop-panel")


def test_the_page_stores_nothing_new_in_the_database() -> None:
    assert set(re.findall(r'\.collection\(("[a-z]+"|[A-Z_]+)\)', TEMPLATE)) == {'"seats"', '"tools"', "DROP_COLLECTION"}
    assert set(re.findall(r'claude\.use\("([a-z]+)"\)', TEMPLATE)) == {"user", "db"}


def test_both_themes_and_reduced_motion_are_designed() -> None:
    assert "@media (prefers-color-scheme: dark)" in TEMPLATE
    assert ':root:not([data-theme="light"])' in TEMPLATE
    assert ':root[data-theme="dark"]' in TEMPLATE
    for animated in re.finditer(r"animation:|transition:", TEMPLATE):
        inside = TEMPLATE.rfind("@media (prefers-reduced-motion: no-preference)", 0, animated.start())
        assert inside != -1, "motion outside the reduced-motion guard"


def test_the_page_says_forecast_and_never_plan() -> None:
    assert not re.findall(r"\bplan(?:s|ned)?\b", TEMPLATE, flags=re.IGNORECASE)
