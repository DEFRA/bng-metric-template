"""allowed_values.py: the values a list column allows, read from the
template's lists and the filters of the drop-downs that read them."""

import sys
import unittest

from tests import support

if str(support.TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(support.TOOLS_DIR))

import allowed_values  # noqa: E402

RETENTION = ["Created", "Retained", "Enhanced"]


def described(columns, rows):
    return {"columns": columns, "rows": rows}


def use(stored, expression):
    return {"storedColumn": stored, "filter": expression}


class ReadFilterTest(unittest.TestCase):

    def test_a_list_column_equal_to_a_feature_column(self):
        self.assertEqual(
            ("UKHAB", None, [("Baseline Habitat Type", None)], [], None),
            allowed_values.read_filter(
                '"UKHAB"=current_value(\'Baseline Habitat Type\')', "Label"))

    def test_a_list_column_equal_to_a_fixed_value(self):
        self.assertEqual(
            ("Base", "On-site", [], [], None),
            allowed_values.read_filter('"Base" = \'On-site\'', "Description"))

    def test_feature_columns_joined_with_a_value_for_a_blank_one(self):
        self.assertEqual(
            ("ID", None, [("Baseline Tree Size", "N/A"),
                          ("Retention Category", None)], [], None),
            allowed_values.read_filter(
                '"ID"=concat(coalesce(current_value(\'Baseline Tree Size\'),'
                '\'N/A\'),current_value(\'Retention Category\'))', "New"))

    def test_a_test_of_the_value_itself_is_kept_and_others_are_a_rule(self):
        _, _, _, tests, rule = allowed_values.read_filter(
            '"ID"=current_value(\'A\') AND NOT ("New" IN (\'X\',\'Y\'))'
            ' AND "New" IN (\'Z\') AND current_value(\'B\')=\'C\'', "New")
        self.assertEqual([(False, {"X", "Y"}), (True, {"Z"})], tests)
        self.assertEqual("current_value('B')='C'", rule)

    def test_a_filter_it_cannot_read_is_refused(self):
        with self.assertRaisesRegex(allowed_values.FilterError,
                                    "cannot read"):
            allowed_values.read_filter("\"ID\" LIKE 'x%'", "New")


class AllowedValuesTest(unittest.TestCase):

    def test_types_that_allow_the_same_values_are_one_group(self):
        lists = described(["UKHAB", "Irreplaceable"], [
            ["Wet woodland", "Yes"], ["Wet woodland", "No"],
            ["Bracken", "No"], ["Upland oakwood", "Yes"],
            ["Upland oakwood", "No"], ["Cereal crops", "No"]])
        found = allowed_values.allowed_values(lists, use(
            "Irreplaceable", '"UKHAB"=current_value(\'Baseline Habitat '
            'Type\')'), {})
        self.assertEqual([
            {"when": [["Wet woodland", "Upland oakwood"]],
             "values": ["Yes", "No"]},
            {"when": [["Bracken", "Cereal crops"]], "values": ["No"]},
        ], found["groups"])

    def test_a_joined_key_is_split_on_the_last_column_s_values(self):
        lists = described(["ID", "New"], [
            ["Coastal lagoonsCreated", "Urban"],
            ["Coastal lagoonsRetained", "Coastal lagoons"],
            ["UrbanCreated", "Urban"]])
        found = allowed_values.allowed_values(lists, use(
            "New", '"ID"=concat(current_value(\'Baseline Broad Habitat '
            'Type\'),current_value(\'Retention Category\'))'),
            {"Retention Category": RETENTION})
        self.assertEqual([
            {"when": [["Coastal lagoons", "Urban"], "Created"],
             "values": ["Urban"]},
            {"when": [["Coastal lagoons"], "Retained"],
             "values": ["Coastal lagoons"]},
        ], found["groups"])

    def test_a_value_in_place_of_a_blank_column_is_none(self):
        lists = described(["Value", "Options"], [
            ["To be created", "Created"], ["Native hedgerow", "Retained"]])
        found = allowed_values.allowed_values(lists, use(
            "Options", '"Value"=coalesce(current_value(\'Baseline Hedge '
            'Type\'),\'To be created\')'),
            {"Baseline Hedge Type": ["Native hedgerow"]})
        self.assertEqual([None], found["groups"][0]["when"][0])
        self.assertEqual({}, found["blankAs"])

    def test_a_blank_stand_in_the_column_can_also_hold_is_named(self):
        lists = described(["ID", "New"], [["N/ACreated", "Small"]])
        found = allowed_values.allowed_values(lists, use(
            "New", '"ID"=concat(coalesce(current_value(\'Baseline Tree '
            'Size\'),\'N/A\'),current_value(\'Retention Category\'))'),
            {"Baseline Tree Size": ["Small", "N/A"],
             "Retention Category": RETENTION})
        self.assertEqual(["N/A"], found["groups"][0]["when"][0])
        self.assertEqual({"Baseline Tree Size": "N/A"}, found["blankAs"])

    def test_a_fixed_value_keeps_only_its_rows(self):
        lists = described(["Base", "Description"], [
            ["On-site", "N/A"], ["Off-site", "Neighbouring LPA"]])
        found = allowed_values.allowed_values(
            lists, use("Description", '"Base" = \'On-site\''), {})
        self.assertEqual([], found["dependsOn"])
        self.assertEqual([{"when": [], "values": ["N/A"]}], found["groups"])

    def test_a_key_that_ends_with_no_value_of_its_column_is_refused(self):
        lists = described(["ID", "New"], [["UrbanLost", "Urban"]])
        with self.assertRaisesRegex(allowed_values.FilterError,
                                    "does not end with a value of"):
            allowed_values.allowed_values(lists, use(
                "New", '"ID"=concat(current_value(\'A\'),'
                'current_value(\'Retention Category\'))'),
                {"Retention Category": RETENTION})


