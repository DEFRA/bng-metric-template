"""Export to the Statutory Metric: a BNG Service site into the workbook.

Each test fills a copy of a blank metric from reference/, in a temporary
folder.
"""

import html
import re
import unittest
import zipfile
from unittest import mock
from collections import defaultdict

from tests import support

# support puts the converter modules on sys.path.
import gpkg_write
import reference_lists as rl
import to_metric

SITE_ARGS = ("--habitats", "10", "--area-ha", "4", "--hedgerows", "2",
             "--trees", "6", "--seed", "5", "--no-legacy", "--no-metric")
AREA_PI = "Area Habitats Post-Intervention"
AREA_BASELINE_SHEET = to_metric.LAYOUT["areas"]["baseline"][0]
AREA_CREATION_SHEET = to_metric.LAYOUT["areas"]["creation"][0]
KEPT = ("Retained", "Enhanced")
# Sizes are written to 6 decimal places, so each line can be 5e-7 ha out.
AREA_TOLERANCE_HA = 1e-4
HEDGE_BASELINE_SHEET = to_metric.LAYOUT["hedgerows"]["baseline"][0]
AREA_ENHANCEMENT_SHEET = to_metric.LAYOUT["areas"]["enhancement"][0]
AREA_COLUMNS = {stage: to_metric.LAYOUT["areas"][stage][3]
                for stage in ("baseline", "creation", "enhancement")}
TREE_BASELINE = "Individual Trees Baseline"
TREE_PI = "Individual Trees Post-Intervention"
# Module -> (baseline table, post-intervention table).
TABLES = {kind: (base, pi) for kind, base, pi, *_rest in to_metric.MODULES}
TABLES["trees"] = to_metric.TREE_TABLES
# Module -> the module whose sheets it is written on.
SHEETS_OF = {"areas": "areas", "hedgerows": "hedgerows",
             "watercourses": "watercourses", "trees": "areas"}
WATERCOURSE_LINE = [(455900.0, 285300.0), (455950.0, 285310.0)]
WATERCOURSE = {
    "Baseline River Type": "Ditches",
    "Baseline Distinctiveness": "Medium",
    "Baseline Condition": "Fairly Poor",
    "Baseline Strategic Significance": "Low",
    "Baseline Encroachment into Watercourse": "Minor",
    "Baseline Encroachment into riparian zone": "Major/Minor",
}
WATERCOURSE_PROPOSED = {
    "Retention Category": "Enhanced",
    "Proposed River Type": "Ditches",
    "Proposed Condition": "Moderate",
    "Proposed Strategic Significance": "Low",
    "Proposed Encroachment into Watercourse": "No Encroachment",
    "Proposed Encroachment into riparian zone": "Minor/Minor",
    "Spatial risk category": "N/A",
}
VBA_PART = "xl/vbaProject.bin"
FULL_CALC = 'fullCalcOnLoad="1"'
NO_HABITATS = "holds no habitats"


def sheet_xml(workbook, sheet):
    with zipfile.ZipFile(workbook) as archive:
        return archive.read(to_metric.sheet_paths(archive)[sheet]).decode(
            "utf-8")


def numbers_in_column(xml, column, first_row, last_row):
    """Every number written in one column of a sheet's data rows."""
    pattern = re.compile(
        rf'<c r="{column}(\d+)"[^>]*><v>([^<]+)</v></c>')
    return [float(value) for row, value in pattern.findall(xml)
            if first_row <= int(row) <= last_row]


def inline(text):
    """A value as to_metric writes it into a cell."""
    return f'<t xml:space="preserve">{to_metric.escape(text)}</t>'


def cells_by_row(xml, column):
    """Row number -> the text written in one column of a sheet."""
    pattern = re.compile(
        rf'<c r="{column}(\d+)"[^>]*t="inlineStr"><is>'
        rf'<t xml:space="preserve">(.*?)</t></is></c>', re.S)
    return {int(row): html.unescape(text)
            for row, text in pattern.findall(xml)}


def typed_cell(xml, ref):
    """The value of one cell as Excel reads it: a number, text or None."""
    cell = re.search(rf'<c r="{ref}"((?:\s+[a-zA-Z:]+="[^"]*")*)\s*'
                     rf'(?:/>|>(.*?)</c>)', xml, re.S)
    if cell is None or not cell.group(2):
        return None
    text = re.search(r'<t xml:space="preserve">(.*?)</t>', cell.group(2), re.S)
    if 't="inlineStr"' in cell.group(1) and text:
        return html.unescape(text.group(1))
    number = re.search(r"<v>([^<]*)</v>", cell.group(2))
    if number is None or 't="' in cell.group(1):
        return None
    value = float(number.group(1))
    return int(value) if value.is_integer() else value


def typed_on_row_of(xml, ref_column, ref, column):
    """The typed value in `column` on the row whose reference cell is `ref`."""
    rows = [number for number, text in cells_by_row(xml, ref_column).items()
            if text == ref]
    if len(rows) != 1:
        raise AssertionError(f"{ref!r} is on {len(rows)} row(s)")
    return typed_cell(xml, f"{column}{rows[0]}")


def cell_on_row_of(xml, ref_column, ref, column):
    """The text in `column` on the row whose reference cell holds `ref`."""
    rows = [number for number, text in cells_by_row(xml, ref_column).items()
            if text == ref]
    if len(rows) != 1:
        raise AssertionError(f"{ref!r} is on {len(rows)} row(s)")
    return cells_by_row(xml, column).get(rows[0])


