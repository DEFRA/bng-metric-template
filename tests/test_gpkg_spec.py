"""The GeoPackage specification, spec/gpkg-spec.json and spec/gpkg-spec.md.

gpkg_spec.py generates it from the template. These tests check that it
describes all of the template, that it comes out the same each time, and
that the committed copy is what the template gives now.
"""

import json
import shutil
import sys

from tests import support

if str(support.TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(support.TOOLS_DIR))

# support puts the converter modules on sys.path.
import gpkg_common  # noqa: E402
import gpkg_spec  # noqa: E402
import allowed_values  # noqa: E402

LINEAGE = ("feature_uuid", "Parent Ref", "parent_uuid", "parent_geom")
POST = "Post-Intervention"
BASELINE = "Baseline"


def table_of(spec, name):
    return next(table for table in spec["tables"] if table["name"] == name)


def column_of(spec, table, name):
    return next(column for column in table_of(spec, table)["columns"]
                if column["name"] == name)


class SpecContentTest(support.TempDirTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.spec = gpkg_spec.build_spec()

    def test_every_table_and_column_of_the_template_is_described(self):
        tables = support.feature_tables(support.SERVICE_GPKG)
        described = [table["name"] for table in self.spec["tables"]]
        self.assertEqual(sorted(tables), sorted(described))
        for table in tables:
            with self.subTest(table=table):
                self.assertEqual(
                    support.columns(support.SERVICE_GPKG, table),
                    [column["name"]
                     for column in table_of(self.spec, table)["columns"]])

    def test_every_table_has_its_geometry_type_and_coordinate_system(self):
        for table in self.spec["tables"]:
            with self.subTest(table=table["name"]):
                self.assertIn(table["geometryType"],
                              ("POLYGON", "LINESTRING", "POINT"))
                self.assertEqual(27700, table["srsId"])
        self.assertEqual(["OSGB36 / British National Grid"],
                         [system["name"]
                          for system in self.spec["coordinateSystems"]])

    def test_text_widths_are_the_template_limits(self):
        for table in self.spec["tables"]:
            for column in table["columns"]:
                limit = gpkg_common.TEXT_LIMITS.get(column["name"])
                if column["type"].upper().startswith("TEXT"):
                    with self.subTest(table=table["name"],
                                      column=column["name"]):
                        self.assertEqual(limit, column["width"])

    def test_the_version_record_names_the_format_and_version(self):
        record = self.spec["versionRecord"]
        self.assertEqual(gpkg_common.TEMPLATE_METADATA_URI,
                         record["mdStandardUri"])
        self.assertEqual({"format": gpkg_common.FORMAT_NAME,
                          "version": gpkg_common.TEMPLATE_VERSION},
                         record["metadata"])
        self.assertEqual("geopackage",
                         record["reference"]["referenceScope"])
        self.assertEqual(gpkg_common.TEMPLATE_VERSION,
                         self.spec["templateVersion"])

    def test_lineage_columns_are_marked_on_their_stage(self):
        self.assertEqual(set(LINEAGE), {entry["column"] for entry in
                                        self.spec["lineageColumns"]})
        for table in self.spec["tables"]:
            for column in table["columns"]:
                with self.subTest(table=table["name"], column=column["name"]):
                    self.assertEqual(column["name"] in LINEAGE,
                                     column["lineage"])
        self.assertTrue(column_of(self.spec, "Hedgerows Baseline",
                                  "feature_uuid")["lineage"])
        self.assertTrue(column_of(self.spec, f"Hedgerows {POST}",
                                  "parent_geom")["lineage"])

    def test_a_list_drop_down_names_a_list_that_is_described(self):
        lists = {entry["list"]: entry for entry in self.spec["lists"]}
        for table in self.spec["tables"]:
            for column in table["columns"]:
                drop_down = column["dropDown"]
                if drop_down and drop_down["kind"] == "list":
                    with self.subTest(table=table["name"],
                                      column=column["name"]):
                        described = lists[drop_down["list"]]
                        self.assertIn(drop_down["storedColumn"],
                                      described["columns"])
                        self.assertTrue(
                            (support.SERVICE_TEMPLATE_DIR
                             / drop_down["list"]).is_file())

    def test_a_list_that_depends_on_another_column_names_it(self):
        drop_down = column_of(self.spec, f"Area Habitats {BASELINE}",
                              "Baseline Habitat Type")["dropDown"]
        self.assertEqual(["Baseline Broad Habitat Type"],
                         drop_down["dependsOn"])
        self.assertIn("current_value", drop_down["filter"])

    def test_a_fixed_list_holds_its_values_but_not_the_blank_marker(self):
        drop_down = column_of(self.spec, f"Hedgerows {POST}",
                              "Habitat created in advance/years")["dropDown"]
        self.assertEqual("fixed list", drop_down["kind"])
        stored = [value["stored"] for value in drop_down["values"]]
        self.assertEqual("0", stored[0])
        self.assertEqual("30+", stored[-1])
        self.assertNotIn(gpkg_spec.VALUE_MAP_NULL, stored)
        self.assertTrue(drop_down["blankOffered"])

    def test_defaults_and_locked_columns_come_from_the_project(self):
        spatial_risk = column_of(self.spec, f"Hedgerows {POST}",
                                 "Spatial risk category")
        self.assertEqual("N/A", spatial_risk["default"]["value"])
        self.assertFalse(spatial_risk["editable"])
        self.assertTrue(column_of(self.spec, f"Hedgerows {POST}",
                                  "Comment")["editable"])

    def test_the_shape_rule_is_the_geometry_column_s(self):
        for table in self.spec["tables"]:
            with self.subTest(table=table["name"]):
                geometry = column_of(self.spec, table["name"],
                                     table["geometryColumn"])
                self.assertFalse(geometry["mayBeBlank"])
                self.assertEqual("hard", geometry["rule"]["strength"])
                self.assertIn("$geometry IS NOT NULL",
                              geometry["rule"]["expression"])
                others = [column["name"] for column in table["columns"]
                          if column is not geometry and column["rule"]
                          and "$geometry" in column["rule"]["expression"]]
                self.assertEqual([], others)
        self.assertIsNone(column_of(self.spec, "Red Line Boundary",
                                    "Site Name")["rule"])
        self.assertTrue(column_of(self.spec, "Red Line Boundary",
                                  "Site Name")["mayBeBlank"])

    def test_a_list_that_cannot_be_read_is_refused_naming_its_column(self):
        use = {"table": "Hedgerows Baseline", "column": "Baseline Condition",
               "storedColumn": "Condition", "shownColumn": "Condition",
               "filter": None}
        with self.assertRaisesRegex(
                gpkg_spec.SpecError,
                "Hedgerows Baseline / Baseline Condition: cannot read its "
                "list CSV References/Gone.csv"):
            gpkg_spec.describe_list("CSV References/Gone.csv", [use])

    def test_a_list_without_a_column_a_drop_down_reads_is_refused(self):
        path = "CSV References/Hedgerows/Hedgerow Condition.csv"
        use = {"table": "Hedgerows Baseline", "column": "Baseline Condition",
               "storedColumn": "Grade", "shownColumn": "Condition",
               "filter": '"Habitat"=current_value(\'Baseline Hedge Type\')'}
        with self.assertRaisesRegex(
                gpkg_spec.SpecError,
                "Hedgerows Baseline / Baseline Condition: its list .* has no "
                "column Grade"):
            gpkg_spec.describe_list(path, [use])

    def test_two_lists_with_the_same_name_are_refused(self):
        with self.assertRaisesRegex(
                gpkg_spec.SpecError,
                "Habitats/Condition.csv and .*Hedgerows/Condition.csv have "
                "the same name, Condition"):
            gpkg_spec.check_list_names(["CSV References/Habitats/Condition.csv",
                                        "CSV References/Hedgerows/"
                                        "Condition.csv"])

    def test_collecting_two_lists_with_the_same_name_is_refused(self):
        def column(name, path):
            return {"name": name, "dropDown": {
                "kind": "list", "list": path, "storedColumn": "Label",
                "shownColumn": "Label", "filter": None}}
        tables = [{"name": "Hedgerows Baseline", "columns": [
            column("Baseline Condition",
                   "CSV References/Habitats/Condition.csv"),
            column("Proposed Condition",
                   "CSV References/Hedgerows/Condition.csv"),
        ]}]
        with self.assertRaisesRegex(
                gpkg_spec.SpecError,
                "CSV References/Habitats/Condition.csv and CSV References/"
                "Hedgerows/Condition.csv have the same name, Condition"):
            gpkg_spec.collect_lists(tables)

    def test_the_page_says_what_it_covers_and_where_from(self):
        markdown = gpkg_spec.render_markdown(self.spec)
        covers = markdown.index("## What this page covers")
        self.assertLess(covers, markdown.index("## Version record"))
        self.assertIn("`templates/bng-service/`", markdown)
        self.assertIn("`Layers/BNG Service Layers.gpkg`", markdown)
        self.assertIn("`BNG Service Habitat Mapping.qgz`", markdown)
        self.assertIn("The project and the CSV lists are included here",
                      markdown)

    def test_the_page_points_tool_builders_at_the_json_and_library(self):
        markdown = gpkg_spec.render_markdown(self.spec)
        tools = markdown.index("## Building tools and integrations")
        self.assertLess(markdown.index("## What this page covers"), tools)
        self.assertLess(tools, markdown.index("## Version record"))
        section = markdown[tools:markdown.index("## Version record")]
        self.assertIn(f"]({gpkg_spec.JSON_URL})", section)
        self.assertIn(f"]({gpkg_spec.LIBRARY_URL})", section)
        self.assertIn(
            "\n```sh\nnpm install github:DEFRA/bng-library\n```\n", section)

    def test_a_list_is_headed_by_its_name_and_columns_point_at_it(self):
        markdown = gpkg_spec.render_markdown(self.spec)
        path = "CSV References/Hedgerows/Hedgerow Condition.csv"
        self.assertNotIn(f"### {path}", markdown)
        self.assertIn("### Hedgerow Condition\n", markdown)
        self.assertIn("| Allowed values: Hedgerow Condition; depends on "
                      "Baseline Hedge Type |", markdown)

    def test_each_list_links_to_its_csv_file_in_the_template(self):
        markdown = gpkg_spec.render_markdown(self.spec)
        for described in self.spec["lists"]:
            name = gpkg_spec.list_name(described["list"])
            with self.subTest(list=name):
                heading = markdown.index(f"### {name}\n")
                end = markdown.find("\n### ", heading + 1)
                section = markdown[heading:end if end > 0 else None]
                self.assertIn(
                    f"In the QGIS template: [`{described['list']}`]"
                    f"({gpkg_spec.list_url(described['list'])}).", section)
                self.assertTrue((gpkg_spec.TEMPLATE_DIR
                                 / described["list"]).is_file())
        self.assertEqual(
            "https://github.com/DEFRA/bng-metric-template/blob/main/"
            "templates/bng-service/CSV%20References/Habitats/"
            "Habitat%20Irreplaceable.csv",
            gpkg_spec.list_url("CSV References/Habitats/"
                               "Habitat Irreplaceable.csv"))

    def test_few_allowed_values_are_a_table_of_ticks(self):
        markdown = gpkg_spec.render_markdown(self.spec)
        heading = markdown.index("### Habitat Irreplaceable\n")
        section = markdown[heading:markdown.index("\n### ", heading + 1)]
        lines = section.splitlines()
        top = lines.index("| Baseline Habitat Type | `Yes` | `No` |")
        rows = [line for line in lines[top + 2:] if line.startswith("| ")]
        self.assertEqual(133, len(rows))
        names = [row.split("`")[1] for row in rows]
        self.assertEqual(names, sorted(names, key=str.casefold))
        self.assertIn("| `Wet woodland` | ✓ | ✓ |", rows)
        self.assertIn("| `Blanket bog` | ✓ | |", rows)
        self.assertIn("| `Modified grassland` | | ✓ |", rows)

    def test_a_scale_keeps_its_order_across_the_tick_columns(self):
        markdown = gpkg_spec.render_markdown(self.spec)
        self.assertIn("| Habitat Type | `Good` | `Fairly Good` | `Moderate` "
                      "| `Fairly Poor` | `Poor` |", markdown)

    def test_tick_rows_follow_the_later_column_then_the_first(self):
        groups = [{"when": [["Good"], "Retained"], "values": ["Good"]},
                  {"when": [["Poor", "Good"], "Created"],
                   "values": ["Good", "Poor"]},
                  {"when": [["Poor"], "Retained"], "values": ["Poor"]}]
        groups[1]["when"][0].insert(0, None)
        self.assertEqual(
            [["| A | B | `Good` | `Poor` |", "| --- | --- | --- | --- |",
              "| `Good` | `Retained` | ✓ | |",
              "| `Poor` | `Retained` | | ✓ |",
              "| `Good` | `Created` | ✓ | ✓ |",
              "| `Poor` | `Created` | ✓ | ✓ |",
              "| blank | `Created` | ✓ | ✓ |", ""]],
            [gpkg_spec.ticks_md(groups, ["A", "B"], [None, None])])

    def test_many_or_long_allowed_values_are_not_ticks(self):
        markdown = gpkg_spec.render_markdown(self.spec)
        heading = markdown.index("### Vertical Area Habitat Options- pre\n")
        self.assertIn("**When Baseline Broad Habitat Type is",
                      markdown[heading:heading + 600])

    def test_a_column_s_values_follow_it_where_they_are_the_longer(self):
        markdown = gpkg_spec.render_markdown(self.spec)
        heading = markdown.index("### Habitat Options- pre\n")
        self.assertIn("**When Baseline Broad Habitat Type is `Coastal "
                      "saltmarsh`**, allowed:\n\n| | |\n| --- | --- |\n"
                      "| `Saltmarshes and saline reedbeds` | `Artificial "
                      "saltmarshes and saline reedbeds` |\n",
                      markdown[heading:])

    def test_a_grid_reads_down_each_column_and_leaves_no_column_empty(self):
        self.assertEqual(
            ["| | | |", "| --- | --- | --- |", "| a | c | e |",
             "| b | d | |"],
            gpkg_spec.grid_md(["a", "b", "c", "d", "e"]))
        self.assertEqual(
            ["| | |", "| --- | --- |", "| a | c |", "| b | d |"],
            gpkg_spec.grid_md(["a", "b", "c", "d"]))
        self.assertEqual(["| |", "| --- |", "| a\\|b |"],
                         gpkg_spec.grid_md(["a|b"]))

    def test_values_that_follow_two_columns_are_a_table(self):
        markdown = gpkg_spec.render_markdown(self.spec)
        heading = markdown.index("### Habitat Proposed Broad Options\n")
        self.assertIn("| Baseline Broad Habitat Type | Retention Category | "
                      "Allowed values |", markdown[heading:heading + 1500])

    def test_the_json_keeps_each_list_s_rows_and_its_allowed_values(self):
        described = next(
            entry for entry in self.spec["lists"]
            if entry["list"].endswith("Habitat Irreplaceable.csv"))
        self.assertIn(["Wet woodland", "Yes"], described["rows"])
        self.assertIn(["Wet woodland", "No"], described["rows"])
        use = described["uses"][0]
        self.assertEqual(["Baseline Habitat Type"], use["dependsOn"])
        group = next(group for group in use["groups"]
                     if "Wet woodland" in group["when"][0])
        self.assertEqual(["Yes", "No"], group["values"])

    def test_allowed_values_give_back_every_row_each_drop_down_offers(self):
        # Joined back into the list's keys, the grouped values are the
        # list's rows that each drop-down's filter offers, no more or less.
        for described in self.spec["lists"]:
            columns = described["columns"]
            for use in described["uses"]:
                drop_down = column_of(self.spec, use["table"],
                                      use["column"])["dropDown"]
                key_column, fixed, parts, tests, _ = (
                    allowed_values.read_filter(drop_down["filter"],
                                               drop_down["storedColumn"]))
                stored = columns.index(drop_down["storedColumn"])
                key_at = columns.index(key_column) if key_column else None
                # A row whose key no feature can make is not offered.
                choices = gpkg_spec.column_choices(
                    table_of(self.spec, use["table"]),
                    {entry["list"]: entry for entry in self.spec["lists"]})
                offered = {
                    (row[key_at] if parts else None, row[stored])
                    for row in described["rows"]
                    if (fixed is None or row[key_at] == fixed)
                    and all((row[stored] in values) == keep
                            for keep, values in tests)
                    and (not parts or allowed_values.split_key(
                        row[key_at], parts, choices) is not None)}
                given = set()
                for group in use["groups"]:
                    firsts, *rest = group["when"] or [[None]]
                    for first in firsts:
                        key = "".join(
                            (blank or "") if value is None else value
                            for value, (_, blank)
                            in zip([first, *rest], parts)) if parts else None
                        given |= {(key, value) for value in group["values"]}
                with self.subTest(table=use["table"], column=use["column"]):
                    self.assertEqual(offered, given)

    def test_a_blank_hedge_type_has_one_rule_not_two(self):
        # The list's "Created," row is keyed on an empty Baseline Hedge
        # Type, which coalesce never gives: it is left out, not shown as a
        # second, contradictory blank row.
        markdown = gpkg_spec.render_markdown(self.spec)
        heading = markdown.index("### Hedgerow Habitat Options - post\n")
        section = markdown[heading:markdown.index("\n### ", heading + 1)]
        blanks = [line for line in section.splitlines()
                  if line.startswith("| blank |")]
        self.assertEqual(1, len(blanks))
        self.assertTrue(blanks[0].startswith(
            "| blank | `Created` | `Non-native and ornamental hedgerow`, "))
        use = next(entry for entry in self.spec["lists"] if entry["list"]
                   .endswith("Hedgerow Habitat Options - post.csv"))["uses"][0]
        self.assertNotIn("", [value for group in use["groups"]
                              for value in group["when"][0]])

    def test_a_rule_the_rows_cannot_hold_is_in_the_json_and_on_the_page(self):
        described = next(entry for entry in self.spec["lists"] if entry[
            "list"].endswith("Individual tree Retention.csv"))
        rule = ("NOT (\"Retention\"='Enhanced' AND (coalesce(current_value("
                "'Baseline Condition'),'')='Good' OR coalesce(current_value("
                "'Irreplaceable Habitat'),'')='Yes'))")
        self.assertEqual(rule, described["uses"][0]["rule"])
        self.assertIn(["Retained", "Enhanced", "Created"],
                      [group["values"] for group
                       in described["uses"][0]["groups"]])
        markdown = gpkg_spec.render_markdown(self.spec)
        self.assertIn("The template also applies this rule, as a QGIS "
                      f"expression: `{rule}`", markdown)

    def test_drop_downs_that_allow_the_same_values_share_a_section(self):
        markdown = gpkg_spec.render_markdown(self.spec)
        heading = markdown.index("### Habitat Condition\n")
        section = markdown[heading:markdown.index("\n### ", heading + 1)]
        self.assertEqual(1, section.count("Used by: "))
        self.assertIn("Area Habitats Post-Intervention / Proposed Condition, "
                      "by Proposed Habitat Type", section)
        self.assertNotIn("For ", section)

    def test_drop_downs_that_allow_different_values_are_apart(self):
        markdown = gpkg_spec.render_markdown(self.spec)
        heading = markdown.index("### Habitat Proposed Broad Options\n")
        section = markdown[heading:markdown.index("\n### ", heading + 1)]
        area = section.index("For Area Habitats Post-Intervention / Proposed "
                             "Broad Habitat Type, by Baseline Broad Habitat "
                             "Type and Retention Category:")
        vertical = section.index("For Vertical Area Habitats "
                                 "Post-Intervention / Proposed Broad Habitat "
                                 "Type")
        allowed = [line.rsplit("|", 2)[1] for line
                   in section[area:vertical].splitlines()
                   if line.startswith("| `") or line.startswith("| blank")]
        self.assertTrue(allowed)
        self.assertFalse(any("`Intertidal hard structures`" in cell
                             for cell in allowed))
        self.assertIn("| `Intertidal hard structures` | `Urban` |",
                      section[vertical:])
        heading = markdown.index("### Individual tree Condition - pre\n")
        section = markdown[heading:markdown.index("\n### ", heading + 1)]
        self.assertIn("For Individual Trees Baseline / Baseline Condition:\n"
                      "\nAllowed values: `Good`, `Fairly Good`, `Moderate`, "
                      "`Fairly Poor`, `Poor`.", section)
        self.assertIn("For Individual Trees Post-Intervention / Baseline "
                      "Condition, by Category:", section)
        self.assertIn("| `Newly Planted` |", section)

    def test_a_blank_column_the_values_follow_is_shown_as_blank(self):
        markdown = gpkg_spec.render_markdown(self.spec)
        heading = markdown.index("### Hedgerow Retention Options\n")
        self.assertIn("| blank | ✓ | | |", markdown[heading:heading + 600])
        heading = markdown.index("### Individual tree Condition - options\n")
        self.assertIn("| `N/A` or blank | `Created` | ✓ | ✓ | ✓ | ✓ | ✓ |",
                      markdown[heading:heading + 2500])

    def test_a_list_s_note_is_shown_under_its_heading_and_in_the_json(self):
        described = next(
            entry for entry in self.spec["lists"]
            if entry["list"].endswith("Habitat Irreplaceable.csv"))
        note = (gpkg_spec.NOTES_DIR / "Habitat Irreplaceable.md").read_text(
            encoding="utf-8").strip()
        self.assertEqual(note, described["notes"])
        markdown = gpkg_spec.render_markdown(self.spec)
        heading = markdown.index("### Habitat Irreplaceable\n")
        quoted = "".join(f"> {line}".rstrip() + "\n"
                         for line in note.splitlines())
        self.assertEqual(heading + len("### Habitat Irreplaceable\n\n"),
                         markdown.index(quoted))
        self.assertLess(markdown.index(quoted),
                        markdown.index("Used by:", heading))

    def test_a_hash_in_a_code_block_or_a_rule_is_not_a_heading(self):
        self.assertFalse(gpkg_spec.has_heading(
            "Rows.\n\n```sh\n# a comment\n```\n"))
        self.assertFalse(gpkg_spec.has_heading("Rows.\n\n---\n\nMore."))
        self.assertFalse(gpkg_spec.has_heading("#hashtag, not a heading"))

    def test_the_page_names_where_the_notes_come_from(self):
        markdown = gpkg_spec.render_markdown(self.spec)
        covers = markdown[markdown.index("## What this page covers"):
                          markdown.index("## Building tools")]
        self.assertIn(f"[`spec/list-notes/`]({gpkg_spec.NOTES_URL})", covers)
        self.assertIn("or a list's note in `spec/list-notes/`, and "
                      "regenerate.", markdown)

    def test_a_note_of_several_paragraphs_stays_one_blockquote(self):
        self.assertEqual(["> One.", ">", "> - Two", ""],
                         gpkg_spec.note_md("One.\n\n- Two"))

    def test_a_list_without_a_note_has_none(self):
        described = next(entry for entry in self.spec["lists"]
                         if entry["list"].endswith("Hedgerow Condition.csv"))
        self.assertIsNone(described["notes"])

    def test_a_note_for_a_list_no_drop_down_reads_is_refused(self):
        notes = self.tmp / "unknown-notes"
        notes.mkdir()
        (notes / "Gone.md").write_text("Rows.\n", encoding="utf-8")
        with self.assertRaisesRegex(gpkg_spec.SpecError,
                                    "note for Gone, which no drop-down reads"):
            gpkg_spec.add_notes(
                [{"list": "CSV References/Habitats/Habitat Condition.csv"}],
                notes)

    def test_an_empty_note_or_one_with_a_heading_is_refused(self):
        for name, text, message in (
                ("empty", "\n", "is empty"),
                ("heading", "## Why\nRows.\n", "has a heading"),
                ("indented", "Rows.\n\n  ## Why\n", "has a heading"),
                ("underlined", "Why\n---\nRows.\n", "has a heading"),
                ("double-underlined", "Why\n===\n", "has a heading")):
            with self.subTest(note=name):
                notes = self.tmp / f"{name}-notes"
                notes.mkdir()
                (notes / "Habitat Condition.md").write_text(
                    text, encoding="utf-8")
                with self.assertRaisesRegex(gpkg_spec.SpecError, message):
                    gpkg_spec.add_notes(
                        [{"list": "CSV References/Habitats/"
                                  "Habitat Condition.csv"}], notes)

    def test_a_template_with_a_lineage_column_missing_is_refused(self):
        spec = json.loads(gpkg_spec.render_json(self.spec))
        table = table_of(spec, f"Watercourses {POST}")
        table["columns"] = [column for column in table["columns"]
                            if column["name"] != "parent_uuid"]
        with self.assertRaisesRegex(gpkg_spec.SpecError,
                                    "Watercourses Post-Intervention.*"
                                    "parent_uuid"):
            gpkg_spec.check_lineage(spec["tables"])


class SpecOutputTest(support.TempDirTestCase):

    def test_two_runs_give_the_same_bytes(self):
        first = gpkg_spec.outputs(gpkg_spec.build_spec())
        second = gpkg_spec.outputs(gpkg_spec.build_spec())
        self.assertEqual(first, second)

    def test_the_committed_specification_is_up_to_date(self):
        found = gpkg_spec.differences(
            gpkg_spec.outputs(gpkg_spec.build_spec()))
        self.assertEqual(
            [], found,
            "Run python3 development/tools/gpkg_spec.py and commit spec/.")

    def test_a_stale_copy_is_reported_with_its_differences(self):
        stale = self.tmp / "spec"
        shutil.copytree(gpkg_spec.SPEC_DIR, stale)
        path = stale / gpkg_spec.MARKDOWN_NAME
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("TEXT(999)", "TEXT(500)", 1),
                        encoding="utf-8")
        found = gpkg_spec.differences(
            gpkg_spec.outputs(gpkg_spec.build_spec()), stale)
        self.assertEqual(1, len(found))
        self.assertIn(f"committed spec/{gpkg_spec.MARKDOWN_NAME}", found[0])
        self.assertIn("-| `Site Name` | `TEXT(500)`", found[0])
        self.assertIn("+| `Site Name` | `TEXT(999)`", found[0])

    def test_check_writes_nothing_and_passes_on_the_committed_copy(self):
        before = {name: (gpkg_spec.SPEC_DIR / name).read_bytes()
                  for name in (gpkg_spec.JSON_NAME, gpkg_spec.MARKDOWN_NAME)}
        result = support.run_python(support.TOOLS_DIR / "gpkg_spec.py",
                                    "--check")
        self.assertEqual(0, result.returncode, support.describe(result))
        for name, content in before.items():
            self.assertEqual(content, (gpkg_spec.SPEC_DIR / name).read_bytes())
