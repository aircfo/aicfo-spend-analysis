"""The card page's own script, run without a browser: what the card says for a person, a company and a card with nothing in it."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from aicfo_spend.wrapped import card as rules

from .card_pages import Json, company_card, empty_card, every_node, needs_node, page_of, parts_of, person_card, run_page, texts_in, words_of

SVG_NAMESPACE = "http://www.w3.org/2000/svg"


def drawn(tmp_path: Path, card: Json) -> Json:
    """The card the page drew, having checked it wrote no markup and said nothing went wrong."""
    did = run_page(page_of(tmp_path / "page", card))
    assert did["markup"] == []
    said = did["said"]
    assert isinstance(said, dict) and said["save-status"]["text"] == "" and not said["save"]["hidden"]
    svg = did["card"]
    assert isinstance(svg, dict)
    return svg


def attributes_of(node: Json) -> dict[str, str]:
    attributes = node["attributes"]
    assert isinstance(attributes, dict)
    return {str(name): str(value) for name, value in attributes.items()}


def all_words(svg: Json) -> list[str]:
    return texts_in(svg)


def with_parts(card: Json, **parts: object) -> Json:
    return {**copy.deepcopy(card), **parts}


@needs_node
def test_a_personal_card_leads_with_the_archetype_then_style_work_badges_and_numbers(tmp_path: Path) -> None:
    svg = drawn(tmp_path, person_card())

    assert words_of(svg, "header") == ["2026 WITH CLAUDE", "Pat Lee"]
    assert words_of(svg, "hero") == ["The Builder", "Mostly here to make software"]
    assert words_of(svg, "style") == ["Orchestrator style", "Hands work to subagents and scheduled tasks"]
    assert [texts_in(bar) for bar in parts_of(svg, "bar")] == [
        ["Building software", "48%"],
        ["Automating", "24%"],
        ["Working with numbers", "15%"],
    ]
    assert words_of(svg, "pill") == ["Daily Driver", "On a Streak", "Night Owl"]
    assert [texts_in(stat) for stat in parts_of(svg, "stat")] == [
        ["412", "SESSIONS"],
        ["142", "ACTIVE DAYS"],
        ["23", "DAY STREAK"],
        ["9pm", "PEAK HOUR"],
    ]
    assert words_of(svg, "footer") == ["Apr 14 – Dec 4, 2026  ·  12 days missing", "Made with AI Wrapped"]
    assert parts_of(svg, "families") == []


@needs_node
def test_a_company_card_leads_with_its_requests_then_products_the_mix_models_and_extras(tmp_path: Path) -> None:
    svg = drawn(tmp_path, company_card())

    assert words_of(svg, "header") == ["2026 WITH CLAUDE", "Acme"]
    assert words_of(svg, "hero") == ["1.2M", "requests", "from 42 people active"]
    assert [texts_in(bar) for bar in parts_of(svg, "bar")] == [["Cowork", "51%"], ["Claude Code", "33%"], ["Chat", "15%"]]
    assert words_of(svg, "pill") == ["21 people mostly in Cowork", "12 people mostly in Claude Code", "6 people mostly in Chat"]
    assert words_of(svg, "family") == ["Opus 58%", "Sonnet 35%", "Haiku 7%"]
    assert [texts_in(stat) for stat in parts_of(svg, "stat")] == [
        ["October", "BUSIEST MONTH"],
        ["37", "SKILLS SHARED"],
        ["112", "SCHEDULED TASKS"],
    ]
    assert words_of(svg, "footer") == ["Apr 14 – Dec 4, 2026  ·  12 days missing", "Made with AI Wrapped"]
    assert parts_of(svg, "style") == []


@needs_node
def test_each_bar_is_as_long_as_its_share(tmp_path: Path) -> None:
    svg = drawn(tmp_path, person_card())

    lengths = []
    for bar in parts_of(svg, "bar"):
        track, filled = (attributes_of(node) for node in every_node(bar) if node["tag"] == "rect")
        lengths.append((attributes_of(bar)["data-share"], round(100 * int(filled["width"]) / int(track["width"]))))

    assert lengths == [("48", 48), ("24", 24), ("15", 15)]


@needs_node
def test_the_card_is_one_svg_of_the_size_feeds_like_described_in_a_sentence(tmp_path: Path) -> None:
    svg = drawn(tmp_path, person_card())
    attributes = attributes_of(svg)

    assert (svg["tag"], svg["namespace"]) == ("svg", SVG_NAMESPACE)
    assert (attributes["width"], attributes["height"], attributes["viewBox"]) == ("1080", "1350", "0 0 1080 1350")
    assert attributes["role"] == "img"
    assert attributes["aria-label"] == (
        "Pat Lee: 2026 with Claude. The Builder, Mostly here to make software. Orchestrator style. "
        "What the work was: Building software 48%, Automating 24%, Working with numbers 15%. "
        "Daily Driver, On a Streak, Night Owl. 412 sessions, 142 active days, 23 day streak, 9pm peak hour. "
        "Apr 14 – Dec 4, 2026, 12 days missing."
    )
    assert {str(node["namespace"]) for node in every_node(svg)} == {SVG_NAMESPACE}
    # Fonts every computer has, set on the words themselves so they are in the saved picture.
    families = {attributes_of(node)["font-family"] for node in every_node(svg) if node["tag"] == "text"}
    assert families == {"Georgia, 'Times New Roman', serif", "-apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"}
    assert not [node for node in every_node(svg) if node["tag"] in ("image", "use", "foreignObject", "script", "style", "a")]


@needs_node
def test_a_card_never_shows_a_currency_sign_and_its_notes_go_under_it_not_on_it(tmp_path: Path) -> None:
    for card in (person_card(), company_card()):
        did = run_page(page_of(tmp_path / str(card["kind"]), card))

        assert not [text for text in texts_in(did["card"]) if "$" in text or "undefined" in text or "NaN" in text or "null" in text]
        notes = did["notes"]
        assert isinstance(notes, list) and notes == card["notes"]
        assert not [text for text in texts_in(did["card"]) if text in notes]


@needs_node
def test_with_nothing_tagged_a_personal_card_leads_with_the_product_used_most(tmp_path: Path) -> None:
    svg = drawn(tmp_path, with_parts(person_card(), archetype=None, style=None, work={"tags": [], "tagged": 0, "untagged": 412}))

    assert words_of(svg, "hero") == ["MOST USED", "Claude Code", "66% of requests"]
    assert parts_of(svg, "style") == [] and parts_of(svg, "bars") == []
    assert [texts_in(stat)[0] for stat in parts_of(svg, "stat")] == ["412", "142", "23", "9pm"]


@needs_node
def test_with_nothing_tagged_and_no_products_a_personal_card_leads_with_its_sessions(tmp_path: Path) -> None:
    svg = drawn(tmp_path, with_parts(person_card(), archetype=None, products=[]))

    assert words_of(svg, "hero") == ["412", "sessions"]
    # The hero's number isn't repeated among the numbers below it.
    assert [texts_in(stat) for stat in parts_of(svg, "stat")] == [["142", "ACTIVE DAYS"], ["23", "DAY STREAK"], ["9pm", "PEAK HOUR"]]


@needs_node
def test_a_card_with_nothing_but_its_period_still_draws(tmp_path: Path) -> None:
    for kind in ("person", "company"):
        did = run_page(page_of(tmp_path / kind, empty_card(kind)))
        svg = did["card"]
        assert isinstance(svg, dict)

        assert did["markup"] == [] and did["notes"] == []
        assert all_words(svg) == ["2026 WITH CLAUDE", "2026 with Claude", "Nov 1 – Nov 30, 2026", "Made with AI Wrapped"]
        assert attributes_of(svg)["aria-label"] == "2026 with Claude. Nov 1 – Nov 30, 2026."
        said = did["said"]
        assert isinstance(said, dict) and said["notes"]["hidden"] and said["save-status"]["text"] == ""


@needs_node
def test_a_company_with_no_request_count_leads_with_the_people_active(tmp_path: Path) -> None:
    svg = drawn(tmp_path, with_parts(company_card(), totals={"people_active": 42}))

    assert words_of(svg, "hero") == ["42", "people active"]
    assert "PEOPLE ACTIVE" not in words_of(svg, "stat")


@needs_node
def test_large_numbers_are_shortened_and_small_ones_get_separators(tmp_path: Path) -> None:
    shown = {}
    for requests in (0, 999, 9999, 10000, 12345, 348_000, 999_499, 999_500, 1_204_300, 5_300_000_000):
        svg = drawn(tmp_path / str(requests), with_parts(company_card(), totals={"requests": requests}))
        shown[requests] = words_of(svg, "hero")[0]

    assert shown == {
        0: "0",
        999: "999",
        9999: "9,999",
        10000: "10K",
        12345: "12.3K",
        348_000: "348K",
        999_499: "999K",
        # Not "1000K".
        999_500: "1M",
        1_204_300: "1.2M",
        5_300_000_000: "5.3B",
    }


@needs_node
def test_a_period_that_crosses_a_year_names_both_years_and_one_missing_day_is_one_day(tmp_path: Path) -> None:
    period = {"start": "2025-12-20", "end": "2026-01-05", "days_covered": 16, "days_missing": 1, "sources": []}

    svg = drawn(tmp_path, with_parts(person_card(), period=period))

    assert words_of(svg, "header")[0] == "2025–26 WITH CLAUDE"
    assert words_of(svg, "footer")[0] == "Dec 20, 2025 – Jan 5, 2026  ·  1 day missing"


@needs_node
def test_long_names_are_shrunk_then_cut_with_an_ellipsis_and_never_run_past_their_room(tmp_path: Path) -> None:
    long_name = "Bartholomew Featherstonehaugh Wolfeschlegelsteinhausen " * 3
    card = with_parts(
        company_card(),
        name=long_name,
        products=[{"name": long_name, "requests": 9, "share": 100}],
        product_mix=[{"name": long_name, "people": 9}],
        extras=[{"label": long_name, "value": 123456789012}],
    )

    svg = drawn(tmp_path, card)

    cut = [text for text in all_words(svg) if text.endswith("…")]
    assert len(cut) >= 4 and all(len(text) < len(long_name.strip()) for text in cut)
    assert long_name.strip() not in all_words(svg)

    def name_size(card_drawn: Json) -> int:
        return [int(attributes_of(node)["font-size"]) for node in every_node(parts_of(card_drawn, "header")[0]) if node["tag"] == "text"][1]

    assert name_size(svg) < name_size(drawn(tmp_path / "short", company_card()))
    # Every run of words says how much room it was fitted to, which the browser checks again once it can measure.
    assert all(int(attributes_of(node)["data-room"]) > 0 for node in every_node(svg) if node["tag"] == "text")


@needs_node
def test_markup_in_a_card_is_drawn_as_the_words_it_is(tmp_path: Path) -> None:
    hostile = "</script><script>alert(1)</script>"
    card = with_parts(person_card(), name=hostile, notes=[hostile, "<img src=x onerror=alert(1)>"])
    card["archetype"] = {"id": "builder", "name": "<b>Bold</b>", "line": hostile}

    did = run_page(page_of(tmp_path / "page", card))
    svg = did["card"]
    assert isinstance(svg, dict)

    assert did["markup"] == []
    assert did["notes"] == [hostile, "<img src=x onerror=alert(1)>"]
    assert words_of(svg, "hero")[0] == "<b>Bold</b>"
    assert {str(node["tag"]) for node in every_node(svg)} <= {"svg", "defs", "linearGradient", "stop", "g", "rect", "circle", "text"}


@needs_node
def test_a_part_that_isnt_what_the_page_reads_is_drawn_as_if_it_were_empty(tmp_path: Path) -> None:
    # The builder refuses such a card; this is the page's own guard, for a page put together some other way.
    page = page_of(tmp_path / "page", person_card())
    card = with_parts(person_card(), totals="many", badges=None, highlights=[7], work=[], archetype="The Builder")
    start = page.read_text(encoding="utf-8").index('id="card-data">') + len('id="card-data">')
    text = page.read_text(encoding="utf-8")
    page.write_text(text[:start] + json.dumps(card) + text[text.index("</script>", start) :], encoding="utf-8")

    did = run_page(page)
    svg = did["card"]
    assert isinstance(svg, dict)

    assert words_of(svg, "hero") == ["MOST USED", "Claude Code", "66% of requests"]
    assert parts_of(svg, "pill") == [] and parts_of(svg, "stat") == [] and parts_of(svg, "bar") == []


@needs_node
def test_save_image_downloads_a_picture_twice_the_cards_size_named_for_the_kind_of_card(tmp_path: Path) -> None:
    for card, name in ((person_card(), "my-card.png"), (company_card(), "company-card.png")):
        did = run_page(page_of(tmp_path / name, card), "works")

        assert did["saved"] == [{"name": name, "picture": {"type": "image/png", "width": 2160, "height": 2700}}]
        said = did["said"]
        assert isinstance(said, dict)
        assert said["save-status"]["text"] == f"Saved as {name}. If no file appeared, take a screenshot of the card instead."
        assert not said["save"]["disabled"]


@needs_node
def test_when_the_picture_cant_be_made_the_page_says_to_take_a_screenshot(tmp_path: Path) -> None:
    for how in ("fails", "refused"):
        did = run_page(page_of(tmp_path / how, person_card()), how)

        said = did["said"]
        assert isinstance(said, dict)
        assert did["saved"] == []
        assert said["save-status"]["text"] == "This browser couldn't save the picture. Take a screenshot of the card instead."
        assert not said["save"]["disabled"]


@needs_node
def test_every_archetype_and_style_leaves_room_for_the_whole_personal_card(tmp_path: Path) -> None:
    longest_style = max(rules.STYLES, key=lambda style: len(style.line))
    pairs = [(archetype, longest_style) for archetype in rules.ARCHETYPES] + [(rules.ARCHETYPES[0], style) for style in rules.STYLES]
    for number, (archetype, style) in enumerate(pairs):
        card = with_parts(
            person_card(),
            name="Bartholomew Featherstonehaugh",
            archetype={"id": archetype.id, "name": archetype.name, "line": archetype.line},
            style={"id": style.id, "name": style.name, "line": style.line},
            badges=[
                {"id": badge.id, "name": badge.name, "line": badge.line}
                for badge in (rules.WEEKEND_WARRIOR, rules.ONE_TRUE_MODEL, rules.DAILY_DRIVER)
            ],
        )

        svg = drawn(tmp_path / str(number), card)

        assert " ".join(words_of(svg, "hero")) == f"{archetype.name} {archetype.line}", archetype.name
        assert words_of(svg, "style") == [f"{style.name.removeprefix('The ')} style", style.line]
        counts = [len(parts_of(svg, part)) for part in ("header", "hero", "style", "bar", "pill", "stat", "footer")]
        assert counts == [1, 1, 1, 3, 3, 4, 1], archetype.name
        assert not [text for text in all_words(svg) if text.endswith("…")], archetype.name


@needs_node
def test_the_longest_product_names_leave_room_for_the_whole_company_card(tmp_path: Path) -> None:
    longest = sorted(rules.KNOWN_PRODUCTS, key=len, reverse=True)[:3]
    card = with_parts(
        company_card(),
        name="Acme International Holdings Group",
        products=[{"name": name, "requests": 1000, "share": 33} for name in longest],
        product_mix=[{"name": name, "people": 1234} for name in longest],
        extras=[{"label": "Skills shared across the company", "value": 1234}, {"label": "Scheduled tasks", "value": 56789}],
        models=[{"family": family, "requests": 10, "share": 25} for family in rules.FAMILY_NAMES[:4]],
    )

    svg = drawn(tmp_path, card)

    counts = [len(parts_of(svg, part)) for part in ("header", "hero", "bar", "pill", "family", "stat", "footer")]
    assert counts == [1, 1, 3, 3, 4, 3, 1]
    assert words_of(svg, "pill") == [f"1,234 people mostly in {name}" for name in longest]
    assert not [text for text in all_words(svg) if text.endswith("…")]


@needs_node
def test_a_count_the_engine_wrote_with_separators_is_shown_as_a_number(tmp_path: Path) -> None:
    highlights = [
        {"id": "subagents", "label": "Subagents launched", "value": "1,234,567"},
        {"id": "projects", "label": "Projects worked in", "value": "1,280"},
    ]

    svg = drawn(tmp_path, with_parts(person_card(), totals={}, highlights=highlights))

    assert [texts_in(stat) for stat in parts_of(svg, "stat")] == [["1.2M", "SUBAGENTS LAUNCHED"], ["1,280", "PROJECTS WORKED IN"]]
