"""The template's field rules, as QGIS itself applies them.

These run with PyQGIS, inside the official qgis/qgis Docker image (see
tests_qgis/README.md). Each test works on a fresh copy of
templates/bng-service, so the template itself is never written.
"""
import csv
import os
import shutil
import sys
import tempfile
import unittest

from qgis.core import (Qgis, QgsApplication, QgsFeature, QgsFeatureRequest,
                       QgsFieldConstraints, QgsFields, QgsGeometry,
                       QgsLineString,
                       QgsPoint, QgsProject, QgsVectorLayerUtils)
from qgis.gui import (QgsAttributeEditorContext, QgsAttributeForm, QgsGui,
                      QgsEditorWidgetWrapper)
from qgis.PyQt import QtWidgets
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QComboBox
import qgis.utils

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE_DIR = os.path.join(REPO, "templates", "bng-service")
PROJECT_NAME = "BNG Service Habitat Mapping.qgz"
TOOLS_DIR = os.path.join(REPO, "development", "tools")

sys.path.insert(0, TOOLS_DIR)
from run_actions_headless import FakeIface, FakeProgress, load_action  # noqa: E402

AREA_BASE = "Area Habitats Baseline"
AREA_PI = "Area Habitats Post-Intervention"
HEDGE_BASE = "Hedgerows Baseline"
HEDGE_PI = "Hedgerows Post-Intervention"
TREE_BASE = "Individual Trees Baseline"
TREE_PI = "Individual Trees Post-Intervention"
WATER_BASE = "Watercourses Baseline"
WATER_PI = "Watercourses Post-Intervention"
VERTICAL_BASE = "Vertical Area Habitats Baseline"
VERTICAL_PI = "Vertical Area Habitats Post-Intervention"
# Post-intervention layer -> the baseline layer its rows' parents are on.
BASELINE_OF = {AREA_PI: AREA_BASE, HEDGE_PI: HEDGE_BASE, TREE_PI: TREE_BASE,
               WATER_PI: WATER_BASE, VERTICAL_PI: VERTICAL_BASE}
PARENT_REF = "Parent Ref"
PARENT_UUID = "parent_uuid"
# A parent is drawn this far east of its row, so that no shape of the one is
# the shape of the other, and the paste rules leave the row alone.
PARENT_OFFSET = 10000

REF = "Habitat Ref"
RETENTION = "Retention Category"
PROPOSED_SIG = "Proposed Strategic Significance"
BASELINE_SIG = "Baseline Strategic Significance"
SPATIAL_RISK = "Spatial risk category"
ADVANCE = "Habitat created in advance/years"
DELAY = "Delay in starting habitat creation/years"
TREE_ADVANCE = "Habitat Created/Enhanced in advance/years"
TREE_DELAY = "Delay in starting habitat creation/enhancement in years"

SQUARE = "POLYGON((0 0,100 0,100 100,0 100,0 0))"
OTHER_SQUARE = "POLYGON((200 0,300 0,300 100,200 100,200 0))"
HEDGE_LINE = "LINESTRING(0 0,50 0,100 10)"
TREE_POINT = "POINT(10 10)"

# Unless OGR_SQLITE_JOURNAL is set, QGIS manages a GeoPackage's journal mode
# itself and switches it back as it closes the file. On a file holding the
# template version record (gpkg_metadata), GDAL then logs "ERROR 1:
# sqlite3_get_table(...) failed: unable to open database file" whenever a
# project that edited a layer is closed. The file and its record are
# unharmed. Naming WAL, the mode QGIS uses anyway, skips that switch, so the
# log shows only real errors.
os.environ.setdefault("OGR_SQLITE_JOURNAL", "WAL")

APP = QgsApplication([], True)
APP.initQgis()
QgsGui.editorWidgetRegistry().initEditors()


def is_null(value):
    return value is None or (hasattr(value, "isNull") and value.isNull())


def is_baseline_value(name):
    """A value of a baseline feature, which a post-intervention row reads
    from its parent (template version 1.1)."""
    return name.startswith("Baseline ") or name == "Irreplaceable Habitat"


class TemplateCase(unittest.TestCase):
    """Opens a fresh copy of the template for each test."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bng-template-")
        self.dir = os.path.join(self.tmp, "bng-service")
        shutil.copytree(TEMPLATE_DIR, self.dir)
        self.project = QgsProject.instance()
        self.assertTrue(self.project.read(os.path.join(self.dir, PROJECT_NAME)),
                        "the template project should open")

    def tearDown(self):
        for layer in self.project.mapLayers().values():
            if hasattr(layer, "isEditable") and layer.isEditable():
                layer.rollBack()
        self.project.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def layer(self, name):
        found = self.project.mapLayersByName(name)
        self.assertEqual(len(found), 1, f"one layer named {name!r}")
        return found[0]

    def add(self, layer, wkt, **values):
        """Add a feature as a drawn one would be, with the layer defaults.

        A post-intervention row holds no baseline values: it reads them from
        its parent. Baseline values given for one are put on a new parent,
        saved on the baseline layer, and the row names that parent.
        """
        baseline = {name: value for name, value in values.items()
                    if is_baseline_value(name)
                    and layer.fields().indexOf(name) < 0}
        if baseline and layer.name() in BASELINE_OF:
            values = {name: value for name, value in values.items()
                      if name not in baseline}
            values.update(self.parent(layer.name(), wkt, baseline))
        if not layer.isEditable():
            layer.startEditing()
        index = layer.fields().indexOf
        attributes = {index(name): value for name, value in values.items()}
        geometry = QgsGeometry.fromWkt(wkt) if wkt else QgsGeometry()
        feature = QgsVectorLayerUtils.createFeature(
            layer, geometry, attributes, layer.createExpressionContext())
        self.assertTrue(layer.addFeature(feature))
        return feature.id()

    def parent(self, name, wkt, values):
        """Save a baseline feature holding `values`, away from `wkt`, and
        return the columns that name it as a row's parent."""
        base = self.layer(BASELINE_OF[name])
        ref = f"PARENT-{base.featureCount() + 1}"
        geometry = QgsGeometry.fromWkt(wkt)
        geometry.translate(PARENT_OFFSET, 0)
        self.add(base, geometry.asWkt(), **{REF: ref, **values})
        self.assertTrue(base.commitChanges(), base.commitErrors())
        (parent,) = base.getFeatures(
            QgsFeatureRequest().setFilterExpression(f"\"{REF}\" = '{ref}'"))
        return {PARENT_REF: ref, PARENT_UUID: parent["feature_uuid"]}

    def set_parent(self, layer, fid, name, value):
        """Change one value of the row's parent, and save it."""
        base = self.layer(BASELINE_OF[layer.name()])
        (parent,) = base.getFeatures(QgsFeatureRequest().setFilterExpression(
            f"\"feature_uuid\" = '{self.get(layer, fid)[PARENT_UUID]}'"))
        base.startEditing()
        self.set(base, parent.id(), name, value)
        self.assertTrue(base.commitChanges(), base.commitErrors())

    def set(self, layer, fid, name, value):
        """Change one value, as a cell of the attribute table does."""
        layer.changeAttributeValue(fid, layer.fields().indexOf(name), value)
        return layer.getFeature(fid)

    def get(self, layer, fid):
        return layer.getFeature(fid)