class ValueTestsTest(unittest.TestCase):
    """A test of the value itself in a filter, as it changes the groups."""

    LISTS = described(["ID", "New"], [
        ["UrbanCreated", "Urban"], ["UrbanCreated", "Grassland"],
        ["UrbanCreated", "Intertidal hard structures"]])
    KEY = ('"ID"=concat(current_value(\'Baseline Broad Habitat Type\'),'
           'current_value(\'Retention Category\'))')
    CHOICES = {"Retention Category": RETENTION}

    def values(self, tests):
        found = allowed_values.allowed_values(
            self.LISTS, use("New", f"{self.KEY}{tests}"), self.CHOICES)
        return [group["values"] for group in found["groups"]]

    def test_not_in_leaves_out_its_values(self):
        # As the area habitat layers leave out Intertidal hard structures.
        self.assertEqual([["Urban", "Grassland"]], self.values(
            ' AND NOT ("New" IN (\'Intertidal hard structures\'))'))

    def test_in_keeps_only_its_values(self):
        # As the vertical area habitat layers keep only two.
        self.assertEqual([["Urban", "Intertidal hard structures"]],
                         self.values(' AND "New" IN (\'Intertidal hard '
                                     'structures\',\'Urban\')'))

    def test_both_together(self):
        self.assertEqual([["Grassland"]], self.values(
            ' AND "New" IN (\'Grassland\',\'Urban\') AND NOT ("New" IN '
            '(\'Urban\'))'))

    def test_tests_that_leave_out_every_row_leave_no_groups(self):
        self.assertEqual([], self.values(' AND "New" IN (\'Lakes\')'))


class UnreachableKeyTest(unittest.TestCase):
    """A row keyed on a value no feature can give the filter."""

    def test_an_empty_part_coalesce_rules_out_is_left_out(self):
        lists = described(["Value", "Description"], [
            ["To be createdCreated", "Native hedgerow"],
            ["Created", ""]])
        found = allowed_values.allowed_values(lists, use(
            "Description", '"Value"=concat(coalesce(current_value(\'Baseline '
            'Hedge Type\'),\'To be created\'),current_value(\'Retention '
            'Category\'))'), {"Retention Category": RETENTION})
        self.assertEqual([{"when": [[None], "Created"],
                           "values": ["Native hedgerow"]}], found["groups"])

    def test_an_empty_part_of_a_joined_key_is_a_blank_column(self):
        lists = described(["ID", "New"], [["Created", "Urban"]])
        found = allowed_values.allowed_values(lists, use(
            "New", '"ID"=concat(current_value(\'Baseline Broad Habitat '
            'Type\'),current_value(\'Retention Category\'))'),
            {"Retention Category": RETENTION})
        self.assertEqual([[None], "Created"], found["groups"][0]["when"])

    def test_an_empty_key_compared_directly_is_left_out(self):
        lists = described(["UKHAB", "Label"], [["", "Good"],
                                               ["Bracken", "Good"]])
        found = allowed_values.allowed_values(lists, use(
            "Label", '"UKHAB"=current_value(\'Baseline Habitat Type\')'), {})
        self.assertEqual([{"when": [["Bracken"]], "values": ["Good"]}],
                         found["groups"])


class SharedNamesTest(unittest.TestCase):

    def test_both_stages_share_a_heading(self):
        self.assertEqual(["Habitat Type"], allowed_values.shared_names(
            [["Baseline Habitat Type"], ["Proposed Habitat Type"]]))

    def test_one_column_keeps_its_own_name(self):
        self.assertEqual(["Baseline Habitat Type", "Retention Category"],
                         allowed_values.shared_names(
                             [["Baseline Habitat Type", "Retention Category"],
                              ["Baseline Habitat Type",
                               "Retention Category"]]))


if __name__ == "__main__":
    unittest.main()
