"""Convert from legacy: a Natural England pair into the BNG Service template.

The legacy pair is made by converting a generated site with new_to_old, so
the round trip can be checked against the site it came from. A copy of the
pair then gets the values the template cannot hold (Medium significance,
High on a Retained row, an off-site spatial risk, a blank distinctiveness,
a text advance value), to check what the converter does with each.
"""

import csv
import unittest

from tests import support

# support puts the converter modules on sys.path.
import gpkg_common
import new_to_old
import old_to_new
import reference_lists as rl

SITE_ARGS = ("--habitats", "10", "--area-ha", "4", "--hedgerows", "2",
             "--trees", "6", "--seed", "5", "--no-legacy", "--no-metric")
BASELINE_FILE = f"{new_to_old.LEGACY_LAYERS_STEM} - Baseline.gpkg"
PI_FILE = f"{new_to_old.LEGACY_LAYERS_STEM} - Post-intervention.gpkg"
SQ_M_PER_HA = 10000
# Legacy stores whole square metres and whole metres.
AREA_TOLERANCE_HA = 0.5 / SQ_M_PER_HA
LENGTH_TOLERANCE_M = 0.5

REF = "Habitat Ref"
PARENT_REF = "Parent Ref"
PARCEL_REF = old_to_new.PARCEL_REF
RETENTION = "Retention Category"
SPATIAL_RISK = "Spatial risk category"
ADVANCE = "Habitat created in advance/years"
DELAY = "Delay in starting habitat creation/years"
MUTATED_COPY = "mutated"
VERSION_FIELD = "version"
BASELINE_SIGNIFICANCE = rl.BASELINE_SIGNIFICANCE
PROPOSED_SIGNIFICANCE = rl.PROPOSED_SIGNIFICANCE
OFF_SITE_RISK = "Compensation inside LPA boundary or NCA of impact site"
BLANKET_BOG = ("Wetland", "Blanket bog")

AREA_BASELINE = old_to_new.AREA_HABITATS_BASELINE
AREA_PI = "Area Habitats Post-Intervention"
BASELINE_TABLES = (old_to_new.AREA_HABITATS_BASELINE, "Hedgerows Baseline",
                   "Watercourses Baseline", old_to_new.INDIVIDUAL_TREES_BASELINE)
PI_TABLES = ("Area Habitats Post-Intervention", old_to_new.HEDGEROWS_POST_INTERVENTION,
             "Watercourses Post-Intervention",
             old_to_new.INDIVIDUAL_TREES_POST_INTERVENTION)
LAYER_KEYS = {
    "Area Habitats": old_to_new.AREAS,
    old_to_new.HEDGEROWS: old_to_new.HEDGEROWS_KEY,
    "Watercourses": old_to_new.WATERCOURSES_KEY,
    "Individual Trees": old_to_new.TREES_KEY,
}
CONDITION_COLUMNS = ("Baseline Condition", old_to_new.PROPOSED_CONDITION)
ROUND_TRIP_TABLES = BASELINE_TABLES + PI_TABLES
ROUND_TRIP_FIELDS = {
    AREA_BASELINE: (old_to_new.BASELINE_HABITAT_TYPE, "Baseline Condition",
                    old_to_new.BASELINE_DISTINCTIVENESS, BASELINE_SIGNIFICANCE),
    AREA_PI: (PARENT_REF, RETENTION, "Proposed Habitat Type",
              old_to_new.PROPOSED_CONDITION, PROPOSED_SIGNIFICANCE, SPATIAL_RISK),
    old_to_new.HEDGEROWS_POST_INTERVENTION: (PARENT_REF, RETENTION,
                                    "Proposed Hedge Type",
                                    PROPOSED_SIGNIFICANCE),
    old_to_new.INDIVIDUAL_TREES_POST_INTERVENTION: (PARENT_REF, RETENTION, "Category",
                                           old_to_new.PROPOSED_CONDITION,
                                           PROPOSED_SIGNIFICANCE),
}


def layer_key(table):
    """The converter's key for a template table: "areas", "trees"..."""
    return next(key for prefix, key in LAYER_KEYS.items()
                if table.startswith(prefix))


def first(rows, predicate):
    return next(row for row in rows if predicate(row))


def legacy_pair(service_gpkg, folder):
    new_to_old.convert(service_gpkg, folder, carry_lineage=True,
                       dry_run=False)
    return folder / BASELINE_FILE, folder / PI_FILE


def template_copy(folder, name="target.gpkg"):
    return support.copy_to(support.SERVICE_GPKG, folder, name)


def fill(baseline, pi, into, force=False):
    return old_to_new.convert(str(baseline), str(pi), None, str(into), force,
                              dry_run=False)


