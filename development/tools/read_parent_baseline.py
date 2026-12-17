"""Read a post-intervention row's baseline values from its parent.

From template version 1.1 a post-intervention layer holds no baseline
columns: no column whose name starts with "Baseline", and no Irreplaceable
Habitat. Its rows name their parent, the baseline feature they come from,
through parent_uuid, and Parent Ref. A rule that needs a baseline value reads
it from that parent (paste_lineage.parent_value). This tool writes the two
parts of that which no other tool owns:

- Each filtered drop-down of a post-intervention layer whose filter reads a
  baseline value, such as the habitat types a Retained or Enhanced row may
  take, reads it from the parent. A row with no parent reads NULL, so the
  drop-down offers what the Metric allows for a habitat created where there
  was none.
- Each post-intervention layer gets a read-only field for each baseline value
  of its parent, such as "Parent Habitat Type". It is an expression field of
  the project, not a column of the GeoPackage: the form shows it under the
  row's own values, and the attribute table hides it.

reset_stale_dropdowns.py and set_field_rules.py write the defaults and
constraints that read the parent.

    python3 development/tools/read_parent_baseline.py [--check] <project.qgz>

Edits the layer settings in place and leaves every other byte alone, for the
same reasons as qgz_actions.py. Running it twice changes nothing. With
--check it writes nothing, lists what it would change, and exits 1 if
anything would change.
"""
import html
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import paste_lineage                                            # noqa: E402
from qgz_actions import escape, read_project, write_project     # noqa: E402

CHECK = "--check"
BASELINE = "Baseline "
IRREPLACEABLE = "Irreplaceable Habitat"
PARENT = "Parent "
LENGTH = "Length"

# Post-intervention layer -> the parent's columns its form shows, in order.
# Each is shown as "Parent " and the column's name less "Baseline ".
SHOWN = {
    "Area Habitats Post-Intervention": (
        "Baseline Broad Habitat Type", "Baseline Habitat Type",
        "Baseline Distinctiveness", "Baseline Condition",
        "Baseline Strategic Significance", IRREPLACEABLE),
    "Vertical Area Habitats Post-Intervention": (
        "Baseline Broad Habitat Type", "Baseline Habitat Type",
        "Baseline Distinctiveness", "Baseline Condition",
        "Baseline Strategic Significance", IRREPLACEABLE),
    "Hedgerows Post-Intervention": (
        "Baseline Hedge Type", "Baseline Distinctiveness",
        "Baseline Condition", "Baseline Strategic Significance", LENGTH),
    "Watercourses Post-Intervention": (
        "Baseline River Type", "Baseline Distinctiveness",
        "Baseline Condition", "Baseline Strategic Significance",
        "Baseline Encroachment into Watercourse",
        "Baseline Encroachment into riparian zone", LENGTH),
    "Individual Trees Post-Intervention": (
        "Baseline Tree Size", "Baseline Tree Type",
        "Baseline Rural or Urban Tree", "Baseline Condition",
        "Baseline Strategic Significance", IRREPLACEABLE),
}

FILTER = re.compile(
    r'(<Option name="FilterExpression" type="QString" value=")([^"]*)(")')
CURRENT_VALUE = re.compile(r"current_value\(\s*'([^']+)'\s*\)")
EXPRESSION_FIELDS = re.compile(
    r"[ \t]*<expressionfields\s*/>|[ \t]*<expressionfields>.*?</expressionfields>",
    re.S)
TABLE_COLUMNS = re.compile(
    r"(<attributetableconfig\b[^>]*>\s*<columns>)(.*?)([ \t]*</columns>)",
    re.S)
TABLE_COLUMN = re.compile(r'[ \t]*<column\b[^>]*\bname="([^"]*)"[^>]*/>\n?')

# QGIS's own codes for a text and a decimal expression field.
STRING_TYPE = ("10", "string")
DOUBLE_TYPE = ("6", "double")


def shown_name(column):
    """"Parent Habitat Type" for "Baseline Habitat Type"."""
    if column.startswith(BASELINE):
        column = column[len(BASELINE):]
    return PARENT + column


def is_baseline_value(column):
    return column.startswith(BASELINE) or column == IRREPLACEABLE