class ToMetricTest(support.TempDirTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.gpkg = support.site_gpkg(site)
        cls.blank = support.copy_to(support.METRIC_XLSX, cls.tmp / "blank")
        cls.out = cls.tmp / "filled.xlsx"
        cls.report = to_metric.convert(cls.gpkg, cls.blank, cls.out)

    def test_writes_one_valid_workbook(self):
        self.assertEqual([self.out], [support.Path(p)
                                      for p in self.report.paths])
        with zipfile.ZipFile(self.out) as archive:
            self.assertIsNone(archive.testzip())
            self.assertIn("[Content_Types].xml", archive.namelist())
            self.assertIn(FULL_CALC, archive.read("xl/workbook.xml").decode())

    def assert_written(self, sheet, values):
        xml = sheet_xml(self.out, sheet)
        for value in values:
            with self.subTest(sheet=sheet, value=value):
                self.assertTrue(inline(value) in xml, value)

    def test_baseline_sheet_holds_each_habitat_type(self):
        rows = support.read_rows(self.gpkg, "Area Habitats Baseline")
        self.assert_written(AREA_BASELINE_SHEET,
                            {row["Baseline Habitat Type"] for row in rows})

    def test_each_kept_part_has_its_own_baseline_line(self):
        rows = support.read_rows(self.gpkg, AREA_PI)
        self.assert_written(AREA_BASELINE_SHEET,
                            [row["Habitat Ref"] for row in rows
                             if row["Retention Category"] in KEPT])

    def test_each_created_part_has_a_creation_line(self):
        rows = support.read_rows(self.gpkg, AREA_PI)
        self.assert_written(AREA_CREATION_SHEET,
                            [row["Habitat Ref"] for row in rows
                             if row["Retention Category"] == "Created"])

    def test_baseline_sizes_add_up_to_the_baseline_area(self):
        """Area habitats and the tree helper's area of every baseline tree."""
        sheet, first_row, last_row, columns = to_metric.LAYOUT["areas"][
            "baseline"]
        sizes = numbers_in_column(sheet_xml(self.out, sheet),
                                  columns["size"], first_row, last_row)
        expected = sum(row["Area"] for row in support.read_rows(
            self.gpkg, "Area Habitats Baseline"))
        expected += sum(
            to_metric.TREE_AREA_HA[row["Baseline Tree Size"]]
            for row in support.read_rows(self.gpkg, TREE_BASELINE))
        self.assertAlmostEqual(expected, sum(sizes), delta=AREA_TOLERANCE_HA)

    def test_trees_follow_the_area_habitats_on_the_baseline_sheet(self):
        xml = sheet_xml(self.out, AREA_BASELINE_SHEET)
        refs = [row["Habitat Ref"]
                for row in support.read_rows(self.gpkg, TREE_BASELINE)]
        rows = cells_by_row(xml, AREA_COLUMNS["baseline"]["ref"])
        tree_rows = [number for number, text in rows.items() if text in refs]
        self.assertTrue(tree_rows)
        self.assertEqual(sorted(rows)[-len(tree_rows):], sorted(tree_rows))
        broad = cells_by_row(xml, AREA_COLUMNS["baseline"]["broad"])
        for number in tree_rows:
            with self.subTest(row=number):
                self.assertEqual(to_metric.TREES_BROAD, broad[number])

    def test_created_trees_are_on_the_creation_sheet(self):
        planted = [row["Habitat Ref"] for row in support.read_rows(
            self.gpkg, TREE_PI) if row["Retention Category"] == "Created"]
        self.assertTrue(planted)
        self.assert_written(AREA_CREATION_SHEET, planted)

    def test_significance_takes_the_metric_wording(self):
        xml = sheet_xml(self.out, AREA_BASELINE_SHEET)
        self.assertTrue(inline(rl.NE_SIGNIFICANCE_LOW) in xml)
        self.assertFalse(inline(rl.SIGNIFICANCE_LOW) in xml)

    def test_conditions_are_plain_words(self):
        rows = support.read_rows(self.gpkg, "Area Habitats Baseline")
        self.assert_written(AREA_BASELINE_SHEET,
                            {row["Baseline Condition"] for row in rows})

    def test_hedgerows_are_written(self):
        rows = support.read_rows(self.gpkg, "Hedgerows Baseline")
        self.assert_written(HEDGE_BASELINE_SHEET,
                            {row["Baseline Hedge Type"] for row in rows})

    def test_the_workbook_can_score_every_condition(self):
        result = support.run_python(
            support.TOOLS_DIR / "check_metric_lookups.py", self.out)
        self.assertEqual(0, result.returncode, support.describe(result))

    def test_the_blank_is_not_changed(self):
        self.assertEqual(support.METRIC_XLSX.read_bytes(),
                         self.blank.read_bytes())

    def test_refuses_a_workbook_that_already_holds_habitats(self):
        with self.assertRaisesRegex(ValueError, "already holds habitat"):
            to_metric.convert(self.gpkg, self.out, self.tmp / "again.xlsx")

    def test_allow_occupied_writes_over_a_filled_workbook(self):
        target = self.tmp / "occupied.xlsx"
        report = to_metric.convert(self.gpkg, self.out, target,
                                   allow_occupied=True)
        self.assertEqual([target], [support.Path(p) for p in report.paths])
        self.assertTrue(zipfile.is_zipfile(target))

    def test_macro_enabled_blank_gives_a_macro_enabled_copy(self):
        blank = support.copy_to(support.METRIC_XLSM, self.tmp / "blank")
        report = to_metric.convert(self.gpkg, blank,
                                   self.tmp / "macro.xlsx")
        written = support.Path(report.paths[0])
        self.assertEqual(".xlsm", written.suffix)
        with zipfile.ZipFile(written) as archive:
            self.assertIn(VBA_PART, archive.namelist())
        self.assertTrue(inline(rl.NE_SIGNIFICANCE_LOW)
                        in sheet_xml(written, AREA_BASELINE_SHEET))

    def test_refuses_the_gis_import_tool(self):
        with self.assertRaisesRegex(ValueError, "not a readable"):
            to_metric.convert(self.gpkg, support.GIS_IMPORT_TOOL,
                              self.tmp / "import-tool.xlsx")

    def test_command_line_reports_a_filled_workbook(self):
        result = support.run_python(
            support.PACKAGE_DIR / "to_metric.py", self.gpkg,
            "--metric", self.out, "-o", self.tmp / "cli.xlsx")
        self.assertEqual(1, result.returncode)
        self.assertIn("already holds habitat data", result.stderr)


# The Statutory Metric 1.1.1 holds this many data rows on every sheet.
ROWS_A_SHEET = 350
# Where each sheet marks a data row: the column of a baseline or creation
# sheet that holds the metric's own line number, or the column of an
# enhancement sheet whose formula reaches back to its baseline sheet.
DATA_ROW_MARKERS = {
    ("areas", "baseline"): "D", ("areas", "creation"): "B",
    ("areas", "enhancement"): "E",
    ("hedgerows", "baseline"): "B", ("hedgerows", "creation"): "B",
    ("hedgerows", "enhancement"): "B",
    ("watercourses", "baseline"): "C", ("watercourses", "creation"): "B",
    ("watercourses", "enhancement"): "B",
}


def cell_body(xml, ref):
    match = re.search(rf'<c r="{ref}"[^>]*?(?:/>|>(.*?)</c>)', xml, re.S)
    return (match.group(1) or "") if match else ""


def with_cell_cleared(workbook, out, sheet, ref):
    """A copy of `workbook` whose `ref` on `sheet` holds no value."""
    with zipfile.ZipFile(workbook) as source:
        path = to_metric.sheet_paths(source)[sheet]
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
            for item in source.infolist():
                data = source.read(item.filename)
                if item.filename == path:
                    data = re.sub(
                        rf'(<c r="{ref}"[^>]*?)>.*?</c>', r"\1/>",
                        data.decode("utf-8"), count=1, flags=re.S
                    ).encode("utf-8")
                target.writestr(item, data)
    return out


class MetricLayoutTest(support.TempDirTestCase):
    """LAYOUT is the blank workbook's own rows, and nothing else is filled."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.blank = support.copy_to(support.METRIC_XLSX, cls.tmp / "blank")

    def test_every_sheet_holds_350_rows(self):
        for kind, stages in to_metric.LAYOUT.items():
            for stage in stages:
                with self.subTest(kind=kind, stage=stage):
                    self.assertEqual(ROWS_A_SHEET,
                                     to_metric.stage_capacity(kind, stage))

    def test_the_last_row_is_the_blank_workbooks_last_data_row(self):
        for (kind, stage), column in DATA_ROW_MARKERS.items():
            sheet, _first, last, _columns = to_metric.LAYOUT[kind][stage]
            xml = sheet_xml(self.blank, sheet)
            with self.subTest(sheet=sheet):
                if stage == "enhancement":
                    self.assertIn("<f>", cell_body(xml, f"{column}{last}"))
                    self.assertNotIn("<f>",
                                     cell_body(xml, f"{column}{last + 1}"))
                else:
                    self.assertIn(f"<v>{ROWS_A_SHEET}</v>",
                                  cell_body(xml, f"{column}{last}"))
                    self.assertNotIn("<v>", cell_body(xml, f"{column}{last + 1}"))

    def test_refuses_a_blank_with_fewer_rows_and_writes_nothing(self):
        sheet, _first, last, _columns = to_metric.LAYOUT["areas"]["baseline"]
        earlier = with_cell_cleared(
            self.blank, self.tmp / "earlier.xlsx", sheet,
            f"{to_metric.LINE_NUMBER_COLUMN}{last}")
        site = support.generate_site(self.tmp / "site", *SITE_ARGS)
        out = self.tmp / "from-earlier.xlsx"
        with self.assertRaisesRegex(ValueError, "earlier release"):
            to_metric.convert(support.site_gpkg(site), earlier, out)
        self.assertFalse(out.exists())


def add_watercourse(gpkg):
    """A watercourse enhanced in place, so every module has an enhancement."""
    uuid = "c0ffee00-0000-4000-8000-000000000001"
    support.insert_feature(gpkg, "Watercourses Baseline",
                           support.line(WATERCOURSE_LINE),
                           {"Habitat Ref": "WC-01", "Length": 51.0,
                            "feature_uuid": uuid, **WATERCOURSE})
    support.insert_feature(gpkg, "Watercourses Post-Intervention",
                           support.line(WATERCOURSE_LINE),
                           {"Habitat Ref": "WC-01", "Parent Ref": "WC-01",
                            "parent_uuid": uuid, "Length": 51.0,
                            **WATERCOURSE, **WATERCOURSE_PROPOSED})


class CommentsAndTreesTest(support.TempDirTestCase):
    """Every row commented, and a tree enhanced, then exported."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.gpkg = support.copy_to(support.site_gpkg(site), cls.tmp,
                                   "commented.gpkg")
        add_watercourse(cls.gpkg)
        support.comment_every_row(cls.gpkg)
        cls.tree = support.enhance_a_tree(cls.gpkg)
        kept = next(row for row in support.read_rows(cls.gpkg, TREE_PI)
                    if row["Retention Category"] == "Retained")
        cls.irreplaceable_tree = kept["Habitat Ref"]
        # A post-intervention tree reads it from its parent.
        support.update(cls.gpkg, TREE_BASELINE,
                       {"Irreplaceable Habitat": "Yes"},
                       "feature_uuid", kept["parent_uuid"])
        cls.blank = support.copy_to(support.METRIC_XLSX, cls.tmp / "blank")
        cls.out = cls.tmp / "commented.xlsx"
        cls.report = to_metric.convert(cls.gpkg, cls.blank, cls.out)
        cls.parents = {}
        cls.rows = {}
        for kind, (base, pi) in TABLES.items():
            baseline = support.read_rows(cls.gpkg, base)
            cls.rows[kind] = (baseline, support.read_rows(cls.gpkg, pi))
            cls.parents.update(
                {row["feature_uuid"]: (base, row) for row in baseline})

    def sheet(self, kind, stage):
        name, _first, _last, columns = to_metric.LAYOUT[SHEETS_OF[kind]][stage]
        return sheet_xml(self.out, name), columns

    def comments_on(self, kind, stage, ref):
        """The comments on every row of a sheet holding `ref`.

        A kept part and its parent's lost remainder can share a reference.
        """
        xml, columns = self.sheet(kind, stage)
        comments = cells_by_row(xml, columns["comment"])
        return [comments.get(number) for number, text
                in cells_by_row(xml, columns["ref"]).items() if text == ref]

    def test_each_part_carries_its_comments_to_its_own_sheet(self):
        for kind, (_baseline, pi_rows) in self.rows.items():
            pi = TABLES[kind][1]
            for row in pi_rows:
                own = support.comment_for(pi, row["fid"])
                retention = row["Retention Category"]
                parent = self.parents.get(row["parent_uuid"])
                with self.subTest(kind=kind, ref=row["Habitat Ref"]):
                    if retention == "Created" or parent is None:
                        self.assertEqual([own], self.comments_on(
                            kind, "creation", row["Habitat Ref"]))
                        continue
                    base_comment = support.comment_for(parent[0],
                                                       parent[1]["fid"])
                    on_baseline = self.comments_on(kind, "baseline",
                                                   row["Habitat Ref"])
                    if retention == "Enhanced":
                        self.assertIn(base_comment, on_baseline)
                        self.assertEqual([own], self.comments_on(
                            kind, "enhancement", row["Habitat Ref"]))
                    else:
                        self.assertIn(
                            f"{base_comment} | Post-intervention: {own}",
                            on_baseline)

    def test_a_lost_line_carries_its_baseline_comment(self):
        xml, columns = self.sheet("areas", "baseline")
        comments = set(cells_by_row(xml, columns["comment"]).values())
        kept = {row["parent_uuid"] for row in self.rows["trees"][1]
                if row["Retention Category"] in KEPT}
        lost = [row for row in self.rows["trees"][0]
                if row["feature_uuid"] not in kept]
        self.assertTrue(lost)
        for row in lost:
            with self.subTest(ref=row["Habitat Ref"]):
                self.assertIn(support.comment_for(TREE_BASELINE, row["fid"]),
                              comments)

    def test_an_enhanced_tree_is_on_the_enhancement_sheet(self):
        part = next(row for row in self.rows["trees"][1]
                    if row["Habitat Ref"] == self.tree)
        parent = self.parents[part["parent_uuid"]][1]
        xml, columns = self.sheet("trees", "enhancement")
        self.assertEqual(part["Proposed Condition"], cell_on_row_of(
            xml, columns["ref"], self.tree, columns["condition"]))
        self.assertEqual(part["Proposed Rural or Urban Tree"], cell_on_row_of(
            xml, columns["ref"], self.tree, columns["habitat"]))
        xml, columns = self.sheet("trees", "baseline")
        rows = [n for n, text in cells_by_row(xml, columns["ref"]).items()
                if text == self.tree]
        enhanced = numbers_in_column(xml, columns["enhanced"], rows[0],
                                     rows[0])
        area = to_metric.TREE_AREA_HA[parent["Baseline Tree Size"]]
        self.assertAlmostEqual(area, enhanced[0], places=6)

    def test_the_enhancement_rows_follow_the_enhanced_baseline_rows(self):
        """The nth enhancement row belongs to the nth enhanced baseline row."""
        for kind in ("areas", "hedgerows", "watercourses"):
            xml, columns = self.sheet(kind, "baseline")
            first = to_metric.LAYOUT[kind]["baseline"][1]
            last = to_metric.LAYOUT[kind]["baseline"][2]
            refs = cells_by_row(xml, columns["ref"])
            enhanced = re.findall(
                rf'<c r="{columns["enhanced"]}(\d+)"[^>]*><v>([^<]+)</v>', xml)
            in_order = [refs[int(row)] for row, value in enhanced
                        if first <= int(row) <= last and float(value) > 0]
            xml, columns = self.sheet(kind, "enhancement")
            written = [text for _row, text in sorted(
                cells_by_row(xml, columns["ref"]).items())]
            with self.subTest(kind=kind):
                self.assertTrue(written)
                self.assertEqual(in_order, written)

    def test_the_workbook_can_score_every_condition(self):
        result = support.run_python(
            support.TOOLS_DIR / "check_metric_lookups.py", self.out)
        self.assertEqual(0, result.returncode, support.describe(result))

    def test_a_tree_carries_its_irreplaceable_flag(self):
        xml, columns = self.sheet("trees", "baseline")
        flags = cells_by_row(xml, columns["irreplaceable"])
        for number, ref in cells_by_row(xml, columns["ref"]).items():
            if ref == self.irreplaceable_tree:
                self.assertEqual("Yes", flags[number])
                break
        else:
            self.fail(f"{self.irreplaceable_tree} is not on the sheet")

    def test_consolidating_keeps_every_comment(self):
        out = self.tmp / "consolidated.xlsx"
        to_metric.convert(self.gpkg, self.blank, out, consolidate=True)
        xml, columns = sheet_xml(out, AREA_CREATION_SHEET), AREA_COLUMNS[
            "creation"]
        written = " | ".join(cells_by_row(xml, columns["comment"]).values())
        for row in self.rows["areas"][1]:
            if row["Retention Category"] != "Created":
                continue
            with self.subTest(ref=row["Habitat Ref"]):
                self.assertIn(support.comment_for(
                    "Area Habitats Post-Intervention", row["fid"]), written)