class Mutations:
    """The legacy rows changed for the test, by their reference."""

    def __init__(self, baseline, pi):
        habitats = support.read_rows(baseline, old_to_new.HABITATS)
        pi_habitats = support.read_rows(pi, old_to_new.HABITATS)
        self.high_baseline = habitats[0][PARCEL_REF]
        self.blank_distinctiveness = habitats[1][PARCEL_REF]
        self.bog = habitats[2][PARCEL_REF]
        self.medium = first(pi_habitats,
                            lambda r: r[RETENTION] == "Created")[PARCEL_REF]
        self.retained_high = first(
            pi_habitats, lambda r: r[RETENTION] == old_to_new.RETAINED)[PARCEL_REF]
        self.off_site = first(
            pi_habitats, lambda r: r[PARCEL_REF] != self.medium)[PARCEL_REF]
        hedges = support.read_rows(pi, old_to_new.HEDGEROWS)
        self.text_timing = hedges[0][PARCEL_REF]
        self.many_trees = support.read_rows(baseline, "Urban Trees")[0][
            old_to_new.TREE_REF]
        self.apply(baseline, pi)

    def apply(self, baseline, pi):
        support.update(baseline, old_to_new.HABITATS,
                       {BASELINE_SIGNIFICANCE: rl.NE_SIGNIFICANCE_HIGH},
                       PARCEL_REF, self.high_baseline)
        support.update(baseline, old_to_new.HABITATS,
                       {old_to_new.BASELINE_DISTINCTIVENESS: None},
                       PARCEL_REF, self.blank_distinctiveness)
        support.update(baseline, old_to_new.HABITATS,
                       {"Baseline Broad Habitat Type": BLANKET_BOG[0],
                        old_to_new.BASELINE_HABITAT_TYPE: BLANKET_BOG[1]},
                       PARCEL_REF, self.bog)
        support.update(pi, old_to_new.HABITATS,
                       {PROPOSED_SIGNIFICANCE: rl.NE_SIGNIFICANCE_MEDIUM},
                       PARCEL_REF, self.medium)
        support.update(pi, old_to_new.HABITATS,
                       {PROPOSED_SIGNIFICANCE: rl.NE_SIGNIFICANCE_HIGH},
                       PARCEL_REF, self.retained_high)
        support.update(pi, old_to_new.HABITATS, {SPATIAL_RISK: OFF_SITE_RISK},
                       PARCEL_REF, self.off_site)
        support.update(pi, old_to_new.HEDGEROWS, {
            ADVANCE: "Habitat already in target condition",
            DELAY: "5",
        }, PARCEL_REF, self.text_timing)
        support.update(baseline, "Urban Trees", {"Count": 3},
                       old_to_new.TREE_REF, self.many_trees)


