"""The card page builder: a card goes into the page whole, can't break out of it, and anything that isn't a card is refused."""

from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from .card_pages import Json, builder, company_card, empty_card, person_card

TEMPLATE = '<title>__TITLE__</title><main></main><script type="application/json" id="card-data">__CARD_JSON__</script>'
SVG_NAMESPACE = "http://www.w3.org/2000/svg"
HOSTILE = ("</script><script>alert(1)</script>", "<img src=x onerror=alert(1)>", "<!--<script>", "]]>&lt;</ScRiPt >")


def embedded(page: str) -> object:
    start = page.index('id="card-data">') + len('id="card-data">')
    return json.loads(page[start : page.index("</script>", start)])


def written(tmp_path: Path, card: object, name: str = "my-card.json") -> Path:
    source = tmp_path / name
    source.write_text(card if isinstance(card, str) else json.dumps(card), encoding="utf-8")
    return source


def refusal(tmp_path: Path, card: object) -> str:
    """What the builder says when it refuses this card file, having written no page."""
    source = written(tmp_path, card)
    with pytest.raises(SystemExit) as stopped:
        builder.build_page(source)
    assert not source.with_suffix(".html").exists()
    message = str(stopped.value)
    assert message.startswith("build_card_page: ") and message.endswith("Run the engine's `wrapped` command again, then this.")
    return message


def test_a_personal_card_becomes_one_page_beside_it_with_the_card_inside_unchanged(tmp_path: Path) -> None:
    card = person_card()

    page = builder.build_page(written(tmp_path, card))

    assert page == tmp_path / "my-card.html"
    assert embedded(page.read_text(encoding="utf-8")) == card
    assert "<title>Pat Lee: a year with Claude</title>" in page.read_text(encoding="utf-8")
    assert sorted(path.name for path in tmp_path.iterdir()) == ["my-card.html", "my-card.json"]


def test_a_company_card_becomes_one_page_beside_it_with_the_card_inside_unchanged(tmp_path: Path) -> None:
    card = company_card()

    page = builder.build_page(written(tmp_path, card, "company-card.json"))

    assert page == tmp_path / "company-card.html"
    assert embedded(page.read_text(encoding="utf-8")) == card
    assert sorted(path.name for path in tmp_path.iterdir()) == ["company-card.html", "company-card.json"]


def test_a_card_with_nothing_but_its_period_still_builds(tmp_path: Path) -> None:
    for kind in ("person", "company"):
        page = builder.build_page(written(tmp_path, empty_card(kind), f"{kind}.json"))

        assert embedded(page.read_text(encoding="utf-8")) == empty_card(kind)
        assert "<title>A year with Claude</title>" in page.read_text(encoding="utf-8")


def test_the_page_goes_where_it_is_told_to(tmp_path: Path) -> None:
    source = written(tmp_path, person_card())

    page = builder.build_page(source, tmp_path / "shared" / "pat.html")

    assert page == tmp_path / "shared" / "pat.html" and page.is_file()
    assert not source.with_suffix(".html").exists()