class TheProject(TemplateCase):

    def test_every_layer_is_valid(self):
        invalid = [layer.name() for layer in self.project.mapLayers().values()
                   if not layer.isValid()]
        self.assertEqual(invalid, [])

    def test_the_data_layers_are_empty(self):
        for name in (AREA_BASE, AREA_PI, HEDGE_BASE, HEDGE_PI, TREE_PI):
            self.assertEqual(self.layer(name).featureCount(), 0, name)


class FilledColumns(TemplateCase):

    def test_a_new_post_intervention_row_is_low_and_n_a(self):
        layer = self.layer(AREA_PI)
        row = self.get(layer, self.add(layer, SQUARE, **{REF: "PI-1",
                                                         RETENTION: "Created"}))
        self.assertEqual(row[PROPOSED_SIG], "Low")
        self.assertEqual(row[SPATIAL_RISK], "N/A")

    def test_baseline_significance_is_always_low(self):
        layer = self.layer(AREA_BASE)
        row = self.get(layer, self.add(layer, SQUARE, **{REF: "PR-1"}))
        self.assertEqual(row[BASELINE_SIG], "Low")

    def test_distinctiveness_follows_the_habitat_type(self):
        layer = self.layer(AREA_BASE)
        fid = self.add(layer, SQUARE, **{
            REF: "PR-1", "Baseline Broad Habitat Type": "Grassland",
            "Baseline Habitat Type": "Modified grassland"})
        self.assertEqual(self.get(layer, fid)["Baseline Distinctiveness"], "Low")
        fid = self.add(layer, OTHER_SQUARE, **{
            REF: "PR-2", "Baseline Broad Habitat Type": "Wetland",
            "Baseline Habitat Type": "Blanket bog"})
        self.assertEqual(self.get(layer, fid)["Baseline Distinctiveness"],
                         "V.High")

    def test_a_single_allowed_condition_fills_itself_in(self):
        layer = self.layer(AREA_BASE)
        fid = self.add(layer, SQUARE, **{
            REF: "PR-1", "Baseline Broad Habitat Type": "Urban",
            "Baseline Habitat Type": "Developed land; sealed surface"})
        self.assertEqual(self.get(layer, fid)["Baseline Condition"],
                         "N/A - Other")

    def test_a_choice_of_conditions_is_left_to_the_surveyor(self):
        layer = self.layer(AREA_BASE)
        fid = self.add(layer, SQUARE, **{
            REF: "PR-1", "Baseline Broad Habitat Type": "Grassland",
            "Baseline Habitat Type": "Modified grassland"})
        self.assertTrue(is_null(self.get(layer, fid)["Baseline Condition"]))

    def test_irreplaceable_habitat_fills_itself_in(self):
        layer = self.layer(AREA_BASE)
        bog = self.add(layer, SQUARE, **{
            REF: "PR-1", "Baseline Broad Habitat Type": "Wetland",
            "Baseline Habitat Type": "Blanket bog"})
        grass = self.add(layer, OTHER_SQUARE, **{
            REF: "PR-2", "Baseline Broad Habitat Type": "Grassland",
            "Baseline Habitat Type": "Modified grassland"})
        self.assertEqual(self.get(layer, bog)["Irreplaceable Habitat"], "Yes")
        self.assertEqual(self.get(layer, grass)["Irreplaceable Habitat"], "No")


class RetainedSignificance(TemplateCase):

    def test_a_retained_row_cannot_be_high(self):
        layer = self.layer(AREA_PI)
        fid = self.add(layer, SQUARE, **{REF: "PI-1", RETENTION: "Retained"})
        self.assertEqual(self.set(layer, fid, PROPOSED_SIG, "High")[PROPOSED_SIG],
                         "Low")

    def test_a_retained_row_cannot_be_blank(self):
        layer = self.layer(AREA_PI)
        fid = self.add(layer, SQUARE, **{REF: "PI-1", RETENTION: "Retained"})
        self.assertEqual(self.set(layer, fid, PROPOSED_SIG, None)[PROPOSED_SIG],
                         "Low")

    def test_a_created_row_can_be_high(self):
        layer = self.layer(AREA_PI)
        fid = self.add(layer, SQUARE, **{REF: "PI-1", RETENTION: "Created"})
        self.assertEqual(self.set(layer, fid, PROPOSED_SIG, "High")[PROPOSED_SIG],
                         "High")


class AdvanceOrDelay(TemplateCase):

    def assert_not_both(self, layer, fid, advance, delay):
        row = self.get(layer, fid)
        above = [name for name in (advance, delay)
                 if not is_null(row[name]) and row[name] != "0"]
        self.assertLessEqual(len(above), 1,
                             f"advance={row[advance]} delay={row[delay]}")

    def test_a_table_cell_cannot_set_both(self):
        for name, wkt, advance, delay in (
                (AREA_PI, SQUARE, ADVANCE, DELAY),
                (HEDGE_PI, HEDGE_LINE, ADVANCE, DELAY),
                (TREE_PI, TREE_POINT, TREE_ADVANCE, TREE_DELAY)):
            with self.subTest(layer=name):
                layer = self.layer(name)
                fid = self.add(layer, wkt, **{REF: "PI-1"})
                self.set(layer, fid, delay, "5")
                self.set(layer, fid, advance, "4")
                self.assert_not_both(layer, fid, advance, delay)

    def stored(self, name, wkt, values, ref="PI-1"):
        """A saved row holding `values` as an older file would, past the
        template's rules, then opened for editing."""
        layer = self.layer(name)
        self.add(layer, wkt, **{REF: ref})
        self.assertTrue(layer.commitChanges(), layer.commitErrors())
        (fid,) = [f.id() for f in layer.getFeatures() if f[REF] == ref]
        index = layer.fields().indexOf
        self.assertTrue(layer.dataProvider().changeAttributeValues(
            {fid: {index(column): value for column, value in values.items()}}))
        layer.reload()
        row = self.get(layer, fid)
        for column, value in values.items():
            self.assertEqual(row[column], value)
        layer.startEditing()
        return layer, fid

    def test_an_old_text_value_is_cleared_when_the_row_is_edited(self):
        cases = [(name, column, text)
                 for name in (HEDGE_PI, WATER_PI)
                 for column in (ADVANCE, DELAY)
                 for text in ("N/A", "Habitat already in target condition")]
        for number, (name, column, text) in enumerate(cases):
            with self.subTest(layer=name, column=column, text=text):
                layer, fid = self.stored(name, HEDGE_LINE, {column: text},
                                         ref=f"PI-{number}")
                self.set(layer, fid, COMMENT, NOTE)
                self.assertTrue(layer.commitChanges(), layer.commitErrors())
                row = self.get(layer, fid)
                self.assertTrue(is_null(row[column]), row[column])
                self.assertEqual(row[COMMENT], NOTE)

    def test_an_old_text_value_does_not_blank_a_year_beside_it(self):
        # Text is not a year above 0, so the other column keeps its year.
        for name in (HEDGE_PI, WATER_PI):
            with self.subTest(layer=name):
                layer, fid = self.stored(name, HEDGE_LINE,
                                         {ADVANCE: "N/A", DELAY: "5"})
                self.set(layer, fid, COMMENT, NOTE)
                self.assertTrue(layer.commitChanges(), layer.commitErrors())
                row = self.get(layer, fid)
                self.assertTrue(is_null(row[ADVANCE]), row[ADVANCE])
                self.assertEqual(row[DELAY], "5")

    def test_a_value_beside_a_zero_is_kept(self):
        # Once advance is above 0, the delay is stored blank: a 0 there
        # becomes NULL, which the Metric reads the same way.
        layer = self.layer(AREA_PI)
        fid = self.add(layer, SQUARE, **{REF: "PI-1"})
        self.set(layer, fid, DELAY, "0")
        row = self.set(layer, fid, ADVANCE, "3")
        self.assertEqual(row[ADVANCE], "3")
        self.assertTrue(is_null(row[DELAY]) or row[DELAY] == "0")