class TreeWarningsTest(support.TempDirTestCase):
    """What the metric refuses from a tree layer is named in the report."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.gpkg = support.copy_to(support.site_gpkg(site), cls.tmp,
                                   "trees.gpkg")
        cls.tree = support.enhance_a_tree(cls.gpkg)
        part = next(row for row in support.read_rows_as_read(cls.gpkg, TREE_PI)
                    if row["Habitat Ref"] == cls.tree)
        # A post-intervention tree reads it from its parent.
        support.update(cls.gpkg, TREE_BASELINE,
                       {"Irreplaceable Habitat": "Yes"},
                       "feature_uuid", part["parent_uuid"])
        support.update(cls.gpkg, TREE_PI,
                       {"Proposed Condition": part["Baseline Condition"],
                        "Proposed Tree Size": "Very large",
                        "Comment": "Bad\x0bcharacter"},
                       "fid", part["fid"])
        cls.blank = support.copy_to(support.METRIC_XLSX, cls.tmp / "blank")
        cls.out = cls.tmp / "trees.xlsx"
        cls.report = to_metric.convert(cls.gpkg, cls.blank, cls.out)

    def warnings_mentioning(self, text):
        return [w for w in self.report.warnings if text in w]

    def test_an_enhanced_tree_that_does_not_improve_is_named(self):
        found = self.warnings_mentioning("do not move to a better condition")
        self.assertEqual(1, len(found))
        self.assertIn(self.tree, found[0])

    def test_an_enhanced_tree_that_grows_is_named(self):
        found = self.warnings_mentioning("proposed size class")
        self.assertEqual(1, len(found))
        self.assertIn(self.tree, found[0])

    def test_an_irreplaceable_enhanced_tree_is_named(self):
        found = self.warnings_mentioning("Enhanced tree(s) are irreplaceable")
        self.assertEqual(1, len(found))
        self.assertIn(self.tree, found[0])

    def test_a_character_xml_cannot_hold_is_left_out(self):
        xml = sheet_xml(self.out, AREA_ENHANCEMENT_SHEET)
        self.assertIn(inline("Badcharacter"), xml)
        self.assertNotIn("\x0b", xml)


HEDGE_BASELINE = "Hedgerows Baseline"
HEDGE_PI = "Hedgerows Post-Intervention"
HEDGE_CREATION_SHEET = to_metric.LAYOUT["hedgerows"]["creation"][0]
HEDGE_COLUMNS = {stage: to_metric.LAYOUT["hedgerows"][stage][3]
                 for stage in ("baseline", "creation")}
# Hedgerow lengths are written in kilometres, to 6 decimal places.
LENGTH_TOLERANCE_KM = 1e-5


class DegradedHedgerowTest(support.TempDirTestCase):
    """The Metric team's scenario: a hedge that ends up in a worse condition.

    A retained habitat cannot get worse, so the Metric records the hedge as
    lost and a new hedge, the same length or shorter, created in its place
    in the worse condition. In the template the surveyor copies the baseline
    hedge, which links it to its parent, and sets it to Created. The link
    stays, so the baseline and post-intervention records can still be
    matched, but nothing is carried forward.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.gpkg = support.copy_to(support.site_gpkg(site), cls.tmp,
                                   "degraded.gpkg")
        pi_rows = support.read_rows(cls.gpkg, HEDGE_PI)
        children = defaultdict(list)
        for row in pi_rows:
            children[row["parent_uuid"]].append(row)
        cls.parent = next(
            row for row in support.read_rows(cls.gpkg, HEDGE_BASELINE)
            if len(children[row["feature_uuid"]]) == 1
            and children[row["feature_uuid"]][0]["Retention Category"]
            in KEPT)
        part = children[cls.parent["feature_uuid"]][0]
        cls.length = cls.parent["Length"]
        support.update(cls.gpkg, HEDGE_BASELINE,
                       {"Baseline Condition": "Good"},
                       "fid", cls.parent["fid"])
        support.update(cls.gpkg, HEDGE_PI,
                       {"Retention Category": "Created",
                        "Proposed Hedge Type": cls.parent["Baseline Hedge Type"],
                        "Proposed Condition": "Poor",
                        "Length": cls.length},
                       "fid", part["fid"])
        cls.part = next(row for row in support.read_rows(cls.gpkg, HEDGE_PI)
                        if row["fid"] == part["fid"])
        cls.blank = support.copy_to(support.METRIC_XLSX, cls.tmp / "blank")
        cls.out = cls.tmp / "degraded.xlsx"
        cls.report = to_metric.convert(cls.gpkg, cls.blank, cls.out)

    def rows_of(self, stage, ref):
        xml = sheet_xml(self.out, (HEDGE_BASELINE_SHEET if stage == "baseline"
                                   else HEDGE_CREATION_SHEET))
        columns = HEDGE_COLUMNS[stage]
        refs = cells_by_row(xml, columns["ref"])
        return xml, columns, [row for row, text in refs.items()
                              if text == ref]

    def number(self, xml, column, row):
        found = numbers_in_column(xml, column, row, row)
        return found[0] if found else 0.0

    def test_the_hedge_keeps_its_link_to_the_baseline(self):
        self.assertEqual(self.parent["feature_uuid"], self.part["parent_uuid"])

    def test_the_baseline_hedge_is_wholly_lost(self):
        xml, columns, rows = self.rows_of("baseline",
                                          self.parent["Habitat Ref"])
        self.assertEqual(1, len(rows))
        row = rows[0]
        self.assertEqual("Good", cells_by_row(xml, columns["condition"])[row])
        self.assertAlmostEqual(self.length / to_metric.METRES_PER_KM,
                               self.number(xml, columns["size"], row),
                               delta=LENGTH_TOLERANCE_KM)
        self.assertEqual(0.0, self.number(xml, columns["retained"], row))
        self.assertEqual(0.0, self.number(xml, columns["enhanced"], row))

    def test_the_worse_hedge_is_created_in_its_place(self):
        xml, columns, rows = self.rows_of("creation",
                                          self.part["Habitat Ref"])
        self.assertEqual(1, len(rows))
        row = rows[0]
        self.assertEqual("Poor", cells_by_row(xml, columns["condition"])[row])
        self.assertAlmostEqual(self.length / to_metric.METRES_PER_KM,
                               self.number(xml, columns["size"], row),
                               delta=LENGTH_TOLERANCE_KM)

    def test_the_report_counts_the_loss(self):
        lost = [line for line in self.report.lines
                if line.startswith(f"{HEDGE_BASELINE}:")]
        self.assertEqual(1, len(lost))
        self.assertRegex(lost[0], r"[1-9]\d* feature\(s\) carry nothing")