class OldToNewTest(support.TempDirTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.source = support.site_gpkg(site)
        cls.baseline, cls.pi = legacy_pair(cls.source, cls.tmp / "legacy")
        cls.base_copy = support.copy_to(cls.baseline, cls.tmp / MUTATED_COPY)
        cls.pi_copy = support.copy_to(cls.pi, cls.tmp / MUTATED_COPY)
        cls.changed = Mutations(cls.base_copy, cls.pi_copy)
        cls.target = template_copy(cls.tmp / MUTATED_COPY)
        cls.report = fill(cls.base_copy, cls.pi_copy, cls.target)

    def rows(self, table):
        """The rows as a reader sees them: a post-intervention row with its
        parent's baseline values."""
        return support.read_rows_as_read(self.target, table)

    def row(self, table, ref):
        return first(self.rows(table), lambda r: r[REF] == ref)

    def warnings_mentioning(self, *texts):
        return [w for w in self.report.warnings
                if all(text in w for text in texts)]

    def test_a_point_of_several_trees_becomes_one_tree_with_a_warning(self):
        rows = [row for row in self.rows(old_to_new.INDIVIDUAL_TREES_BASELINE)
                if row[REF] == self.changed.many_trees]
        self.assertEqual(1, len(rows))
        self.assertNotIn("Count", rows[0])
        self.assertEqual(1, len(self.warnings_mentioning(
            self.changed.many_trees, "Count above 1")))

    def test_every_baseline_row_is_low(self):
        for table in BASELINE_TABLES:
            for row in self.rows(table):
                with self.subTest(table=table, ref=row[REF]):
                    self.assertEqual(rl.SIGNIFICANCE_LOW,
                                     row[BASELINE_SIGNIFICANCE])
        self.assertTrue(self.warnings_mentioning(self.changed.high_baseline,
                                                 "Baseline Strategic"))

    def test_medium_significance_is_left_blank_with_a_warning(self):
        row = self.row(AREA_PI, self.changed.medium)
        self.assertIsNone(row[PROPOSED_SIGNIFICANCE])
        self.assertTrue(self.warnings_mentioning(rl.NE_SIGNIFICANCE_MEDIUM,
                                                 self.changed.medium))

    def test_retained_rows_are_low(self):
        for table in PI_TABLES:
            for row in self.rows(table):
                if row[RETENTION] != old_to_new.RETAINED:
                    continue
                with self.subTest(table=table, ref=row[REF]):
                    self.assertEqual(rl.SIGNIFICANCE_LOW,
                                     row[PROPOSED_SIGNIFICANCE])
        self.assertTrue(self.warnings_mentioning(
            old_to_new.RETAINED, self.changed.retained_high))

    def test_proposed_significance_is_low_high_or_blank(self):
        for table in PI_TABLES:
            for row in self.rows(table):
                with self.subTest(table=table, ref=row[REF]):
                    self.assertIn(row[PROPOSED_SIGNIFICANCE],
                                  (rl.SIGNIFICANCE_LOW, rl.SIGNIFICANCE_HIGH,
                                   None))

    def test_baseline_significance_on_pi_rows_follows_the_baseline_part(self):
        found = set()
        for table in PI_TABLES:
            key = layer_key(table)
            for row in self.rows(table):
                expected = (rl.SIGNIFICANCE_LOW
                            if rl.has_baseline_part(key, row) else None)
                found.add(row.get(BASELINE_SIGNIFICANCE))
                with self.subTest(table=table, ref=row[REF]):
                    self.assertEqual(expected, row.get(BASELINE_SIGNIFICANCE))
        # The site plants trees and a hedge, which have no baseline part.
        self.assertEqual({rl.SIGNIFICANCE_LOW, None}, found)

    def test_spatial_risk_is_not_applicable(self):
        for table in PI_TABLES:
            for row in self.rows(table):
                with self.subTest(table=table, ref=row[REF]):
                    self.assertEqual(rl.NOT_APPLICABLE, row[SPATIAL_RISK])
        self.assertTrue(self.warnings_mentioning(SPATIAL_RISK,
                                                 self.changed.off_site))

    def test_a_text_advance_or_delay_is_left_blank(self):
        row = self.row(old_to_new.HEDGEROWS_POST_INTERVENTION,
                       self.changed.text_timing)
        self.assertIsNone(row[ADVANCE])
        self.assertEqual("5", row[DELAY])
        self.assertTrue(self.warnings_mentioning(
            self.changed.text_timing, "left blank"))
        self.assertFalse(self.warnings_mentioning(
            self.changed.text_timing, "both"))

    def test_blank_distinctiveness_is_filled_from_the_list(self):
        row = self.row(AREA_BASELINE, self.changed.blank_distinctiveness)
        lookup, _type = rl.DISTINCTIVENESS_LISTS[old_to_new.AREAS][
            old_to_new.BASELINE_DISTINCTIVENESS]
        self.assertEqual(lookup.only(row[old_to_new.BASELINE_HABITAT_TYPE]),
                         row[old_to_new.BASELINE_DISTINCTIVENESS])
        self.assertIsNotNone(row[old_to_new.BASELINE_DISTINCTIVENESS])

    def test_only_yes_habitat_is_irreplaceable(self):
        bog = self.row(AREA_BASELINE, self.changed.bog)
        self.assertEqual("Yes", bog[old_to_new.IRREPLACEABLE_COLUMN])

    def test_irreplaceable_is_filled_only_where_one_answer_is_allowed(self):
        for row in self.rows(AREA_BASELINE):
            answer = rl.IRREPLACEABLE_LIST.only(row[old_to_new.BASELINE_HABITAT_TYPE])
            with self.subTest(ref=row[REF]):
                self.assertEqual(answer, row[old_to_new.IRREPLACEABLE_COLUMN])

    def test_a_planted_tree_is_not_irreplaceable_and_an_existing_one_is_left(self):
        rows = self.rows(old_to_new.INDIVIDUAL_TREES_POST_INTERVENTION)
        self.assertTrue(rows)
        for row in rows:
            # A Newly Planted tree has no parent, so no baseline value: the
            # service reads it as not irreplaceable. An existing one has its
            # parent's, left blank as the legacy file had none.
            with self.subTest(ref=row[REF]):
                if row["Category"] == "Newly Planted":
                    self.assertIsNone(row[PARENT_REF])
                self.assertIsNone(row.get(old_to_new.IRREPLACEABLE_COLUMN))
        for row in self.rows(old_to_new.INDIVIDUAL_TREES_BASELINE):
            with self.subTest(ref=row[REF]):
                self.assertIsNone(row[old_to_new.IRREPLACEABLE_COLUMN])
        self.assertEqual(1, len(self.warnings_mentioning(
            "Irreplaceable Habitat is blank", "individual tree")))

    def test_list_numbers_are_taken_off(self):
        for table in BASELINE_TABLES + PI_TABLES:
            for row in self.rows(table):
                for column in CONDITION_COLUMNS + (RETENTION,):
                    value = row.get(column)
                    if not value:
                        continue
                    with self.subTest(table=table, ref=row[REF],
                                      column=column):
                        self.assertNotRegex(value,
                                            gpkg_common.NUMBERED_LABEL)

    def test_linked_rows_record_their_parent(self):
        uuids = {row[REF]: row["feature_uuid"]
                 for row in self.rows(AREA_BASELINE)}
        linked = [row for row in self.rows(AREA_PI) if row[PARENT_REF]]
        self.assertTrue(linked)
        for row in linked:
            with self.subTest(ref=row[REF]):
                self.assertEqual(uuids[row[PARENT_REF]], row["parent_uuid"])
                self.assertTrue(row["parent_geom"].startswith("POLYGON"))

    def test_refuses_a_template_that_already_holds_features(self):
        with self.assertRaisesRegex(ValueError, "already has"):
            fill(self.base_copy, self.pi_copy, self.target)

    def test_force_adds_to_a_used_template(self):
        target = support.copy_to(self.target, self.tmp / "forced")
        before = len(support.read_rows(target, AREA_BASELINE))
        fill(self.base_copy, self.pi_copy, target, force=True)
        self.assertEqual(2 * before,
                         len(support.read_rows(target, AREA_BASELINE)))

    def test_refuses_a_template_with_the_old_table_names(self):
        old = support.make_old_named_gpkg(self.tmp / "old-template.gpkg")
        with self.assertRaisesRegex(ValueError, old_to_new.AREA_HABITATS_BASELINE):
            fill(self.base_copy, self.pi_copy, old)

    def test_dry_run_writes_nothing(self):
        target = template_copy(self.tmp / "dry-run")
        before = target.read_bytes()
        old_to_new.convert(str(self.baseline), str(self.pi), None,
                           str(target), False, dry_run=True)
        self.assertEqual(before, target.read_bytes())

    def test_writes_a_new_file_without_into(self):
        out = self.tmp / "new-file"
        old_to_new.convert(str(self.baseline), str(self.pi), str(out), None,
                           False, dry_run=False)
        written = out / f"{self.baseline.stem} - Staged.gpkg"
        self.assertEqual(set(old_to_new.STAGED_LAYERS),
                         support.feature_tables(written))
        self.assertEqual(
            {"format": gpkg_common.FORMAT_NAME,
             VERSION_FIELD: gpkg_common.TEMPLATE_VERSION},
            support.template_version(written))

    def test_a_template_copy_keeps_its_version_and_is_not_warned_about(self):
        self.assertEqual(gpkg_common.TEMPLATE_VERSION,
                         support.template_version(self.target)[VERSION_FIELD])
        self.assertEqual([], self.warnings_mentioning(VERSION_FIELD))

    def test_an_intertidal_hard_structure_on_area_habitats_is_warned_about(self):
        folder = self.tmp / "intertidal"
        baseline = support.copy_to(self.baseline, folder)
        pi = support.copy_to(self.pi, folder)
        carried = {row[PARCEL_REF] for row in support.read_rows(pi, old_to_new.HABITATS)}
        ref = first(support.read_rows(baseline, old_to_new.HABITATS),
                    lambda r: r[PARCEL_REF] in carried)[PARCEL_REF]
        structure = {"Baseline Broad Habitat Type": "Intertidal hard structures",
                     old_to_new.BASELINE_HABITAT_TYPE: "Artificial hard structures"}
        support.update(baseline, old_to_new.HABITATS, structure, PARCEL_REF, ref)
        support.update(pi, old_to_new.HABITATS, structure, PARCEL_REF, ref)
        report = fill(baseline, pi, template_copy(folder))
        warnings = [w for w in report.warnings
                    if "Vertical Area Habitats layers" in w]
        self.assertEqual(1, len(warnings))
        self.assertIn(ref, warnings[0])
        # The ref is on both stages, and is named once.
        self.assertTrue(warnings[0].startswith("1 area habitat row(s)"),
                        warnings[0])

    def test_a_value_over_its_limit_is_carried_whole_and_named(self):
        """A legacy file can hold more than its declared width: SQLite does
        not enforce it. The value is written whole, and named."""
        folder = self.tmp / "over-limit"
        baseline = support.copy_to(self.baseline, folder)
        pi = support.copy_to(self.pi, folder)
        hedge = support.read_rows(pi, old_to_new.HEDGEROWS)[0][PARCEL_REF]
        long_ref = "H" * 120
        long_comment = "é" * 1200    # characters, not bytes, are counted
        support.update(baseline, old_to_new.HEDGEROWS, {PARCEL_REF: long_ref},
                       PARCEL_REF, hedge)
        support.update(pi, old_to_new.HEDGEROWS,
                       {PARCEL_REF: long_ref, "Comments": long_comment},
                       PARCEL_REF, hedge)
        site_name = "S" * 1100
        support.update(pi, old_to_new.LEGACY_REDLINE, {"Site Name": site_name},
                       "fid", 1)
        target = template_copy(folder)
        report = fill(baseline, pi, target)

        (red_line,) = support.read_rows(target, old_to_new.LEGACY_REDLINE)
        self.assertEqual(site_name, red_line["Site Name"])
        self.assertEqual(1, len(self.warnings_in(
            report, f"{old_to_new.LEGACY_REDLINE}, row 1: Site Name is 1100 "
            "characters long, over the template's limit of 999")))
        (row,) = [r for r in support.read_rows(
            target, old_to_new.HEDGEROWS_POST_INTERVENTION)
            if r[REF] == long_ref]
        self.assertEqual((long_ref, long_ref, long_comment),
                         (row[REF], row[PARENT_REF], row[old_to_new.COMMENT]))
        self.assertEqual(1, len([r for r in support.read_rows(
            target, "Hedgerows Baseline") if r[REF] == long_ref]))

        cut_ref = repr("H" * 99 + gpkg_common.CUT_MARK)
        for table, column, limit, length in (
                ("Hedgerows Baseline", REF, 99, 120),
                (old_to_new.HEDGEROWS_POST_INTERVENTION, REF, 99, 120),
                (old_to_new.HEDGEROWS_POST_INTERVENTION, PARENT_REF, 99, 120),
                (old_to_new.HEDGEROWS_POST_INTERVENTION, old_to_new.COMMENT,
                 999, 1200)):
            with self.subTest(table=table, column=column):
                found = [w for w in report.warnings if w.startswith(
                    f"{table}, {REF} {cut_ref}: {column} is {length} "
                    f"characters long, over the template's limit of {limit}")]
                self.assertEqual(1, len(found), report.warnings)
                self.assertNotIn("H" * 100, found[0])
        (comment,) = self.warnings_in(report, "Comment is 1200")
        self.assertIn(repr("é" * 99 + gpkg_common.CUT_MARK), comment)
        self.assertEqual([], self.warnings_mentioning("over the template's"))

    def test_spaces_at_the_ends_of_a_value_do_not_count(self):
        """The BNG service removes the spaces at the start and end of a value
        before it counts the characters. A value over its limit only because
        of those spaces is written as it is, and is not named."""
        folder = self.tmp / "spaces-at-the-ends"
        baseline = support.copy_to(self.baseline, folder)
        pi = support.copy_to(self.pi, folder)
        site_name = "  " + "S" * 999 + "   "
        support.update(pi, old_to_new.LEGACY_REDLINE, {"Site Name": site_name},
                       "fid", 1)
        target = template_copy(folder)
        report = fill(baseline, pi, target)

        (red_line,) = support.read_rows(target, old_to_new.LEGACY_REDLINE)
        self.assertEqual(site_name, red_line["Site Name"])
        self.assertEqual([], self.warnings_in(report, "over the template's"))

    @staticmethod
    def warnings_in(report, text):
        return [w for w in report.warnings if text in w]

    def test_a_target_without_a_version_is_warned_about_and_left_alone(self):
        target = template_copy(self.tmp / "no-version")
        conn = support.open_for_writing(target)
        try:
            conn.execute("DELETE FROM gpkg_metadata")
            conn.execute("DELETE FROM gpkg_metadata_reference")
            conn.commit()
        finally:
            conn.close()
        report = fill(self.base_copy, self.pi_copy, target)
        self.assertEqual(1, len([w for w in report.warnings
                                 if "does not record its version" in w]))
        self.assertIsNone(support.template_version(target))


class RoundTripTest(support.TempDirTestCase):
    """BNG Service -> legacy -> BNG Service keeps what legacy can carry."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.source = support.copy_to(support.site_gpkg(site), cls.tmp,
                                     "source.gpkg")
        support.comment_every_row(cls.source)
        cls.enhanced_tree = support.enhance_a_tree(cls.source)
        baseline, pi = legacy_pair(cls.source, cls.tmp / "legacy")
        cls.target = template_copy(cls.tmp / "back")
        fill(baseline, pi, cls.target)

    def test_comments_survive_without_the_lineage_breadcrumbs(self):
        for table in ROUND_TRIP_TABLES:
            before, after = self.both(table)
            for ref, row in before.items():
                with self.subTest(table=table, ref=ref):
                    self.assertEqual(row[old_to_new.COMMENT], after[ref][old_to_new.COMMENT])

    def test_an_older_template_without_comments_is_warned_about(self):
        """A template from before post-intervention layers had a Comment."""
        older = template_copy(self.tmp / "older")
        conn = support.open_for_writing(older)
        try:
            for table in PI_TABLES + ("Vertical Area Habitats "
                                      "Post-Intervention",):
                conn.execute(f'ALTER TABLE "{table}" DROP COLUMN "Comment"')
            conn.commit()
        finally:
            conn.close()
        baseline, pi = legacy_pair(self.source, self.tmp / "legacy-older")
        report = fill(baseline, pi, older)
        dropped = [w for w in report.warnings
                   if "comment(s) were not written" in w]
        self.assertEqual(1, len(dropped))
        for table in PI_TABLES:
            if not support.read_rows(self.source, table):
                continue
            with self.subTest(table=table):
                self.assertIn(table, dropped[0])

    def test_an_enhanced_tree_survives(self):
        before, after = self.both(old_to_new.INDIVIDUAL_TREES_POST_INTERVENTION)
        self.assertEqual("Enhanced", after[self.enhanced_tree][RETENTION])
        self.assertEqual(before[self.enhanced_tree][old_to_new.PROPOSED_CONDITION],
                         after[self.enhanced_tree][old_to_new.PROPOSED_CONDITION])

    def both(self, table):
        return (support.by_ref(support.read_rows(self.source, table), REF),
                support.by_ref(support.read_rows(self.target, table), REF))

    def test_every_table_keeps_its_references(self):
        for table in ROUND_TRIP_TABLES:
            before, after = self.both(table)
            with self.subTest(table=table):
                self.assertEqual(set(before), set(after))

    def test_key_fields_survive(self):
        for table, fields in ROUND_TRIP_FIELDS.items():
            before, after = self.both(table)
            for ref, row in before.items():
                for field in fields:
                    with self.subTest(table=table, ref=ref, field=field):
                        self.assertEqual(row[field], after[ref][field])

    def test_areas_survive_to_the_square_metre(self):
        for table in (AREA_BASELINE, AREA_PI):
            before, after = self.both(table)
            for ref, row in before.items():
                with self.subTest(table=table, ref=ref):
                    self.assertAlmostEqual(row["Area"], after[ref]["Area"],
                                           delta=AREA_TOLERANCE_HA)

    def test_hedgerow_lengths_survive_to_the_metre(self):
        before, after = self.both(old_to_new.HEDGEROWS_POST_INTERVENTION)
        for ref, row in before.items():
            with self.subTest(ref=ref):
                self.assertAlmostEqual(row["Length"], after[ref]["Length"],
                                       delta=LENGTH_TOLERANCE_M)


class TimingTextTest(unittest.TestCase):
    """A legacy text advance or delay is blank, and is not a year above 0."""

    def test_text_is_blanked_before_both_above_zero_is_judged(self):
        post = {key: [] for key in old_to_new.LEGACY_REFS}
        post[old_to_new.HEDGEROWS_KEY] = [{
            old_to_new.PARCEL_REF: "H-1",
            ADVANCE: "Habitat already in target condition",
            DELAY: "0",
        }]
        post[old_to_new.WATERCOURSES_KEY] = [
            {old_to_new.PARCEL_REF: "W-1", ADVANCE: "N/A", DELAY: "12"},
            {old_to_new.PARCEL_REF: "W-2", ADVANCE: "N/A", DELAY: "N/A"},
            {old_to_new.PARCEL_REF: "W-3", ADVANCE: "4", DELAY: "6"},
            {old_to_new.PARCEL_REF: "W-4", ADVANCE: "30+", DELAY: None},
        ]
        post[old_to_new.TREES_KEY] = [{
            old_to_new.TREE_REF: "T-1",
            "Habitat Created/Enhanced in advance/years": "N/A",
            "Delay in starting habitat creation/enhancement in years": "1",
        }]
        report = old_to_new.Report()
        old_to_new._post_timing(post, report)

        self.assertIsNone(post[old_to_new.HEDGEROWS_KEY][0][ADVANCE])
        self.assertEqual("0", post[old_to_new.HEDGEROWS_KEY][0][DELAY])
        self.assertIsNone(post[old_to_new.WATERCOURSES_KEY][0][ADVANCE])
        self.assertEqual("12", post[old_to_new.WATERCOURSES_KEY][0][DELAY])
        self.assertIsNone(post[old_to_new.WATERCOURSES_KEY][1][ADVANCE])
        self.assertIsNone(post[old_to_new.WATERCOURSES_KEY][1][DELAY])
        self.assertEqual("4", post[old_to_new.WATERCOURSES_KEY][2][ADVANCE])
        self.assertEqual("6", post[old_to_new.WATERCOURSES_KEY][2][DELAY])
        self.assertEqual("30+", post[old_to_new.WATERCOURSES_KEY][3][ADVANCE])
        self.assertIsNone(post[old_to_new.TREES_KEY][0][
            "Habitat Created/Enhanced in advance/years"])
        self.assertEqual("1", post[old_to_new.TREES_KEY][0][
            "Delay in starting habitat creation/enhancement in years"])

        blanked = [w for w in report.warnings if "left blank" in w]
        named = " ".join(blanked)
        self.assertIn("H-1", named)
        self.assertIn("W-1", named)
        self.assertIn("W-2", named)
        self.assertIn("T-1", named)
        self.assertNotIn("W-3", named)
        self.assertNotIn("W-4", named)
        both = [w for w in report.warnings if "above 0" in w]
        self.assertEqual(1, len(both))
        self.assertIn("W-3", both[0])

    def test_a_year_is_written_without_spaces_around_it(self):
        # The template's rule compares exactly, so " 5" would be cleared on
        # the next edit.
        post = {key: [] for key in old_to_new.LEGACY_REFS}
        post[old_to_new.WATERCOURSES_KEY] = [
            {old_to_new.PARCEL_REF: "W-1", ADVANCE: " 5", DELAY: None},
            {old_to_new.PARCEL_REF: "W-2", ADVANCE: "  ", DELAY: "30+ "},
            {old_to_new.PARCEL_REF: "W-3", ADVANCE: 7, DELAY: "0"},
        ]
        report = old_to_new.Report()
        old_to_new._post_timing(post, report)

        rows = post[old_to_new.WATERCOURSES_KEY]
        self.assertEqual(("5", None), (rows[0][ADVANCE], rows[0][DELAY]))
        self.assertEqual((None, "30+"), (rows[1][ADVANCE], rows[1][DELAY]))
        self.assertEqual(("7", "0"), (rows[2][ADVANCE], rows[2][DELAY]))
        self.assertFalse([w for w in report.warnings if "left blank" in w])

    def test_a_meander_text_advance_is_blank_in_the_watercourse(self):
        # The legacy meanders layer spells its advance column with a
        # trailing space.
        advance = old_to_new.MEANDER_ADVANCE_YEARS
        post = {key: [] for key in old_to_new.LEGACY_REFS}
        post[old_to_new.MEANDERS] = [
            {old_to_new.BASELINE_PARCEL_REF: "M-1", advance: "N/A",
             DELAY: "N/A"},
            {old_to_new.BASELINE_PARCEL_REF: "M-2", advance: "3",
             DELAY: "5"},
        ]
        report = old_to_new.Report()
        old_to_new._post_timing(post, report)

        rows = old_to_new.build_meander_rows(
            post[old_to_new.MEANDERS], {}, old_to_new.Report())
        text, years = (values for _blob, values in rows)
        self.assertIsNone(text[ADVANCE])
        self.assertIsNone(text[DELAY])
        self.assertEqual("3", years[ADVANCE])
        self.assertEqual("5", years[DELAY])

        blanked = " ".join(w for w in report.warnings if "left blank" in w)
        self.assertIn("M-1", blanked)
        self.assertNotIn("M-2", blanked)
        both = " ".join(w for w in report.warnings if "above 0" in w)
        self.assertIn("M-2", both)
        self.assertNotIn("W-1", both[0])
        self.assertNotIn("H-1", both[0])


    def test_a_meander_is_enhanced_by_realignment(self):
        # BMD-1212 AC9: a legacy meanders row is a re-meandered watercourse,
        # written with an Enhancement Type the template's list offers, so the
        # service's text value checks accept it.
        index = {"W-1": {"uuid": "u-1", "geom": None, "size": 100.0}}
        rows = old_to_new.build_meander_rows(
            [{old_to_new.BASELINE_PARCEL_REF: "W-1",
              old_to_new.LENGTH: 130}], index, old_to_new.Report())
        ((_blob, values),) = rows
        self.assertEqual("Enhanced", values[old_to_new.RETENTION_CATEGORY])
        self.assertEqual("Enhanced by Realignment",
                         values[old_to_new.ENHANCEMENT_TYPE])
        self.assertEqual(130, values[old_to_new.LENGTH])
        self.assertEqual("W-1", values[old_to_new.PARENT_REF])
        self.assertEqual(100.0, values[old_to_new.BASELINE_LENGTH])
        options = support.SERVICE_TEMPLATE_DIR / "CSV References" / \
            "Watercourses" / "Watercourse Enhancement Options.csv"
        with open(options, newline="", encoding="utf-8-sig") as handle:
            offered = {(row["Value"], row["Options"])
                       for row in csv.DictReader(handle)}
        self.assertIn(("Enhanced", values[old_to_new.ENHANCEMENT_TYPE]),
                      offered)


class PlaceholderRowsTest(unittest.TestCase):
    """A legacy new feature goes on the post-intervention layer only.

    The legacy template recorded a new hedgerow or watercourse as a baseline
    row typed "To be created", and a newly planted tree as one typed "N/A".
    The BNG Service template has no baseline row for a new feature, and leaves
    its baseline columns blank.
    """

    HEDGE_TYPE = old_to_new.BASELINE_HEDGE_TYPE
    RIVER_TYPE = old_to_new.BASELINE_RIVER_TYPE
    TREE_TYPE = old_to_new.BASELINE_TREE_TYPE

    def legacy(self):
        rows = {key: [] for key in old_to_new.LEGACY_REFS}
        rows[old_to_new.HEDGEROWS_KEY] = [
            {old_to_new.PARCEL_REF: "H-1", self.HEDGE_TYPE: "Native hedgerow",
             "Baseline Condition": "Good"},
            {old_to_new.PARCEL_REF: "H-2", self.HEDGE_TYPE: "To be created",
             "Baseline Condition": "N/A", "Baseline Distinctiveness": "N/A"},
            {old_to_new.PARCEL_REF: "H-3", self.HEDGE_TYPE: None},
        ]
        rows[old_to_new.WATERCOURSES_KEY] = [
            {old_to_new.PARCEL_REF: "W-1", self.RIVER_TYPE: "Ditches"},
            {old_to_new.PARCEL_REF: "W-2", self.RIVER_TYPE: "To be created",
             "Baseline Encroachment into Watercourse": "N/A"},
        ]
        rows[old_to_new.TREES_KEY] = [
            {old_to_new.TREE_REF: "T-1", self.TREE_TYPE: "Native"},
            {old_to_new.TREE_REF: "T-2", self.TREE_TYPE: "N/A",
             old_to_new.BASELINE_TREE_SIZE: "N/A", "Category": "Newly Planted"},
        ]
        return rows

    @staticmethod
    def refs(rows, key=old_to_new.PARCEL_REF):
        return [row[key] for row in rows]

    def test_the_baseline_layers_leave_out_the_placeholder_rows(self):
        baseline = self.legacy()
        report = old_to_new.Report()
        old_to_new.drop_placeholder_baselines(baseline, report)
        # A blank type is an unfinished baseline feature, and stays.
        self.assertEqual(["H-1", "H-3"],
                         self.refs(baseline[old_to_new.HEDGEROWS_KEY]))
        self.assertEqual(["W-1"],
                         self.refs(baseline[old_to_new.WATERCOURSES_KEY]))
        self.assertEqual(["T-1"], self.refs(baseline[old_to_new.TREES_KEY],
                                            old_to_new.TREE_REF))
        self.assertEqual(3, len(report.lines))

    def test_a_new_feature_has_blank_baseline_values(self):
        post = self.legacy()
        report = old_to_new.Report()
        old_to_new.blank_placeholder_baselines(post, report)
        hedges = post[old_to_new.HEDGEROWS_KEY]
        self.assertEqual("Native hedgerow", hedges[0][self.HEDGE_TYPE])
        self.assertEqual("Good", hedges[0]["Baseline Condition"])
        self.assertEqual({self.HEDGE_TYPE: None, "Baseline Condition": None,
                          "Baseline Distinctiveness": None},
                         {k: v for k, v in hedges[1].items()
                          if k.startswith("Baseline ")})
        water = post[old_to_new.WATERCOURSES_KEY][1]
        self.assertIsNone(water[self.RIVER_TYPE])
        self.assertIsNone(water["Baseline Encroachment into Watercourse"])
        tree = post[old_to_new.TREES_KEY][1]
        self.assertIsNone(tree[self.TREE_TYPE])
        self.assertIsNone(tree[old_to_new.BASELINE_TREE_SIZE])
        self.assertEqual("Newly Planted", tree["Category"])
        self.assertEqual(3, len(report.lines))


class PlaceholderConversionTest(support.TempDirTestCase):
    """A converted legacy pair holds no placeholder, and links no new feature."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        site = support.generate_site(cls.tmp / "site", *SITE_ARGS)
        cls.baseline, cls.pi = legacy_pair(support.site_gpkg(site),
                                           cls.tmp / "legacy")
        new_hedge = {old_to_new.PARCEL_REF: "HN-99",
                     old_to_new.BASELINE_HEDGE_TYPE: "To be created",
                     "Baseline Condition": "N/A",
                     "Baseline Distinctiveness": "N/A"}
        line = support.line([(0, 0), (10, 0)])
        support.insert_feature(cls.baseline, "Hedgerows", line, new_hedge)
        support.insert_feature(cls.pi, "Hedgerows", line, dict(
            new_hedge, **{RETENTION: "Created",
                          "Proposed Hedge Type": "Native hedgerow"}))
        cls.target = template_copy(cls.tmp)
        fill(cls.baseline, cls.pi, cls.target)

    def test_the_new_hedgerow_is_on_the_post_intervention_layer_only(self):
        baseline = support.read_rows(self.target, "Hedgerows Baseline")
        self.assertNotIn("HN-99", [row[REF] for row in baseline])
        (row,) = [r for r in support.read_rows_as_read(
            self.target, old_to_new.HEDGEROWS_POST_INTERVENTION)
            if r[REF] == "HN-99"]
        self.assertEqual("Created", row[RETENTION])
        self.assertIsNone(row[PARENT_REF])
        self.assertIsNone(row["parent_uuid"])
        self.assertIsNone(row.get(old_to_new.BASELINE_HEDGE_TYPE))
        self.assertIsNone(row.get("Baseline Condition"))

    def test_no_baseline_type_holds_a_placeholder(self):
        columns = {"Hedgerows": old_to_new.BASELINE_HEDGE_TYPE,
                   "Watercourses": old_to_new.BASELINE_RIVER_TYPE,
                   "Individual Trees": old_to_new.BASELINE_TREE_TYPE}
        for kind, column in columns.items():
            for stage in ("Baseline", "Post-Intervention"):
                for row in support.read_rows_as_read(self.target,
                                                     f"{kind} {stage}"):
                    with self.subTest(table=f"{kind} {stage}", ref=row[REF]):
                        self.assertNotIn(row.get(column), rl.NO_HABITAT_TYPES)


class BaselineCommentTest(unittest.TestCase):
    """A breadcrumb typed or pasted onto a legacy baseline row is lineage,
    not the surveyor's comment, so it is taken out there too."""

    def test_each_baseline_builder_strips_the_breadcrumbs(self):
        report = old_to_new.Report()
        note = "Grazed by sheep [parent=H-1] [pi=H-1]"
        built = {
            old_to_new.AREAS: old_to_new.build_area_baseline(
                [{old_to_new.PARCEL_REF: "A-1", old_to_new.COMMENT: note}], report),
            old_to_new.HEDGEROWS_KEY: old_to_new.build_linear_baseline(
                [{old_to_new.PARCEL_REF: "H-1", "Comments": note}], {}, report,
                old_to_new.HEDGEROWS),
            old_to_new.TREES_KEY: old_to_new.build_tree_baseline(
                [{old_to_new.TREE_REF: "T-1", old_to_new.COMMENT: note}], report),
        }
        for kind, (rows, _index) in built.items():
            with self.subTest(kind=kind):
                self.assertEqual("Grazed by sheep", rows[0][1][old_to_new.COMMENT])


if __name__ == "__main__":
    unittest.main()