GRASSLAND = {"Baseline Broad Habitat Type": "Grassland",
             "Baseline Habitat Type": "Modified grassland",
             "Baseline Condition": "Moderate",
             "Proposed Broad Habitat Type": "Grassland",
             "Proposed Habitat Type": "Modified grassland"}
GREEN_WALL = {"Baseline Broad Habitat Type": "Urban",
              "Baseline Habitat Type": "Facade-bound green wall",
              "Baseline Condition": "Good",
              "Proposed Broad Habitat Type": "Urban",
              "Proposed Habitat Type": "Facade-bound green wall"}
NATIVE_HEDGE = {"Baseline Hedge Type": "Native hedgerow",
                "Baseline Condition": "Good",
                "Proposed Hedge Type": "Native hedgerow"}
DITCH = {"Baseline River Type": "Ditches",
         "Baseline Condition": "Moderate",
         "Proposed River Type": "Ditches"}
THIRTY_PLUS = "30+"
PROPOSED_CONDITION = "Proposed Condition"
WORSE = "Poor"


class DegradedAdvance(TemplateCase):
    """A habitat whose condition gets worse is created 30+ years in advance.

    The Metric team asks for an area habitat or a hedge that gets worse to be
    recorded as Created, in the same habitat type and a worse condition, with
    30 or more years
    created in advance. The template fills that in, and the surveyor can pick
    another value. A 30+ on any other row is kept, but the form warns: one
    left behind would credit the habitat with gains it has not made.
    Watercourses follow the Metric's own rules, so they get no default.
    """

    def degrade(self, name, wkt, values, condition=WORSE):
        """Copy a row, set it to Created, then set its Proposed Condition."""
        layer = self.layer(name)
        fid = self.add(layer, wkt, **{REF: "PI-1", RETENTION: "Retained",
                                      **values})
        self.assertTrue(is_null(self.get(layer, fid)[ADVANCE]))
        self.set(layer, fid, RETENTION, "Created")
        row = self.set(layer, fid, PROPOSED_CONDITION, condition)
        self.assertEqual(row[PROPOSED_CONDITION], condition)
        return layer, fid, row

    def test_a_worse_area_habitat_or_hedge_is_30_plus_years_in_advance(self):
        # Vertical area habitats follow the area habitat rules.
        for name, wkt, values in ((AREA_PI, SQUARE, GRASSLAND),
                                  (VERTICAL_PI, HEDGE_LINE, GREEN_WALL),
                                  (HEDGE_PI, HEDGE_LINE, NATIVE_HEDGE)):
            with self.subTest(layer=name):
                _layer, _fid, row = self.degrade(name, wkt, values)
                self.assertEqual(row[ADVANCE], THIRTY_PLUS)

    def test_the_same_or_a_better_condition_gets_no_default(self):
        # Grassland stripped for temporary works and reseeded, in its
        # baseline condition or better, is a new creation, not a habitat
        # that gets worse, and keeps its temporal risk.
        for condition in ("Moderate", "Good"):
            with self.subTest(condition=condition):
                _layer, _fid, row = self.degrade(AREA_PI, SQUARE, GRASSLAND,
                                                 condition)
                self.assertTrue(is_null(row[ADVANCE]))

    def test_a_condition_with_no_rank_gets_no_default(self):
        layer = self.layer(AREA_PI)
        sealed = {"Baseline Broad Habitat Type": "Urban",
                  "Baseline Habitat Type": "Developed land; sealed surface",
                  "Baseline Condition": "N/A - Other",
                  "Proposed Broad Habitat Type": "Urban",
                  "Proposed Habitat Type": "Developed land; sealed surface"}
        fid = self.add(layer, SQUARE, **{REF: "PI-1", RETENTION: "Created",
                                         PROPOSED_CONDITION: "N/A - Other",
                                         **sealed})
        self.assertTrue(is_null(self.get(layer, fid)[ADVANCE]))

    def warns(self, layer, fid):
        """The soft constraint on the years created in advance fails."""
        valid, _errors = QgsVectorLayerUtils.validateAttribute(
            layer, self.get(layer, fid), layer.fields().indexOf(ADVANCE),
            QgsFieldConstraints.ConstraintStrengthSoft)
        return not valid

    def test_a_worse_row_has_no_warning(self):
        layer, fid, _row = self.degrade(HEDGE_PI, HEDGE_LINE, NATIVE_HEDGE)
        self.assertFalse(self.warns(layer, fid))

    def test_a_30_plus_left_behind_is_kept_with_a_warning(self):
        # A row set back, for example to Enhanced, to another type, or to
        # the baseline condition, keeps the 30+ the template filled in. It
        # can still be saved, but the form warns beside it.
        changes = ((RETENTION, "Enhanced"),
                   ("Proposed Habitat Type", "Other neutral grassland"),
                   (PROPOSED_CONDITION, "Moderate"))
        for column, value in changes:
            with self.subTest(change=column):
                layer, fid, _row = self.degrade(AREA_PI, SQUARE, GRASSLAND)
                row = self.set(layer, fid, column, value)
                self.assertEqual(row[ADVANCE], THIRTY_PLUS)
                self.assertTrue(self.warns(layer, fid))

    def test_a_30_plus_the_surveyor_picks_elsewhere_is_kept_with_a_warning(
            self):
        layer = self.layer(AREA_PI)
        fid = self.add(layer, SQUARE, **{REF: "PI-1", RETENTION: "Created",
                                         "Proposed Broad Habitat Type":
                                         "Grassland",
                                         "Proposed Habitat Type":
                                         "Modified grassland"})
        row = self.set(layer, fid, ADVANCE, THIRTY_PLUS)
        self.assertEqual(row[ADVANCE], THIRTY_PLUS)
        self.assertTrue(self.warns(layer, fid))

    def test_the_surveyor_can_pick_another_value(self):
        layer, fid, _row = self.degrade(HEDGE_PI, HEDGE_LINE, NATIVE_HEDGE)
        for value in ("10", "0"):
            with self.subTest(value=value):
                self.assertEqual(self.set(layer, fid, ADVANCE, value)[ADVANCE],
                                 value)

    def test_a_delay_takes_its_place(self):
        layer, fid, _row = self.degrade(HEDGE_PI, HEDGE_LINE, NATIVE_HEDGE)
        self.set(layer, fid, ADVANCE, "0")
        row = self.set(layer, fid, DELAY, "5")
        self.assertEqual(row[DELAY], "5")
        self.assertTrue(is_null(row[ADVANCE]) or row[ADVANCE] == "0")

    def test_the_surveyors_own_value_stays_when_the_row_changes(self):
        layer, fid, _row = self.degrade(HEDGE_PI, HEDGE_LINE, NATIVE_HEDGE)
        self.set(layer, fid, ADVANCE, "25")
        self.assertEqual(self.set(layer, fid, RETENTION, "Enhanced")[ADVANCE],
                         "25")

    def test_a_change_of_habitat_type_gets_no_default(self):
        built_on = {**GRASSLAND, "Proposed Broad Habitat Type": "Urban",
                    "Proposed Habitat Type": "Developed land; sealed surface"}
        layer = self.layer(AREA_PI)
        fid = self.add(layer, SQUARE, **{REF: "PI-1", RETENTION: "Created",
                                         **built_on})
        row = self.get(layer, fid)
        self.assertEqual(row["Proposed Habitat Type"],
                         "Developed land; sealed surface")
        self.assertTrue(is_null(row[ADVANCE]))

    def test_a_new_hedge_gets_no_default(self):
        layer = self.layer(HEDGE_PI)
        fid = self.add(layer, HEDGE_LINE, **{
            REF: "PI-1", RETENTION: "Created",
            "Proposed Hedge Type": "Native hedgerow"})
        self.assertTrue(is_null(self.get(layer, fid)[ADVANCE]))

    def test_a_created_existing_watercourse_gets_no_default(self):
        _layer, _fid, row = self.degrade(WATER_PI, HEDGE_LINE, DITCH)
        self.assertTrue(is_null(row[ADVANCE]))