class DegradedTreeTest(support.TempDirTestCase):
    """An existing tree whose condition gets worse.

    A retained habitat cannot get worse, so the Metric records the tree as
    lost and created again, the same size class and setting, in a lower
    condition and 30+ years in advance (User Guide, section 5, "Habitat
    retention"). In the template the surveyor copies the baseline tree, which
    links it to its parent and keeps it Existing, and sets it to Created. As
    with a hedge (DegradedHedgerowTest), nothing is carried forward.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.gpkg = support.copy_to(support.site_gpkg(site), cls.tmp,
                                   "degraded-tree.gpkg")
        pi_rows = support.read_rows(cls.gpkg, TREE_PI)
        children = defaultdict(list)
        for row in pi_rows:
            children[row["parent_uuid"]].append(row)
        cls.parent = next(
            row for row in support.read_rows(cls.gpkg, TREE_BASELINE)
            if len(children[row["feature_uuid"]]) == 1
            and children[row["feature_uuid"]][0]["Retention Category"]
            in KEPT)
        part = children[cls.parent["feature_uuid"]][0]
        support.update(cls.gpkg, TREE_BASELINE,
                       {"Baseline Condition": "Good"},
                       "fid", cls.parent["fid"])
        support.update(cls.gpkg, TREE_PI,
                       {"Retention Category": "Created",
                        "Category": "Existing",
                        "Proposed Tree Size": cls.parent["Baseline Tree Size"],
                        "Proposed Rural or Urban Tree":
                            cls.parent["Baseline Rural or Urban Tree"],
                        "Proposed Condition": "Poor",
                        "Habitat Created/Enhanced in advance/years": "30+",
                        "Delay in starting habitat creation/enhancement "
                        "in years": "0"},
                       "fid", part["fid"])
        cls.part = next(row for row in support.read_rows(cls.gpkg, TREE_PI)
                        if row["fid"] == part["fid"])
        cls.area = to_metric.tree_area(cls.parent["Baseline Tree Size"])
        cls.blank = support.copy_to(support.METRIC_XLSX, cls.tmp / "blank")
        cls.out = cls.tmp / "degraded-tree.xlsx"
        cls.report = to_metric.convert(cls.gpkg, cls.blank, cls.out)

    def rows_of(self, stage, ref):
        xml = sheet_xml(self.out, (AREA_BASELINE_SHEET if stage == "baseline"
                                   else AREA_CREATION_SHEET))
        columns = AREA_COLUMNS[stage]
        refs = cells_by_row(xml, columns["ref"])
        return xml, columns, [row for row, text in refs.items()
                              if text == ref]

    def number(self, xml, column, row):
        found = numbers_in_column(xml, column, row, row)
        return found[0] if found else 0.0

    def test_the_tree_keeps_its_link_to_the_baseline(self):
        self.assertEqual(self.parent["feature_uuid"], self.part["parent_uuid"])

    def test_the_baseline_tree_is_wholly_lost(self):
        xml, columns, rows = self.rows_of("baseline",
                                          self.parent["Habitat Ref"])
        self.assertEqual(1, len(rows))
        row = rows[0]
        self.assertEqual("Good", cells_by_row(xml, columns["condition"])[row])
        self.assertAlmostEqual(self.area,
                               self.number(xml, columns["size"], row),
                               delta=AREA_TOLERANCE_HA)
        self.assertEqual(0.0, self.number(xml, columns["retained"], row))
        self.assertEqual(0.0, self.number(xml, columns["enhanced"], row))

    def test_the_worse_tree_is_created_in_its_place_30_plus_years_ahead(self):
        xml, columns, rows = self.rows_of("creation",
                                          self.part["Habitat Ref"])
        self.assertEqual(1, len(rows))
        row = rows[0]
        self.assertEqual("Poor", cells_by_row(xml, columns["condition"])[row])
        self.assertEqual(self.parent["Baseline Rural or Urban Tree"],
                         cells_by_row(xml, columns["habitat"])[row])
        self.assertAlmostEqual(self.area,
                               self.number(xml, columns["size"], row),
                               delta=AREA_TOLERANCE_HA)
        self.assertEqual("30+", cells_by_row(xml, columns["advance"])[row])


WATERCOURSE_BASELINE = "Watercourses Baseline"
WATERCOURSE_PI = "Watercourses Post-Intervention"
WATERCOURSE_BASELINE_SHEET = to_metric.LAYOUT["watercourses"]["baseline"][0]
WATERCOURSE_CREATION_SHEET = to_metric.LAYOUT["watercourses"]["creation"][0]
WATERCOURSE_COLUMNS = {stage: to_metric.LAYOUT["watercourses"][stage][3]
                       for stage in ("baseline", "creation")}
WATERCOURSE_LENGTH_M = 51.0
WORSE_WATERCOURSE = {
    "Retention Category": "Created",
    "Proposed River Type": "Ditches",
    "Proposed Condition": "Poor",
    "Proposed Strategic Significance": "Low",
    "Proposed Encroachment into Watercourse": "Major",
    "Proposed Encroachment into riparian zone": "Major/Major",
    "Spatial risk category": "N/A",
}


class CreatedExistingWatercourseTest(support.TempDirTestCase):
    """An existing watercourse set to Created, worse in condition and
    encroachment.

    The surveyor copies the baseline watercourse, which links it to its
    parent, and sets it to Created with its own type. As with a hedge
    (DegradedHedgerowTest), the Metric then counts the baseline watercourse
    as lost and the Created one as new. The link stays, but nothing is
    carried forward.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.gpkg = support.copy_to(support.site_gpkg(site), cls.tmp,
                                   "worse-watercourse.gpkg")
        uuid = "c0ffee00-0000-4000-8000-000000000002"
        support.insert_feature(cls.gpkg, WATERCOURSE_BASELINE,
                               support.line(WATERCOURSE_LINE),
                               {"Habitat Ref": "WC-02",
                                "Length": WATERCOURSE_LENGTH_M,
                                "feature_uuid": uuid, **WATERCOURSE})
        support.insert_feature(cls.gpkg, WATERCOURSE_PI,
                               support.line(WATERCOURSE_LINE),
                               {"Habitat Ref": "WC-02", "Parent Ref": "WC-02",
                                "parent_uuid": uuid,
                                "Length": WATERCOURSE_LENGTH_M,
                                **WATERCOURSE, **WORSE_WATERCOURSE})
        cls.blank = support.copy_to(support.METRIC_XLSX, cls.tmp / "blank")
        cls.out = cls.tmp / "worse-watercourse.xlsx"
        cls.report = to_metric.convert(cls.gpkg, cls.blank, cls.out)

    def row_of(self, stage):
        sheet = (WATERCOURSE_BASELINE_SHEET if stage == "baseline"
                 else WATERCOURSE_CREATION_SHEET)
        xml = sheet_xml(self.out, sheet)
        columns = WATERCOURSE_COLUMNS[stage]
        rows = [row for row, text
                in cells_by_row(xml, columns["ref"]).items()
                if text == "WC-02"]
        self.assertEqual(1, len(rows))
        return xml, columns, rows[0]

    def number(self, xml, column, row):
        found = numbers_in_column(xml, column, row, row)
        return found[0] if found else 0.0

    def test_the_baseline_watercourse_is_wholly_lost(self):
        xml, columns, row = self.row_of("baseline")
        self.assertAlmostEqual(WATERCOURSE_LENGTH_M / to_metric.METRES_PER_KM,
                               self.number(xml, columns["size"], row),
                               delta=LENGTH_TOLERANCE_KM)
        self.assertEqual(0.0, self.number(xml, columns["retained"], row))
        self.assertEqual(0.0, self.number(xml, columns["enhanced"], row))

    def test_the_created_watercourse_keeps_its_type_and_is_worse(self):
        xml, columns, row = self.row_of("creation")
        expected = {"habitat": "Ditches", "condition": "Poor",
                    "encroachment": "Major", "riparian": "Major/Major"}
        for column, value in expected.items():
            with self.subTest(column=column):
                self.assertEqual(value,
                                 cells_by_row(xml, columns[column])[row])
        self.assertAlmostEqual(WATERCOURSE_LENGTH_M / to_metric.METRES_PER_KM,
                               self.number(xml, columns["size"], row),
                               delta=LENGTH_TOLERANCE_KM)


PARENT_UUID_R001 = "c0ffee00-0000-4000-8000-000000001212"
REMEANDER_PARENT_M = 100.0


def _watercourse_parent(length=REMEANDER_PARENT_M):
    return {"Habitat Ref": "R001", "Length": length,
            "feature_uuid": PARENT_UUID_R001, **WATERCOURSE}


def _watercourse_part(ref, retention, length):
    return {"Habitat Ref": ref, "Parent Ref": "R001",
            "parent_uuid": PARENT_UUID_R001, "Length": length,
            **WATERCOURSE, **WATERCOURSE_PROPOSED,
            "Retention Category": retention}


def _watercourse_lines(*parts, parent_length=REMEANDER_PARENT_M):
    """The baseline lines the export writes for R001 and these parts."""
    rule, tolerance = to_metric.ACCOUNTING[to_metric.WATERCOURSES]
    baseline, _creation, accounting = to_metric.build_lines(
        {"baseline": [_watercourse_parent(parent_length)], "pi": list(parts)},
        "Length", "River Type", consolidate=False, rule=rule,
        tolerance=tolerance)
    return baseline, accounting


def _sections(baseline):
    """Each baseline line as (ref, length, retained, enhanced), in metres."""
    return [(line["ref"], round(line["size"], 6),
             round(line[to_metric.RETAINED_SIZE], 6),
             round(line[to_metric.ENHANCED_SIZE], 6)) for line in baseline]


