"""The field settings in the template's QGIS project, and the tools that
keep them in step.

The project XML is read straight out of the .qgz, in memory. The maintenance
tools are run with --check against a copy of the template folder, so a tool
that misbehaved could not write to templates/.
"""

import contextlib
import io
import shutil
import sys
import unittest
import xml.etree.ElementTree as ET
import zipfile

from tests import support

# QGIS stores a Value Map's NULL entry under this key
# (QgsValueMapFieldFormatter::NULL_VALUE).
NULL_VALUE = "{2839923C-8B7D-419E-B84B-CA2FE9B80EC7}"
VALUE_MAP = "ValueMap"
VALUE_RELATION = "ValueRelation"
APPLY_ON_UPDATE = "1"
LOCKED = "0"
EDITABLE = "1"
# QgsFieldConstraints: ConstraintExpression = 4, ConstraintStrengthHard = 1.
EXPRESSION_CONSTRAINT = 4
HARD = "1"
SOFT = "2"
SHAPE_EXPRESSION = "$geometry IS NOT NULL"

RED_LINE = "Red Line Boundary"
AREA, VERTICAL, HEDGE, WATER, TREE = (
    "Area Habitats", "Vertical Area Habitats", "Hedgerows", "Watercourses",
    "Individual Trees")
KINDS = (AREA, VERTICAL, HEDGE, WATER, TREE)
BASELINE, POST = "Baseline", "Post-Intervention"
WITH_DISTINCTIVENESS = (AREA, VERTICAL, HEDGE, WATER)
WITH_VALUE_MAP_SIGNIFICANCE = (AREA, VERTICAL)

BASELINE_SIGNIFICANCE = "Baseline Strategic Significance"
PROPOSED_SIGNIFICANCE = "Proposed Strategic Significance"
SPATIAL_RISK = "Spatial risk category"
IRREPLACEABLE = "Irreplaceable Habitat"
COMMENT = "Comment"
BASELINE_TYPE = {
    AREA: "Baseline Habitat Type",
    VERTICAL: "Baseline Habitat Type",
    HEDGE: "Baseline Hedge Type",
    WATER: "Baseline River Type",
    TREE: "Baseline Tree Type",
}
TIMING = {kind: ("Habitat created in advance/years",
                 "Delay in starting habitat creation/years")
          for kind in (AREA, VERTICAL, HEDGE, WATER)}
TIMING[TREE] = ("Habitat Created/Enhanced in advance/years",
                "Delay in starting habitat creation/enhancement in years")

# Kind -> (baseline type, proposed type) of the layers whose blank years
# created in advance become 30+ on a habitat whose condition gets worse. A
# tree's habitat type is its Urban or Rural setting.
DEGRADED_TYPES = {
    AREA: ("Baseline Habitat Type", "Proposed Habitat Type"),
    VERTICAL: ("Baseline Habitat Type", "Proposed Habitat Type"),
    HEDGE: ("Baseline Hedge Type", "Proposed Hedge Type"),
    TREE: ("Baseline Rural or Urban Tree", "Proposed Rural or Urban Tree"),
}


# The Proposed Condition is ranked below a ranked Baseline Condition, best
# first. N/A conditions have no rank.
WORSE_CONDITION = (
    "with_variable('rank', array('Good', 'Fairly Good', 'Moderate', "
    "'Fairly Poor', 'Poor'), coalesce(array_find(@rank, \"Proposed "
    "Condition\") > array_find(@rank, \"Baseline Condition\") AND "
    "array_find(@rank, \"Baseline Condition\") >= 0, false))")


def degraded(kind):
    """A row that is Created, keeps its baseline type and is in a worse
    condition."""
    base, proposed = DEGRADED_TYPES[kind]
    # A tree only as the baseline tree itself: Newly Planted is planting.
    existing = "\"Category\" = 'Existing' AND " if kind == TREE else ""
    return (f'"Retention Category" = \'Created\' AND {existing}"{base}" IS NOT NULL '
            f'AND "{base}" NOT IN (\'To be created\', \'N/A\') AND '
            f'"{proposed}" = "{base}" AND {WORSE_CONDITION}')


