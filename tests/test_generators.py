"""The two site generators and the drop-down check they end with.

The NSIP generator writes to a fixed folder beside itself. These tests run it
in a child process with that folder pointed at a temporary one, and build a
small section of the route only: the whole corridor is about 100 MB.
"""

import filecmp
import re
import shutil
import sys
import unittest
import zipfile

from tests import support

# support puts the converter modules and the NSIP generator on sys.path.
import gpkg_common

if str(support.SITE_GENERATOR.parent) not in sys.path:
    sys.path.insert(0, str(support.SITE_GENERATOR.parent))

import site_plan  # noqa: E402
import site_writers  # noqa: E402

# A 5% section builds in about a second, with every layer populated.
NSIP_FRACTION = "0.05"
NSIP_SECTION = "site-5pc"
# Below about 4% the route is shorter than the canal the generator draws
# beside it (see test_a_short_section_builds_or_says_why).
NSIP_SHORT_FRACTION = "0.02"
NSIP_LAYERS = ("Area Habitats Baseline", "Area Habitats Post-Intervention",
               "Hedgerows Baseline", "Watercourses Baseline",
               "Individual Trees Baseline", "Red Line Boundary")
ALL_VALUES_OFFERED = "every drop-down value is one the template offers"

SITE_HABITATS = 12
SITE_HEDGEROWS = 2
SITE_TREES = 5
SITE_AREA_HA = 3.0
SITE_ARGS = ("--habitats", str(SITE_HABITATS), "--hedgerows",
             str(SITE_HEDGEROWS), "--trees", str(SITE_TREES), "--area-ha",
             str(SITE_AREA_HA), "--landscape", "arable", "--scheme", "solar")
SQ_M_PER_HA = 10000
# generate_site.py promises the parcels tile the red line to 0.01 sq m.
TILING_TOLERANCE_SQ_M = 0.01
LEGACY_FOLDERS = ("legacy-ne-baseline", "legacy-ne-post-intervention")
LEGACY_GPKG = support.Path("Layers") / "Net Gain Habitat Mapping Layers.gpkg"
# The GeoPackages a generated site holds, relative to the site.
SITE_GPKGS = (
    support.Path(support.SERVICE_SITE_FOLDER) / support.SERVICE_GPKG_IN_SITE,
    *(support.Path(folder) / LEGACY_GPKG for folder in LEGACY_FOLDERS))
METRIC_NAME = "The_Statutory_Metric_Macro_Enabled_1.1.1.xlsm"
USAGE_ERROR = 2
BAD_VALUE = "Not a condition"


def run_nsip_generator(working_dir, fraction):
    """Run generate.py with its working copy moved into `working_dir`."""
    snippet = (
        "import sys\n"
        f"sys.path.insert(0, {str(support.NSIP_GENERATOR_DIR)!r})\n"
        "import generate\n"
        f"generate.WORKING_DIR = {str(working_dir)!r}\n"
        f"generate.main(['--fraction', {fraction!r}])\n")
    return support.run_python("-c", snippet)


def zip_contents(path):
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}