class RemeanderedWatercourseLinesTest(unittest.TestCase):
    """BMD-1212: the Metric records a re-meandered watercourse's total
    enhanced length, with no loss (user guide, section 7, Watercourse
    enhancement), and splits a baseline stretch into a retained section and
    an enhanced one."""

    def test_a_longer_enhanced_line_is_enhanced_by_its_whole_length(self):
        baseline, accounting = _watercourse_lines(
            _watercourse_part("R001", "Enhanced", 130.0))
        self.assertEqual([("R001", 100.0, 0.0, 130.0)], _sections(baseline))
        self.assertEqual([], accounting[to_metric.PARTLY_LOST])
        self.assertEqual([], accounting[to_metric.OVERSUBSCRIBED])

    def test_a_split_has_a_retained_and_an_enhanced_section(self):
        baseline, accounting = _watercourse_lines(
            _watercourse_part("R001a", "Retained", 40.0),
            _watercourse_part("R001b", "Enhanced", 90.0))
        self.assertEqual([("R001a", 40.0, 40.0, 0.0),
                          ("R001b", 60.0, 0.0, 90.0)], _sections(baseline))
        self.assertEqual([], accounting[to_metric.PARTLY_LOST])

    def test_enhanced_parts_share_the_rest_by_their_drawn_lengths(self):
        baseline, _accounting = _watercourse_lines(
            _watercourse_part("R001a", "Retained", 40.0),
            _watercourse_part("R001b", "Enhanced", 50.0),
            _watercourse_part("R001c", "Enhanced", 70.0))
        self.assertEqual([("R001a", 40.0, 40.0, 0.0),
                          ("R001b", 25.0, 0.0, 50.0),
                          ("R001c", 35.0, 0.0, 70.0)], _sections(baseline))

    def test_a_shorter_enhanced_line_loses_the_rest_in_its_section(self):
        # The Metric counts a section's length less its retained and
        # enhanced lengths as lost: 100 m less 80 m enhanced is 20 m.
        baseline, _accounting = _watercourse_lines(
            _watercourse_part("R001", "Enhanced", 80.0))
        self.assertEqual([("R001", 100.0, 0.0, 80.0)], _sections(baseline))

    def test_a_shorter_retained_line_loses_the_rest(self):
        baseline, accounting = _watercourse_lines(
            _watercourse_part("R001", "Retained", 75.0))
        self.assertEqual([("R001", 75.0, 75.0, 0.0),
                          ("R001", 25.0, 0.0, 0.0)], _sections(baseline))
        self.assertEqual(["R001"], accounting[to_metric.PARTLY_LOST])

    def test_a_retained_line_longer_than_its_parent_keeps_only_the_parent(self):
        baseline, _accounting = _watercourse_lines(
            _watercourse_part("R001", "Retained", 120.0))
        self.assertEqual([("R001", 100.0, 100.0, 0.0)], _sections(baseline))

    def test_a_shorter_enhanced_line_is_reported_as_partly_lost(self):
        # The Metric counts its 20 m as lost, so the export's note counts its
        # parent among the features that carry forward only part of their size.
        _baseline, accounting = _watercourse_lines(
            _watercourse_part("R001", "Enhanced", 80.0))
        self.assertEqual(["R001"], accounting[to_metric.PARTLY_LOST])
        report = to_metric.Report()
        to_metric.report_accounting("Watercourses Baseline", accounting, report)
        self.assertTrue(any("1 carry forward only part" in line
                            for line in report.lines), report.lines)

    def test_a_longer_or_whole_enhanced_line_is_not_reported_as_partly_lost(self):
        for length in (100.0, 130.0):
            with self.subTest(length=length):
                _baseline, accounting = _watercourse_lines(
                    _watercourse_part("R001", "Enhanced", length))
                self.assertEqual([], accounting[to_metric.PARTLY_LOST])

    def test_an_enhanced_part_left_nothing_by_its_retained_part_is_warned_of(self):
        for retained in (100.0, 110.0):
            with self.subTest(retained=retained):
                baseline, accounting = _watercourse_lines(
                    _watercourse_part("R001a", "Retained", retained),
                    _watercourse_part("R001b", "Enhanced", 30.0))
                # Nothing of the parent is left for R001b, so no row is
                # written for it, and the export says so.
                self.assertEqual([("R001a", 100.0, 100.0, 0.0)],
                                 _sections(baseline))
                self.assertEqual(["R001b"],
                                 accounting[to_metric.NOTHING_TO_ENHANCE])
                report = to_metric.Report()
                to_metric.report_accounting(
                    "Watercourses Baseline", accounting, report)
                self.assertEqual(1, len(report.warnings), report.warnings)
                self.assertIn("1 Enhanced part(s) have nothing of their "
                              "baseline feature left to enhance (R001b): "
                              "their Retained siblings are as long as the "
                              "whole feature.",
                              report.warnings[0])

    def test_a_parent_with_no_length_is_not_put_down_to_its_retained_parts(self):
        # With no baseline Length every section is empty, Retained part or
        # not, so the nothing-to-enhance warning, which blames the Retained
        # parts, is not given.
        for parts in ((_watercourse_part("R001", "Enhanced", 130.0),),
                      (_watercourse_part("R001a", "Retained", 40.0),
                       _watercourse_part("R001b", "Enhanced", 90.0))):
            with self.subTest(parts=[p["Habitat Ref"] for p in parts]):
                _baseline, accounting = _watercourse_lines(
                    *parts, parent_length=0.0)
                self.assertEqual([], accounting[to_metric.NOTHING_TO_ENHANCE])

    def test_a_split_with_room_for_its_enhanced_part_warns_of_nothing(self):
        _baseline, accounting = _watercourse_lines(
            _watercourse_part("R001a", "Retained", 40.0),
            _watercourse_part("R001b", "Enhanced", 90.0))
        self.assertEqual([], accounting[to_metric.NOTHING_TO_ENHANCE])
        self.assertEqual([], accounting[to_metric.PARTLY_LOST])

    def test_the_enhancement_type_does_not_change_the_lines(self):
        lines = []
        for kind in ("Enhanced by Realignment", "Standard Enhancement"):
            part = _watercourse_part("R001", "Enhanced", 130.0)
            part["Enhancement Type"] = kind
            lines.append(_sections(_watercourse_lines(part)[0]))
        self.assertEqual(lines[0], lines[1])


class RemeanderedWatercourseExportTest(support.TempDirTestCase):
    """BMD-1212 AC8: a 100 m ditch re-meandered onto a 130 m route, exported
    to the Statutory Metric."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.gpkg = support.copy_to(support.site_gpkg(site), cls.tmp,
                                   "remeandered.gpkg")
        support.insert_feature(cls.gpkg, WATERCOURSE_BASELINE,
                               support.line(WATERCOURSE_LINE),
                               _watercourse_parent())
        part = _watercourse_part("R001", "Enhanced", 130.0)
        part["Enhancement Type"] = "Enhanced by Realignment"
        support.insert_feature(cls.gpkg, WATERCOURSE_PI,
                               support.line(WATERCOURSE_LINE), part)
        cls.blank = support.copy_to(support.METRIC_XLSX, cls.tmp / "blank")
        cls.out = cls.tmp / "remeandered.xlsx"
        cls.report = to_metric.convert(cls.gpkg, cls.blank, cls.out)

    def test_the_total_enhanced_length_is_recorded_with_no_loss(self):
        xml = sheet_xml(self.out, WATERCOURSE_BASELINE_SHEET)
        columns = WATERCOURSE_COLUMNS["baseline"]
        rows = [row for row, text in cells_by_row(xml, columns["ref"]).items()
                if text == "R001"]
        # One row: a lost row would be a second one.
        self.assertEqual(1, len(rows))
        row = rows[0]

        def number(column):
            found = numbers_in_column(xml, columns[column], row, row)
            return found[0] if found else 0.0

        self.assertAlmostEqual(0.1, number("size"), delta=LENGTH_TOLERANCE_KM)
        self.assertAlmostEqual(0.13, number("enhanced"),
                               delta=LENGTH_TOLERANCE_KM)
        self.assertEqual(0.0, number("retained"))


class OlderTemplateTreeCountTest(support.TempDirTestCase):
    """A file from the template before 1.7.0, whose trees have a Count."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.gpkg = support.copy_to(support.site_gpkg(site), cls.tmp,
                                   "counted.gpkg")
        cls.refs = support.add_tree_counts(cls.gpkg)
        cls.blank = support.copy_to(support.METRIC_XLSX, cls.tmp / "blank")
        cls.report = to_metric.convert(cls.gpkg, cls.blank,
                                       cls.tmp / "counted.xlsx")

    def test_each_table_names_its_point_of_several_trees(self):
        for table, ref in self.refs.items():
            with self.subTest(table=table):
                found = [w for w in self.report.warnings
                         if w.startswith(f"{table}:") and "Count above 1" in w]
                self.assertEqual(1, len(found))
                self.assertIn(ref, found[0])


AREA_PI_TABLE = "Area Habitats Post-Intervention"
AREA_BASELINE_TABLE = "Area Habitats Baseline"
ADVANCE = to_metric.ADVANCE_FIELD
DELAY = to_metric.DELAY_FIELD
TREE_ADVANCE = to_metric.TREE_ADVANCE
TREE_DELAY = to_metric.TREE_DELAY
TEXT_TIMING = "Habitat already in target condition"
SQUARE = [(455900.0, 285300.0), (455920.0, 285300.0),
          (455920.0, 285320.0), (455900.0, 285320.0),
          (455900.0, 285300.0)]
TREE_POINT = (455905.0, 285305.0)


def _area(ref, **values):
    return {"Habitat Ref": ref, "Area": 1.0, **values}