# Blank, then these: the years the Statutory Metric takes.
YEAR_VALUES = tuple(str(year) for year in range(31)) + ("30+",)
YEARS_OFFERED = ", ".join(f"'{year}'" for year in YEAR_VALUES)
YEARS_ABOVE_ZERO = ", ".join(
    f"'{year}'" for year in YEAR_VALUES if year != "0")


def other_above_zero(other):
    return f'coalesce("{other}", \'0\') IN ({YEARS_ABOVE_ZERO})'


def kept_year(field):
    return (f'if(coalesce("{field}", \'0\') IN ({YEARS_OFFERED}), '
            f'"{field}", NULL)')


def only_one_timing(field, other):
    return f'if({other_above_zero(other)}, NULL, {kept_year(field)})'


def advance_default(kind, advance, delay):
    """Blank while the delay is a year above 0; 30+ on a blank one of a
    degraded row; a value the list does not offer is cleared."""
    keep = kept_year(advance)
    if kind in DEGRADED_TYPES:
        keep = (f'if("{advance}" IS NULL AND {degraded(kind)}, \'30+\', '
                f'{kept_year(advance)})')
    return f'if({other_above_zero(delay)}, NULL, {keep})'


PROPOSED_SIGNIFICANCE_DEFAULT = (
    'if("Retention Category" = \'Retained\', \'Low\', '
    'coalesce("Proposed Strategic Significance", \'Low\'))')
PROPOSED_SIGNIFICANCE_EDITABLE = (
    'coalesce("Retention Category", \'\') <> \'Retained\'')
IRREPLACEABLE_LIST_LAYER = "Habitat Irreplaceable"

# The generated settings, in the order MAINTAINERS.md runs them.
CHECK_TOOLS = ("set_field_rules.py", "reset_stale_dropdowns.py",
               "set_paste_defaults.py", "order_dropdowns.py",
               "allow_blank.py", "require_shape.py",
               "limit_vertical_habitats.py", "style_enhanced_trees.py",
               "drop_to_be_created.py", "set_uuid_policies.py")
VERTICAL_BROAD_HABITATS = ["Intertidal hard structures", "Urban"]
NO_CHANGE = "no change needed"

FEATURE_UUID = "feature_uuid"
NEW_UUID = "uuid('WithoutBraces')"
DEFAULT_VALUE_POLICY = "DefaultValue"
# QgsFieldConstraints: ConstraintUnique = 2.
UNIQUE_CONSTRAINT = 2
# Every BNG Service project: the template and the two copies built from it.
SERVICE_PROJECTS = (
    support.SERVICE_PROJECT,
    support.TEMPLATES_DIR / "bng-service-labels"
    / "BNG Service Habitat Mapping - Labels.qgz",
    support.TEMPLATES_DIR / "bng-service-ukhab"
    / "BNG Service Habitat Mapping - UKHab symbology.qgz",
)


def data_layers():
    names = [RED_LINE]
    for kind in KINDS:
        names += [f"{kind} {BASELINE}", f"{kind} {POST}"]
    return names


def read_project_xml(path):
    with zipfile.ZipFile(path) as archive:
        qgs = [name for name in archive.namelist() if name.endswith(".qgs")]
        return archive.read(qgs[0]).decode("utf-8")


class Layer:
    """The settings of one map layer, keyed by field name."""

    def __init__(self, element):
        self.element = element
        self.id = element.findtext("id")
        self.widgets = {
            field.get("name"): field.find("editWidget")
            for field in element.iterfind("fieldConfiguration/field")}
        self.defaults = {d.get("field"): d
                         for d in element.iterfind("defaults/default")}
        self.editable = {f.get("name"): f.get("editable")
                         for f in element.iterfind("editable/field")}
        self.constraints = {
            c.get("field"): c
            for c in element.iterfind("constraints/constraint")}
        self.constraint_expressions = {
            c.get("field"): c.get("exp")
            for c in element.iterfind("constraintExpressions/constraint")}
        self.columns = {
            c.get("name"): c
            for c in element.iterfind("attributetableconfig/columns/column")
            if c.get("name")}
        self.split_policies = {
            p.get("field"): p.get("policy")
            for p in element.iterfind("splitPolicies/policy")}
        self.duplicate_policies = {
            p.get("field"): p.get("policy")
            for p in element.iterfind("duplicatePolicies/policy")}
        self.alias_indexes = [int(a.get("index"))
                              for a in element.iterfind("aliases/alias")]
        self.aliases = {a.get("field"): a.get("name")
                        for a in element.iterfind("aliases/alias")}
        self.data_defined_editable = {}
        for field in element.iterfind("dataDefinedFieldProperties/field"):
            for option in field.iter("Option"):
                if option.get("name") == "dataDefinedEditable":
                    expression = [o.get("value") for o in option
                                  if o.get("name") == "expression"]
                    self.data_defined_editable[field.get("name")] = (
                        expression[0] if expression else None)

    def default(self, field):
        element = self.defaults[field]
        return element.get("expression"), element.get("applyOnUpdate")

    def widget_type(self, field):
        return self.widgets[field].get("type")