class NsipGeneratorTest(support.TempDirTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.result = run_nsip_generator(cls.tmp / "site", NSIP_FRACTION)
        cls.site = cls.tmp / NSIP_SECTION
        cls.gpkg = cls.site / support.SERVICE_GPKG_IN_SITE

    def test_builds_a_section_and_checks_every_value(self):
        self.assertEqual(0, self.result.returncode,
                         support.describe(self.result))
        self.assertIn(ALL_VALUES_OFFERED, self.result.stdout)

    def test_every_layer_is_populated(self):
        for table in NSIP_LAYERS:
            with self.subTest(table=table):
                self.assertTrue(support.read_rows(self.gpkg, table))

    def test_copies_the_template_project_and_lists(self):
        self.assertEqual(support.SERVICE_PROJECT.read_bytes(),
                         (self.site / support.SERVICE_PROJECT.name)
                         .read_bytes())
        comparison = filecmp.dircmp(
            support.SERVICE_TEMPLATE_DIR / support.CSV_REFERENCES,
            self.site / support.CSV_REFERENCES)
        self.assertEqual([], comparison.left_only + comparison.right_only
                         + comparison.diff_files)

    def test_same_section_gives_the_same_bytes(self):
        again = run_nsip_generator(self.tmp / "again" / "site", NSIP_FRACTION)
        self.assertEqual(0, again.returncode, support.describe(again))
        copy = self.tmp / "again" / NSIP_SECTION / support.SERVICE_GPKG_IN_SITE
        self.assertEqual(self.gpkg.read_bytes(), copy.read_bytes())

    def test_dropdown_check_passes_on_the_section(self):
        result = support.run_python(support.DROPDOWN_CHECK, self.site)
        self.assertEqual(0, result.returncode, support.describe(result))
        self.assertIn(ALL_VALUES_OFFERED, result.stdout)

    def test_dropdown_check_limits_advance_and_delay_to_the_years_list(self):
        # Blank, 0 to 30 and 30+ when the other column is not a year above
        # 0. Text such as N/A is not a year above 0, so it does not blank
        # the other column. A year above 0 in either one blanks the other.
        site = self.tmp / "timing-years"
        shutil.copytree(self.site, site)
        gpkg = site / support.SERVICE_GPKG_IN_SITE
        table = "Area Habitats Post-Intervention"
        advance = "Habitat created in advance/years"
        delay = "Delay in starting habitat creation/years"
        rows = support.read_rows(gpkg, table)
        self.assertGreaterEqual(len(rows), 4)
        text, both, kept, alongside = rows[:4]
        support.update(gpkg, table, {advance: "N/A", delay: "0"},
                       "fid", text["fid"])
        support.update(gpkg, table, {advance: "4", delay: "6"},
                       "fid", both["fid"])
        support.update(gpkg, table, {advance: "30+", delay: None},
                       "fid", kept["fid"])
        support.update(gpkg, table, {advance: "5", delay: "N/A"},
                       "fid", alongside["fid"])
        result = support.run_python(support.DROPDOWN_CHECK, site)
        self.assertEqual(1, result.returncode, support.describe(result))
        self.assertIn(f"{table} / {advance}", result.stdout)
        self.assertIn(f"{table} / {delay}", result.stdout)
        for value in ("N/A", "4", "6"):
            with self.subTest(value=value):
                self.assertIn(repr(value), result.stdout)
        for value in ("30+", "5", "0"):
            with self.subTest(value=value):
                self.assertNotIn(repr(value), result.stdout)

    def test_dropdown_check_names_a_value_no_list_offers(self):
        site = self.tmp / "bad-value"
        shutil.copytree(self.site, site)
        gpkg = site / support.SERVICE_GPKG_IN_SITE
        ref = support.read_rows(gpkg, "Area Habitats Baseline")[0]
        support.update(gpkg, "Area Habitats Baseline",
                       {"Baseline Condition": BAD_VALUE},
                       "Habitat Ref", ref["Habitat Ref"])
        result = support.run_python(support.DROPDOWN_CHECK, site)
        self.assertEqual(1, result.returncode, support.describe(result))
        self.assertIn("Area Habitats Baseline / Baseline Condition",
                      result.stdout)
        self.assertIn(repr(BAD_VALUE), result.stdout)

    def test_dropdown_check_names_a_non_vertical_habitat_on_a_vertical_layer(self):
        site = self.tmp / "vertical-grassland"
        shutil.copytree(self.site, site)
        gpkg = site / support.SERVICE_GPKG_IN_SITE
        wall = support.line([(455910.0, 285320.0), (455915.0, 285320.0)])
        support.insert_feature(gpkg, "Vertical Area Habitats Baseline", wall, {
            "Habitat Ref": "VA-B01",
            "Baseline Broad Habitat Type": "Grassland",
            "Baseline Habitat Type": "Modified grassland"})
        support.insert_feature(gpkg, "Vertical Area Habitats Post-Intervention",
                               wall, {
            "Habitat Ref": "VA-P01",
            "Baseline Broad Habitat Type": "Urban",
            "Retention Category": "Created",
            "Proposed Broad Habitat Type": "Grassland"})
        result = support.run_python(support.DROPDOWN_CHECK, site)
        self.assertEqual(1, result.returncode, support.describe(result))
        for field in ("Vertical Area Habitats Baseline / "
                      "Baseline Broad Habitat Type",
                      "Vertical Area Habitats Baseline / Baseline Habitat Type",
                      "Vertical Area Habitats Post-Intervention / "
                      "Proposed Broad Habitat Type"):
            with self.subTest(field=field):
                self.assertIn(field, result.stdout)

    def test_dropdown_check_refuses_an_enhanced_tree_the_list_hides(self):
        # The Retention Category list hides Enhanced for a tree already in
        # Good condition: the check reads the whole filter, AND NOT and all.
        site = self.tmp / "good-tree-enhanced"
        shutil.copytree(self.site, site)
        gpkg = site / support.SERVICE_GPKG_IN_SITE
        table = "Individual Trees Post-Intervention"
        tree = next(row for row in support.read_rows(gpkg, table)
                    if row["Category"] == "Existing")
        # The tree reads its baseline condition from its parent.
        support.update(gpkg, "Individual Trees Baseline",
                       {"Baseline Condition": "Good"},
                       "feature_uuid", tree["parent_uuid"])
        support.update(gpkg, table, {"Retention Category": "Enhanced",
                                     "Proposed Condition": None},
                       "fid", tree["fid"])
        result = support.run_python(support.DROPDOWN_CHECK, site)
        self.assertEqual(1, result.returncode, support.describe(result))
        self.assertIn(f"{table} / Retention Category", result.stdout)

    # BUG: --fraction accepts any value above 0, but below about 0.04 the
    # run dies with an IndexError traceback. corridor_linear.build_watercourses
    # (scale-test-nsip/generator/corridor_linear.py:224-229) always draws the
    # four canal stretches from station int(stations * 0.155) to 43 stations
    # beyond it, without clipping them to the route, so a short section asks
    # corridor_mesh.node (corridor_mesh.py:214) for stations that do not
    # exist. generate.py should build the section or refuse the fraction.
    @unittest.expectedFailure
    def test_a_short_section_builds_or_says_why(self):
        result = run_nsip_generator(self.tmp / "short" / "site",
                                    NSIP_SHORT_FRACTION)
        self.assertNotIn("Traceback", result.stderr)


class SiteGeneratorTest(support.TempDirTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.first = support.generate_site(cls.tmp / "first", *SITE_ARGS)
        cls.second = support.generate_site(cls.tmp / "second", *SITE_ARGS)
        cls.other_seed = support.generate_site(
            cls.tmp / "other-seed", *SITE_ARGS, "--seed", "7")
        cls.gpkg = support.site_gpkg(cls.first)

    def test_site_records_the_template_version(self):
        self.assertEqual(gpkg_common.TEMPLATE_VERSION,
                         support.template_version(self.gpkg)["version"])

    def test_same_inputs_give_the_same_geopackages(self):
        for relative in SITE_GPKGS:
            with self.subTest(file=str(relative)):
                self.assertEqual((self.first / relative).read_bytes(),
                                 (self.second / relative).read_bytes())

    def test_same_inputs_give_the_same_metric_contents(self):
        """The zip dates differ between runs; the parts inside do not."""
        self.assertEqual(zip_contents(self.first / METRIC_NAME),
                         zip_contents(self.second / METRIC_NAME))

    def test_another_seed_gives_another_site(self):
        relative = SITE_GPKGS[0]
        self.assertNotEqual((self.first / relative).read_bytes(),
                            (self.other_seed / relative).read_bytes())

    def test_site_has_what_was_asked_for(self):
        counts = {
            "Area Habitats Baseline": SITE_HABITATS,
            "Hedgerows Baseline": SITE_HEDGEROWS,
            "Individual Trees Baseline": SITE_TREES,
        }
        for table, expected in counts.items():
            with self.subTest(table=table):
                self.assertEqual(expected,
                                 len(support.read_rows(self.gpkg, table)))

    def test_parcels_tile_the_red_line(self):
        redline = support.read_rows(self.gpkg, "Red Line Boundary")
        parcels = support.read_rows(self.gpkg, "Area Habitats Baseline")
        redline_area = sum(gpkg_common.polygon_blob_area_sqm(row["geom"])
                           for row in redline)
        parcel_area = sum(gpkg_common.polygon_blob_area_sqm(row["geom"])
                          for row in parcels)
        self.assertAlmostEqual(SITE_AREA_HA * SQ_M_PER_HA, redline_area,
                               delta=TILING_TOLERANCE_SQ_M)
        self.assertAlmostEqual(redline_area, parcel_area,
                               delta=TILING_TOLERANCE_SQ_M)

    def test_area_column_is_hectares(self):
        for row in support.read_rows(self.gpkg, "Area Habitats Baseline"):
            measured = gpkg_common.polygon_blob_area_sqm(row["geom"])
            with self.subTest(ref=row["Habitat Ref"]):
                self.assertAlmostEqual(measured / SQ_M_PER_HA, row["Area"],
                                       delta=TILING_TOLERANCE_SQ_M
                                       / SQ_M_PER_HA)

    def test_every_baseline_significance_is_low(self):
        for row in support.read_rows(self.gpkg, "Area Habitats Baseline"):
            with self.subTest(ref=row["Habitat Ref"]):
                self.assertEqual("Low",
                                 row["Baseline Strategic Significance"])

    def test_writes_both_legacy_templates_and_the_metric(self):
        for folder in LEGACY_FOLDERS:
            with self.subTest(folder=folder):
                self.assertTrue((self.first / folder / LEGACY_GPKG).is_file())
        self.assertTrue(zipfile.is_zipfile(self.first / METRIC_NAME))

    def test_refuses_inputs_out_of_range(self):
        result = support.run_python(support.SITE_GENERATOR, "--out",
                                    self.tmp / "refused", "--habitats", "51")
        self.assertEqual(USAGE_ERROR, result.returncode)
        self.assertFalse((self.tmp / "refused").exists())

    # BUG: dropdown_check.check_site (scale-test-nsip/generator/
    # dropdown_check.py:330) opens the GeoPackage as f"file:{gpkg}?mode=ro".
    # SQLite reads everything after a `#` as a URI fragment, so a site folder
    # named "Site #3" opens a database that is not there and fails with
    # "no such table: Area Habitats Baseline". gpkg_common.read_only_uri
    # exists to avoid exactly this. The site generator runs the same check,
    # so it fails on such a folder too.
    @unittest.expectedFailure
    def test_builds_into_a_folder_whose_name_has_a_hash(self):
        result = support.run_python(
            support.SITE_GENERATOR, "--out", self.tmp / "Site #3",
            "--habitats", "3", "--no-legacy", "--no-metric")
        self.assertEqual(0, result.returncode, support.describe(result))


# Every layer of the template, with each retention category the layer can
# hold: seed 8 of this site shows them all.
FULL_SITE_ARGS = ("--habitats", "30", "--area-ha", "8", "--hedgerows", "5",
                  "--trees", "12", "--watercourses", "2", "--vertical", "4",
                  "--seed", "8", "--no-legacy", "--no-metric")
KINDS = ("Area Habitats", "Vertical Area Habitats", "Hedgerows",
         "Watercourses", "Individual Trees")


class _StraightMesh:
    """A mesh of 10 m squares, each edge a straight line."""

    def edge_line(self, kind, i, j):
        step = (1, 0) if kind == "A" else (0, 1)
        return [(10.0 * i, 10.0 * j),
                (10.0 * (i + step[0]), 10.0 * (j + step[1]))]


class _RecordingConnection:
    """Keeps the rows a writer inserts, by table, as dicts."""

    def __init__(self):
        self.rows = {}

    def execute(self, _sql):
        """Describes no table, so the writer keeps every column."""
        return iter(())

    def executemany(self, sql, rows):
        table = re.search(r'INSERT INTO "([^"]+)"', sql).group(1)
        columns = re.findall(r'"([^"]+)"', sql.split("(", 1)[1].split(")")[0])
        self.rows[table] = [dict(zip(columns, row)) for row in rows]


class SiteGeneratorAllLayersTest(support.TempDirTestCase):
    """--watercourses and --vertical add the two layers a site did not have."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.first = support.generate_site(cls.tmp / "first", *FULL_SITE_ARGS)
        cls.second = support.generate_site(cls.tmp / "second", *FULL_SITE_ARGS)
        cls.gpkg = support.site_gpkg(cls.first)

    def test_same_inputs_give_the_same_geopackage(self):
        self.assertEqual(self.gpkg.read_bytes(),
                         support.site_gpkg(self.second).read_bytes())

    def test_site_has_what_was_asked_for(self):
        for table, expected in (("Watercourses Baseline", 2),
                                ("Vertical Area Habitats Baseline", 4)):
            with self.subTest(table=table):
                self.assertEqual(expected,
                                 len(support.read_rows(self.gpkg, table)))

    def test_every_layer_shows_each_retention_category(self):
        for kind in KINDS:
            rows = support.read_rows(self.gpkg, f"{kind} Post-Intervention")
            found = {row["Retention Category"] for row in rows}
            with self.subTest(layer=kind):
                self.assertEqual({"Retained", "Enhanced", "Created"}, found)

    def test_linear_and_point_layers_lose_a_feature(self):
        for kind in KINDS[1:]:
            baseline = {row["feature_uuid"] for row in support.read_rows(
                self.gpkg, f"{kind} Baseline")}
            kept = {row["parent_uuid"] for row in support.read_rows(
                self.gpkg, f"{kind} Post-Intervention")}
            with self.subTest(layer=kind):
                self.assertTrue(baseline - kept)

    def test_a_split_watercourse_keeps_its_parent(self):
        """Each kept stretch is a run of its parent's points, measured, and
        names its parent; the stretch between them is gone."""
        parents = {row["Habitat Ref"]: row for row in support.read_rows(
            self.gpkg, "Watercourses Baseline")}
        children = {}
        for row in support.read_rows_as_read(
                self.gpkg, "Watercourses Post-Intervention"):
            if row["Parent Ref"] is not None:
                children.setdefault(row["Parent Ref"], []).append(row)
        split = {ref: rows for ref, rows in children.items() if len(rows) > 1}
        self.assertTrue(split)
        for ref, rows in split.items():
            parent = parents[ref]
            _, points = gpkg_common.blob_geometry(parent["geom"])
            runs = []
            for number, row in enumerate(rows, start=1):
                with self.subTest(ref=row["Habitat Ref"]):
                    self.assertEqual(f"{ref}-{number}", row["Habitat Ref"])
                    self.assertEqual(parent["feature_uuid"],
                                     row["parent_uuid"])
                    self.assertEqual(parent["Length"], row["Baseline Length"])
                    self.assertEqual(
                        [round(v, 3) for point in points for v in point],
                        [float(v) for v in re.findall(r"-?[\d.]+",
                                                      row["parent_geom"])])
                    self.assertAlmostEqual(
                        gpkg_common.line_blob_length_m(row["geom"]),
                        row["Length"], places=2)
                    _, stretch = gpkg_common.blob_geometry(row["geom"])
                    start = points.index(stretch[0])
                    self.assertEqual(points[start:start + len(stretch)],
                                     stretch)
                    runs.append((start, start + len(stretch) - 1))
            with self.subTest(parent=ref):
                self.assertTrue(all(end < next_start for (_, end), (next_start, _)
                                    in zip(runs, runs[1:])))
                self.assertLess(sum(row["Length"] for row in rows),
                                parent["Length"])

    def test_a_watercourse_through_core_keeps_the_exact_stretches(self):
        """A fixed path of five 10 m edges, the middle one in CORE: the two
        stretches either side are kept, point for point."""
        nodes = [(i, 1) for i in range(6)]
        zones = {(i, j): site_plan.OUTER for i in range(6) for j in (0, 1)}
        zones[(2, 0)] = zones[(2, 1)] = site_plan.CORE
        site = {"mesh": _StraightMesh(), "choose": site_plan.Chooser(1),
                "zones": zones, "scheme": "housing", "seed": 1,
                "watercourses": [nodes], "new_watercourse": None}
        conn = _RecordingConnection()
        site_writers.write_watercourses(conn, site)
        (parent,) = conn.rows["Watercourses Baseline"]
        children = conn.rows["Watercourses Post-Intervention"]
        expected = {"WC-01-1": ([(0.0, 10.0), (10.0, 10.0), (20.0, 10.0)], 20.0),
                    "WC-01-2": ([(30.0, 10.0), (40.0, 10.0), (50.0, 10.0)], 20.0)}
        self.assertEqual(50.0, parent["Length"])
        self.assertEqual(list(expected), [c["Habitat Ref"] for c in children])
        for child in children:
            points, length = expected[child["Habitat Ref"]]
            with self.subTest(ref=child["Habitat Ref"]):
                self.assertEqual(points, [tuple(point) for point in
                                          gpkg_common.blob_geometry(
                                              child["geom"])[1]])
                self.assertAlmostEqual(length, child["Length"])
                self.assertEqual("WC-01", child["Parent Ref"])
                self.assertEqual(parent["feature_uuid"], child["parent_uuid"])
                self.assertEqual(50.0, child["Baseline Length"])
                self.assertEqual(
                    "LINESTRING (0.000 10.000, 10.000 10.000, 20.000 10.000, "
                    "30.000 10.000, 40.000 10.000, 50.000 10.000)",
                    child["parent_geom"])

    def test_the_converters_take_every_generated_layer(self):
        """The new watercourse, the new walls and the split stretches go
        through new_to_old.py and to_metric.py."""
        args = [a for a in FULL_SITE_ARGS
                if a not in ("--no-legacy", "--no-metric")]
        site = support.generate_site(self.tmp / "converted", *args)
        for folder in LEGACY_FOLDERS:
            with self.subTest(folder=folder):
                self.assertTrue((site / folder / LEGACY_GPKG).is_file())
        self.assertTrue(zipfile.is_zipfile(site / METRIC_NAME))

    def test_says_when_there_is_no_room(self):
        result = support.run_python(
            support.SITE_GENERATOR, "--out", self.tmp / "no-room",
            "--habitats", "2", "--watercourses", "5",
            "--no-legacy", "--no-metric")
        self.assertEqual(1, result.returncode, support.describe(result))
        self.assertRegex(result.stdout + result.stderr,
                         r"room for \d+ of 5 watercourses")

    def test_without_them_a_site_has_neither(self):
        site = support.generate_site(self.tmp / "without", *SITE_ARGS,
                                     "--no-legacy", "--no-metric")
        gpkg = support.site_gpkg(site)
        for table in ("Watercourses Baseline",
                      "Vertical Area Habitats Baseline"):
            with self.subTest(table=table):
                self.assertEqual([], support.read_rows(gpkg, table))


if __name__ == "__main__":
    unittest.main()
