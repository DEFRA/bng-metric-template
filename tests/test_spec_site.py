"""The GitHub Pages site that publishes the specification: one HTML page,
converted as the Confluence page is, and the JSON as it is committed."""

import sys
import tempfile
import unittest
from pathlib import Path

from tests import support

if str(support.TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(support.TOOLS_DIR))

import build_spec_site  # noqa: E402
import gpkg_spec  # noqa: E402
from markdown_to_confluence import markdown_to_storage  # noqa: E402


class SpecSitePageTest(unittest.TestCase):

    def test_the_page_is_titled_by_the_specification(self):
        page = build_spec_site.page("# Spec `1.0` & more\n\n## Section")
        self.assertTrue(page.startswith("<!DOCTYPE html>\n"))
        self.assertIn("<title>Spec 1.0 &amp; more</title>", page)

    def test_contents_come_before_the_first_section_and_link_to_it(self):
        page = build_spec_site.page(
            "# Title\n\nIntroduction.\n\n## Columns\n\n### `Red Line`\n\n"
            "## Lists")
        contents = page.index("<nav>")
        self.assertLess(page.index("<p>Introduction.</p>"), contents)
        self.assertLess(contents, page.index('<h2 id="columns">'))
        self.assertIn(
            '<li><a href="#columns">Columns</a><ul><li><a href="#red-line">'
            "<code>Red Line</code></a></li></ul></li>"
            '<li><a href="#lists">Lists</a></li>', page)
        self.assertIn('<h3 id="red-line"><code>Red Line</code></h3>', page)

    def test_headings_with_the_same_words_get_different_anchors(self):
        page = build_spec_site.page("# T\n\n## A b\n\n## A-b")
        self.assertIn('<h2 id="a-b">', page)
        self.assertIn('<h2 id="a-b-2">', page)

    def test_liquid_like_text_is_left_as_it_is(self):
        page = build_spec_site.page("# T\n\n## S\n\n`{{ x }}` and {% if %}")
        self.assertIn("<code>{{ x }}</code> and {% if %}", page)

    def test_the_specification_keeps_every_table_and_row(self):
        markdown = gpkg_spec.render_markdown(gpkg_spec.build_spec())
        page = build_spec_site.page(markdown)
        storage = markdown_to_storage(markdown)
        self.assertEqual(storage.count("<table>"), page.count("<table>"))
        self.assertEqual(storage.count("<tr>"), page.count("<tr>"))
        self.assertNotIn("| ---", page)
        self.assertEqual(
            page.count("<h2 id=") + page.count("<h3 id="),
            page.split("</nav>")[0].count('href="#'))


class SpecSiteBuildTest(unittest.TestCase):

    def test_the_site_is_the_page_and_the_committed_json(self):
        with tempfile.TemporaryDirectory() as first, \
                tempfile.TemporaryDirectory() as second:
            build_spec_site.build(Path(first))
            build_spec_site.build(Path(second))
            names = sorted(path.name for path in Path(first).iterdir())
            self.assertEqual(["gpkg-spec.json", "index.html"], names)
            self.assertEqual(
                (build_spec_site.SPEC_DIR / "gpkg-spec.json").read_bytes(),
                (Path(first) / "gpkg-spec.json").read_bytes())
            self.assertEqual((Path(first) / "index.html").read_bytes(),
                             (Path(second) / "index.html").read_bytes())


if __name__ == "__main__":
    unittest.main()