class TextTimingExportTest(support.TempDirTestCase):
    """A text advance or delay from an older file is a blank years cell.

    A year the metric offers is written as its drop-down stores it: 0 to 30
    as a number and 30+ as text. Excel counts any text as more than any
    number, so a year written as text breaks the metric's checks. The log
    names each row whose text was left blank.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.gpkg = support.copy_to(support.SERVICE_GPKG, cls.tmp,
                                   "timing.gpkg")
        polygon = gpkg_write.polygon_blob(SQUARE)
        kept = "aaaaaaaa-0000-4000-8000-000000000001"
        enhanced = "aaaaaaaa-0000-4000-8000-000000000002"
        support.insert_feature(
            cls.gpkg, AREA_BASELINE_TABLE, polygon,
            _area("A-ret", feature_uuid=kept,
                  **{"Baseline Habitat Type": "Other neutral grassland"}))
        support.insert_feature(
            cls.gpkg, AREA_BASELINE_TABLE, polygon,
            _area("A-enh", feature_uuid=enhanced,
                  **{"Baseline Habitat Type": "Other neutral grassland"}))
        rows = [
            _area("A-text", **{"Retention Category": "Created",
                               ADVANCE: TEXT_TIMING, DELAY: "0"}),
            _area("A-na", **{"Retention Category": "Created",
                             ADVANCE: "N/A", DELAY: "N/A"}),
            _area("A-year", **{"Retention Category": "Created",
                               ADVANCE: "30+", DELAY: None}),
            _area("A-both", **{"Retention Category": "Created",
                               ADVANCE: "4", DELAY: "6"}),
            _area("A-pad", **{"Retention Category": "Created",
                              ADVANCE: " 5", DELAY: "  "}),
            _area("A-zero", **{"Retention Category": "Created",
                               ADVANCE: "0", DELAY: "0"}),
            _area("A-ret", **{"Retention Category": "Retained",
                              "parent_uuid": kept, ADVANCE: "N/A"}),
            _area("A-enh", **{"Retention Category": "Enhanced",
                              "parent_uuid": enhanced,
                              ADVANCE: "12", DELAY: TEXT_TIMING}),
        ]
        for values in rows:
            support.insert_feature(cls.gpkg, AREA_PI_TABLE, polygon, values)
        support.insert_feature(
            cls.gpkg, TREE_PI, gpkg_write.point_blob(TREE_POINT),
            {"Habitat Ref": "T-text", "Retention Category": "Created",
             "Proposed Tree Size": "Small",
             "Proposed Rural or Urban Tree": "Urban",
             "Proposed Condition": "Poor",
             "Proposed Strategic Significance": "Low",
             TREE_ADVANCE: "N/A", TREE_DELAY: "1"})
        cls.blank = support.copy_to(support.METRIC_XLSX, cls.tmp / "blank")
        cls.out = cls.tmp / "timing.xlsx"
        cls.report = to_metric.convert(cls.gpkg, cls.blank, cls.out)

    def years(self, stage, ref):
        sheet, _first, _last, columns = to_metric.LAYOUT["areas"][stage]
        xml = sheet_xml(self.out, sheet)
        return (typed_on_row_of(xml, columns["ref"], ref, columns["advance"]),
                typed_on_row_of(xml, columns["ref"], ref, columns["delay"]))

    def warnings_for(self, table):
        return [w for w in self.report.warnings
                if w.startswith(f"{table}:") and "left blank" in w]

    def test_a_text_advance_is_blank_and_a_year_is_kept(self):
        self.assertEqual((None, 0), self.years("creation", "A-text"))

    def test_text_on_both_cells_is_blank(self):
        self.assertEqual((None, None), self.years("creation", "A-na"))

    def test_thirty_plus_is_written_as_the_row_stores_it(self):
        self.assertEqual(("30+", None), self.years("creation", "A-year"))

    def test_years_up_to_thirty_are_written_as_numbers(self):
        self.assertEqual((4, 6), self.years("creation", "A-both"))

    def test_zero_in_both_cells_is_written_as_numbers(self):
        # As text, "0" would read as more than 0 and raise the metric's
        # "both advance and delayed" error.
        self.assertEqual((0, 0), self.years("creation", "A-zero"))

    def test_a_year_is_written_without_spaces_around_it(self):
        self.assertEqual((5, None), self.years("creation", "A-pad"))

    def test_an_enhanced_row_blanks_its_text_and_keeps_its_year(self):
        self.assertEqual((12, None), self.years("enhancement", "A-enh"))

    def test_a_created_tree_uses_its_own_timing_columns(self):
        self.assertEqual((None, 1), self.years("creation", "T-text"))

    def test_the_log_names_the_rows_whose_text_was_left_blank(self):
        areas = self.warnings_for(AREA_PI_TABLE)
        self.assertEqual(1, len(areas))
        for ref in ("A-text", "A-na", "A-enh"):
            self.assertIn(ref, areas[0])
        for ref in ("A-year", "A-both", "A-pad", "A-zero", "A-ret"):
            self.assertNotIn(ref, areas[0])
        trees = self.warnings_for(TREE_PI)
        self.assertEqual(1, len(trees))
        self.assertIn("T-text", trees[0])


class OldTableNamesTest(support.TempDirTestCase):
    """A file from before the "Area Habitats" / "Individual Trees" rename."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.old = support.make_old_named_gpkg(cls.tmp / "old.gpkg")
        cls.blank = support.copy_to(support.METRIC_XLSX, cls.tmp / "blank")

    def test_refuses_a_file_with_the_old_table_names(self):
        out = self.tmp / "refused.xlsx"
        with self.assertRaisesRegex(ValueError, "earlier version") as caught:
            to_metric.convert(self.old, self.blank, out)
        self.assertIn('"Trees Baseline"', str(caught.exception))
        self.assertFalse(out.exists())

    def test_refuses_a_file_with_no_habitat_tables(self):
        redline_only = support.make_redline_only_gpkg(
            self.tmp / "redline-only.gpkg")
        with self.assertRaisesRegex(ValueError, "none of the BNG Service"):
            to_metric.convert(redline_only, self.blank,
                              self.tmp / "none.xlsx")

    def test_an_empty_current_file_still_warns_it_has_no_habitats(self):
        empty = support.copy_to(support.SERVICE_GPKG, self.tmp / "empty")
        report = to_metric.convert(empty, self.blank, self.tmp / "empty.xlsx")
        self.assertTrue(any(NO_HABITATS in w for w in report.warnings))

    def test_command_line_explains_the_refusal(self):
        result = support.run_python(
            support.PACKAGE_DIR / "to_metric.py", self.old,
            "--metric", self.blank, "-o", self.tmp / "cli.xlsx")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("earlier version", result.stderr + result.stdout)
        self.assertNotIn("Traceback", result.stderr)



def number_on_row_of(xml, ref_column, ref, column):
    """The number in `column` on the row whose reference cell holds `ref`."""
    rows = [number for number, text in cells_by_row(xml, ref_column).items()
            if text == ref]
    if len(rows) != 1:
        raise AssertionError(f"{ref!r} is on {len(rows)} row(s)")
    found = re.search(rf'<c r="{column}{rows[0]}"[^>]*><v>([^<]+)</v></c>',
                      xml)
    return float(found.group(1)) if found else None


def rows_of(xml, ref_column, refs):
    """The row numbers holding any of `refs` in the reference column."""
    return [number for number, text in cells_by_row(xml, ref_column).items()
            if text in refs]