def value_map_values(widget):
    return [option.get("value")
            for option in widget.iterfind(
                "config/Option/Option[@name='map']/Option/Option")]


def widget_options(widget):
    return {option.get("name"): option.get("value")
            for option in widget.iter("Option") if option.get("name")}


class ProjectXmlTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.xml = read_project_xml(support.SERVICE_PROJECT)
        root = ET.fromstring(cls.xml)
        cls.layers = {element.findtext("layername"): Layer(element)
                      for element in root.iter("maplayer")}

    def layer(self, kind, stage):
        return self.layers[f"{kind} {stage}"]

    def each_stage(self, stages=(BASELINE, POST), kinds=KINDS):
        for kind in kinds:
            for stage in stages:
                yield kind, stage, self.layer(kind, stage)

    def test_project_has_every_data_layer(self):
        for name in data_layers():
            with self.subTest(layer=name):
                self.assertIn(name, self.layers)

    def test_vertical_layers_offer_only_vertical_broad_habitats(self):
        for stage in (BASELINE, POST):
            layer = self.layer(VERTICAL, stage)
            with self.subTest(stage=stage):
                self.assertEqual(
                    [NULL_VALUE] + VERTICAL_BROAD_HABITATS,
                    value_map_values(
                        layer.widgets["Baseline Broad Habitat Type"]))
        proposed = widget_options(self.layer(VERTICAL, POST).widgets[
            "Proposed Broad Habitat Type"])
        self.assertTrue(proposed["FilterExpression"].endswith(
            "\"New\" IN ('Intertidal hard structures','Urban')"))

    def test_area_layers_do_not_offer_a_vertical_only_broad_habitat(self):
        """Intertidal hard structures are all counted by vertical area."""
        for stage in (BASELINE, POST):
            layer = self.layer(AREA, stage)
            with self.subTest(stage=stage):
                offered = value_map_values(
                    layer.widgets["Baseline Broad Habitat Type"])
                self.assertNotIn("Intertidal hard structures", offered)
                self.assertIn("Urban", offered)
        proposed = widget_options(self.layer(AREA, POST).widgets[
            "Proposed Broad Habitat Type"])
        self.assertTrue(proposed["FilterExpression"].endswith(
            "NOT (\"New\" IN ('Intertidal hard structures'))"))

    def test_parent_checksum_is_gone_from_the_project(self):
        self.assertNotIn("parent_checksum", self.xml)

    def test_every_value_map_offers_a_blank(self):
        for name in data_layers():
            layer = self.layers[name]
            for field, widget in layer.widgets.items():
                if widget.get("type") != VALUE_MAP:
                    continue
                with self.subTest(layer=name, field=field):
                    self.assertIn(NULL_VALUE, value_map_values(widget))

    def test_every_value_relation_allows_a_blank(self):
        for name in data_layers():
            layer = self.layers[name]
            for field, widget in layer.widgets.items():
                if widget.get("type") != VALUE_RELATION:
                    continue
                with self.subTest(layer=name, field=field):
                    self.assertEqual("true",
                                     widget_options(widget).get("AllowNull"))

    def test_every_habitat_layer_has_an_editable_comment(self):
        """A free-text field, shown in the table, with nothing filled in."""
        for kind, stage, layer in self.each_stage():
            with self.subTest(layer=f"{kind} {stage}"):
                self.assertIn(COMMENT, layer.widgets)
                self.assertIn(layer.widget_type(COMMENT), ("", "TextEdit"))
                self.assertNotEqual(LOCKED, layer.editable.get(COMMENT))
                self.assertEqual(("", "0"), layer.default(COMMENT))
                self.assertEqual("0", layer.columns[COMMENT].get("hidden"))
                self.assertEqual(sorted(layer.alias_indexes),
                                 layer.alias_indexes)

    def test_distinctiveness_is_locked_and_looked_up(self):
        for kind, stage, layer in self.each_stage(kinds=WITH_DISTINCTIVENESS):
            prefixes = ("Baseline",) if stage == BASELINE else (
                "Baseline", "Proposed")
            for prefix in prefixes:
                field = f"{prefix} Distinctiveness"
                with self.subTest(layer=f"{kind} {stage}", field=field):
                    self.assertEqual(LOCKED, layer.editable[field])
                    expression, on_update = layer.default(field)
                    self.assertIn("aggregate(layer:=", expression)
                    self.assertEqual(APPLY_ON_UPDATE, on_update)

    def test_area_and_vertical_area_are_hectares(self):
        """QGIS measures an area habitat; the surveyor estimates a face, in
        the same unit, the Metric's."""
        for kind, stage, layer in self.each_stage(kinds=(AREA, VERTICAL)):
            with self.subTest(layer=f"{kind} {stage}"):
                self.assertEqual("Area (ha)", layer.aliases["Area"])

    def test_trees_have_no_distinctiveness(self):
        for _kind, _stage, layer in self.each_stage(kinds=(TREE,)):
            self.assertNotIn("Baseline Distinctiveness", layer.widgets)

    def test_baseline_significance_is_locked_at_low(self):
        for kind, _stage, layer in self.each_stage(stages=(BASELINE,)):
            with self.subTest(layer=kind):
                self.assertEqual(LOCKED, layer.editable[BASELINE_SIGNIFICANCE])
                self.assertEqual(("'Low'", APPLY_ON_UPDATE),
                                 layer.default(BASELINE_SIGNIFICANCE))

    def test_post_baseline_significance_is_low_only_with_a_baseline_part(self):
        for kind, _stage, layer in self.each_stage(stages=(POST,)):
            column = BASELINE_TYPE[kind]
            expected = (f'if("{column}" IS NULL OR "{column}" IN '
                        "('To be created', 'N/A'), NULL, 'Low')")
            with self.subTest(layer=kind):
                self.assertEqual(LOCKED, layer.editable[BASELINE_SIGNIFICANCE])
                self.assertEqual((expected, APPLY_ON_UPDATE),
                                 layer.default(BASELINE_SIGNIFICANCE))

    def test_spatial_risk_is_locked_at_not_applicable(self):
        for kind, _stage, layer in self.each_stage(stages=(POST,)):
            with self.subTest(layer=kind):
                self.assertEqual(LOCKED, layer.editable[SPATIAL_RISK])
                self.assertEqual(("'N/A'", APPLY_ON_UPDATE),
                                 layer.default(SPATIAL_RISK))

    def test_proposed_significance_defaults_low_and_low_when_retained(self):
        for kind, _stage, layer in self.each_stage(stages=(POST,)):
            with self.subTest(layer=kind):
                self.assertEqual(EDITABLE,
                                 layer.editable[PROPOSED_SIGNIFICANCE])
                self.assertEqual(
                    (PROPOSED_SIGNIFICANCE_DEFAULT, APPLY_ON_UPDATE),
                    layer.default(PROPOSED_SIGNIFICANCE))

    def test_proposed_significance_is_greyed_out_when_retained(self):
        for kind, _stage, layer in self.each_stage(stages=(POST,)):
            with self.subTest(layer=kind):
                self.assertEqual(
                    PROPOSED_SIGNIFICANCE_EDITABLE,
                    layer.data_defined_editable.get(PROPOSED_SIGNIFICANCE))

    def test_proposed_significance_offers_only_low_and_high(self):
        for kind, _stage, layer in self.each_stage(
                stages=(POST,), kinds=WITH_VALUE_MAP_SIGNIFICANCE):
            with self.subTest(layer=kind):
                widget = layer.widgets[PROPOSED_SIGNIFICANCE]
                self.assertEqual(VALUE_MAP, widget.get("type"))
                self.assertEqual([NULL_VALUE, "Low", "High"],
                                 value_map_values(widget))
        for kind in (HEDGE, WATER, TREE):
            layer = self.layer(kind, POST)
            with self.subTest(layer=kind):
                options = widget_options(layer.widgets[PROPOSED_SIGNIFICANCE])
                self.assertEqual(VALUE_RELATION,
                                 layer.widget_type(PROPOSED_SIGNIFICANCE))
                self.assertEqual("", options["FilterExpression"])
                self.assertIn("Strategic Significance", options["LayerName"])

    def test_timing_dropdowns_offer_years_only(self):
        for kind, _stage, layer in self.each_stage(stages=(POST,)):
            for field in TIMING[kind]:
                with self.subTest(layer=kind, field=field):
                    widget = layer.widgets[field]
                    self.assertEqual(VALUE_MAP, widget.get("type"))
                    self.assertEqual([NULL_VALUE, *YEAR_VALUES],
                                     value_map_values(widget))

    def test_timing_fields_allow_only_one_of_advance_and_delay(self):
        for kind, _stage, layer in self.each_stage(stages=(POST,)):
            advance, delay = TIMING[kind]
            for field, other in ((advance, delay), (delay, advance)):
                with self.subTest(layer=kind, field=field):
                    expected = (
                        advance_default(kind, advance, delay)
                        if field == advance else
                        only_one_timing(field, other))
                    self.assertEqual((expected, APPLY_ON_UPDATE),
                                     layer.default(field))
                    self.assertEqual(
                        f'coalesce("{other}", \'0\') NOT IN '
                        f'({YEARS_ABOVE_ZERO})',
                        layer.data_defined_editable.get(field))

    def test_30_plus_outside_a_degraded_row_gets_a_warning(self):
        for kind, _stage, layer in self.each_stage(
                stages=(POST,), kinds=tuple(DEGRADED_TYPES)):
            advance = TIMING[kind][0]
            with self.subTest(layer=kind):
                constraint = layer.constraints[advance]
                flags = int(constraint.get("constraints"))
                self.assertTrue(flags & EXPRESSION_CONSTRAINT)
                self.assertEqual(SOFT, constraint.get("exp_strength"))
                self.assertEqual(
                    f'coalesce("{advance}", \'\') <> \'30+\' OR '
                    f'({degraded(kind)})',
                    layer.constraint_expressions[advance])

    def test_data_layers_refuse_a_row_with_no_shape(self):
        for name in data_layers():
            field = "Site Name" if name == RED_LINE else "Habitat Ref"
            layer = self.layers[name]
            with self.subTest(layer=name):
                constraint = layer.constraints[field]
                flags = int(constraint.get("constraints"))
                self.assertTrue(flags & EXPRESSION_CONSTRAINT)
                self.assertEqual(HARD, constraint.get("exp_strength"))
                self.assertEqual(SHAPE_EXPRESSION,
                                 layer.constraint_expressions[field])

    def test_irreplaceable_habitat_fills_itself_from_its_list(self):
        list_id = self.layers[IRREPLACEABLE_LIST_LAYER].id
        for stage in (BASELINE, POST):
            layer = self.layer(AREA, stage)
            with self.subTest(stage=stage):
                expression, on_update = layer.default(IRREPLACEABLE)
                self.assertIn(list_id, expression)
                self.assertIn("array_length", expression)
                self.assertEqual(APPLY_ON_UPDATE, on_update)


    def test_trees_offer_yes_no_or_blank_for_irreplaceable(self):
        for stage in (BASELINE, POST):
            layer = self.layer(TREE, stage)
            with self.subTest(stage=stage):
                self.assertEqual(VALUE_MAP, layer.widget_type(IRREPLACEABLE))
                self.assertEqual(
                    [NULL_VALUE, "Yes", "No"],
                    value_map_values(layer.widgets[IRREPLACEABLE]))
        self.assertEqual(("", "0"),
                         self.layer(TREE, BASELINE).default(IRREPLACEABLE))

    def test_a_newly_planted_tree_is_not_irreplaceable(self):
        expression, on_update = self.layer(TREE, POST).default(IRREPLACEABLE)
        self.assertTrue(expression.startswith('if(coalesce("Category", '))
        self.assertTrue(expression.endswith(
            "= 'Newly Planted', 'No', \"Irreplaceable Habitat\")"))
        self.assertEqual(APPLY_ON_UPDATE, on_update)


