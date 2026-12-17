"""Paths, imports and helpers shared by the test modules.

Every test works on copies in a temporary folder. Nothing here writes under
templates/ or reference/.
"""

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

# The scripts under test are run from the repository, as their READMEs say.
# Bytecode is not written, so a test run leaves no __pycache__ behind.
sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_DIR = REPO_ROOT / "plugin"
PACKAGE_DIR = PLUGIN_DIR / "bng_template_convert"
NSIP_GENERATOR_DIR = REPO_ROOT / "scale-test-nsip" / "generator"
SITE_GENERATOR = REPO_ROOT / "site-generator" / "generate_site.py"
DROPDOWN_CHECK = NSIP_GENERATOR_DIR / "dropdown_check.py"
TOOLS_DIR = REPO_ROOT / "development" / "tools"

TEMPLATES_DIR = REPO_ROOT / "templates"
SERVICE_TEMPLATE_DIR = TEMPLATES_DIR / "bng-service"
SERVICE_GPKG = SERVICE_TEMPLATE_DIR / "Layers" / "BNG Service Layers.gpkg"
SERVICE_PROJECT = SERVICE_TEMPLATE_DIR / "BNG Service Habitat Mapping.qgz"
LEGACY_TEMPLATE_DIR = TEMPLATES_DIR / "legacy-ne"
CSV_REFERENCES = "CSV References"

REFERENCE_DIR = REPO_ROOT / "reference"
METRIC_XLSX = REFERENCE_DIR / "The_Statutory_Metric_Macro_Disabled_1.1.1.xlsx"
METRIC_XLSM = REFERENCE_DIR / "The_Statutory_Metric_Macro_Enabled_1.1.1.xlsm"
GIS_IMPORT_TOOL = REFERENCE_DIR / "GIS Import Tool.xlsb"

# The converter modules run as plain scripts, the way build_plugin.py and the
# generators import them. The NSIP generator folder supplies gpkg_write and
# dropdown_check.
for folder in (PACKAGE_DIR, NSIP_GENERATOR_DIR):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import gpkg_common  # noqa: E402
import gpkg_write  # noqa: E402

SCRIPT_TIMEOUT_S = 300
SERVICE_SITE_FOLDER = "bng-service"
SERVICE_GPKG_IN_SITE = Path("Layers") / "BNG Service Layers.gpkg"