class TheForm(TemplateCase):
    """The attribute form greys out what the surveyor cannot change."""

    def open_form(self, layer, fid):
        form = QgsAttributeForm(layer, layer.getFeature(fid),
                                QgsAttributeEditorContext())
        form.setMode(QgsAttributeEditorContext.SingleEditMode)
        self.addCleanup(form.deleteLater)
        return {w.field().name(): w
                for w in form.findChildren(QgsEditorWidgetWrapper)}

    def pick(self, widgets, name, value):
        widget = widgets[name].widget()
        combo = widget if isinstance(widget, QComboBox) else \
            widget.findChild(QComboBox)
        combo.setCurrentIndex(combo.findData(value))
        APP.processEvents()

    def enabled(self, widgets, name):
        """Whether the surveyor can change the value. QGIS locks a text box
        by making it read-only, and a drop-down by greying it out."""
        widget = widgets[name].widget()
        read_only = getattr(widget, "isReadOnly", lambda: False)()
        return widget.isEnabled() and not read_only

    def test_picking_one_timing_value_greys_out_the_other(self):
        layer = self.layer(AREA_PI)
        widgets = self.open_form(layer, self.add(layer, SQUARE, **{
            REF: "PI-1", RETENTION: "Created"}))
        self.assertTrue(self.enabled(widgets, DELAY))
        self.pick(widgets, ADVANCE, "3")
        self.assertFalse(self.enabled(widgets, DELAY))
        self.pick(widgets, ADVANCE, "0")
        self.assertTrue(self.enabled(widgets, DELAY))

    def test_retained_greys_out_proposed_significance(self):
        layer = self.layer(AREA_PI)
        widgets = self.open_form(layer, self.add(layer, SQUARE, **{
            REF: "PI-1", RETENTION: "Created"}))
        self.assertTrue(self.enabled(widgets, PROPOSED_SIG))
        self.pick(widgets, RETENTION, "Retained")
        self.assertFalse(self.enabled(widgets, PROPOSED_SIG))

    def test_distinctiveness_is_locked(self):
        layer = self.layer(AREA_BASE)
        widgets = self.open_form(layer, self.add(layer, SQUARE, **{REF: "PR-1"}))
        self.assertFalse(self.enabled(widgets, "Baseline Distinctiveness"))
        self.assertFalse(self.enabled(widgets, BASELINE_SIG))


class EveryRowNeedsAShape(TemplateCase):

    def test_a_row_without_a_shape_breaks_a_hard_constraint(self):
        layer = self.layer(AREA_BASE)
        feature = QgsFeature(layer.fields())
        feature[REF] = "PR-1"
        valid, errors = QgsVectorLayerUtils.validateAttribute(
            layer, feature, layer.fields().indexOf(REF))
        self.assertFalse(valid, "a shapeless row should be refused")
        self.assertTrue(any("shape" in error for error in errors), errors)

    def test_a_row_with_a_shape_passes(self):
        layer = self.layer(AREA_BASE)
        feature = QgsFeature(layer.fields())
        feature[REF] = "PR-1"
        feature.setGeometry(QgsGeometry.fromWkt(SQUARE))
        valid, _ = QgsVectorLayerUtils.validateAttribute(
            layer, feature, layer.fields().indexOf(REF))
        self.assertTrue(valid)


class PasteLineage(TemplateCase):
    """A pasted copy of a baseline feature is linked to it."""

    def test_a_pasted_baseline_shape_gets_its_parent(self):
        base = self.layer(AREA_BASE)
        self.add(base, SQUARE, **{
            REF: "PR-1", "Baseline Broad Habitat Type": "Grassland",
            "Baseline Habitat Type": "Modified grassland"})
        self.assertTrue(base.commitChanges())
        parent = next(base.getFeatures())

        pi = self.layer(AREA_PI)
        row = self.get(pi, self.add(pi, SQUARE))
        self.assertEqual(row["Parent Ref"], "PR-1")
        self.assertEqual(row["parent_uuid"], parent["feature_uuid"])
        # The row holds no baseline values: the form shows its parent's.
        self.assertEqual(row["Parent Habitat Type"], "Modified grassland")

    def test_a_new_shape_gets_no_parent(self):
        base = self.layer(AREA_BASE)
        self.add(base, SQUARE, **{REF: "PR-1"})
        self.assertTrue(base.commitChanges())
        pi = self.layer(AREA_PI)
        row = self.get(pi, self.add(pi, OTHER_SQUARE, **{REF: "PI-POND"}))
        self.assertTrue(is_null(row["Parent Ref"]))
        self.assertTrue(is_null(row["parent_uuid"]))


BROAD_OPTIONS = os.path.join(TEMPLATE_DIR, "CSV References", "Habitats",
                             "Habitat Proposed Broad Options.csv")
PROPOSED_BROAD = "Proposed Broad Habitat Type"
PROPOSED_TYPE = "Proposed Habitat Type"
# The area habitat layers leave out the broad habitats whose every habitat
# is a vertical one.
VERTICAL_ONLY = ("Intertidal hard structures",)


def broad_options(key):
    """The broad habitats the list offers under `key`, as version 1.0 did:
    its baseline broad habitat type, then its Retention Category."""
    with open(BROAD_OPTIONS, encoding="utf-8-sig") as handle:
        return sorted({row["New"] for row in csv.DictReader(handle)
                       if row["ID"] == key
                       and row["New"] not in VERTICAL_ONLY})