class BaselineUuidTest(unittest.TestCase):
    """No edit in QGIS gives two baseline features the same feature_uuid.

    A post-intervention row names its parent by feature_uuid, and the
    service refuses a baseline that holds one twice. QGIS fills a split part
    and a duplicated or pasted feature from the policies and the unique
    constraint, not only from the default (set_uuid_policies.py).
    """

    @classmethod
    def setUpClass(cls):
        cls.projects = {}
        for path in SERVICE_PROJECTS:
            root = ET.fromstring(read_project_xml(path))
            cls.projects[path.name] = {
                element.findtext("layername"): Layer(element)
                for element in root.iter("maplayer")}

    def each_baseline_layer(self):
        for project, layers in self.projects.items():
            for kind in KINDS:
                yield project, kind, layers[f"{kind} {BASELINE}"]

    def test_a_drawn_feature_gets_a_new_uuid(self):
        for project, kind, layer in self.each_baseline_layer():
            with self.subTest(project=project, layer=kind):
                self.assertEqual((NEW_UUID, "0"), layer.default(FEATURE_UUID))
                self.assertEqual(LOCKED, layer.editable[FEATURE_UUID])

    def test_a_split_part_gets_a_new_uuid(self):
        for project, kind, layer in self.each_baseline_layer():
            with self.subTest(project=project, layer=kind):
                self.assertEqual(DEFAULT_VALUE_POLICY,
                                 layer.split_policies[FEATURE_UUID])

    def test_a_duplicated_feature_gets_a_new_uuid(self):
        """Duplicate Feature, and a paste into the layer it was copied from."""
        for project, kind, layer in self.each_baseline_layer():
            with self.subTest(project=project, layer=kind):
                self.assertEqual(DEFAULT_VALUE_POLICY,
                                 layer.duplicate_policies[FEATURE_UUID])

    def test_a_pasted_uuid_the_layer_holds_is_replaced(self):
        """A paste from elsewhere; soft, so an older file still saves."""
        for project, kind, layer in self.each_baseline_layer():
            with self.subTest(project=project, layer=kind):
                constraint = layer.constraints[FEATURE_UUID]
                flags = int(constraint.get("constraints"))
                self.assertTrue(flags & UNIQUE_CONSTRAINT)
                self.assertEqual(SOFT, constraint.get("unique_strength"))

    def test_post_intervention_parts_keep_their_parent(self):
        """A split post-intervention row still continues the same parent."""
        for project, layers in self.projects.items():
            for kind in KINDS:
                layer = layers[f"{kind} {POST}"]
                with self.subTest(project=project, layer=kind):
                    self.assertNotIn(FEATURE_UUID, layer.widgets)
                    self.assertEqual("Duplicate",
                                     layer.split_policies["parent_uuid"])
                    self.assertEqual("Duplicate",
                                     layer.duplicate_policies["parent_uuid"])