def test_the_command_writes_the_page_and_says_where(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = written(tmp_path, company_card(), "company-card.json")

    assert builder.main([str(source)]) == 0
    assert capsys.readouterr().out == f"Wrote {tmp_path / 'company-card.html'}\n"
    assert builder.main([str(source), "--out", str(tmp_path / "other.html")]) == 0
    assert (tmp_path / "other.html").read_text(encoding="utf-8") == (tmp_path / "company-card.html").read_text(encoding="utf-8")


def test_the_command_run_wrongly_shows_how_to_run_it(tmp_path: Path) -> None:
    source = str(written(tmp_path, person_card()))
    for arguments in ([], [source, "extra"], [source, "--out"], ["--loud"]):
        with pytest.raises(SystemExit) as stopped:
            builder.main(arguments)
        assert "python3 build_card_page.py <card.json> [--out <page.html>]" in str(stopped.value)


def test_the_script_run_on_a_bad_card_ends_with_exit_code_1_and_one_plain_line(tmp_path: Path) -> None:
    source = written(tmp_path, "this is not JSON")

    ran = subprocess.run(
        [sys.executable, str(builder.TEMPLATE.with_name("build_card_page.py")), str(source)], capture_output=True, text=True
    )

    assert ran.returncode == 1
    assert (
        ran.stderr.strip()
        == f"build_card_page: couldn't read {source} as a card file. Run the engine's `wrapped` command again, then this."
    )
    assert ran.stdout == ""


def test_a_file_that_isnt_json_or_isnt_there_is_refused_in_plain_words(tmp_path: Path) -> None:
    assert "couldn't read" in refusal(tmp_path, "{ not JSON")
    with pytest.raises(SystemExit) as stopped:
        builder.build_page(tmp_path / "nowhere.json")
    assert "couldn't read" in str(stopped.value)


def test_json_that_isnt_a_card_is_refused_in_plain_words(tmp_path: Path) -> None:
    for not_a_card in ([], [person_card()], "text", 7, None):
        assert "isn't a card the engine writes" in refusal(tmp_path, json.dumps(not_a_card))


def test_a_card_of_another_format_is_refused_in_plain_words(tmp_path: Path) -> None:
    for other in (2, 0, "1", 1.0, True, None):
        assert "its format isn't 1" in refusal(tmp_path, {**person_card(), "format": other})
    missing = person_card()
    del missing["format"]
    assert "its format isn't 1" in refusal(tmp_path, missing)


def test_a_card_for_neither_a_company_nor_a_person_is_refused_in_plain_words(tmp_path: Path) -> None:
    for other in ("team", "", None, 3, ["person"]):
        assert "a card for neither a company nor a person" in refusal(tmp_path, {**person_card(), "kind": other})


def test_a_card_with_a_part_missing_or_of_the_wrong_kind_is_refused_naming_the_part(tmp_path: Path) -> None:
    wrong_values: dict[str, list[object]] = {
        builder.TEXT: [None, 7, ["Pat"]],
        builder.PART: [None, [], "text"],
        builder.PART_OR_NOTHING: [[], "text", 0],
        builder.ROWS: [None, {}, ["a row that isn't one"], "text"],
        builder.LIST: [None, {}, [{"note": "not text"}], [7]],
    }
    for kind, card in (("person", person_card()), ("company", company_card())):
        for part, part_kind in builder.parts_for(kind).items():
            without = {name: value for name, value in card.items() if name != part}
            assert f"missing or not as expected: {part})" in refusal(tmp_path, without)
            for wrong in wrong_values[part_kind]:
                assert f"missing or not as expected: {part})" in refusal(tmp_path, {**card, part: wrong})


def test_a_personal_card_needs_no_company_parts_and_a_company_card_no_personal_ones(tmp_path: Path) -> None:
    assert "work" not in company_card() and "product_mix" not in person_card()
    assert "missing or not as expected: work, archetype, style)" in refusal(tmp_path, {**company_card(), "kind": "person"})


def test_a_period_whose_days_arent_days_is_refused(tmp_path: Path) -> None:
    for bad in ("last spring", "2026-4-14", "", None, 20260414, "2026-04-14<b>"):
        card = copy.deepcopy(person_card())
        period = card["period"]
        assert isinstance(period, dict)
        period["start"] = bad
        assert "missing or not as expected: period.start)" in refusal(tmp_path, card)


def test_a_number_that_isnt_one_or_half_a_character_is_refused_in_plain_words(tmp_path: Path) -> None:
    for bad in ("NaN", "Infinity", '"half a character: \\ud83d"'):
        text = json.dumps(person_card()).replace('"sessions": 412', f'"sessions": {bad}')
        assert bad in text
        assert "holds a number or a character a page can't show" in refusal(tmp_path, text)


def hostile_cards() -> list[Json]:
    """Cards with markup wherever a card holds words. The engine writes none of these; a hand-made file could."""
    cards: list[Json] = []
    for words in HOSTILE:
        person = copy.deepcopy(person_card())
        person.update(name=words, notes=[words], badges=[{"id": words, "name": words, "line": words}])
        person["archetype"] = {"id": "builder", "name": words, "line": words}
        person["highlights"] = [{"id": words, "label": words, "value": words}]
        company = copy.deepcopy(company_card())
        company.update(name=words, extras=[{"label": words, "value": words}], product_mix=[{"name": words, "people": 4}])
        company["products"] = [{"name": words, "requests": 5, "share": 100}]
        cards += [person, company]
    return cards


def test_words_in_a_card_cannot_close_the_script_that_holds_them_or_open_a_tag(tmp_path: Path) -> None:
    template = builder.TEMPLATE.read_text(encoding="utf-8")
    for number, card in enumerate(hostile_cards()):
        page = builder.build_page(written(tmp_path, card, f"card-{number}.json")).read_text(encoding="utf-8")

        assert embedded(page) == card
        start = page.index('id="card-data">') + len('id="card-data">')
        data = page[start : page.index("</script>", start)]
        assert "<" not in data
        # The page holds exactly the tags its template does: nothing from the card became one.
        assert re.findall(r"<[a-zA-Z/!][^>]*>", page.replace(data, "")) == re.findall(
            r"<[a-zA-Z/!][^>]*>", template.replace("__CARD_JSON__", "")
        )
        assert len(re.findall(r"<script\b", page, flags=re.IGNORECASE)) == 2 and page.lower().count("</script") == 2
        assert "<img" not in page.lower() and "onerror=alert(1)>" not in page.replace(data, "")


def test_a_name_is_text_in_the_pages_title(tmp_path: Path) -> None:
    page = builder.page_from({**person_card(), "name": "Smith & Sons </title><script>"}, TEMPLATE)

    assert "<title>Smith &amp; Sons &lt;/title&gt;&lt;script&gt;: a year with Claude</title>" in page
    assert page.count("<script") == 1


def test_a_template_without_exactly_one_place_for_the_card_is_refused() -> None:
    for template in ("<main></main>", "__CARD_JSON__ and __CARD_JSON__"):
        with pytest.raises(SystemExit) as stopped:
            builder.page_from(person_card(), template)
        assert "the template needs exactly one __CARD_JSON__" in str(stopped.value)


def test_the_page_fetches_nothing_from_anywhere(tmp_path: Path) -> None:
    for card in (person_card(), company_card()):
        page = builder.build_page(written(tmp_path, card)).read_text(encoding="utf-8")
        lowered = page.replace(SVG_NAMESPACE, "").lower()

        # The one address in the page is the name every SVG element carries, which nothing fetches.
        assert page.count(SVG_NAMESPACE) == 1
        assert "http://" not in lowered and "https://" not in lowered and "//" not in re.sub(r"(?m)^\s*//.*$|\s//\s.*$", "", lowered)
        assert not re.search(
            r"@import|@font-face|(?<![a-z])url\((?!#)|<link\b|<img\b|<iframe\b|\ssrc\s*=\s*[\x22\x27]|fetch\(|xmlhttprequest|sendbeacon|websocket",
            lowered,
        )
        assert "default-src 'none'" in page


def test_the_page_never_writes_markup_or_shows_a_brand_or_a_currency_sign() -> None:
    template = builder.TEMPLATE.read_text(encoding="utf-8")
    script = template[template.rindex("<script>") :]

    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function", script)
    assert "aircfo" not in template.lower() and "anthropic" not in template.lower()
    # Every "$" in the script ends a pattern; none is ever written onto a card.
    assert not re.search(r"\$(?!/)", script)
    assert template.count('const MADE_WITH = "Made with AI Wrapped";') == 1 and template.count("AI Wrapped") == 1


def test_the_page_and_its_builder_hold_the_same_table_of_parts() -> None:
    template = builder.TEMPLATE.read_text(encoding="utf-8")
    table = template[template.index("const PART_KINDS = {") :]
    table = table[: table.index("};")]
    groups = dict(re.findall(r"(shared|person|company): \{(.*?)\}", table, flags=re.DOTALL))
    in_page = {group: dict(re.findall(r'(\w+): "(part or nothing|part|list|rows|text)"', body)) for group, body in groups.items()}

    assert in_page == {"shared": builder.SHARED_PARTS, **builder.PARTS_BY_KIND}


def test_the_builder_needs_nothing_but_python_itself() -> None:
    source = builder.TEMPLATE.with_name("build_card_page.py").read_text(encoding="utf-8")
    imported = set(re.findall(r"(?m)^(?:from|import) ([\w.]+)", source))

    assert imported == {"__future__", "html", "json", "re", "sys", "collections.abc", "pathlib"}