class VerticalAreaHabitatsTest(support.TempDirTestCase):
    """BMD-1216: vertical area habitats go on the area habitat tabs."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.gpkg = support.copy_to(support.site_gpkg(site), cls.tmp,
                                   "vertical.gpkg")
        support.add_vertical_habitats(cls.gpkg)
        cls.blank = support.copy_to(support.METRIC_XLSX, cls.tmp / "blank")
        cls.out = cls.tmp / "vertical.xlsx"
        cls.report = to_metric.convert(cls.gpkg, cls.blank, cls.out)
        cls.baseline = sheet_xml(cls.out, AREA_BASELINE_SHEET)

    def baseline_value(self, ref, field):
        return number_on_row_of(self.baseline, AREA_COLUMNS["baseline"]["ref"],
                                ref, AREA_COLUMNS["baseline"][field])

    def baseline_text(self, ref, field):
        return cell_on_row_of(self.baseline, AREA_COLUMNS["baseline"]["ref"],
                              ref, AREA_COLUMNS["baseline"][field])

    def test_each_type_has_one_baseline_line_with_its_area(self):
        for ref, (broad, habitat, area, _outcome) in (
                support.VERTICAL_BASELINES.items()):
            with self.subTest(ref=ref):
                self.assertEqual(broad, self.baseline_text(ref, "broad"))
                self.assertEqual(habitat, self.baseline_text(ref, "habitat"))
                self.assertAlmostEqual(area, self.baseline_value(ref, "size"))

    def test_a_retained_wall_is_all_retained(self):
        self.assertAlmostEqual(0.005, self.baseline_value("VA-1", "retained"))
        self.assertEqual(0, self.baseline_value("VA-1", "enhanced"))

    def test_a_lost_wall_keeps_nothing(self):
        self.assertAlmostEqual(0.004, self.baseline_value("VA-2", "size"))
        self.assertEqual(0, self.baseline_value("VA-2", "retained"))
        self.assertEqual(0, self.baseline_value("VA-2", "enhanced"))
        self.assertTrue(any("Vertical Area Habitats Baseline: 1 feature(s) "
                            "carry nothing forward" in line
                            for line in self.report.lines))

    def test_an_enhanced_structure_is_on_the_enhancement_tab(self):
        self.assertAlmostEqual(0.02, self.baseline_value("VA-3", "enhanced"))
        xml = sheet_xml(self.out, AREA_ENHANCEMENT_SHEET)
        columns = AREA_COLUMNS["enhancement"]
        self.assertEqual(support.IGGI, cell_on_row_of(
            xml, columns["ref"], "VA-3", columns["habitat"]))

    def test_a_created_wall_is_on_the_creation_tab(self):
        xml = sheet_xml(self.out, AREA_CREATION_SHEET)
        columns = AREA_COLUMNS["creation"]
        self.assertEqual(support.GROUND_WALL, cell_on_row_of(
            xml, columns["ref"], "VA-6", columns["habitat"]))
        self.assertAlmostEqual(0.003, number_on_row_of(
            xml, columns["ref"], "VA-6", columns["size"]))

    def test_significance_and_comment_are_carried(self):
        self.assertEqual(rl.NE_SIGNIFICANCE_HIGH,
                         self.baseline_text("VA-1", "significance"))
        self.assertEqual(support.VERTICAL_COMMENT,
                         self.baseline_text("VA-1", "comment"))

    def test_the_metric_leaves_them_out_of_the_site_area(self):
        """AC6: the metric's own site area formula excludes all 5 types.

        A-1 sums the area column, two rows below its totals row, except for
        the "Broad - Type" labels it names from G-1. Each vertical line's
        broad habitat and type, as written, must be one of those labels.
        """
        site_area = f'H{to_metric.LAYOUT["areas"]["baseline"][2] + 2}'
        formula = html.unescape(re.search(
            rf'<c r="{site_area}"[^>]*><f>(.*?)</f>', self.baseline,
            re.S).group(1))
        excluded_cells = re.findall(r"'G-1 All Habitats'!B(\d+)", formula)
        g1 = sheet_xml(self.out, "G-1 All Habitats")
        with zipfile.ZipFile(self.out) as archive:
            shared = [html.unescape(re.sub("<[^>]+>", "", text)) for text in
                      re.findall(r"<si>(.*?)</si>",
                                 archive.read("xl/sharedStrings.xml")
                                 .decode("utf-8"), re.S)]
        excluded = set()
        for row in excluded_cells:
            cell = re.search(rf'<c r="B{row}"[^>]*t="s"[^>]*><v>(\d+)</v>', g1)
            excluded.add(shared[int(cell.group(1))])
        for ref in support.VERTICAL_BASELINES:
            label = (f"{self.baseline_text(ref, 'broad')} - "
                     f"{self.baseline_text(ref, 'habitat')}")
            with self.subTest(ref=ref):
                self.assertIn(label, excluded)

    def test_vertical_lines_follow_the_area_and_tree_lines(self):
        ref_column = AREA_COLUMNS["baseline"]["ref"]
        vertical = rows_of(self.baseline, ref_column,
                           set(support.VERTICAL_BASELINES))
        earlier = [
            row["Habitat Ref"] for table in (
                "Area Habitats Post-Intervention", TREE_PI,
                "Area Habitats Baseline", TREE_BASELINE)
            for row in support.read_rows(self.gpkg, table)]
        others = rows_of(self.baseline, ref_column, set(earlier))
        self.assertTrue(others)
        self.assertLess(max(others), min(vertical))

    def test_the_counts_name_the_vertical_lines(self):
        self.assertEqual(5, self.report.counts["vertical areas baseline"])
        self.assertEqual(1, self.report.counts["vertical areas creation"])
        self.assertEqual(1, self.report.counts["vertical areas enhancement"])

    def test_a_blank_area_is_reported_under_the_vertical_layer(self):
        gpkg = support.copy_to(self.gpkg, self.tmp / "blank-area")
        support.update(gpkg, support.VERTICAL_BASELINE, {"Area": None},
                       "Habitat Ref", "VA-4")
        report = to_metric.convert(
            gpkg, self.blank, self.tmp / "blank-area.xlsx")
        found = [w for w in report.warnings
                 if w.startswith("Vertical Area Habitats Baseline:")
                 and "missing values the metric needs" in w]
        self.assertEqual(1, len(found))
        self.assertIn("Area on 1 (VA-4)", found[0])

    def test_merging_joins_matching_vertical_lines_only(self):
        """Two lost walls differing only in area become one line.

        A third lost wall of the same type is drawn on the area habitat
        layer, as a surveyor might by mistake: it must stay its own line,
        because merging keeps each layer's lines among themselves.
        """
        gpkg = support.copy_to(self.gpkg, self.tmp / "merge")
        twin = support.read_rows(gpkg, support.VERTICAL_BASELINE)
        va2 = next(row for row in twin if row["Habitat Ref"] == "VA-2")
        values = {key: value for key, value in va2.items()
                  if key not in ("fid", "geom")}
        values.update({"Habitat Ref": "VA-2b", "Area": 0.001,
                       "feature_uuid": "{vertical-VA-2b}"})
        support.insert_feature(gpkg, support.VERTICAL_BASELINE,
                               va2["geom"], values)
        area = {key: value for key, value in values.items()
                if key != "feature_uuid"}
        area.update({"Habitat Ref": "AH-WALL", "Area": 0.002,
                     "feature_uuid": "{area-wall}"})
        support.insert_feature(gpkg, "Area Habitats Baseline",
                               va2["geom"], area)
        out = self.tmp / "merged.xlsx"
        to_metric.convert(gpkg, self.blank, out, consolidate=True)
        xml = sheet_xml(out, AREA_BASELINE_SHEET)
        columns = AREA_COLUMNS["baseline"]
        self.assertAlmostEqual(0.005, number_on_row_of(
            xml, columns["ref"], "VA-2 +", columns["size"]))
        self.assertAlmostEqual(0.002, number_on_row_of(
            xml, columns["ref"], "AH-WALL", columns["size"]))

class VerticalAreaHabitatsSplitTest(support.TempDirTestCase):
    """A site split across workbooks keeps each enhancement with its line."""

    # Five rows a sheet, so the scenario site needs several workbooks.
    SMALL = 5

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.gpkg = support.copy_to(support.site_gpkg(site), cls.tmp,
                                   "vertical.gpkg")
        support.add_vertical_habitats(cls.gpkg)
        cls.blank = support.copy_to(support.METRIC_XLSX, cls.tmp / "blank")
        cls.whole = to_metric.convert(cls.gpkg, cls.blank,
                                      cls.tmp / "whole.xlsx")
        small = {stage: (sheet, first, first + cls.SMALL - 1, columns)
                 for stage, (sheet, first, _last, columns)
                 in to_metric.LAYOUT["areas"].items()}
        with mock.patch.dict(to_metric.LAYOUT, {"areas": small}):
            cls.split = to_metric.convert(cls.gpkg, cls.blank,
                                          cls.tmp / "split.xlsx")

    def refs_on(self, workbook, stage):
        sheet = to_metric.LAYOUT["areas"][stage][0]
        column = AREA_COLUMNS[stage]["ref"]
        return set(cells_by_row(sheet_xml(workbook, sheet), column).values())

    def test_the_site_is_split(self):
        self.assertGreater(len(self.split.paths), 1)

    def test_the_enhanced_structure_is_in_its_baselines_workbook(self):
        holding = [path for path in self.split.paths
                   if "VA-3" in self.refs_on(path, "enhancement")]
        self.assertEqual(1, len(holding))
        self.assertIn("VA-3", self.refs_on(holding[0], "baseline"))

    def test_the_parts_add_up_to_the_whole(self):
        column = AREA_COLUMNS["baseline"]["size"]

        _sheet, first, last, _columns = to_metric.LAYOUT["areas"]["baseline"]

        def total(paths):
            return sum(sum(numbers_in_column(
                sheet_xml(path, AREA_BASELINE_SHEET), column, first, last))
                for path in paths)

        self.assertAlmostEqual(total(self.whole.paths),
                               total(self.split.paths), places=5)



SHARED_UUID = "2e65f251-9044-4f62-93fb-e3cda9d3a53b"
# Every layer whose parts are linked to their parent, so every rule that
# writes a kept part (areas and trees by shortfall, hedgerows, watercourses by
# sections) meets a shared uuid.
SHARED_KINDS = ("areas", "trees", "hedgerows", "watercourses")


def run_sql(gpkg, sql, params):
    conn = support.open_for_writing(gpkg)
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def share_one_uuid(gpkg, base, pi):
    """Give every baseline feature one feature_uuid, as a QGIS split does."""
    run_sql(gpkg, f'UPDATE "{base}" SET feature_uuid = ?', (SHARED_UUID,))
    run_sql(gpkg, f'UPDATE "{pi}" SET parent_uuid = ? '
            "WHERE parent_uuid IS NOT NULL", (SHARED_UUID,))


def _line_wkt(points):
    return "LINESTRING (%s)" % ", ".join(
        f"{x:.3f} {y:.3f}" for x, y in points)


# Two watercourses that differ in length and condition, so a part written
# against the other one's baseline shows in the workbook.
TWO_WATERCOURSES = (
    ("Retained", [(455900.0, 285300.0), (455950.0, 285310.0)], 51.0,
     "Fairly Poor"),
    ("Enhanced", [(455900.0, 285400.0), (455980.0, 285410.0)], 80.6,
     "Poor"),
)


def add_two_watercourses(gpkg):
    """Two watercourses, one Retained and one Enhanced, each its own uuid."""
    for number, (retention, points, length, condition) in enumerate(
            TWO_WATERCOURSES, start=1):
        ref = f"WC-0{number}"
        uuid = f"c0ffee00-0000-4000-8000-00000000000{number}"
        baseline = {**WATERCOURSE, "Baseline Condition": condition}
        support.insert_feature(gpkg, "Watercourses Baseline",
                               support.line(points),
                               {"Habitat Ref": ref, "Length": length,
                                "feature_uuid": uuid, **baseline})
        support.insert_feature(gpkg, "Watercourses Post-Intervention",
                               support.line(points),
                               {"Habitat Ref": ref, "Parent Ref": ref,
                                "parent_uuid": uuid,
                                "parent_geom": _line_wkt(points),
                                "Length": length, **baseline,
                                **WATERCOURSE_PROPOSED,
                                "Retention Category": retention})


class SharedFeatureUuidTest(support.TempDirTestCase):
    """Baseline features that share a feature_uuid (user research, Dec 2026).

    A site whose 20 baseline parcels had all been split from one had 300
    baseline rows written for its 25 post-intervention parts: each kept part
    was written once against every parcel with the uuid it named.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.gpkg = support.copy_to(support.site_gpkg(site), cls.tmp,
                                   "own.gpkg")
        add_two_watercourses(cls.gpkg)
        cls.blank = support.copy_to(support.METRIC_XLSX, cls.tmp / "blank")
        cls.expected = to_metric.convert(cls.gpkg, cls.blank,
                                         cls.tmp / "own.xlsx")
        cls.shared = support.copy_to(cls.gpkg, cls.tmp, "shared.gpkg")
        for kind in SHARED_KINDS:
            share_one_uuid(cls.shared, *TABLES[kind])
        cls.report = to_metric.convert(cls.shared, cls.blank,
                                       cls.tmp / "shared.xlsx")

    def test_each_part_is_written_once_against_its_own_parent(self):
        keys = [f"{kind} {stage}" for kind in SHARED_KINDS
                for stage in ("baseline", "creation", "enhancement")
                if f"{kind} {stage}" in self.expected.counts]
        for kind in ("hedgerows", "watercourses"):
            with self.subTest(kind=kind):
                self.assertGreaterEqual(
                    self.expected.counts[f"{kind} baseline"], 2)
        self.assertEqual(1, self.expected.counts["watercourses enhancement"])
        for key in keys:
            with self.subTest(key=key):
                self.assertEqual(self.expected.counts[key],
                                 self.report.counts[key])

    def test_every_sheet_is_the_same_as_with_their_own_uuids(self):
        """Each part takes its own parent's values, not another's."""
        for kind in ("areas", "hedgerows", "watercourses"):
            for stage, (sheet, *_rest) in to_metric.LAYOUT[kind].items():
                with self.subTest(sheet=sheet):
                    self.assertEqual(sheet_xml(self.tmp / "own.xlsx", sheet),
                                     sheet_xml(self.tmp / "shared.xlsx",
                                               sheet))

    def test_baseline_sizes_are_the_same_as_with_their_own_uuids(self):
        sheet, first, last, columns = to_metric.LAYOUT["areas"]["baseline"]
        for out in ("own.xlsx", "shared.xlsx"):
            with self.subTest(out=out):
                sizes = numbers_in_column(sheet_xml(self.tmp / out, sheet),
                                          columns["size"], first, last)
                expected = sum(row["Area"] for row in support.read_rows(
                    self.gpkg, AREA_BASELINE_TABLE))
                expected += sum(
                    to_metric.TREE_AREA_HA[row["Baseline Tree Size"]]
                    for row in support.read_rows(self.gpkg, TREE_BASELINE))
                self.assertAlmostEqual(expected, sum(sizes),
                                       delta=AREA_TOLERANCE_HA)

    def test_the_report_says_the_service_refuses_the_file(self):
        for base in (TABLES[kind][0] for kind in SHARED_KINDS):
            with self.subTest(table=base):
                found = [w for w in self.report.warnings
                         if w.startswith(f"{base}:")
                         and "share a feature_uuid" in w]
                self.assertEqual(1, len(found))
                self.assertIn("service refuses", found[0])
                self.assertNotIn("match none", found[0])

    def test_a_file_with_its_own_uuids_says_nothing_of_them(self):
        self.assertFalse([w for w in self.expected.warnings
                          if "share a feature_uuid" in w])


