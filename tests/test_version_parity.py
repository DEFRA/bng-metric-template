"""A version 1.0 file and its version 1.1 twin give the same results.

Version 1.1 of the template holds no baseline values on a post-intervention
row: each row reads them from its parent. The Plugin tools read both
versions, and a site gives the same Statutory Metric workbook and the same
legacy files whichever version it is in (BMD-1255).
"""
import zipfile

from tests import support

import new_to_old
import old_to_new
import to_metric

SITE_ARGS = ("--habitats", "10", "--area-ha", "4", "--hedgerows", "3",
             "--watercourses", "2", "--vertical", "2", "--trees", "6",
             "--seed", "11",
             "--no-legacy", "--no-metric")
WORKSHEETS = "xl/worksheets/"
REF = "Habitat Ref"
PARENT_REF = "Parent Ref"
# The legacy template has no vertical area habitats, so Convert to legacy
# leaves them out (with a warning) and the round trip cannot bring them back.
NOT_IN_LEGACY = "Vertical Area Habitats Post-Intervention"


def round_trip_tables(gpkg):
    return [table for table in support.feature_tables(gpkg)
            if table.endswith(support.POST_INTERVENTION)
            and table != NOT_IN_LEGACY]


def worksheets(workbook):
    """Each worksheet of a workbook, by its part name."""
    with zipfile.ZipFile(workbook) as archive:
        return {name: archive.read(name) for name in archive.namelist()
                if name.startswith(WORKSHEETS)}


def legacy_rows(folder):
    """Each table of each legacy GeoPackage in a folder, row by row."""
    return {(path.name, table): support.read_rows(path, table)
            for path in sorted(folder.glob("*.gpkg"))
            for table in support.feature_tables(path)}


class VersionParityTest(support.TempDirTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.v11 = support.copy_to(support.site_gpkg(site), cls.tmp,
                                  "version-1.1.gpkg")
        support.enhance_a_tree(cls.v11)
        cls.v10 = support.as_version_1_0(
            support.copy_to(cls.v11, cls.tmp, "version-1.0.gpkg"))

    def test_the_twins_record_their_versions(self):
        self.assertEqual("1.1", support.template_version(self.v11)["version"])
        self.assertEqual("1.0", support.template_version(self.v10)["version"])

    def test_only_version_1_0_repeats_the_baseline_values(self):
        for table in support.feature_tables(self.v11):
            if not table.endswith(support.POST_INTERVENTION):
                continue
            with self.subTest(table=table):
                self.assertFalse([name for name in
                                  support.columns(self.v11, table)
                                  if name.startswith("Baseline ")])
                self.assertIn("Baseline Condition",
                              support.columns(self.v10, table))

    def test_export_writes_the_same_workbook(self):
        out = {}
        for name, gpkg in (("1.0", self.v10), ("1.1", self.v11)):
            blank = support.copy_to(support.METRIC_XLSX, self.tmp / name)
            report = to_metric.convert(gpkg, blank,
                                       self.tmp / name / "export.xlsx")
            out[name] = (worksheets(report.paths[0]), report.warnings)
        self.assertEqual(out["1.0"][1], out["1.1"][1])
        self.assertEqual(sorted(out["1.0"][0]), sorted(out["1.1"][0]))
        for part, xml in out["1.0"][0].items():
            with self.subTest(sheet=part):
                self.assertEqual(xml, out["1.1"][0][part])

    def test_convert_to_legacy_writes_the_same_files(self):
        for name, gpkg in (("1.0", self.v10), ("1.1", self.v11)):
            new_to_old.convert(gpkg, self.tmp / f"legacy-{name}",
                               carry_lineage=True, dry_run=False)
        self.assertEqual(legacy_rows(self.tmp / "legacy-1.0"),
                         legacy_rows(self.tmp / "legacy-1.1"))


class LegacyRoundTripTest(support.TempDirTestCase):
    """Convert to legacy, then Convert from legacy, keeps each parent."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.source = support.copy_to(support.site_gpkg(site), cls.tmp,
                                     "source.gpkg")
        legacy = cls.tmp / "legacy"
        new_to_old.convert(cls.source, legacy, carry_lineage=True,
                           dry_run=False)
        cls.target = support.copy_to(support.SERVICE_GPKG, cls.tmp / "back",
                                     "target.gpkg")
        cls.report = old_to_new.convert(
            str(legacy / f"{new_to_old.LEGACY_LAYERS_STEM} - Baseline.gpkg"),
            str(legacy / f"{new_to_old.LEGACY_LAYERS_STEM}"
                         " - Post-intervention.gpkg"),
            None, str(cls.target), False, dry_run=False)

    def test_the_result_is_version_1_1(self):
        self.assertEqual("1.1",
                         support.template_version(self.target)["version"])

    def test_each_feature_keeps_its_parent(self):
        for table in round_trip_tables(self.source):
            baseline = table[:-len(support.POST_INTERVENTION)] + " Baseline"
            before = {row[REF]: row[PARENT_REF]
                      for row in support.read_rows(self.source, table)}
            if not before:
                continue
            parents = {row["feature_uuid"]: row[REF]
                       for row in support.read_rows(self.target, baseline)}
            after = support.read_rows(self.target, table)
            with self.subTest(table=table):
                self.assertEqual(before, {row[REF]: row[PARENT_REF]
                                          for row in after})
                for row in after:
                    if row[PARENT_REF]:
                        self.assertEqual(row[PARENT_REF],
                                         parents.get(row["parent_uuid"]))

    def test_the_parents_baseline_values_come_back(self):
        for table in round_trip_tables(self.source):
            before = support.by_ref(
                support.read_rows_as_read(self.source, table), REF)
            after = support.by_ref(
                support.read_rows_as_read(self.target, table), REF)
            for ref, row in before.items():
                with self.subTest(table=table, ref=ref):
                    self.assertEqual(row.get("Baseline Condition"),
                                     after[ref].get("Baseline Condition"))