class SetUuidPoliciesTest(unittest.TestCase):
    """set_uuid_policies.py changes only what it owns."""

    @classmethod
    def setUpClass(cls):
        cls.tool = _uuid_policies_tool()
        cls.xml = read_project_xml(support.SERVICE_PROJECT)

    def test_an_old_project_is_set_and_a_second_run_changes_nothing(self):
        old = _with_old_uuid_settings(self.xml)
        for now, _before, _count in UUID_SETTINGS:
            self.assertNotIn(now, old)
        new, changed, errors = self.tool.rewrite(old)
        self.assertEqual([], errors)
        self.assertEqual(len(KINDS), len(changed))
        self.assertEqual(self.xml, new)
        self.assertEqual((self.xml, [], []), self.tool.rewrite(new))

    def test_a_policy_someone_chose_is_not_replaced(self):
        chosen = self.xml.replace(
            '<policy policy="DefaultValue" field="feature_uuid"/>',
            '<policy policy="UnsetField" field="feature_uuid"/>', 1)
        _new, _changed, errors = self.tool.rewrite(chosen)
        self.assertEqual(1, len(errors))
        self.assertIn("UnsetField", errors[0])


def _uuid_policies_tool():
    sys.path.insert(0, str(support.TOOLS_DIR))
    import set_uuid_policies
    return set_uuid_policies


