"""development/tools/read_parent_baseline.py: rules that read the parent.

From template version 1.1 a post-intervention layer holds no baseline values.
The tool makes its drop-down filters read them from the row's parent, and
shows the parent's values in the form, read-only.
"""

import contextlib
import io
import sys
import unittest

from tests import support

if str(support.TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(support.TOOLS_DIR))

import paste_lineage  # noqa: E402
import read_parent_baseline as tool  # noqa: E402

BASELINE_ID = "Area_Habitats_Baseline_0123"
HELD = {"Retention Category", "Proposed Broad Habitat Type"}


def table(*columns):
    rows = "".join(f'        <column name="{name}" hidden="0" type="field" '
                   f'width="-1"/>\n' for name in columns)
    return ('<attributetableconfig actionWidgetStyle="dropDown">\n'
            "      <columns>\n" + rows + "      </columns>\n"
            "</attributetableconfig>\n")


class ShownNameTest(unittest.TestCase):

    def test_baseline_becomes_parent(self):
        self.assertEqual("Parent Habitat Type",
                         tool.shown_name("Baseline Habitat Type"))
        self.assertEqual("Parent Irreplaceable Habitat",
                         tool.shown_name("Irreplaceable Habitat"))


class RewriteFilterTest(unittest.TestCase):

    def test_a_baseline_value_the_layer_lacks_is_read_from_the_parent(self):
        expression = ("\"ID\" = current_value('Baseline Broad Habitat Type')"
                      " || current_value('Retention Category')")
        new = tool.rewrite_filter(expression, BASELINE_ID, HELD)
        self.assertIn(paste_lineage.parent_value(
            BASELINE_ID, "Baseline Broad Habitat Type", form=True), new)
        self.assertNotIn("current_value('Baseline", new)
        self.assertIn("current_value('Retention Category')", new)

    def test_a_value_the_layer_holds_is_left_alone(self):
        expression = "\"ID\" = current_value('Baseline Condition')"
        self.assertEqual(expression, tool.rewrite_filter(
            expression, BASELINE_ID, HELD | {"Baseline Condition"}))

    def test_irreplaceable_habitat_is_read_from_the_parent(self):
        expression = "current_value('Irreplaceable Habitat') = 'Yes'"
        self.assertIn("attribute(@bng_parent, 'Irreplaceable Habitat')",
                      tool.rewrite_filter(expression, BASELINE_ID, HELD))

    def test_the_form_lookup_reads_the_form_values(self):
        lookup = paste_lineage.parent_value(BASELINE_ID, "Baseline Condition",
                                            form=True)
        self.assertIn("current_value('parent_uuid')", lookup)
        self.assertIn("current_value('Parent Ref')", lookup)


class HideInTableTest(unittest.TestCase):
    LAYER = "Hedgerows Post-Intervention"

    def test_the_parent_fields_are_hidden_after_the_rows_own(self):
        block = table("Habitat Ref", "Parent Condition", "Comment")
        new = tool.hide_in_table(block, self.LAYER)
        names = tool.TABLE_COLUMN.findall(new)
        shown = [tool.shown_name(c) for c in tool.SHOWN[self.LAYER]]
        self.assertEqual(["Habitat Ref", "Comment"] + shown, names)
        for name in shown:
            self.assertIn(f'<column name="{name}" hidden="1"', new)

    def test_running_again_changes_nothing(self):
        once = tool.hide_in_table(table("Habitat Ref"), self.LAYER)
        self.assertEqual(once, tool.hide_in_table(once, self.LAYER))


class TemplateTest(unittest.TestCase):

    def test_every_post_intervention_layer_shows_only_baseline_values(self):
        for layer, columns in tool.SHOWN.items():
            with self.subTest(layer=layer):
                self.assertTrue(all(tool.is_baseline_value(c)
                                    or c == tool.LENGTH for c in columns))

    def test_the_template_is_in_step(self):
        with contextlib.redirect_stdout(io.StringIO()):
            status = tool.main(["--check", str(support.SERVICE_PROJECT)])
        self.assertEqual(0, status)


if __name__ == "__main__":
    unittest.main()