def run_python(*args, cwd=REPO_ROOT):
    """Run a Python script or `-c` snippet. Returns the CompletedProcess."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(
        [sys.executable, *[str(arg) for arg in args]],
        cwd=cwd, env=env, capture_output=True, text=True,
        timeout=SCRIPT_TIMEOUT_S, check=False)


def describe(result):
    """The output of a finished script, for a failure message."""
    return (f"exit {result.returncode}\n--- stdout\n{result.stdout}"
            f"\n--- stderr\n{result.stderr}")


def generate_site(out_dir, *args):
    """Run the small-site generator into `out_dir`. Returns the folder."""
    result = run_python(SITE_GENERATOR, "--out", out_dir, *args)
    if result.returncode != 0:
        raise AssertionError(f"site generator failed: {describe(result)}")
    return Path(out_dir)


def site_gpkg(site_dir):
    """The BNG Service GeoPackage inside a generated site folder."""
    return Path(site_dir) / SERVICE_SITE_FOLDER / SERVICE_GPKG_IN_SITE


def copy_to(source, folder, name=None):
    """Copy one file into `folder`. Returns the new path."""
    target = Path(folder) / (name or Path(source).name)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    return target


def connect_read_only(gpkg):
    return sqlite3.connect(gpkg_common.read_only_uri(gpkg), uri=True)


def feature_tables(gpkg):
    conn = connect_read_only(gpkg)
    try:
        return gpkg_common.feature_table_names(conn)
    finally:
        conn.close()


def columns(gpkg, table):
    conn = connect_read_only(gpkg)
    try:
        return [row[1] for row in conn.execute(
            f"PRAGMA table_info({gpkg_common.quote_ident(table)})")]
    finally:
        conn.close()


def template_version(gpkg):
    """The template version record of a GeoPackage, or None."""
    conn = connect_read_only(gpkg)
    try:
        return gpkg_common.read_template_version(conn)
    finally:
        conn.close()


def read_rows(gpkg, table):
    """Every row of a table, as dicts, in fid order."""
    conn = connect_read_only(gpkg)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(
            f"SELECT * FROM {gpkg_common.quote_ident(table)} ORDER BY fid")]
    finally:
        conn.close()


POST_INTERVENTION = " Post-Intervention"


def read_rows_as_read(gpkg, table):
    """Every row of a table, as a reader of the template sees it.

    A version 1.1 post-intervention row holds no baseline values: a reader
    takes them from the row's parent (gpkg_common.with_parent_baseline). Any
    other table, and a version 1.0 one, reads as read_rows reads it.
    """
    rows = read_rows(gpkg, table)
    if not table.endswith(POST_INTERVENTION):
        return rows
    baseline = table[:-len(POST_INTERVENTION)] + " Baseline"
    return gpkg_common.with_parent_baseline(read_rows(gpkg, baseline), rows)


def held_values(conn, table, values):
    """The values, less any baseline value a post-intervention table does
    not hold.

    The tests build their rows as template version 1.0 holds them. From
    version 1.1 a post-intervention row holds no baseline values, and reads
    them from its parent, so the parent must hold them.
    """
    held = {row[1] for row in conn.execute(
        f"PRAGMA table_info({gpkg_common.quote_ident(table)})")}
    return {name: value for name, value in values.items()
            if name in held or not gpkg_common.is_baseline_value(name)}


def by_ref(rows, ref_column):
    return {row[ref_column]: row for row in rows}


def as_version_1_0(gpkg):
    """Make a version 1.1 GeoPackage its version 1.0 twin, in place.

    Version 1.0 repeated each parent's baseline values on its
    post-intervention rows. The twin holds them again, as a reader of 1.1
    takes them from the parent, and records version 1.0.
    """
    tables = [table for table in feature_tables(gpkg)
              if table.endswith(POST_INTERVENTION)]
    read = {table: read_rows_as_read(gpkg, table) for table in tables}
    conn = open_for_writing(gpkg)
    try:
        for table in tables:
            baseline = table[:-len(POST_INTERVENTION)] + " Baseline"
            types = {row[1]: row[2] for row in conn.execute(
                f"PRAGMA table_info({gpkg_common.quote_ident(baseline)})")}
            held = set(gpkg_common.table_column_names(conn, table))
            added = sorted({name for row in read[table] for name in row
                            if name not in held})
            for name in added:
                conn.execute(
                    f"ALTER TABLE {gpkg_common.quote_ident(table)} ADD COLUMN "
                    f"{gpkg_common.quote_ident(name)} {types.get(name, 'REAL')}")
            for row in read[table]:
                for name in added:
                    conn.execute(
                        f"UPDATE {gpkg_common.quote_ident(table)} SET "
                        f"{gpkg_common.quote_ident(name)} = ? WHERE fid = ?",
                        (row[name], row["fid"]))
        gpkg_common.write_template_version(conn, "1.0")
        conn.commit()
    finally:
        conn.close()
    return gpkg


def open_for_writing(gpkg):
    """A connection that can write to a template copy, triggers and all."""
    conn = sqlite3.connect(gpkg)
    gpkg_common.register_spatial_functions(conn)
    return conn


def update(gpkg, table, values, where_column, where_value):
    """Set `values` on the rows of `table` whose column matches."""
    conn = open_for_writing(gpkg)
    try:
        values = held_values(conn, table, values)
        if not values:
            return
        assignments = ", ".join(
            f"{gpkg_common.quote_ident(name)} = ?" for name in values)
        conn.execute(
            f"UPDATE {gpkg_common.quote_ident(table)} SET {assignments} "
            f"WHERE {gpkg_common.quote_ident(where_column)} = ?",
            [*values.values(), where_value])
        conn.commit()
    finally:
        conn.close()


def insert_feature(gpkg, table, geometry, values):
    """Add one feature, with its geometry in the `geom` column."""
    conn = open_for_writing(gpkg)
    try:
        values = held_values(conn, table, values)
        names = ["geom", *values]
        quoted = ", ".join(gpkg_common.quote_ident(name) for name in names)
        marks = ", ".join("?" for _ in names)
        conn.execute(
            f"INSERT INTO {gpkg_common.quote_ident(table)} ({quoted}) "
            f"VALUES ({marks})", [geometry, *values.values()])
        conn.commit()
    finally:
        conn.close()


HABITAT_TABLES = tuple(
    f"{kind} {stage}"
    for kind in ("Area Habitats", "Vertical Area Habitats", "Hedgerows",
                 "Watercourses", "Individual Trees")
    for stage in ("Baseline", "Post-Intervention"))
TREE_CONDITION_SCALE = ("Poor", "Fairly Poor", "Moderate", "Fairly Good",
                        "Good")


def comment_for(table, ref):
    """A comment naming its row, over two lines, as a surveyor might write."""
    return f"Note on {ref} in {table}\nsecond line & <more>"


def comment_every_row(gpkg, tables=HABITAT_TABLES):
    """Give every row of the tables its own comment. Returns how many."""
    written = 0
    for table in tables:
        for row in read_rows(gpkg, table):
            update(gpkg, table, {"Comment": comment_for(table, row["fid"])},
                   "fid", row["fid"])
            written += 1
    return written


def enhance_a_tree(gpkg):
    """Make one Retained tree Enhanced, one condition better. Returns its ref.

    The site generator enhances some trees already. This makes sure there is
    one whatever the seed.
    """
    table = "Individual Trees Post-Intervention"
    rows = read_rows_as_read(gpkg, table)
    for row in rows:
        if row["Retention Category"] == "Enhanced":
            return row["Habitat Ref"]
    for row in rows:
        condition = row["Baseline Condition"]
        if (row["Retention Category"] == "Retained"
                and condition in TREE_CONDITION_SCALE[:-1]):
            better = TREE_CONDITION_SCALE[
                TREE_CONDITION_SCALE.index(condition) + 1]
            update(gpkg, table, {"Retention Category": "Enhanced",
                                 "Proposed Condition": better},
                   "fid", row["fid"])
            return row["Habitat Ref"]
    raise AssertionError("the site has no retained tree to enhance")


def make_a_tree_irreplaceable(gpkg):
    """Mark one kept baseline tree, and its post-intervention row, as
    irreplaceable. Returns the post-intervention row's ref.

    A version 1.1 post-intervention row reads it from its parent, so the
    update to the row changes nothing there."""
    table = "Individual Trees Post-Intervention"
    row = next(r for r in read_rows(gpkg, table)
               if r["Retention Category"] in ("Retained", "Enhanced"))
    update(gpkg, table, {"Irreplaceable Habitat": "Yes"}, "fid", row["fid"])
    update(gpkg, "Individual Trees Baseline", {"Irreplaceable Habitat": "Yes"},
           "feature_uuid", row["parent_uuid"])
    return row["Habitat Ref"]


VERTICAL_BASELINE = "Vertical Area Habitats Baseline"
VERTICAL_PI = "Vertical Area Habitats Post-Intervention"
URBAN, INTERTIDAL = "Urban", "Intertidal hard structures"
FACADE_WALL = "Facade-bound green wall"
GROUND_WALL = "Ground based green wall"
HARD_STRUCTURES = "Artificial hard structures"
HARD_FEATURES = "Artificial features of hard structures"
IGGI = ("Artificial hard structures with integrated greening of grey "
        "infrastructure (IGGI)")
# Ref -> (broad habitat, habitat type, area in hectares, what happens to it).
# One of each of the 5 vertical area habitat types, and each outcome:
# Retained, Enhanced, Lost, and a Created feature with no parent.
VERTICAL_BASELINES = {
    "VA-1": (URBAN, FACADE_WALL, 0.0050, "Retained"),
    "VA-2": (URBAN, GROUND_WALL, 0.0040, "Lost"),
    "VA-3": (INTERTIDAL, HARD_STRUCTURES, 0.0200, "Enhanced"),
    "VA-4": (INTERTIDAL, HARD_FEATURES, 0.0010, "Retained"),
    "VA-5": (INTERTIDAL, IGGI, 0.0020, "Retained"),
}
VERTICAL_CREATED = ("VA-6", URBAN, GROUND_WALL, 0.0030)
VERTICAL_COMMENT = "North face of plant room"


def _vertical_line(index):
    return line([(455900.0 + 10 * index, 285400.0),
                 (455905.0 + 10 * index, 285400.0)])


def _vertical_baseline_values(ref, broad, habitat, area):
    return {
        "Habitat Ref": ref,
        "Baseline Broad Habitat Type": broad,
        "Baseline Habitat Type": habitat,
        "Baseline Distinctiveness": "Medium" if habitat == IGGI else "Low",
        "Baseline Condition": "Good",
        "Baseline Strategic Significance": "Low",
        "Irreplaceable Habitat": "No",
        "Area": area,
        "feature_uuid": f"{{vertical-{ref}}}",
    }


def _vertical_part(ref, baseline, retention):
    """A post-intervention part of `baseline`, kept whole."""
    values = {key: value for key, value in baseline.items()
              if key != "feature_uuid"}
    proposed = IGGI if retention == "Enhanced" else values[
        "Baseline Habitat Type"]
    values.update({
        "Parent Ref": ref,
        "parent_uuid": baseline["feature_uuid"],
        "Retention Category": retention,
        "Proposed Broad Habitat Type": values["Baseline Broad Habitat Type"],
        "Proposed Habitat Type": proposed,
        "Proposed Distinctiveness": "Medium" if proposed == IGGI else "Low",
        # The enhancement raises distinctiveness and keeps the condition. A
        # lower one is a reduction the metric refuses to score.
        "Proposed Condition": "Good",
        "Proposed Strategic Significance": "Low",
        "Spatial risk category": "N/A",
    })
    return values


def add_vertical_habitats(gpkg):
    """Add the vertical area habitat scenario above to a site's GeoPackage.

    VA-1 is High strategic significance with a comment, to show both carry.
    """
    for index, (ref, (broad, habitat, area, outcome)) in enumerate(
            VERTICAL_BASELINES.items()):
        baseline = _vertical_baseline_values(ref, broad, habitat, area)
        if ref == "VA-1":
            baseline.update({"Baseline Strategic Significance": "High",
                             "Comment": VERTICAL_COMMENT})
        insert_feature(gpkg, VERTICAL_BASELINE, _vertical_line(index),
                       baseline)
        if outcome != "Lost":
            part = _vertical_part(ref, baseline, outcome)
            part.pop("Comment", None)
            insert_feature(gpkg, VERTICAL_PI, _vertical_line(index), part)
    ref, broad, habitat, area = VERTICAL_CREATED
    insert_feature(gpkg, VERTICAL_PI, _vertical_line(9), {
        "Habitat Ref": ref,
        "Retention Category": "Created",
        "Irreplaceable Habitat": "No",
        "Proposed Broad Habitat Type": broad,
        "Proposed Habitat Type": habitat,
        "Proposed Distinctiveness": "Low",
        "Proposed Condition": "Moderate",
        "Proposed Strategic Significance": "Low",
        "Habitat created in advance/years": "0",
        "Delay in starting habitat creation/years": "0",
        "Spatial risk category": "N/A",
        "Area": area,
    })


def add_tree_counts(gpkg, count=3):
    """Give the tree tables the Count of the template before 1.7.0, with
    `count` on the first tree of each. Returns {table: that tree's ref}."""
    refs = {}
    conn = open_for_writing(gpkg)
    try:
        for table in ("Individual Trees Baseline",
                      "Individual Trees Post-Intervention"):
            quoted = gpkg_common.quote_ident(table)
            conn.execute(f'ALTER TABLE {quoted} ADD COLUMN "Count" MEDIUMINT')
            fid, ref = conn.execute(
                f'SELECT fid, "Habitat Ref" FROM {quoted} ORDER BY fid'
            ).fetchone()
            conn.execute(f'UPDATE {quoted} SET "Count" = ? WHERE fid = ?',
                         (count, fid))
            refs[table] = ref
        conn.commit()
    finally:
        conn.close()
    return refs


def line(points):
    return gpkg_write.line_blob(points)


def make_gpkg_with_tables(path, tables):
    """An empty GeoPackage holding the given (name, geometry type) tables."""
    conn = sqlite3.connect(path)
    try:
        source = connect_read_only(SERVICE_GPKG)
        srs_rows = gpkg_common.read_srs_rows(source)
        source.close()
        gpkg_common.create_gpkg_system_tables(conn, srs_rows)
        for table, kind in tables:
            gpkg_common.create_feature_table(
                conn, table, "geom", kind, [("Habitat Ref", "TEXT")])
        conn.commit()
    finally:
        conn.close()
    return Path(path)


def make_old_named_gpkg(path):
    """A GeoPackage with the table names from before the 1.5.0 rename."""
    return make_gpkg_with_tables(path, (
        ("Red Line Boundary", "POLYGON"),
        ("Habitats Baseline", "POLYGON"),
        ("Habitats Post-Intervention", "POLYGON"),
        ("Trees Baseline", "POINT"),
        ("Trees Post-Intervention", "POINT")))


def make_redline_only_gpkg(path):
    """A GeoPackage with a red line but none of the habitat tables."""
    return make_gpkg_with_tables(path, (("Red Line Boundary", "POLYGON"),))


def make_partial_gpkg(path):
    """A current GeoPackage that holds the area habitat tables only."""
    return make_gpkg_with_tables(path, (
        ("Red Line Boundary", "POLYGON"),
        ("Area Habitats Baseline", "POLYGON"),
        ("Area Habitats Post-Intervention", "POLYGON")))


class TempDirTestCase(unittest.TestCase):
    """A test class with one temporary folder, removed after its tests."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        holder = tempfile.TemporaryDirectory(prefix="bng-template-tests-")
        cls.addClassCleanup(holder.cleanup)
        cls.tmp = Path(holder.name)