class ParentBaseline(TemplateCase):
    """A post-intervention row reads its baseline values from its parent
    (template version 1.1), and offers what it offered when it held them."""

    def offered(self, layer, fid, name):
        """The values a drop-down offers the row, as its form lists them."""
        form = QgsAttributeForm(layer, layer.getFeature(fid),
                                QgsAttributeEditorContext())
        form.setMode(QgsAttributeEditorContext.SingleEditMode)
        self.addCleanup(form.deleteLater)
        APP.processEvents()
        (wrapper,) = [w for w in form.findChildren(QgsEditorWidgetWrapper)
                      if w.field().name() == name]
        widget = wrapper.widget()
        combo = widget if isinstance(widget, QComboBox) else \
            widget.findChild(QComboBox)
        return sorted({combo.itemData(i) for i in range(combo.count())
                       if not is_null(combo.itemData(i))})

    def test_a_copied_grassland_offers_the_choices_it_offered(self):
        layer = self.layer(AREA_PI)
        for retention in ("Retained", "Enhanced", "Created"):
            with self.subTest(retention=retention):
                fid = self.add(layer, SQUARE, **{
                    REF: f"PI-{retention}", RETENTION: retention,
                    **GRASSLAND})
                self.assertEqual(broad_options(f"Grassland{retention}"),
                                 self.offered(layer, fid, PROPOSED_BROAD))

    def test_a_new_habitat_with_no_parent_offers_each_value(self):
        layer = self.layer(AREA_PI)
        fid = self.add(layer, OTHER_SQUARE, **{REF: "PI-POND",
                                               RETENTION: "Created"})
        row = self.get(layer, fid)
        self.assertTrue(is_null(row[PARENT_UUID]))
        offered = self.offered(layer, fid, PROPOSED_BROAD)
        self.assertEqual(broad_options("Created"), offered)
        self.assertGreater(len(offered), 10)

    def test_the_form_shows_the_parent_read_only(self):
        layer = self.layer(AREA_PI)
        fid = self.add(layer, SQUARE, **{REF: "PI-1", RETENTION: "Retained",
                                         **GRASSLAND})
        row = self.get(layer, fid)
        self.assertEqual(row["Parent Broad Habitat Type"], "Grassland")
        self.assertEqual(row["Parent Condition"], "Moderate")
        index = layer.fields().indexOf("Parent Condition")
        self.assertEqual(QgsFields.OriginExpression,
                         layer.fields().fieldOrigin(index))
        form = QgsAttributeForm(layer, row, QgsAttributeEditorContext())
        form.setMode(QgsAttributeEditorContext.SingleEditMode)
        self.addCleanup(form.deleteLater)
        (wrapper,) = [w for w in form.findChildren(QgsEditorWidgetWrapper)
                      if w.field().name() == "Parent Condition"]
        widget = wrapper.widget()
        self.assertFalse(widget.isEnabled()
                         and not getattr(widget, "isReadOnly",
                                         lambda: False)())
        columns = {column.name: column.hidden
                   for column in layer.attributeTableConfig().columns()}
        self.assertTrue(columns["Parent Condition"])
        self.assertFalse(any(name.startswith("Baseline ")
                             for name in layer.fields().names()))

    def test_a_split_row_keeps_its_proposed_values(self):
        # QGIS rebuilds each part column by column, and parent_uuid is still
        # blank to the drop-downs before it. Parent Ref already holds the
        # parent, so the parts keep what the row held.
        layer = self.layer(AREA_PI)
        self.add(layer, SQUARE, **{REF: "PI-1", RETENTION: "Retained",
                                   **GRASSLAND})
        self.assertTrue(layer.commitChanges(), layer.commitErrors())
        self.assertTrue(layer.startEditing())
        result, _points = layer.splitFeatures(
            QgsLineString(SPLIT_LINE), preserveCircular=False)
        self.assertEqual(Qgis.GeometryOperationResult.Success, result)
        parts = list(layer.getFeatures())
        self.assertEqual(2, len(parts))
        for part in parts:
            with self.subTest(fid=part.id()):
                self.assertEqual(part[RETENTION], "Retained")
                self.assertEqual(part[PROPOSED_BROAD], "Grassland")
                self.assertEqual(part[PROPOSED_TYPE], "Modified grassland")
                self.assertEqual(part["Parent Habitat Type"],
                                 "Modified grassland")


BASELINE_SHAPES = {
    AREA_BASE: SQUARE,
    "Vertical Area Habitats Baseline": HEDGE_LINE,
    HEDGE_BASE: HEDGE_LINE,
    "Watercourses Baseline": HEDGE_LINE,
    "Individual Trees Baseline": TREE_POINT,
}
UUID = "feature_uuid"
# Crosses the square and both lines, between their first two vertices.
SPLIT_LINE = [QgsPoint(25, -10), QgsPoint(25, 110)]


class BaselineUuids(TemplateCase):
    """No edit gives two baseline features the same feature_uuid.

    The service refuses a baseline that holds one twice, as it cannot tell
    which feature a post-intervention row continues. The measured cases are
    those that copied it before set_uuid_policies.py.
    """

    def saved_feature(self, name):
        layer = self.layer(name)
        self.add(layer, BASELINE_SHAPES[name], **{REF: "B-1"})
        self.assertTrue(layer.commitChanges(), layer.commitErrors())
        self.assertTrue(layer.startEditing())
        return layer, next(layer.getFeatures())

    def uuids(self, layer):
        return [f[UUID] for f in layer.getFeatures()]

    def assert_all_different(self, uuids, count):
        self.assertEqual(count, len(uuids))
        self.assertFalse(any(is_null(u) for u in uuids), uuids)
        self.assertEqual(count, len(set(uuids)), uuids)

    def test_a_split_gives_each_part_its_own_uuid(self):
        for name, wkt in BASELINE_SHAPES.items():
            if wkt == TREE_POINT:
                continue
            with self.subTest(layer=name):
                layer, original = self.saved_feature(name)
                result, _points = layer.splitFeatures(
                    QgsLineString(SPLIT_LINE), preserveCircular=False)
                self.assertEqual(Qgis.GeometryOperationResult.Success, result)
                uuids = self.uuids(layer)
                self.assert_all_different(uuids, 2)
                # The feature that was split keeps its uuid, and with it
                # any post-intervention row that names it.
                self.assertIn(original[UUID], uuids)

    def test_a_duplicate_gets_its_own_uuid(self):
        """Duplicate Feature, and a paste into the layer it came from."""
        for name in BASELINE_SHAPES:
            with self.subTest(layer=name):
                layer, original = self.saved_feature(name)
                copy, _context = QgsVectorLayerUtils.duplicateFeature(
                    layer, original, self.project)
                self.assertEqual(original[REF], copy[REF])
                self.assert_all_different(self.uuids(layer), 2)

    def test_a_paste_from_elsewhere_gets_its_own_uuid(self):
        """Every column of the copied row arrives with it, uuid included."""
        for name in BASELINE_SHAPES:
            with self.subTest(layer=name):
                layer, original = self.saved_feature(name)
                fid = layer.fields().indexOf("fid")
                row = {i: original.attribute(i)
                       for i in range(layer.fields().count()) if i != fid}
                data = QgsVectorLayerUtils.QgsFeatureData(
                    original.geometry(), row)
                pasted = QgsVectorLayerUtils.createFeatures(
                    layer, [data, data], layer.createExpressionContext())
                self.assertTrue(layer.addFeatures(pasted))
                self.assert_all_different(self.uuids(layer), 3)

HABITAT_LAYERS = {
    AREA_BASE: SQUARE, AREA_PI: SQUARE,
    "Vertical Area Habitats Baseline": HEDGE_LINE,
    "Vertical Area Habitats Post-Intervention": HEDGE_LINE,
    HEDGE_BASE: HEDGE_LINE, HEDGE_PI: HEDGE_LINE,
    "Watercourses Baseline": HEDGE_LINE,
    "Watercourses Post-Intervention": HEDGE_LINE,
    "Individual Trees Baseline": TREE_POINT, TREE_PI: TREE_POINT,
}
COMMENT = "Comment"
NOTE = "Hedgehog highway through the fence\nsecond line"