# What set_uuid_policies.py writes on each baseline layer, and what was
# there before it: (now, before, how many in the project).
UUID_SETTINGS = (
    ('<policy policy="DefaultValue" field="feature_uuid"/>',
     '<policy policy="Duplicate" field="feature_uuid"/>',
     2 * len(KINDS)),
    ('constraints="2" unique_strength="2" notnull_strength="0" '
     'field="feature_uuid"',
     'constraints="0" unique_strength="0" notnull_strength="0" '
     'field="feature_uuid"',
     len(KINDS)),
)


def _with_old_uuid_settings(xml):
    """The project as it was before set_uuid_policies.py ran on it.

    Each setting must be found as often as there are places for it, so a
    project saved with its attributes in another order fails here, not in
    a test that would then prove nothing.
    """
    for now, before, count in UUID_SETTINGS:
        if xml.count(now) != count:
            raise AssertionError(
                f"expected {count} of {now!r}, found {xml.count(now)}")
        xml = xml.replace(now, before)
    return xml


class SetUuidPoliciesCommandTest(support.TempDirTestCase):
    """The command writes a project only when it is asked to and can."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tool = _uuid_policies_tool()
        cls.xml = read_project_xml(support.SERVICE_PROJECT)

    def project(self, name, xml):
        """A copy of the template project holding `xml`, in its own folder."""
        folder = self.tmp / name
        folder.mkdir()
        path = folder / "project.qgz"
        with zipfile.ZipFile(support.SERVICE_PROJECT) as source, \
                zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as out:
            for entry in source.namelist():
                data = source.read(entry)
                if entry.endswith(".qgs"):
                    data = xml.encode("utf-8")
                out.writestr(entry, data)
        return path

    def run_tool(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            return self.tool.main([str(arg) for arg in argv])

    def assert_untouched(self, path, before):
        self.assertEqual(before, path.read_bytes())
        self.assertEqual([path.name],
                         sorted(entry.name for entry in path.parent.iterdir()))

    def test_check_reports_old_settings_and_writes_nothing(self):
        path = self.project("check", _with_old_uuid_settings(self.xml))
        before = path.read_bytes()
        self.assertEqual(1, self.run_tool(self.tool.CHECK, path))
        self.assert_untouched(path, before)

    def test_a_policy_someone_chose_stops_the_write(self):
        chosen = _with_old_uuid_settings(self.xml).replace(
            '<policy policy="Duplicate" field="feature_uuid"/>',
            '<policy policy="UnsetField" field="feature_uuid"/>', 1)
        path = self.project("chosen", chosen)
        before = path.read_bytes()
        self.assertEqual(1, self.run_tool(path))
        self.assert_untouched(path, before)

    def test_old_settings_are_written_with_a_backup(self):
        path = self.project("write", _with_old_uuid_settings(self.xml))
        before = path.read_bytes()
        self.assertEqual(0, self.run_tool(path))
        self.assertEqual(self.xml, read_project_xml(path))
        backups = [entry for entry in path.parent.iterdir()
                   if entry.name.startswith("project.qgz.backup-")]
        self.assertEqual(1, len(backups))
        self.assertEqual(before, backups[0].read_bytes())


class MaintenanceToolCheckTest(support.TempDirTestCase):
    """Each tool reports "no change needed" on a template that is in step."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.template = cls.tmp / "bng-service"
        shutil.copytree(support.SERVICE_TEMPLATE_DIR, cls.template)
        cls.project = cls.template / support.SERVICE_PROJECT.name

    def test_each_generated_setting_is_in_step(self):
        for tool in CHECK_TOOLS:
            with self.subTest(tool=tool):
                result = support.run_python(support.TOOLS_DIR / tool,
                                            "--check", self.project)
                self.assertEqual(0, result.returncode,
                                 support.describe(result))
                self.assertIn(NO_CHANGE, result.stdout)

    def test_check_writes_nothing(self):
        before = self.project.read_bytes()
        support.run_python(support.TOOLS_DIR / CHECK_TOOLS[0], "--check",
                           self.project)
        self.assertEqual(before, self.project.read_bytes())
        backups = list(self.template.glob("*.backup-*"))
        self.assertEqual([], backups)


if __name__ == "__main__":
    unittest.main()
