"""The dashboard page builder: the engine's data goes into the page whole, and can't break out of it."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

import build_dashboard_page as builder

TEMPLATE = '<title>__TITLE__</title><main></main><script type="application/json" id="spend-data">__DASHBOARD_JSON__</script>'


def dashboard(company: str = "Acme", month: str = "2026-10") -> dict[str, object]:
    return {"about": {"company": company, "month": month}, "spend": {"total_cents": 53000}, "notes": []}


def whole_dashboard(month: str = "2026-10") -> dict[str, object]:
    """Every part the page reads, each of the right kind and otherwise empty."""
    parts: dict[str, object] = {
        name: [] if kind in (builder.LIST, builder.ROWS) else None if kind == builder.PART_OR_NOTHING else {}
        for name, kind in builder.SECTION_KINDS.items()
    }
    return {**parts, **dashboard(month=month)}


def embedded(page: str) -> object:
    start = page.index('id="spend-data">') + len('id="spend-data">')
    return json.loads(page[start : page.index("</script>", start)])


class BuildPageTest(unittest.TestCase):
    def test_puts_the_data_in_the_page_unchanged(self) -> None:
        data = dashboard()

        page = builder.build_page(data, TEMPLATE)

        self.assertEqual(embedded(page), data)
        self.assertIn("<title>Acme AI spend</title>", page)

    def test_a_value_cannot_close_the_script_that_holds_it(self) -> None:
        data = dashboard()
        data["notes"] = ["</script><script>alert(1)</script>"]

        page = builder.build_page(data, TEMPLATE)

        self.assertEqual(page.count("</script>"), 1)
        self.assertEqual(embedded(page), data)

    def test_the_company_name_is_text_in_the_title(self) -> None:
        page = builder.build_page(dashboard(company="Smith & Sons <West>"), TEMPLATE)

        self.assertIn("<title>Smith &amp; Sons &lt;West&gt; AI spend</title>", page)

    def test_data_that_isnt_the_engines_is_refused_in_plain_words(self) -> None:
        for not_a_dashboard in ([], [dashboard()], "text", 7, None):
            with self.subTest(data=not_a_dashboard), self.assertRaises(SystemExit) as stopped:
                builder.build_page(not_a_dashboard, TEMPLATE)
            self.assertIn("isn't what the engine writes. Run the engine's `dashboard` again", str(stopped.exception))

    def test_a_number_that_isnt_one_or_half_a_character_is_refused_in_plain_words(self) -> None:
        for bad in (float("nan"), float("inf"), "half a character: \ud83d"):
            data = dashboard()
            data["notes"] = [bad]
            with self.subTest(value=bad), self.assertRaises(SystemExit) as stopped:
                builder.build_page(data, TEMPLATE)
            self.assertIn("a number or a character a page can't show", str(stopped.exception))

    def test_a_company_name_that_isnt_text_gets_the_plain_title(self) -> None:
        page = builder.build_page({"about": {"company": ["Acme"]}}, TEMPLATE)

        self.assertIn("<title>AI spend</title>", page)

    def test_the_shipped_template_has_one_place_for_the_data(self) -> None:
        page = builder.build_page(dashboard(), builder.TEMPLATE.read_text(encoding="utf-8"))

        self.assertNotIn(builder.DATA_SLOT, page)
        self.assertNotIn(builder.TITLE_SLOT, page)
        self.assertNotIn(builder.DROP_OFFS_SLOT, page)

    def test_a_value_cannot_turn_the_drop_control_on(self) -> None:
        data = dashboard()
        data["notes"] = [builder.DROP_OFFS_SLOT, 'data-ready="yes"']

        page = builder.build_page(data, builder.TEMPLATE.read_text(encoding="utf-8"))

        self.assertEqual(page.count('data-ready="no"'), 1)
        self.assertEqual(page.count('data-ready="yes"'), 0)

    def test_the_page_shows_the_logo_published_beside_it(self) -> None:
        page = builder.build_page(dashboard(), builder.TEMPLATE.read_text(encoding="utf-8"))

        self.assertIn(f'src="{builder.LOGO.name}"', page)
        self.assertNotIn("data:image", page)

    def test_the_page_loads_nothing_from_elsewhere_but_its_fonts(self) -> None:
        template = builder.TEMPLATE.read_text(encoding="utf-8")

        loaded = re.findall(r'(?:src|href)="(https?://[^"]+)"', template)
        links_out = re.findall(r'<a [^>]*href="(https?://[^"]+)"', template)

        hosts = {re.sub(r"^https?://([^/]+).*", r"\1", url) for url in loaded if url not in links_out}
        self.assertEqual(hosts, {"fonts.googleapis.com", "fonts.gstatic.com"})


class FolderTest(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def save(self, month: str) -> None:
        path = self.folder / "out" / month / "dashboard.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(whole_dashboard(month=month)), encoding="utf-8")

    def test_writes_the_page_beside_the_newest_months_data(self) -> None:
        self.save("2026-09")
        self.save("2026-10")

        builder.main([str(self.folder)])

        page = (self.folder / "out/2026-10/dashboard.html").read_text(encoding="utf-8")
        self.assertEqual(embedded(page), whole_dashboard(month="2026-10"))
        self.assertFalse((self.folder / "out/2026-09/dashboard.html").exists())

    def test_puts_the_logo_beside_the_page_so_it_publishes_with_it(self) -> None:
        self.save("2026-10")

        builder.main([str(self.folder)])

        self.assertEqual((self.folder / "out/2026-10/aircfo-logo.png").read_bytes(), builder.LOGO.read_bytes())

    def built(self) -> str:
        self.save("2026-10")
        builder.main([str(self.folder)])
        return (self.folder / "out/2026-10/dashboard.html").read_text(encoding="utf-8")

    def test_the_drop_control_is_off_until_the_folder_says_its_rule_is_proven(self) -> None:
        self.assertIn('data-ready="no"', self.built())

    def test_the_drop_control_is_on_once_the_folder_says_its_rule_is_proven(self) -> None:
        (self.folder / "roster.json").write_text('{"kept_in": "dashboard", "drop_offs": true}', encoding="utf-8")

        self.assertIn('data-ready="yes"', self.built())

    def test_the_drop_control_stays_off_for_anything_but_a_plain_yes(self) -> None:
        for roster in ('{"drop_offs": "true"}', '{"drop_offs": 1}', '["drop_offs"]', "{not json", '{"drop_offs": false}'):
            with self.subTest(roster=roster):
                (self.folder / "roster.json").write_text(roster, encoding="utf-8")
                page = self.folder / "out/2026-10/dashboard.html"
                if page.exists():
                    page.parent.joinpath("dashboard.json").unlink()
                    page.unlink()
                    page.parent.joinpath(builder.LOGO.name).unlink()
                    page.parent.rmdir()

                self.assertIn('data-ready="no"', self.built())

    def test_says_what_to_run_when_there_is_no_data(self) -> None:
        with self.assertRaises(SystemExit) as refused:
            builder.main([str(self.folder), "2026-10"])

        self.assertIn("run the engine's `dashboard 2026-10` first", str(refused.exception))

    def test_says_what_to_run_when_the_data_cant_be_read_and_writes_no_page(self) -> None:
        for content in ("{half a file", "[1, 2]", '{"notes": [NaN]}'):
            path = self.folder / "out" / "2026-10" / "dashboard.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            with self.subTest(content=content), self.assertRaises(SystemExit) as refused:
                builder.main([str(self.folder), "2026-10"])
            self.assertIn("Run the engine's `dashboard` again, then this.", str(refused.exception))
            self.assertFalse(path.with_name("dashboard.html").exists())

    def test_refuses_data_missing_a_part_this_versions_page_reads_and_names_it(self) -> None:
        older = whole_dashboard()
        del older["tools_settings"], older["setup"]
        path = self.folder / "out" / "2026-10" / "dashboard.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(older), encoding="utf-8")

        with self.assertRaises(SystemExit) as refused:
            builder.main([str(self.folder), "2026-10"])

        self.assertIn(
            "isn't the dashboard data this version of the page reads (missing or not as expected: setup, tools_settings).",
            str(refused.exception),
        )
        self.assertIn("Run the engine's `dashboard` again, then this.", str(refused.exception))
        self.assertFalse(path.with_name("dashboard.html").exists())

    def test_an_earlier_month_that_is_no_row_is_not_this_versions_data(self) -> None:
        broken = whole_dashboard()
        broken["history"] = [{"month": "2026-09"}, None]

        self.assertEqual(builder.wrong_sections(broken), ["history"])
        self.assertEqual(builder.wrong_sections({**broken, "history": [{"month": "2026-09"}], "notes": ["a note", 3]}), [])

    def test_refuses_data_whose_part_is_the_wrong_kind(self) -> None:
        for name, wrong in (("teams", []), ("history", {}), ("headline", None), ("usage", "none"), ("people", 7)):
            broken = whole_dashboard()
            broken[name] = wrong
            path = self.folder / "out" / "2026-10" / "dashboard.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(broken), encoding="utf-8")
            with self.subTest(name=name), self.assertRaises(SystemExit) as refused:
                builder.main([str(self.folder), "2026-10"])
            self.assertIn(f"(missing or not as expected: {name}).", str(refused.exception))

    def test_takes_a_part_the_engine_leaves_empty_until_its_stage_is_set_up(self) -> None:
        self.save("2026-10")

        builder.main([str(self.folder), "2026-10"])

        self.assertTrue((self.folder / "out/2026-10/dashboard.html").is_file())


if __name__ == "__main__":
    unittest.main()