class Comments(TemplateCase):
    """Every habitat layer takes a free-text comment, on either stage."""

    def test_a_comment_is_saved_on_every_habitat_layer(self):
        for name, wkt in HABITAT_LAYERS.items():
            with self.subTest(layer=name):
                layer = self.layer(name)
                self.add(layer, wkt, **{REF: "C-1", COMMENT: NOTE})
                self.assertTrue(layer.commitChanges(), layer.commitErrors())
                saved = [f[COMMENT] for f in layer.getFeatures()]
                self.assertEqual(saved, [NOTE])

    def test_the_comment_starts_blank_and_can_be_edited_in_the_form(self):
        for name, wkt in HABITAT_LAYERS.items():
            with self.subTest(layer=name):
                layer = self.layer(name)
                fid = self.add(layer, wkt, **{REF: "C-1"})
                self.assertTrue(is_null(self.get(layer, fid)[COMMENT]))
                form = QgsAttributeForm(layer, layer.getFeature(fid),
                                        QgsAttributeEditorContext())
                self.addCleanup(form.deleteLater)
                widgets = {w.field().name(): w for w in
                           form.findChildren(QgsEditorWidgetWrapper)}
                widget = widgets[COMMENT].widget()
                self.assertTrue(widget.isEnabled())
                self.assertFalse(getattr(widget, "isReadOnly",
                                         lambda: False)())


EXISTING_TREE = {
    REF: "T-1", "Category": "Existing", "Baseline Tree Size": "Medium",
    "Baseline Tree Type": "Native", "Baseline Rural or Urban Tree": "Rural tree",
    "Baseline Condition": "Moderate",
}
PROPOSED_CONDITION = "Proposed Condition"


class EnhancedTrees(TemplateCase):
    """An existing tree can be enhanced, by improving its condition only."""

    def tree(self, **values):
        layer = self.layer(TREE_PI)
        fid = self.add(layer, TREE_POINT, **{**EXISTING_TREE, **values})
        return layer, fid

    def test_an_existing_tree_can_be_enhanced_to_a_better_condition(self):
        layer, fid = self.tree()
        self.assertEqual(self.set(layer, fid, RETENTION, "Enhanced")[RETENTION],
                         "Enhanced")
        row = self.set(layer, fid, PROPOSED_CONDITION, "Good")
        self.assertEqual(row[PROPOSED_CONDITION], "Good")
        self.assertEqual(row[RETENTION], "Enhanced")

    def test_the_same_condition_is_not_an_enhancement(self):
        layer, fid = self.tree()
        self.set(layer, fid, RETENTION, "Enhanced")
        row = self.set(layer, fid, PROPOSED_CONDITION, "Moderate")
        self.assertTrue(is_null(row[PROPOSED_CONDITION]))

    def test_the_only_better_condition_fills_itself_in(self):
        layer, fid = self.tree(**{"Baseline Condition": "Fairly Good"})
        row = self.set(layer, fid, RETENTION, "Enhanced")
        self.assertEqual(row[PROPOSED_CONDITION], "Good")

    def test_an_enhanced_tree_keeps_its_size(self):
        layer, fid = self.tree()
        self.set(layer, fid, RETENTION, "Enhanced")
        self.assertEqual(self.set(layer, fid, "Proposed Tree Size",
                                  "Medium")["Proposed Tree Size"], "Medium")
        row = self.set(layer, fid, "Proposed Tree Size", "Large")
        self.assertTrue(is_null(row["Proposed Tree Size"]))

    def test_a_newly_planted_tree_cannot_be_enhanced(self):
        layer, fid = self.tree(**{"Category": "Newly Planted",
                                  "Baseline Condition": "N/A"})
        row = self.set(layer, fid, RETENTION, "Enhanced")
        self.assertTrue(is_null(row[RETENTION]))

    def test_a_tree_in_good_condition_cannot_be_enhanced(self):
        # There is no better condition, so Enhanced would leave the
        # Proposed Condition list empty.
        layer, fid = self.tree(**{"Baseline Condition": "Good"})
        row = self.set(layer, fid, RETENTION, "Enhanced")
        self.assertTrue(is_null(row[RETENTION]))
        self.assertEqual(self.set(layer, fid, RETENTION,
                                  "Retained")[RETENTION], "Retained")

    def test_an_irreplaceable_tree_cannot_be_enhanced(self):
        # The Statutory Metric refuses an enhanced irreplaceable tree. The
        # tree reads Irreplaceable Habitat from its parent.
        layer, fid = self.tree(**{"Irreplaceable Habitat": "Yes"})
        row = self.set(layer, fid, RETENTION, "Enhanced")
        self.assertTrue(is_null(row[RETENTION]))
        self.assertEqual(self.set(layer, fid, RETENTION,
                                  "Retained")[RETENTION], "Retained")

    def test_marking_the_parent_irreplaceable_clears_enhanced(self):
        # The row is checked against its parent when it is next edited.
        layer, fid = self.tree()
        self.set(layer, fid, RETENTION, "Enhanced")
        self.set_parent(layer, fid, "Irreplaceable Habitat", "Yes")
        row = self.set(layer, fid, COMMENT, NOTE)
        self.assertEqual(row["Parent Irreplaceable Habitat"], "Yes")
        self.assertTrue(is_null(row[RETENTION]))


class DegradedTrees(TemplateCase):
    """An existing tree whose condition gets worse is Created.

    It stays Existing, keeps its size class, type and setting, may take any
    condition, and is created 30+ years in advance when it is worse, as an
    area habitat that gets worse is (DegradedAdvance).
    """

    def degrade(self, condition=WORSE):
        """A copied tree, its Proposed values the baseline's as the Copy
        button writes them, set to Created and then to `condition`."""
        layer = self.layer(TREE_PI)
        copied = {"Proposed Tree Size": EXISTING_TREE["Baseline Tree Size"],
                  "Proposed Tree Type": EXISTING_TREE["Baseline Tree Type"],
                  "Proposed Rural or Urban Tree":
                      EXISTING_TREE["Baseline Rural or Urban Tree"]}
        fid = self.add(layer, TREE_POINT, **{**EXISTING_TREE, **copied,
                                             RETENTION: "Retained"})
        self.assertEqual(self.set(layer, fid, RETENTION, "Created")[RETENTION],
                         "Created")
        return layer, fid, self.set(layer, fid, PROPOSED_CONDITION, condition)

    def test_a_worse_existing_tree_is_created_30_plus_years_in_advance(self):
        _layer, _fid, row = self.degrade()
        self.assertEqual(row["Category"], "Existing")
        # Created keeps the copied size class and setting: the lists offer
        # them.
        self.assertEqual(row["Proposed Tree Size"], "Medium")
        self.assertEqual(row["Proposed Rural or Urban Tree"], "Rural tree")
        self.assertEqual(row[PROPOSED_CONDITION], WORSE)
        self.assertEqual(row[TREE_ADVANCE], THIRTY_PLUS)

    def test_a_created_existing_tree_keeps_its_size_type_and_setting(self):
        layer, fid, _row = self.degrade()
        for column, own, other in (
                ("Proposed Tree Size", "Medium", "Large"),
                ("Proposed Tree Type", "Native", "Non-native"),
                ("Proposed Rural or Urban Tree", "Rural tree", "Urban tree")):
            with self.subTest(column=column):
                self.assertEqual(self.set(layer, fid, column, own)[column], own)
                self.assertTrue(is_null(self.set(layer, fid, column,
                                                 other)[column]))

    def test_the_same_or_a_better_condition_gets_no_default(self):
        for condition in ("Moderate", "Good"):
            with self.subTest(condition=condition):
                _layer, _fid, row = self.degrade(condition)
                self.assertTrue(is_null(row[TREE_ADVANCE]))

    def test_a_newly_planted_copy_gets_no_default(self):
        # A copy switched to Newly Planted keeps its parent, but the service
        # prices it as planting, so it is no tree that gets worse, even in
        # its parent's setting and a worse condition.
        layer = self.layer(TREE_PI)
        fid = self.add(layer, TREE_POINT, **{
            **EXISTING_TREE, RETENTION: "Retained",
            "Proposed Rural or Urban Tree": "Rural tree"})
        self.set(layer, fid, "Category", "Newly Planted")
        self.set(layer, fid, RETENTION, "Created")
        self.set(layer, fid, "Proposed Rural or Urban Tree", "Rural tree")
        row = self.set(layer, fid, PROPOSED_CONDITION, WORSE)
        self.assertEqual(row["Parent Rural or Urban Tree"], "Rural tree")
        self.assertEqual(row["Proposed Rural or Urban Tree"], "Rural tree")
        self.assertEqual(row[PROPOSED_CONDITION], WORSE)
        self.assertTrue(is_null(row[TREE_ADVANCE]))