class SharedFeatureUuidNoShapeTest(support.TempDirTestCase):
    """A part that names a shared uuid and records no parent shape."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.gpkg = support.copy_to(support.site_gpkg(site), cls.tmp,
                                   "shared.gpkg")
        share_one_uuid(cls.gpkg, *TABLES["areas"])
        kept = [row for row in support.read_rows(cls.gpkg, AREA_PI_TABLE)
                if row["Retention Category"] in KEPT]
        cls.ref = kept[0]["Habitat Ref"]
        # A kept part with no parent shape and no proposed habitat, and a
        # Created part that names the shared uuid and records no shape.
        run_sql(cls.gpkg, f'UPDATE "{AREA_PI_TABLE}" SET parent_geom = NULL, '
                '"Proposed Habitat Type" = NULL WHERE fid = ?',
                (kept[0]["fid"],))
        created = [row for row in support.read_rows(cls.gpkg, AREA_PI_TABLE)
                   if row["Retention Category"] == "Created"]
        cls.created_ref = created[0]["Habitat Ref"]
        run_sql(cls.gpkg, f'UPDATE "{AREA_PI_TABLE}" SET parent_uuid = ?, '
                "parent_geom = NULL WHERE fid = ?",
                (SHARED_UUID, created[0]["fid"]))
        # A part with no retention yet, no shape and no proposed habitat,
        # as on a site part-way through.
        cls.blank_ref = kept[1]["Habitat Ref"]
        run_sql(cls.gpkg, f'UPDATE "{AREA_PI_TABLE}" SET parent_uuid = ?, '
                'parent_geom = NULL, "Retention Category" = NULL, '
                '"Proposed Habitat Type" = NULL WHERE fid = ?',
                (SHARED_UUID, kept[1]["fid"]))
        blank = support.copy_to(support.METRIC_XLSX, cls.tmp / "blank")
        cls.report = to_metric.convert(cls.gpkg, blank,
                                       cls.tmp / "shared.xlsx")

    def test_it_is_named_and_written_as_created(self):
        found = [w for w in self.report.warnings
                 if "share a feature_uuid" in w]
        self.assertEqual(1, len(found))
        self.assertIn("1 that match none or several", found[0])
        self.assertIn(self.ref, found[0])
        self.assertIn(inline(self.ref),
                      sheet_xml(self.tmp / "shared.xlsx",
                                AREA_CREATION_SHEET))

    def test_a_created_part_is_not_counted_as_unmatched(self):
        found = [w for w in self.report.warnings
                 if "share a feature_uuid" in w]
        self.assertNotIn(self.created_ref, found[0].split("match none")[1])

    def test_its_blank_proposed_habitat_is_reported(self):
        found = [w for w in self.report.warnings
                 if w.startswith(f"{AREA_PI_TABLE}:")
                 and "Proposed Habitat Type" in w]
        self.assertEqual(1, len(found))
        self.assertIn(self.ref, found[0])

    def test_a_part_with_no_retention_is_not_written_as_created(self):
        self.assertNotIn(inline(self.blank_ref),
                         sheet_xml(self.tmp / "shared.xlsx",
                                   AREA_CREATION_SHEET))

    def test_a_part_with_no_retention_needs_no_proposed_habitat(self):
        found = [w for w in self.report.warnings
                 if w.startswith(f"{AREA_PI_TABLE}:")
                 and "Proposed Habitat Type" in w]
        proposed = found[0].split("Proposed Habitat Type")[1].split(";")[0]
        self.assertNotIn(self.blank_ref, proposed)


class SharedFeatureUuidSameShapeTest(support.TempDirTestCase):
    """Two baseline features with one uuid and one shape, as a duplicate is.

    A part's parent shape matches both, so the part cannot be linked to
    either: it is written as created habitat and named, and both features
    are written as wholly lost.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.gpkg = support.copy_to(support.site_gpkg(site), cls.tmp,
                                   "same-shape.gpkg")
        parts = support.read_rows(cls.gpkg, AREA_PI_TABLE)
        baseline = support.read_rows(cls.gpkg, AREA_BASELINE_TABLE)
        cls.parent = next(
            row for row in baseline
            if any(part["parent_uuid"] == row["feature_uuid"]
                   and part["Retention Category"] in KEPT for part in parts))
        cls.kept = [part["Habitat Ref"] for part in parts
                    if part["parent_uuid"] == cls.parent["feature_uuid"]
                    and part["Retention Category"] in KEPT]
        twin = {name: value for name, value in cls.parent.items()
                if name not in ("fid", "geom")}
        twin["Habitat Ref"] = "DUP-1"
        support.insert_feature(cls.gpkg, AREA_BASELINE_TABLE,
                               cls.parent["geom"], twin)
        blank = support.copy_to(support.METRIC_XLSX, cls.tmp / "blank")
        cls.out = cls.tmp / "same-shape.xlsx"
        cls.report = to_metric.convert(cls.gpkg, blank, cls.out)

    def test_each_kept_part_is_named_as_unmatched(self):
        found = [w for w in self.report.warnings
                 if w.startswith(f"{AREA_BASELINE_TABLE}:")
                 and "share a feature_uuid" in w]
        self.assertEqual(1, len(found))
        unmatched = found[0].split("match none or several")[1]
        for ref in self.kept:
            with self.subTest(ref=ref):
                self.assertIn(ref, unmatched)

    def test_each_kept_part_is_written_as_created(self):
        xml = sheet_xml(self.out, AREA_CREATION_SHEET)
        for ref in self.kept:
            with self.subTest(ref=ref):
                self.assertIn(inline(ref), xml)

    def test_both_features_are_written_as_wholly_lost(self):
        xml = sheet_xml(self.out, AREA_BASELINE_SHEET)
        columns = AREA_COLUMNS["baseline"]
        for ref in (self.parent["Habitat Ref"], "DUP-1"):
            for kept in ("retained", "enhanced"):
                with self.subTest(ref=ref, column=kept):
                    self.assertEqual(0, typed_on_row_of(
                        xml, columns["ref"], ref, columns[kept]))


SHARED_TREE_UUID = "7ee5f251-9044-4f62-93fb-e3cda9d3a53b"
# Two trees that share a uuid and differ in everything an Enhanced tree is
# checked against: (ref, point, condition, size, irreplaceable).
TWO_TREES = (
    ("TS-A", (455870.0, 285310.0), "Poor", "Small", "No"),
    ("TS-B", (455880.0, 285310.0), "Good", "Medium", "Yes"),
)
TREE_VALUES = {
    "Baseline Tree Type": "Native",
    "Baseline Rural or Urban Tree": "Rural tree",
    "Baseline Strategic Significance": "Low",
}


def add_two_trees_with_one_uuid(gpkg):
    """Two baseline trees with one uuid, and 1 Enhanced part of each.

    Each part moves to Moderate at the Small size class. That is right for
    TS-A, a Small tree in Poor condition, and wrong three ways for TS-B, an
    irreplaceable Medium tree in Good condition.
    """
    for ref, point, condition, size, irreplaceable in TWO_TREES:
        x, y = point
        baseline = {**TREE_VALUES, "Baseline Condition": condition,
                    "Baseline Tree Size": size,
                    "Irreplaceable Habitat": irreplaceable}
        support.insert_feature(gpkg, TREE_BASELINE,
                               gpkg_write.point_blob(point),
                               {"Habitat Ref": ref,
                                "feature_uuid": SHARED_TREE_UUID,
                                **baseline})
        support.insert_feature(gpkg, TREE_PI, gpkg_write.point_blob(point), {
            "Habitat Ref": f"{ref}1", "Parent Ref": ref,
            "parent_uuid": SHARED_TREE_UUID,
            "parent_geom": f"POINT ({x:.3f} {y:.3f})",
            **baseline, "Irreplaceable Habitat": "No",
            "Retention Category": "Enhanced", "Category": "Existing",
            "Proposed Tree Size": "Small", "Proposed Tree Type": "Native",
            "Proposed Rural or Urban Tree": "Rural tree",
            "Proposed Condition": "Moderate",
            "Proposed Strategic Significance": "Low",
            "Spatial risk category": "N/A"})


class SharedTreeUuidWarningsTest(support.TempDirTestCase):
    """Each Enhanced tree is checked against its own parent, by shape."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.gpkg = support.copy_to(support.site_gpkg(site), cls.tmp,
                                   "trees.gpkg")
        add_two_trees_with_one_uuid(cls.gpkg)
        blank = support.copy_to(support.METRIC_XLSX, cls.tmp / "blank")
        cls.report = to_metric.convert(cls.gpkg, blank,
                                       cls.tmp / "trees.xlsx")

    def warning(self, text):
        found = [w for w in self.report.warnings
                 if w.startswith(f"{TREE_PI}:") and text in w]
        return found[0] if found else ""

    def test_only_the_tree_that_does_not_improve_is_named(self):
        found = self.warning("do not move to a better condition")
        self.assertIn("TS-B1", found)
        self.assertNotIn("TS-A1", found)

    def test_only_the_tree_whose_parent_is_irreplaceable_is_named(self):
        found = self.warning("Enhanced tree(s) are irreplaceable")
        self.assertIn("TS-B1", found)
        self.assertNotIn("TS-A1", found)

    def test_only_the_tree_that_changes_size_is_named(self):
        found = self.warning("proposed size class")
        self.assertIn("TS-B1", found)
        self.assertNotIn("TS-A1", found)


if __name__ == "__main__":
    unittest.main()
