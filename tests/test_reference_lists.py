"""The drop-down lists the converter reads, and how it reads them."""

import csv
import unittest
from collections import defaultdict

from tests import support

import gpkg_common
import reference_lists as rl

# The Strategic Significance lists of the BNG Service template: Low or High.
SERVICE_SIGNIFICANCE_LISTS = (
    "Habitats/Habitats Strategic Significance.csv",
    "Hedgerows/Hedgerow Strategic Significance.csv",
    "Watercourses/Watercourse Strategic Significance.csv",
    "Watercourses/Watercourse Proposed Strategic Significance.csv",
    "Individual trees/Individual tree Strategic Significance - pre.csv",
    "Individual trees/Individual tree Strategic Significance - post.csv",
)
LOW_HIGH = ["Low", "High"]
ONLY_YES_IRREPLACEABLE = {"Blanket bog", "Coastal sand dunes",
                          "Limestone pavement"}
GRASSLAND = "Modified grassland"
DITCHES = "Ditches"
TO_BE_CREATED = "To be created"


def csv_rows(template, relative):
    folder = support.TEMPLATES_DIR / template / support.CSV_REFERENCES
    with open(folder / relative, newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


TREES = "Individual trees"
TREE_CONDITIONS = ["Good", "Fairly Good", "Moderate", "Fairly Poor", "Poor"]
ENHANCED = "Enhanced"


VERTICAL = "Vertical Area Habitats"
# The habitat types the Statutory Metric counts by their vertical area, with
# their distinctiveness (User Guide, "Green roofs and green walls"; the
# Intertidal hard structures broad habitat).
VERTICAL_HABITATS = {
    "Facade-bound green wall": ("Urban", "Low"),
    "Ground based green wall": ("Urban", "Low"),
    "Artificial hard structures": ("Intertidal hard structures", "Low"),
    "Artificial features of hard structures": (
        "Intertidal hard structures", "Low"),
    "Artificial hard structures with integrated greening of grey "
    "infrastructure (IGGI)": ("Intertidal hard structures", "Medium"),
}
HABITAT_CONDITIONS = ["Good", "Fairly Good", "Moderate", "Fairly Poor", "Poor"]


class VerticalAreaHabitatListsTest(unittest.TestCase):
    """The vertical layers offer only the habitats counted by vertical area."""

    def test_habitat_options_are_the_vertical_habitats(self):
        for stage in ("pre", "post"):
            with self.subTest(stage=stage):
                rows = csv_rows("bng-service",
                                f"{VERTICAL}/Vertical Area Habitat Options- "
                                f"{stage}.csv")
                self.assertEqual(
                    {name: broad for name, (broad, _d)
                     in VERTICAL_HABITATS.items()},
                    {row["UKHAB"]: row["ID"] for row in rows})
                self.assertEqual(len(VERTICAL_HABITATS), len(rows))

    def test_distinctiveness_is_the_metric_one(self):
        for stage, column in (("pre", "Baseline Distinctivness"),
                              ("post", "Proposed Distinctivness")):
            with self.subTest(stage=stage):
                rows = csv_rows("bng-service",
                                f"{VERTICAL}/Vertical Area Habitat "
                                f"Distinctiveness- {stage}.csv")
                self.assertEqual(
                    {name: d for name, (_b, d) in VERTICAL_HABITATS.items()},
                    {row["Habitat"]: row[column] for row in rows})

    def test_each_vertical_habitat_has_the_five_conditions(self):
        found = defaultdict(list)
        for row in csv_rows("bng-service",
                            f"{VERTICAL}/Vertical Area Habitat Condition.csv"):
            found[row["UKHAB"]].append(row["Condition"])
        self.assertEqual({name: HABITAT_CONDITIONS
                          for name in VERTICAL_HABITATS}, dict(found))


class AreaHabitatListsTest(unittest.TestCase):
    """The area habitat lists leave out the habitats counted by vertical area.

    They are not part of the site area, which the area habitats must cover
    (User Guide, "Calculating area of green walls" and "Calculating area of
    artificial hard structures and IGGI").
    """

    def test_no_area_list_offers_a_vertical_habitat(self):
        for relative, column in (
                ("Habitats/Habitat Options- pre.csv", "UKHAB"),
                ("Habitats/Habitat Options- post.csv", "UKHAB"),
                ("Habitats/Habitat Distinctiveness- pre.csv", "Habitat"),
                ("Habitats/Habitat Distinctiveness- post.csv", "Habitat"),
                ("Habitats/Habitat Condition.csv", "UKHAB")):
            with self.subTest(list=relative):
                found = {row[column] for row in csv_rows("bng-service",
                                                         relative)}
                self.assertFalse(found & set(VERTICAL_HABITATS))

    def test_converter_reads_the_vertical_habitats(self):
        for name, (broad, _d) in VERTICAL_HABITATS.items():
            with self.subTest(habitat=name):
                self.assertEqual([broad], rl.VERTICAL_HABITATS.values(name))


class EnhancedTreeListsTest(unittest.TestCase):
    """An existing tree can be enhanced, by improving its condition.

    The Statutory Metric counts a tree as enhanced when its condition
    improves (User Guide, page 34), and does not record the growth of a kept
    tree (page 64), so its size and type stay the baseline ones. The Metric
    lets an enhanced tree switch between Urban tree and Rural tree
    (BMD-1243), so its setting may be either.
    """

    def options(self, name):
        found = defaultdict(list)
        for row in csv_rows("bng-service", f"{TREES}/{name}"):
            found[row["ID"]].append(row["New"])
        return found

    def test_only_an_existing_tree_can_be_enhanced(self):
        rows = csv_rows("bng-service", f"{TREES}/Individual tree Retention.csv")
        self.assertIn({"Category": "Existing", "Retention": ENHANCED}, rows)
        self.assertNotIn({"Category": "Newly Planted", "Retention": ENHANCED},
                         rows)

    def test_an_enhanced_tree_can_only_move_to_a_better_condition(self):
        options = self.options("Individual tree Condition - options.csv")
        for rank, condition in enumerate(TREE_CONDITIONS):
            with self.subTest(baseline=condition):
                self.assertEqual(TREE_CONDITIONS[:rank],
                                 options.get(f"{condition}{ENHANCED}", []))

    def test_an_enhanced_tree_keeps_its_size_and_type(self):
        for name, values in (
                ("Individual tree Size - options.csv",
                 ("Small", "Medium", "Large", "Very large")),
                ("Individual tree Type - options.csv",
                 ("Native", "Non-native"))):
            options = self.options(name)
            for value in values:
                with self.subTest(list=name, baseline=value):
                    self.assertEqual([value], options[f"{value}{ENHANCED}"])

    def test_an_enhanced_tree_may_switch_between_urban_and_rural(self):
        options = self.options("Individual tree Rural or Urban - options.csv")
        for setting in ("Rural tree", "Urban tree"):
            with self.subTest(baseline=setting):
                self.assertEqual(["Rural tree", "Urban tree"],
                                 sorted(options[f"{setting}{ENHANCED}"]))

    def test_a_retained_tree_keeps_its_setting(self):
        options = self.options("Individual tree Rural or Urban - options.csv")
        for setting in ("Rural tree", "Urban tree"):
            with self.subTest(baseline=setting):
                self.assertEqual([setting], options[f"{setting}Retained"])

    def test_the_legacy_tree_list_has_no_enhanced(self):
        rows = csv_rows("legacy-ne", f"{TREES}/Individual tree Retention.csv")
        self.assertNotIn(ENHANCED, {row["Retention"] for row in rows})


HEDGES = "Hedgerows"
CREATED = "Created"
NOT_APPLICABLE = "N/A"


class DegradedTreeListsTest(unittest.TestCase):
    """An existing tree whose condition gets worse can be recorded as Created.

    A retained habitat cannot get worse, so the Metric asks for it to be
    recorded as lost and created again, the same area and habitat type, in a
    lower condition and 30+ years in advance (User Guide, section 5, "Habitat
    retention"). A tree is an area habitat, so the surveyor keeps the copied
    tree, which stays Existing and linked to its parent, and sets it to
    Created. It keeps its size class, type and setting: the same tree, in a
    worse condition. See MAINTAINERS.md, "A tree whose condition gets worse".

    The lists used to offer an existing tree nothing when Created: Existing
    offered only Retained and Enhanced, and its Created condition, size, type
    and setting were N/A.
    """

    def options(self, name):
        found = defaultdict(list)
        for row in csv_rows("bng-service", f"{TREES}/{name}"):
            found[row["ID"]].append(row["New"])
        return found

    def test_an_existing_tree_can_be_created(self):
        rows = csv_rows("bng-service", f"{TREES}/Individual tree Retention.csv")
        self.assertIn({"Category": "Existing", "Retention": CREATED}, rows)

    def test_a_created_existing_tree_offers_every_condition(self):
        options = self.options("Individual tree Condition - options.csv")
        for condition in TREE_CONDITIONS:
            with self.subTest(baseline=condition):
                self.assertEqual(TREE_CONDITIONS,
                                 options[f"{condition}{CREATED}"])

    def test_a_created_existing_tree_keeps_its_size_type_and_setting(self):
        for name, values in (
                ("Individual tree Size - options.csv",
                 ("Small", "Medium", "Large", "Very large")),
                ("Individual tree Type - options.csv",
                 ("Native", "Non-native")),
                ("Individual tree Rural or Urban - options.csv",
                 ("Rural tree", "Urban tree"))):
            options = self.options(name)
            for value in values:
                with self.subTest(list=name, baseline=value):
                    self.assertEqual([value], options[f"{value}{CREATED}"])

    def test_a_newly_planted_tree_still_offers_every_choice(self):
        for name, values in (
                ("Individual tree Size - options.csv",
                 ["Small", "Medium", "Large", "Very large"]),
                ("Individual tree Type - options.csv",
                 ["Native", "Non-native"]),
                ("Individual tree Rural or Urban - options.csv",
                 ["Rural tree", "Urban tree"]),
                ("Individual tree Condition - options.csv", TREE_CONDITIONS)):
            with self.subTest(list=name):
                self.assertEqual(values,
                                 self.options(name)[f"{NOT_APPLICABLE}{CREATED}"])


class DegradedHedgeListsTest(unittest.TestCase):
    """A hedge whose condition gets worse keeps its type when set to Created.

    Created looks wrong for a hedge that is still there: it is the same hedge,
    in effect retained in a worse condition. But a retained habitat cannot get
    worse, and no other Retention Category fits, so the Metric team asks
    ecologists to record it as Created. The Metric then counts the old hedge
    as lost and a new one created in its place (DegradedHedgerowTest in
    test_to_metric.py).

    The surveyor keeps the copied row and sets it to Created (the user guide,
    section 2.3, Hedgerows), so the hedge keeps its link to its baseline
    parent. Its Proposed Hedge Type offers the hedge's own type, and only
    that, and the type has a condition to choose. See MAINTAINERS.md, "A hedge
    whose condition gets worse".

    N/A is not offered. The list used to offer only N/A here, apparently left
    from the legacy template's "<hedge>Lost,N/A" rows. The BNG Service
    template records a lost hedge by deleting its row, so a Created hedge
    with no type records nothing the Metric can use.
    """

    def existing_hedges(self):
        rows = csv_rows("bng-service",
                        f"{HEDGES}/Hedgerow Retention Options.csv")
        return [row["Value"] for row in rows
                if row["Options"] == CREATED and row["Value"] != TO_BE_CREATED]

    def created_options(self):
        options = defaultdict(list)
        for row in csv_rows("bng-service",
                            f"{HEDGES}/Hedgerow Habitat Options - post.csv"):
            options[row["Value"]].append(row["Description"])
        return options

    def test_a_copied_hedge_set_to_created_offers_only_its_own_type(self):
        options = self.created_options()
        hedges = self.existing_hedges()
        self.assertTrue(hedges)
        for hedge in hedges:
            with self.subTest(hedge=hedge):
                self.assertEqual([hedge], options[f"{hedge}{CREATED}"])

    def test_a_copied_hedge_set_to_created_is_not_offered_n_a(self):
        options = self.created_options()
        for hedge in self.existing_hedges():
            with self.subTest(hedge=hedge):
                self.assertNotIn(NOT_APPLICABLE, options[f"{hedge}{CREATED}"])

    def test_its_own_type_offers_a_condition(self):
        conditions = {row["Habitat"]
                      for row in csv_rows("bng-service",
                                          f"{HEDGES}/Hedgerow Condition.csv")}
        for hedge in self.existing_hedges():
            with self.subTest(hedge=hedge):
                self.assertIn(hedge, conditions)


WATERCOURSES = "Watercourses"
CULVERT = "Culvert"
WORST_ENCROACHMENT = "Major"
WORST_RIPARIAN = "Major/Major"


class DegradedWatercourseListsTest(unittest.TestCase):
    """An existing watercourse set to Created keeps its own type.

    The Metric team asks for an existing watercourse to be recordable as
    Created, as a hedge is (DegradedHedgeListsTest). Unlike a hedge, the
    template gives a watercourse no recipe: a watercourse that gets worse is
    recorded by the Metric's own watercourse rules, which the surveyor
    applies. See MAINTAINERS.md, "An existing watercourse set to Created".

    The list used to offer only N/A here, which has no condition and no
    encroachment, so a Created watercourse recorded nothing the Metric could
    use. Its own type offers every condition and encroachment the type has,
    so the encroachment can be worse than the baseline's. A culvert offers
    only Poor, and no encroachment, so a Created culvert cannot be worse.
    """

    def existing_watercourses(self):
        rows = csv_rows("bng-service",
                        f"{WATERCOURSES}/Watercourse Retention Options.csv")
        return [row["Value"] for row in rows
                if row["Options"] == CREATED and row["Value"] != TO_BE_CREATED]

    def offered(self, relative, key, value):
        options = defaultdict(list)
        for row in csv_rows("bng-service", f"{WATERCOURSES}/{relative}"):
            options[row[key]].append(row[value])
        return options

    def created_options(self):
        return self.offered("Watercourse Habitat Options - post.csv",
                            "Value", "Description")

    def test_a_created_copied_watercourse_offers_only_its_own_type(self):
        options = self.created_options()
        watercourses = self.existing_watercourses()
        self.assertTrue(watercourses)
        for watercourse in watercourses:
            with self.subTest(watercourse=watercourse):
                self.assertEqual([watercourse],
                                 options[f"{watercourse}{CREATED}"])

    def test_a_copied_watercourse_set_to_created_is_not_offered_n_a(self):
        options = self.created_options()
        for watercourse in self.existing_watercourses():
            with self.subTest(watercourse=watercourse):
                self.assertNotIn(NOT_APPLICABLE,
                                 options[f"{watercourse}{CREATED}"])

    def test_its_own_type_offers_a_condition(self):
        conditions = self.offered("Watercourse Condition.csv",
                                  "Habitat", "Condition")
        for watercourse in self.existing_watercourses():
            with self.subTest(watercourse=watercourse):
                self.assertTrue(conditions[watercourse])

    def test_its_own_type_offers_a_worse_encroachment(self):
        encroachment = self.offered("Watercourse Encroachment.csv",
                                    "Value", "Description")
        riparian = self.offered("Riparian Encroachment.csv",
                                "Value", "Description")
        for watercourse in self.existing_watercourses():
            if watercourse == CULVERT:
                continue
            with self.subTest(watercourse=watercourse):
                self.assertIn(WORST_ENCROACHMENT, encroachment[watercourse])
                self.assertIn(WORST_RIPARIAN, riparian[watercourse])


class ListFilesTest(unittest.TestCase):

    def test_every_list_the_converter_reads_exists_in_its_template(self):
        files = rl.reference_files()
        self.assertTrue(files)
        for template, relative in files:
            with self.subTest(template=template, list=relative):
                path = (support.TEMPLATES_DIR / template
                        / support.CSV_REFERENCES / relative)
                self.assertTrue(path.is_file(), path)

    def test_every_numbered_list_is_read_from_both_templates(self):
        files = set(rl.reference_files())
        for label_list in rl.LABEL_LISTS:
            for template in rl.TEMPLATES:
                with self.subTest(template=template, list=label_list.path):
                    self.assertIn((template, label_list.path), files)

    def test_repository_run_reads_the_lists_in_place(self):
        self.assertFalse((support.PACKAGE_DIR / rl.BUNDLED_DIR).exists(),
                         "a bundled copy in the source tree would shadow "
                         "the templates' own lists")
        for template in rl.TEMPLATES:
            with self.subTest(template=template):
                expected = (support.TEMPLATES_DIR / template
                            / support.CSV_REFERENCES)
                self.assertEqual(
                    expected.resolve(),
                    support.Path(rl.list_folder(template)).resolve())

    def test_unknown_template_names_where_it_looked(self):
        with self.assertRaisesRegex(ValueError, "Cannot find"):
            rl.list_folder("no-such-template")


class SignificanceListsTest(unittest.TestCase):

    def test_service_significance_lists_hold_low_then_high(self):
        for relative in SERVICE_SIGNIFICANCE_LISTS:
            with self.subTest(list=relative):
                rows = csv_rows(rl.SERVICE_TEMPLATE, relative)
                self.assertEqual(LOW_HIGH, [row["Value"] for row in rows])

    def test_legacy_significance_list_holds_the_three_wordings(self):
        rows = csv_rows(rl.LEGACY_TEMPLATE,
                        "Habitats/Habitats Strategic Significance.csv")
        self.assertEqual(
            {rl.NE_SIGNIFICANCE_LOW, rl.NE_SIGNIFICANCE_MEDIUM,
             rl.NE_SIGNIFICANCE_HIGH},
            {row["Value"] for row in rows})

    def test_legacy_tree_list_uses_the_tree_wording(self):
        rows = csv_rows(
            rl.LEGACY_TEMPLATE,
            "Individual trees/Individual tree Strategic Significance - "
            "post.csv")
        values = {row["Significance"] for row in rows}
        self.assertIn(rl.NE_SIGNIFICANCE_HIGH_TREES, values)
        self.assertNotIn(rl.NE_SIGNIFICANCE_HIGH, values)


class LabelFormTest(unittest.TestCase):

    def test_service_lists_store_plain_labels(self):
        for label_list in rl.LABEL_LISTS:
            with self.subTest(list=label_list.path):
                rows = csv_rows(rl.SERVICE_TEMPLATE, label_list.path)
                numbered = [row[label_list.service_key] for row in rows
                            if gpkg_common.NUMBERED_LABEL.match(
                                row[label_list.service_key] or "")]
                self.assertEqual([], numbered)

    def test_legacy_condition_list_stores_numbered_labels(self):
        rows = csv_rows(rl.LEGACY_TEMPLATE, rl.AREA_CONDITION.path)
        self.assertTrue(all(gpkg_common.NUMBERED_LABEL.match(row["Label"])
                            for row in rows if row["Label"]))

    def test_legacy_form_adds_the_number_for_the_context(self):
        self.assertEqual(
            "4. Fairly Poor",
            rl.AREA_CONDITION.legacy_form("Fairly Poor", GRASSLAND))
        self.assertEqual(
            "2. Retained",
            rl.WATERCOURSE_RETENTION.legacy_form("Retained", DITCHES))

    def test_legacy_form_leaves_a_numbered_value_alone(self):
        self.assertEqual(
            "4. Fairly Poor",
            rl.AREA_CONDITION.legacy_form("4. Fairly Poor", GRASSLAND))

    def test_created_on_an_existing_watercourse_takes_the_gap_number(self):
        self.assertEqual(
            "4. Created",
            rl.WATERCOURSE_RETENTION.legacy_form("Created", DITCHES))

    def test_service_form_strips_the_number(self):
        self.assertEqual("Fairly Poor",
                         rl.AREA_CONDITION.service_form("4. Fairly Poor"))
        self.assertEqual("Retained",
                         rl.WATERCOURSE_RETENTION.service_form("2. Retained"))

    def test_service_form_leaves_unknown_and_blank_values_alone(self):
        self.assertEqual("7. Nonsense",
                         rl.AREA_CONDITION.service_form("7. Nonsense"))
        self.assertIsNone(rl.AREA_CONDITION.service_form(None))

    def test_tree_proposed_condition_stays_unnumbered(self):
        rows = csv_rows(rl.LEGACY_TEMPLATE, rl.TREE_PROPOSED_CONDITION.path)
        new_values = {row["New"] for row in rows if row["New"]}
        self.assertTrue(new_values)
        self.assertFalse(any(gpkg_common.NUMBERED_LABEL.match(value)
                             for value in new_values))


class SignificanceMappingTest(unittest.TestCase):

    def legacy(self, key, column, **row):
        return rl.legacy_significance(key, column, row)

    def test_low_and_high_take_the_natural_england_wording(self):
        column = rl.PROPOSED_SIGNIFICANCE
        self.assertEqual(rl.NE_SIGNIFICANCE_LOW,
                         self.legacy("areas", column, **{column: "Low"}))
        self.assertEqual(rl.NE_SIGNIFICANCE_HIGH,
                         self.legacy("areas", column, **{column: "High"}))

    def test_high_on_a_tree_takes_the_tree_wording(self):
        column = rl.PROPOSED_SIGNIFICANCE
        self.assertEqual(rl.NE_SIGNIFICANCE_HIGH_TREES,
                         self.legacy("trees", column, **{column: "High"}))

    def test_blank_on_a_created_hedgerow_is_not_applicable(self):
        column = rl.BASELINE_SIGNIFICANCE
        row = {column: None, "Baseline Hedge Type": TO_BE_CREATED}
        self.assertEqual(rl.NOT_APPLICABLE,
                         self.legacy("hedgerows", column, **row))

    def test_blank_on_a_newly_planted_tree_is_not_applicable(self):
        column = rl.BASELINE_SIGNIFICANCE
        row = {column: None, "Category": rl.TREE_NEWLY_PLANTED}
        self.assertEqual(rl.NOT_APPLICABLE,
                         self.legacy("trees", column, **row))

    def test_blank_on_an_area_habitat_stays_blank(self):
        column = rl.PROPOSED_SIGNIFICANCE
        self.assertIsNone(self.legacy("areas", column, **{column: None}))

    def test_wordings_read_back_as_low_and_high(self):
        expected = {
            rl.NE_SIGNIFICANCE_LOW: ("Low", True),
            rl.NE_SIGNIFICANCE_HIGH: ("High", True),
            rl.NE_SIGNIFICANCE_HIGH_TREES: ("High", True),
            rl.NE_SIGNIFICANCE_MEDIUM: (None, True),
            rl.NOT_APPLICABLE: (None, True),
            None: (None, True),
            "Something else": (None, False),
        }
        for wording, answer in expected.items():
            with self.subTest(wording=wording):
                self.assertEqual(answer, rl.service_significance(wording))


class TemplateFillTest(unittest.TestCase):

    def test_only_yes_habitats_are_the_three_irreplaceable_ones(self):
        answers = defaultdict(set)
        for row in csv_rows(rl.SERVICE_TEMPLATE,
                            rl.IRREPLACEABLE_LIST.path):
            answers[row["UKHAB"]].add(row["Irreplaceable"])
        only_yes = {habitat for habitat, values in answers.items()
                    if values == {"Yes"}}
        self.assertEqual(ONLY_YES_IRREPLACEABLE, only_yes)

    def test_blanks_are_filled_from_the_template_lists(self):
        rows = [
            {"Baseline Habitat Type": "Blanket bog",
             "Baseline Distinctiveness": None,
             "Irreplaceable Habitat": None},
            {"Baseline Habitat Type": GRASSLAND,
             "Baseline Distinctiveness": "",
             "Irreplaceable Habitat": None},
        ]
        rl.fill_template_values("areas", rows)
        self.assertEqual("Yes", rows[0]["Irreplaceable Habitat"])
        self.assertEqual("V.High", rows[0]["Baseline Distinctiveness"])
        self.assertEqual("No", rows[1]["Irreplaceable Habitat"])
        self.assertEqual("Low", rows[1]["Baseline Distinctiveness"])

    def test_a_value_already_there_is_kept(self):
        rows = [{"Baseline Habitat Type": GRASSLAND,
                 "Baseline Distinctiveness": "Kept"}]
        rl.fill_template_values("areas", rows)
        self.assertEqual("Kept", rows[0]["Baseline Distinctiveness"])


if __name__ == "__main__":
    unittest.main()