IRREPLACEABLE = "Irreplaceable Habitat"


class IrreplaceableTrees(TemplateCase):
    """Ancient and veteran trees are irreplaceable; a planted tree is not."""

    def test_an_existing_tree_is_left_for_the_surveyor(self):
        layer = self.layer(TREE_BASE)
        fid = self.add(layer, TREE_POINT, **{
            key: value for key, value in EXISTING_TREE.items()
            if key != "Category"})
        self.assertTrue(is_null(self.get(layer, fid)[IRREPLACEABLE]))
        self.assertEqual(self.set(layer, fid, IRREPLACEABLE,
                                  "Yes")[IRREPLACEABLE], "Yes")

    def test_a_post_intervention_tree_reads_it_from_its_parent(self):
        layer = self.layer(TREE_PI)
        self.assertLess(layer.fields().indexOf(IRREPLACEABLE), 0)
        fid = self.add(layer, TREE_POINT, **{**EXISTING_TREE,
                                             IRREPLACEABLE: "Yes"})
        self.assertEqual(self.get(layer, fid)["Parent Irreplaceable Habitat"],
                         "Yes")

    def test_a_newly_planted_tree_is_not_irreplaceable(self):
        # It has no parent, so nothing makes it irreplaceable.
        layer = self.layer(TREE_PI)
        fid = self.add(layer, TREE_POINT, **{REF: "TN-1",
                                             "Category": "Newly Planted",
                                             RETENTION: "Created"})
        self.assertTrue(is_null(
            self.get(layer, fid)["Parent Irreplaceable Habitat"]))


class CopyBaselineButton(TemplateCase):
    """The Copy baseline to post-intervention button, run headless."""

    def run_button(self, prefix, layer_name):
        project_path = os.path.join(self.dir, PROJECT_NAME)
        body = load_action(project_path, prefix, layer_name)

        class NoQuestions:
            Yes, No = 1, 0

            @staticmethod
            def question(*_args, **_kwargs):
                return NoQuestions.No

        originals = (QtWidgets.QProgressDialog, QtWidgets.QMessageBox,
                     getattr(qgis.utils, "iface", None))
        QtWidgets.QProgressDialog = FakeProgress
        QtWidgets.QMessageBox = NoQuestions
        qgis.utils.iface = FakeIface()
        try:
            exec(compile(body, "<action>", "exec"), {"__name__": "__action__"})
        finally:
            (QtWidgets.QProgressDialog, QtWidgets.QMessageBox,
             qgis.utils.iface) = originals

    def test_a_copied_tree_can_be_enhanced(self):
        base = self.layer("Individual Trees Baseline")
        self.add(base, TREE_POINT, **{
            REF: "T-1", "Baseline Tree Size": "Medium",
            "Baseline Tree Type": "Native",
            "Baseline Rural or Urban Tree": "Rural tree",
            "Baseline Condition": "Poor",
            "Irreplaceable Habitat": "No"})
        self.assertTrue(base.commitChanges())

        self.run_button("Copy baseline", TREE_PI)

        pi = self.layer(TREE_PI)
        (row,) = pi.getFeatures()
        self.assertEqual(row[RETENTION], "Retained")
        self.assertEqual(row["Parent Irreplaceable Habitat"], "No")
        self.assertTrue(is_null(row[COMMENT]))
        pi.startEditing()
        self.set(pi, row.id(), RETENTION, "Enhanced")
        self.set(pi, row.id(), "Proposed Condition", "Moderate")
        self.set(pi, row.id(), COMMENT, NOTE)
        self.assertTrue(pi.commitChanges(), pi.commitErrors())
        (row,) = pi.getFeatures()
        self.assertEqual((row[RETENTION], row["Proposed Condition"],
                          row["Proposed Tree Size"], row[COMMENT]),
                         ("Enhanced", "Moderate", "Medium", NOTE))

    def test_copy_links_every_baseline_hedge(self):
        base = self.layer(HEDGE_BASE)
        self.add(base, HEDGE_LINE, **{REF: "HR-1",
                                      "Baseline Hedge Type": "Line of trees"})
        self.add(base, "LINESTRING(0 50,100 50)", **{
            REF: "HR-2", "Baseline Hedge Type": "Line of trees"})
        self.assertTrue(base.commitChanges())

        self.run_button("Copy baseline", HEDGE_PI)

        pi = self.layer(HEDGE_PI)
        rows = sorted(pi.getFeatures(), key=lambda f: f[REF])
        self.assertEqual([r["Parent Ref"] for r in rows], ["HR-1", "HR-2"])
        self.assertEqual({r[RETENTION] for r in rows}, {"Retained"})
        uuids = {f["feature_uuid"] for f in base.getFeatures()}
        self.assertEqual({r["parent_uuid"] for r in rows}, uuids)


REF_LIMIT = 99
COMMENT_LIMIT = 999
RED_LINE = "Red Line Boundary"
TYPED = "abcdef"