def rewrite_filter(expression, baseline_id, names):
    """The filter, each baseline value it reads taken from the parent.

    A current_value() of a column the layer has stays as it is. Only a
    baseline value the layer no longer holds is read from the parent.
    """
    def replace(match):
        column = match.group(1)
        if column in names or not is_baseline_value(column):
            return match.group(0)
        return paste_lineage.parent_value(baseline_id, column, form=True)
    return CURRENT_VALUE.sub(replace, expression)


def rewrite_filters(block, baseline_id, names):
    def replace(match):
        expression = html.unescape(match.group(2))
        new = rewrite_filter(expression, baseline_id, names)
        if new == expression:
            return match.group(0)
        return match.group(1) + escape(new) + match.group(3)
    return FILTER.sub(replace, block)


def expression_fields(layer, baseline_id, indent):
    """The <expressionfields> element of a post-intervention layer."""
    inner = indent + "  "
    rows = []
    for column in SHOWN[layer]:
        code, type_name = DOUBLE_TYPE if column == LENGTH else STRING_TYPE
        expression = paste_lineage.parent_value(baseline_id, column)
        rows.append(f'{inner}<field name="{escape(shown_name(column))}" '
                    f'expression="{escape(expression)}" '
                    f'type="{code}" typeName="{type_name}" '
                    f'subType="0" length="0" precision="0" comment=""/>')
    return (f"{indent}<expressionfields>\n" + "\n".join(rows)
            + f"\n{indent}</expressionfields>")


def set_expression_fields(block, layer, baseline_id):
    found = EXPRESSION_FIELDS.search(block)
    if found is None:
        raise SystemExit(f"{layer}: no <expressionfields> element")
    text = found.group(0)
    indent = text[:len(text) - len(text.lstrip(" \t"))]
    element = expression_fields(layer, baseline_id, indent)
    return block[:found.start()] + element + block[found.end():]


def hide_in_table(block, layer):
    """Hide each parent field in the attribute table, after the row's own."""
    found = TABLE_COLUMNS.search(block)
    if found is None:
        raise SystemExit(f"{layer}: no attribute table columns")
    columns = found.group(2)
    rows = list(TABLE_COLUMN.finditer(columns))
    if not rows:
        raise SystemExit(f"{layer}: no attribute table columns")
    wanted = {escape(shown_name(column)) for column in SHOWN[layer]}
    indent = re.match(r"[ \t]*", rows[0].group(0)).group(0)
    lead = columns[:rows[0].start()]
    kept = "".join(m.group(0) for m in rows if m.group(1) not in wanted)
    added = "".join(f'{indent}<column name="{escape(shown_name(column))}" '
                    f'hidden="1" type="field" width="-1"/>\n'
                    for column in SHOWN[layer])
    return (block[:found.start(2)] + lead + kept + added
            + block[found.end(2):])


def rewrite(xml):
    """Return the project with every post-intervention layer rewritten."""
    known = paste_lineage.layers(xml)
    missing = sorted(set(SHOWN) - set(known))
    if missing:
        raise SystemExit(f"no layer named {', '.join(missing)}")

    def replace(match):
        block = match.group(0)
        name = paste_lineage.LAYER_NAME.search(block)
        if name is None or name.group(1) not in SHOWN:
            return block
        layer = name.group(1)
        baseline_id, _baseline_names, _ref = paste_lineage.parent_of(
            layer, known)
        names = set(known[layer][1])
        block = rewrite_filters(block, baseline_id, names)
        block = set_expression_fields(block, layer, baseline_id)
        return hide_in_table(block, layer)

    return paste_lineage.MAPLAYER.sub(replace, xml)


def main(argv):
    check = CHECK in argv
    paths = [a for a in argv if a != CHECK]
    if len(paths) != 1:
        print("usage: read_parent_baseline.py [--check] <project.qgz>",
              file=sys.stderr)
        return 2
    project = paths[0]
    qgs, payload = read_project(project)
    xml = payload[qgs].decode("utf-8")
    new_xml = rewrite(xml)
    if new_xml == xml:
        print(f"no change needed: {project}")
        return 0
    if check:
        print(f"the parent's baseline values are not read in {project}")
        return 1
    backup = write_project(project, qgs, payload, new_xml)
    print(f"the post-intervention layers read their parent's baseline values "
          f"in {project} (backup: {backup})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