class TextLimits(TemplateCase):
    """The form stops a typed value at the width its column declares.

    QGIS reads TEXT(99) and TEXT(999) as the field length. Its text editor
    stops at that length, on a single-line field and on Comment alike, so the
    template needs no constraint for it. GDAL itself only warns about a
    longer value, and writes it, so a value from outside the form (a
    converted legacy file, the field calculator) can be longer. The form
    shows it whole, and cuts it to the limit when an edit of the row is
    saved.
    """

    def form_widgets(self, layer, fid):
        form = QgsAttributeForm(layer, layer.getFeature(fid),
                                QgsAttributeEditorContext())
        form.setMode(QgsAttributeEditorContext.SingleEditMode)
        self.addCleanup(form.deleteLater)
        widgets = {w.field().name(): w
                   for w in form.findChildren(QgsEditorWidgetWrapper)}
        return form, widgets

    def type_past(self, layer, fid, name, limit):
        """Fill the field to near its limit, then type past it."""
        form, widgets = self.form_widgets(layer, fid)
        wrapper = widgets[name]
        edit = wrapper.widget()
        wrapper.setValues("x" * (limit - 2), [])
        edit.setFocus()
        edit.end(False)
        QTest.keyClicks(edit, TYPED)
        return form, edit

    def test_the_fields_have_the_declared_lengths(self):
        layer = self.layer(AREA_PI)
        fields = layer.fields()
        self.assertEqual(fields.field(REF).length(), REF_LIMIT)
        self.assertEqual(fields.field("Parent Ref").length(), REF_LIMIT)
        self.assertEqual(fields.field(COMMENT).length(), COMMENT_LIMIT)
        self.assertEqual(fields.field("parent_uuid").length(), 0)

    def test_a_habitat_ref_stops_at_99_characters(self):
        for name, wkt in HABITAT_LAYERS.items():
            with self.subTest(layer=name):
                layer = self.layer(name)
                fid = self.add(layer, wkt, **{REF: "R-1"})
                form, edit = self.type_past(layer, fid, REF, REF_LIMIT)
                self.assertEqual(len(edit.text()), REF_LIMIT)
                self.assertTrue(form.save())
                self.assertEqual(self.get(layer, fid)[REF],
                                 "x" * (REF_LIMIT - 2) + TYPED[:2])

    def test_a_comment_stops_at_999_characters(self):
        for name, wkt in HABITAT_LAYERS.items():
            with self.subTest(layer=name):
                layer = self.layer(name)
                fid = self.add(layer, wkt, **{REF: "C-1"})
                form, edit = self.type_past(layer, fid, COMMENT,
                                            COMMENT_LIMIT)
                self.assertEqual(len(edit.text()), COMMENT_LIMIT)
                self.assertTrue(form.save())
                self.assertEqual(len(self.get(layer, fid)[COMMENT]),
                                 COMMENT_LIMIT)

    def test_the_site_details_stop_at_their_limits(self):
        layer = self.layer(RED_LINE)
        fid = self.add(layer, SQUARE)
        for name, limit in (("Location", REF_LIMIT),
                            ("Site Name", COMMENT_LIMIT)):
            with self.subTest(field=name):
                _form, edit = self.type_past(layer, fid, name, limit)
                self.assertEqual(len(edit.text()), limit)

    def test_a_longer_value_from_outside_the_form_is_cut_on_an_edit(self):
        layer = self.layer(AREA_BASE)
        self.add(layer, SQUARE, **{REF: "R" * 120, COMMENT: "c" * 1100})
        self.assertTrue(layer.commitChanges(), layer.commitErrors())
        (row,) = layer.getFeatures()
        self.assertEqual(len(row[REF]), 120)
        fid = row.id()
        layer.startEditing()
        form, widgets = self.form_widgets(layer, fid)
        self.assertTrue(form.save())
        self.assertEqual(len(self.get(layer, fid)[REF]), 120)
        # An edit of any field, here the comment, saves every field.
        edit = widgets[COMMENT].widget()
        edit.setFocus()
        edit.end(False)
        QTest.keyClicks(edit, TYPED)
        self.assertTrue(form.save())
        row = self.get(layer, fid)
        self.assertEqual((len(row[REF]), len(row[COMMENT])),
                         (REF_LIMIT, COMMENT_LIMIT))


class RefButtons(TemplateCase):
    """The Tidy and Rename buttons never write a ref over 99 characters."""

    def run_button(self, prefix, layer_name, item=None, text=None):
        project_path = os.path.join(self.dir, PROJECT_NAME)
        body = load_action(project_path, prefix, layer_name)

        class Answers:
            @staticmethod
            def getItem(*_args, **_kwargs):
                return item, True

            @staticmethod
            def getText(*_args, **_kwargs):
                return text, True

        iface = FakeIface()
        originals = (QtWidgets.QInputDialog,
                     getattr(qgis.utils, "iface", None))
        QtWidgets.QInputDialog = Answers
        qgis.utils.iface = iface
        try:
            exec(compile(body, "<action>", "exec"), {"__name__": "__action__"})
        finally:
            QtWidgets.QInputDialog, qgis.utils.iface = originals
        return iface.bar.messages

    def pi_refs(self, layer):
        return sorted((f[REF], f["Parent Ref"]) for f in layer.getFeatures())

    def split(self, ref):
        """Two post-intervention halves that share one Habitat Ref."""
        pi = self.layer(AREA_PI)
        for wkt in (SQUARE, OTHER_SQUARE):
            self.add(pi, wkt, **{REF: ref, "Parent Ref": ref,
                                 RETENTION: "Retained"})
        self.assertTrue(pi.commitChanges(), pi.commitErrors())
        return pi

    def test_tidy_gives_split_rows_a_letter_up_to_99_characters(self):
        ref = "A" * (REF_LIMIT - 1)
        pi = self.split(ref)
        messages = self.run_button("Tidy PI refs", AREA_PI)
        self.assertEqual(self.pi_refs(pi), [(ref + "a", ref), (ref + "b", ref)])
        self.assertEqual(messages[-1][0], "success")

    def test_tidy_does_not_take_a_ref_over_99_characters(self):
        ref = "A" * REF_LIMIT
        pi = self.split(ref)
        messages = self.run_button("Tidy PI refs", AREA_PI)
        self.assertEqual(self.pi_refs(pi), [(ref, ref), (ref, ref)])
        kind, _title, text = messages[-1]
        self.assertEqual(kind, "warning")
        self.assertIn("Not renamed: " + ref, text)

    def baseline_with_split_child(self, old="P-1"):
        base = self.layer(AREA_BASE)
        self.add(base, SQUARE, **{REF: old})
        self.assertTrue(base.commitChanges(), base.commitErrors())
        pi = self.split(old)
        self.run_button("Tidy PI refs", AREA_PI)
        self.assertEqual(self.pi_refs(pi), [(old + "a", old),
                                            (old + "b", old)])
        return base, pi

    def test_rename_refuses_a_ref_over_99_characters(self):
        base, pi = self.baseline_with_split_child()
        messages = self.run_button("Rename a ref", AREA_BASE, item="P-1",
                                   text="N" * (REF_LIMIT + 1))
        self.assertEqual([f[REF] for f in base.getFeatures()], ["P-1"])
        self.assertEqual(self.pi_refs(pi), [("P-1a", "P-1"), ("P-1b", "P-1")])
        self.assertEqual(messages[-1][0], "warning")
        self.assertIn("Not renamed", messages[-1][2])

    def test_rename_to_99_characters_keeps_the_lettered_refs(self):
        new = "N" * REF_LIMIT
        base, pi = self.baseline_with_split_child()
        messages = self.run_button("Rename a ref", AREA_BASE, item="P-1",
                                   text=new)
        self.assertEqual([f[REF] for f in base.getFeatures()], [new])
        # The link to the parent follows; the lettered refs stay as they
        # were, as a letter would take them over 99 characters.
        self.assertEqual(self.pi_refs(pi), [("P-1a", new), ("P-1b", new)])
        kind, _title, text = messages[-1]
        self.assertEqual(kind, "warning")
        self.assertIn("Habitat Ref not renamed: P-1a, P-1b", text)

    def test_rename_to_a_shorter_ref_letters_the_split_rows(self):
        base, pi = self.baseline_with_split_child()
        messages = self.run_button("Rename a ref", AREA_BASE, item="P-1",
                                   text="Q-7")
        self.assertEqual(self.pi_refs(pi), [("Q-7a", "Q-7"), ("Q-7b", "Q-7")])
        self.assertEqual(messages[-1][0], "success")


if __name__ == "__main__":
    unittest.main()
