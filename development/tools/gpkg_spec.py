"""Generate the specification of the BNG Service template's GeoPackage format.

Reads the template itself, the templates/bng-service/ folder: its
GeoPackage, its QGIS project and the CSV lists the project's drop-downs read
from its CSV References folder. It writes
spec/gpkg-spec.json, for tools, and spec/gpkg-spec.md, for people. Third
parties that write BNG plans in the template's format read it to know what a
file must hold: every table, with its geometry type and coordinate system;
every column, with its type, width, whether it may be blank, its default and
its drop-down; the values each drop-down list allows; the lineage columns;
and the version record that names the format and its version. A file in the
format is the GeoPackage alone: the project and the CSV lists only say which
values the template offers for its columns.

A list may carry a note, written by hand, that explains what its rows do not
say on their own: a Markdown file in spec/list-notes/ named after the list,
such as spec/list-notes/Habitat Irreplaceable.md. The page shows it under the
list's heading, as a blockquote, and the JSON holds it as the list's
"notes". A note for a list
the drop-downs do not read stops the generator, so a renamed list cannot
leave its note behind.

    python3 development/tools/gpkg_spec.py            # write both files
    python3 development/tools/gpkg_spec.py --check    # write nothing

It reads no clock and nothing outside the template, so an unchanged template
gives the same bytes. With --check it writes nothing, prints how the
committed files differ from what the template gives, and exits 1 if they
differ. CI runs it so, and a template change cannot merge without its
specification. publish_spec.py publishes the Markdown to Confluence.
"""
import argparse
import csv
import difflib
import math
import json
import re
import sqlite3
import sys
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
PLUGIN_DIR = REPO_ROOT / "plugin" / "bng_template_convert"
sys.path.insert(0, str(PLUGIN_DIR))

import gpkg_common                                             # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))

import allowed_values                                          # noqa: E402

TEMPLATE_DIR = REPO_ROOT / "templates" / "bng-service"
GPKG_PATH = TEMPLATE_DIR / "Layers" / "BNG Service Layers.gpkg"
PROJECT_PATH = TEMPLATE_DIR / "BNG Service Habitat Mapping.qgz"
SPEC_DIR = REPO_ROOT / "spec"
# The template's parts, as the specification names them.
TEMPLATE_FOLDER = TEMPLATE_DIR.relative_to(REPO_ROOT).as_posix() + "/"
GPKG_NAME = GPKG_PATH.relative_to(TEMPLATE_DIR).as_posix()
PROJECT_NAME = PROJECT_PATH.relative_to(TEMPLATE_DIR).as_posix()
LIST_FOLDER = "CSV References"
JSON_NAME = "gpkg-spec.json"
MARKDOWN_NAME = "gpkg-spec.md"
# The columns of a grid of values, such as the habitat types that allow one.
GRID_COLUMNS = 3
# A column whose allowed values are few and short enough to head a column
# each, such as conditions or Yes and No, is shown as a table of ticks.
MAX_TICK_COLUMNS = 7
MAX_TICK_HEADINGS = 90
TICK = "✓"
NOTES_DIR = SPEC_DIR / "list-notes"
NOTES_FOLDER = NOTES_DIR.relative_to(REPO_ROOT).as_posix() + "/"
NOTE_SUFFIX = ".md"
# A Markdown heading, as GitHub reads one: a # heading, indented by up to
# three spaces, or a line of = or - under a line of text. Code fences, whose
# lines are not read as headings.
ATX_HEADING = re.compile(r"^ {0,3}#{1,6}(\s|$)")
SETEXT_UNDERLINE = re.compile(r"^ {0,3}(=+|-+)\s*$")
CODE_FENCE = re.compile(r"^ {0,3}(```|~~~)")

# Fixed, not read from git, so the output is the same everywhere.
REPO_URL = "https://github.com/DEFRA/bng-metric-template"
REPO_BRANCH = "main"
JSON_URL = f"{REPO_URL}/blob/{REPO_BRANCH}/spec/{JSON_NAME}"
NOTES_URL = f"{REPO_URL}/tree/{REPO_BRANCH}/spec/list-notes"
TEMPLATE_URL = (f"{REPO_URL}/tree/{REPO_BRANCH}/"
                f"{TEMPLATE_FOLDER.rstrip('/')}")
LIBRARY_URL = "https://github.com/DEFRA/bng-library"

RED_LINE = "Red Line Boundary"
STAGES = ("Baseline", "Post-Intervention")
BOTH_STAGES = "both"

# What each lineage column holds. The generator refuses a template whose
# lineage columns are not these.
LINEAGE_COLUMNS = {
    "feature_uuid": (
        "Baseline",
        "A UUID naming the baseline feature. Each baseline feature of a "
        "table has its own."),
    "Parent Ref": (
        "Post-Intervention",
        "The Habitat Ref of the baseline feature the row continues, for "
        "people to read."),
    "parent_uuid": (
        "Post-Intervention",
        "The feature_uuid of the baseline feature the row continues, on the "
        "baseline table of the same habitat layer. Blank on a habitat "
        "created with no baseline parent."),
    "parent_geom": (
        "Post-Intervention",
        "The parent's shape when the row was copied from it, as WKT with "
        f"coordinates rounded to {gpkg_common.COORD_DECIMALS} decimal "
        "places. It shows whether the baseline changed after the copy."),
}

# QGIS's stored value for the blank choice of a Value Map.
VALUE_MAP_NULL = "{2839923C-8B7D-419E-B84B-CA2FE9B80EC7}"
# QgsFieldConstraints: the not-null constraint, and how strong it is.
CONSTRAINT_NOT_NULL = 1
STRENGTH = {"0": None, "1": "hard", "2": "soft"}
LITERAL_DEFAULT = re.compile(r"'((?:[^']|'')*)'\Z|(-?\d+(?:\.\d+)?)\Z")
TEXT_WIDTH = re.compile(r"TEXT\s*\(\s*(\d+)\s*\)\Z", re.I)
# A rule about the row's shape. QGIS can hold a rule only on a field, so the
# template holds this one on the first text column; it is the geometry's.
GEOMETRY_EXPRESSION = "$geometry"
CURRENT_VALUE = re.compile(r"current_value\('([^']+)'\)")
QUOTED_FIELD = re.compile(r'"([^"]+)"')

WIDGET_KINDS = {
    "": "text",
    "TextEdit": "text",
    "Hidden": "hidden",
    "ValueMap": "fixed list",
    "ValueRelation": "list",
}


class SpecError(Exception):
    """The template cannot be described: what is wrong, and where."""


# ---------------------------------------------------------------------------
# The GeoPackage
# ---------------------------------------------------------------------------

def connect_read_only(path):
    return sqlite3.connect(gpkg_common.read_only_uri(path), uri=True)


def stage_of(table):
    for stage in STAGES:
        if table.endswith(f" {stage}"):
            return stage
    return BOTH_STAGES


def table_order(table):
    """Red Line Boundary first, then the habitat tables in file order."""
    return 0 if table == RED_LINE else 1


def read_columns(conn, table):
    columns = []
    for _cid, name, declared, notnull, default, pk in conn.execute(
            f"PRAGMA table_info({gpkg_common.quote_ident(table)})"):
        width = TEXT_WIDTH.match(declared or "")
        columns.append({
            "name": name,
            "type": declared,
            "width": int(width.group(1)) if width else None,
            "notNull": bool(notnull),
            "fileDefault": default,
            "primaryKey": bool(pk),
        })
    return columns


def read_tables(conn):
    rows = conn.execute(
        "SELECT c.table_name, g.column_name, g.geometry_type_name, g.srs_id, "
        "g.z, g.m FROM gpkg_contents c JOIN gpkg_geometry_columns g "
        "ON g.table_name = c.table_name WHERE c.data_type = 'features' "
        "ORDER BY c.rowid").fetchall()
    tables = [{
        "name": name,
        "stage": stage_of(name),
        "geometryColumn": column,
        "geometryType": kind,
        "srsId": srs,
        "hasZ": bool(z),
        "hasM": bool(m),
        "columns": read_columns(conn, name),
    } for name, column, kind, srs, z, m in rows]
    return sorted(tables, key=lambda table: table_order(table["name"]))


def read_coordinate_systems(conn, srs_ids):
    marks = ", ".join("?" for _ in srs_ids)
    return [{
        "srsId": srs_id,
        "name": name,
        "organization": organization,
        "organizationCoordsysId": coordsys,
    } for srs_id, name, organization, coordsys in conn.execute(
        "SELECT srs_id, srs_name, organization, organization_coordsys_id "
        f"FROM gpkg_spatial_ref_sys WHERE srs_id IN ({marks}) ORDER BY srs_id",
        sorted(srs_ids))]


def read_version_record(conn):
    rows = conn.execute(
        "SELECT m.id, m.md_scope, m.mime_type, m.metadata, "
        "r.reference_scope, r.table_name, r.column_name, r.row_id_value "
        "FROM gpkg_metadata m JOIN gpkg_metadata_reference r "
        "ON r.md_file_id = m.id WHERE m.md_standard_uri = ?",
        (gpkg_common.TEMPLATE_METADATA_URI,)).fetchall()
    if len(rows) != 1:
        raise SpecError(
            f"The template has {len(rows)} version records; it needs one. "
            "Run development/tools/set_template_version.py.")
    _id, scope, mime, metadata, ref_scope, ref_table, ref_column, ref_row = (
        rows[0])
    return {
        "metadataTable": "gpkg_metadata",
        "mdScope": scope,
        "mdStandardUri": gpkg_common.TEMPLATE_METADATA_URI,
        "mimeType": mime,
        "metadata": json.loads(metadata),
        "reference": {
            "table": "gpkg_metadata_reference",
            "referenceScope": ref_scope,
            "tableName": ref_table,
            "columnName": ref_column,
            "rowIdValue": ref_row,
        },
    }


def read_extensions(conn):
    return [{
        "table": table,
        "column": column,
        "extension": name,
        "scope": scope,
    } for table, column, name, scope in conn.execute(
        "SELECT table_name, column_name, extension_name, scope "
        "FROM gpkg_extensions ORDER BY extension_name, table_name")]


# ---------------------------------------------------------------------------
# The QGIS project
# ---------------------------------------------------------------------------

def read_project(path):
    with zipfile.ZipFile(path) as archive:
        names = [name for name in archive.namelist() if name.endswith(".qgs")]
        if len(names) != 1:
            raise SpecError(f"{path.name} holds {len(names)} .qgs files")
        return ET.fromstring(archive.read(names[0]))


def gpkg_layer_table(datasource):
    """The GeoPackage table a layer reads, or None for another source."""
    marker = "|layername="
    if "Layers/" not in datasource or marker not in datasource:
        return None
    return datasource.split(marker, 1)[1].split("|", 1)[0]


def csv_list_path(datasource):
    """A CSV list's path under the template folder, from its layer source."""
    if not datasource.startswith("file:"):
        return None
    path = urllib.parse.unquote(datasource[len("file:"):].split("?", 1)[0])
    return path.removeprefix("./")


def options_of(widget):
    """The widget's options, by name, except the Value Map's list."""
    return {option.get("name"): option.get("value")
            for option in widget.iter("Option")
            if option.get("name") and option.get("type") != "List"}


def value_map_entries(widget):
    for entry in widget.iter("Option"):
        if entry.get("name") == "map" and entry.get("type") == "List":
            return [(item.get("name"), item.get("value"))
                    for option in entry for item in option]
    return []


def by_field(layer, path, attribute="field"):
    return {element.get(attribute): element
            for element in layer.findall(path)}


def read_layers(project):
    """Each GeoPackage table → its layer; each layer id → its CSV list."""
    tables, lists = {}, {}
    for layer in project.iter("maplayer"):
        source = layer.findtext("datasource") or ""
        table = gpkg_layer_table(source)
        if table:
            tables[table] = layer
        csv_path = csv_list_path(source)
        if csv_path:
            lists[layer.findtext("id")] = csv_path
    return tables, lists


# ---------------------------------------------------------------------------
# One column
# ---------------------------------------------------------------------------

def default_of(element):
    if element is None or not (element.get("expression") or "").strip():
        return None
    expression = element.get("expression").strip()
    literal = LITERAL_DEFAULT.match(expression)
    value = None
    if literal:
        value = (literal.group(1).replace("''", "'")
                 if literal.group(1) is not None else literal.group(2))
    return {
        "expression": expression,
        "value": value,
        "appliedOnUpdate": element.get("applyOnUpdate") == "1",
    }


def rule_of(constraint, expression):
    """A constraint expression the template holds the column to, or None."""
    if expression is None or not (expression.get("exp") or "").strip():
        return None
    strength = STRENGTH.get(constraint.get("exp_strength")) if (
        constraint is not None) else None
    return {
        "expression": expression.get("exp").strip(),
        "description": (expression.get("desc") or "").strip() or None,
        "strength": strength,
    }


def not_null_of(element):
    if element is None:
        return None
    if not int(element.get("constraints") or 0) & CONSTRAINT_NOT_NULL:
        return None
    return STRENGTH.get(element.get("notnull_strength"))


def value_map_drop_down(widget):
    entries = value_map_entries(widget)
    return {
        "kind": "fixed list",
        "blankOffered": any(value == VALUE_MAP_NULL for _, value in entries),
        "values": [{"stored": value, "shown": shown}
                   for shown, value in entries if value != VALUE_MAP_NULL],
    }


def value_relation_drop_down(widget, lists, where):
    options = options_of(widget)
    path = lists.get(options.get("Layer"))
    if path is None:
        raise SpecError(
            f"{where}: its drop-down reads layer {options.get('Layer')}, "
            "which is not a CSV list of the project")
    filter_expression = (options.get("FilterExpression") or "").strip()
    return {
        "kind": "list",
        "list": path,
        "storedColumn": options.get("Key"),
        "shownColumn": options.get("Value"),
        "filter": filter_expression or None,
        "dependsOn": sorted(set(CURRENT_VALUE.findall(filter_expression))),
        "blankOffered": options.get("AllowNull") == "true",
    }


def drop_down_of(widget, lists, where):
    kind = widget.get("type") if widget is not None else ""
    if kind == "ValueMap":
        return value_map_drop_down(widget)
    if kind == "ValueRelation":
        return value_relation_drop_down(widget, lists, where)
    return None


def describe_column(column, layer, lists, table):
    where = f"{table} / {column['name']}"
    settings = layer_settings(layer)
    field = settings["fields"].get(column["name"])
    widget = field.find("editWidget") if field is not None else None
    kind = widget.get("type") if widget is not None else ""
    if kind not in WIDGET_KINDS:
        raise SpecError(f"{where}: widget {kind!r} is not described")
    constraint = settings["constraints"].get(column["name"])
    not_null = not_null_of(constraint)
    alias = settings["aliases"].get(column["name"])
    editable = settings["editable"].get(column["name"])
    described = dict(column)
    described.update({
        "alias": (alias.get("name") or None) if alias is not None else None,
        "editable": editable is None or editable.get("editable") != "0",
        "widget": WIDGET_KINDS[kind],
        "notNullInTemplate": not_null,
        "mayBeBlank": not (column["notNull"] or not_null == "hard"),
        "default": default_of(settings["defaults"].get(column["name"])),
        "rule": rule_of(constraint,
                        settings["expressions"].get(column["name"])),
        "dropDown": drop_down_of(widget, lists, where),
        "lineage": column["name"] in LINEAGE_COLUMNS,
    })
    return described


_SETTINGS = {}


def layer_settings(layer):
    """The settings of a layer's fields, read once."""
    key = id(layer)
    if key not in _SETTINGS:
        _SETTINGS[key] = {
            "fields": by_field(layer, "fieldConfiguration/field", "name"),
            "aliases": by_field(layer, "aliases/alias"),
            "defaults": by_field(layer, "defaults/default"),
            "constraints": by_field(layer, "constraints/constraint"),
            "expressions": by_field(layer, "constraintExpressions/constraint"),
            "editable": by_field(layer, "editable/field", "name"),
        }
    return _SETTINGS[key]


# ---------------------------------------------------------------------------
# Lists
# ---------------------------------------------------------------------------

def read_csv(path, where):
    try:
        with open(TEMPLATE_DIR / path, newline="",
                  encoding="utf-8-sig") as handle:
            reader = csv.reader(handle)
            header = next(reader, None)
            rows = [row for row in reader if any(cell for cell in row)]
    except (OSError, UnicodeDecodeError, csv.Error) as error:
        raise SpecError(f"{where}: cannot read its list {path}: {error}") \
            from error
    if not header:
        raise SpecError(f"{where}: its list {path} is empty")
    return header, rows


def check_list_columns(path, header, uses):
    """Every column a drop-down stores, shows or filters on is in its list."""
    for use in uses:
        needed = {use["storedColumn"], use["shownColumn"],
                  *QUOTED_FIELD.findall(use["filter"] or "")}
        missing = sorted(name for name in needed if name not in header)
        if missing:
            raise SpecError(
                f"{use['table']} / {use['column']}: its list {path} has no "
                f"column {', '.join(missing)}")


def list_columns(header, uses):
    """The columns of a list its drop-downs store, show or filter on."""
    wanted = set()
    for use in uses:
        wanted.update({use["storedColumn"], use["shownColumn"]})
        wanted.update(QUOTED_FIELD.findall(use["filter"] or ""))
    return [name for name in header if name in wanted]


def describe_list(path, uses):
    where = "; ".join(sorted({f"{use['table']} / {use['column']}"
                              for use in uses}))
    header, rows = read_csv(path, where)
    check_list_columns(path, header, uses)
    columns = list_columns(header, uses)
    indexes = [header.index(name) for name in columns]
    seen, kept = set(), []
    for row in rows:
        values = tuple(row[index] if index < len(row) else "" for index in
                       indexes)
        if values not in seen:
            seen.add(values)
            kept.append(list(values))
    stored = sorted({use["storedColumn"] for use in uses})
    return {
        "list": path,
        "columns": columns,
        "storedColumns": stored,
        "usedBy": sorted({f"{use['table']} / {use['column']}"
                          for use in uses}),
        "rows": kept,
    }


def list_name(path):
    """A list's name on the page: its file name, without the .csv."""
    return Path(path).stem


def check_list_names(paths):
    """Each list's name names one list, as the page heads it by its name."""
    names = {}
    for path in paths:
        other = names.setdefault(list_name(path), path)
        if other != path:
            raise SpecError(
                f"lists {other} and {path} have the same name, "
                f"{list_name(path)}; the specification heads each list by "
                "its name")


def column_choices(table, lists):
    """Every value each drop-down column of a table can hold: a fixed list's
    values, or every value its list stores."""
    choices = {}
    for column in table["columns"]:
        drop_down = column["dropDown"]
        if not drop_down:
            continue
        if drop_down["kind"] == "fixed list":
            choices[column["name"]] = [value["stored"]
                                       for value in drop_down["values"]]
        elif drop_down["kind"] == "list":
            described = lists[drop_down["list"]]
            at = described["columns"].index(drop_down["storedColumn"])
            choices[column["name"]] = [row[at] for row in described["rows"]]
    return choices


def add_allowed_values(described, uses, choices):
    """Give a list, for each drop-down that reads it, the values it allows
    for the feature's other columns (allowed_values.py). choices maps each
    table to column_choices of it."""
    described["uses"] = []
    for use in uses:
        try:
            allowed = allowed_values.allowed_values(
                described, use, choices[use["table"]])
        except allowed_values.FilterError as error:
            raise SpecError(f"{use['table']} / {use['column']}: its "
                            f"drop-down's filter: {error}") from error
        described["uses"].append(
            {"table": use["table"], "column": use["column"], **allowed})


def collect_lists(tables):
    uses = {}
    for table in tables:
        for column in table["columns"]:
            drop_down = column["dropDown"]
            if drop_down and drop_down["kind"] == "list":
                uses.setdefault(drop_down["list"], []).append(
                    dict(drop_down, table=table["name"],
                         column=column["name"]))
    check_list_names(uses)
    described = {path: describe_list(path, uses[path])
                 for path in sorted(uses)}
    choices = {table["name"]: column_choices(table, described)
               for table in tables}
    for path, entry in described.items():
        add_allowed_values(entry, uses[path], choices)
    return list(described.values())


def has_heading(text):
    """Whether Markdown text has a heading, outside its code blocks."""
    in_code, previous = False, ""
    for line in text.splitlines():
        if CODE_FENCE.match(line):
            in_code, previous = not in_code, ""
            continue
        if in_code:
            continue
        if ATX_HEADING.match(line) or (
                previous.strip() and SETEXT_UNDERLINE.match(line)):
            return True
        previous = line
    return False


def read_note(path):
    try:
        text = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as error:
        raise SpecError(f"cannot read the list note {path.name}: {error}") \
            from error
    if not text:
        raise SpecError(f"the list note {path.name} is empty")
    if has_heading(text):
        raise SpecError(
            f"the list note {path.name} has a heading; the page heads each "
            "list itself")
    return text


def add_notes(lists, notes_dir=NOTES_DIR):
    """Give each list its note, from notes_dir, or None if it has none."""
    paths = sorted(notes_dir.glob(f"*{NOTE_SUFFIX}")) \
        if notes_dir.is_dir() else []
    notes = {path.stem: read_note(path) for path in paths}
    names = {list_name(described["list"]) for described in lists}
    unknown = sorted(set(notes) - names)
    if unknown:
        raise SpecError(
            f"{notes_dir.name}/ has a note for {', '.join(unknown)}, which no "
            "drop-down reads; rename or remove it")
    for described in lists:
        described["notes"] = notes.get(list_name(described["list"]))
    return lists


def move_geometry_rules(table):
    """Report a rule about the row's shape against the geometry column."""
    geometry = next(column for column in table["columns"]
                    if column["name"] == table["geometryColumn"])
    for column in table["columns"]:
        rule = column["rule"]
        if column is geometry or not rule or (
                GEOMETRY_EXPRESSION not in rule["expression"]):
            continue
        if geometry["rule"]:
            raise SpecError(
                f"{table['name']}: more than one rule about the shape")
        geometry["rule"] = dict(rule, heldOn=column["name"])
        column["rule"] = None
        if rule["strength"] == "hard":
            geometry["mayBeBlank"] = False


def check_lineage(tables):
    for name, (stage, _) in LINEAGE_COLUMNS.items():
        for table in tables:
            has = any(column["name"] == name for column in table["columns"])
            expected = table["stage"] == stage
            if has != expected:
                raise SpecError(
                    f"{table['name']}: lineage column {name} is "
                    f"{'there' if has else 'missing'}; LINEAGE_COLUMNS "
                    f"puts it on the {stage} tables only")


# ---------------------------------------------------------------------------
# The specification
# ---------------------------------------------------------------------------

def build_spec(gpkg_path=GPKG_PATH, project_path=PROJECT_PATH):
    _SETTINGS.clear()
    conn = connect_read_only(gpkg_path)
    try:
        tables = read_tables(conn)
        coordinate_systems = read_coordinate_systems(
            conn, {table["srsId"] for table in tables})
        version_record = read_version_record(conn)
        extensions = read_extensions(conn)
    finally:
        conn.close()
    layers, lists = read_layers(read_project(project_path))
    for table in tables:
        layer = layers.get(table["name"])
        if layer is None:
            raise SpecError(
                f"{table['name']}: the project has no layer for it")
        table["columns"] = [describe_column(column, layer, lists,
                                            table["name"])
                            for column in table["columns"]]
        move_geometry_rules(table)
    check_lineage(tables)
    return {
        "format": version_record["metadata"].get("format"),
        "templateVersion": version_record["metadata"].get("version"),
        "versionRecord": version_record,
        "coordinateSystems": coordinate_systems,
        "tables": tables,
        "lineageColumns": [{"column": name, "stage": stage,
                            "description": description}
                           for name, (stage, description)
                           in LINEAGE_COLUMNS.items()],
        "lists": add_notes(collect_lists(tables)),
        "extensions": extensions,
    }


def render_json(spec):
    return json.dumps(spec, indent=2, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------

def cell(value, blank="—"):
    text = blank if value in (None, "") else str(value)
    return text.replace("|", "\\|").replace("\n", " ")


def code(value):
    return f"`{value}`"


def table_md(header, rows, blank="—"):
    """A Markdown table; an empty cell shows `blank`."""
    lines = [f"| {' | '.join(header)} |",
             f"| {' | '.join('---' for _ in header)} |"]
    for row in rows:
        cells = [cell(value, blank) for value in row]
        lines.append("|" + "|".join(f" {text} " if text else " "
                                    for text in cells) + "|")
    return lines


def width_text(column):
    if column["width"] is not None:
        return str(column["width"])
    if column["type"].upper() == "TEXT":
        return "no limit"
    return None


def default_text(column):
    default = column["default"]
    if default is None:
        return None
    if default["value"] is not None:
        return code(default["value"])
    return "Filled in by the template"


def drop_down_text(column):
    drop_down = column["dropDown"]
    if drop_down is None:
        return None
    if drop_down["kind"] == "fixed list":
        return ", ".join(code(value["stored"])
                         for value in drop_down["values"])
    text = f"Allowed values: {list_name(drop_down['list'])}"
    if drop_down["dependsOn"]:
        text += "; depends on " + ", ".join(drop_down["dependsOn"])
    return text


def notes_text(column):
    notes = []
    if column["primaryKey"]:
        notes.append("Primary key")
    if column["lineage"]:
        notes.append("Lineage")
    if column["alias"]:
        notes.append(f"Shown as {column['alias']}")
    if not column["editable"]:
        notes.append("Locked in the template's form")
    if column["widget"] == "hidden":
        notes.append("Hidden in the form")
    return "; ".join(notes) or None


def rules_md(table):
    """The template's rules on the table's columns, as a list."""
    lines = []
    for column in table["columns"]:
        rule = column["rule"]
        if rule:
            strength = f" ({rule['strength']})" if rule["strength"] else ""
            what = rule["description"] or code(rule["expression"])
            lines.append(f"- {code(column['name'])}{strength}: {what}")
    if not lines:
        return []
    return ["Rules the template's form holds the columns to (hard: the row "
            "cannot be saved without it; soft: a warning):", "", *lines, ""]


def columns_md(table):
    rows = [[code(column["name"]), code(column["type"]), width_text(column),
             "yes" if column["mayBeBlank"] else "no", default_text(column),
             drop_down_text(column), notes_text(column)]
            for column in table["columns"]]
    return [f"### {table['name']}", "",
            f"Stage: {table['stage']}. "
            f"Geometry: {code(table['geometryColumn'])}, "
            f"{table['geometryType']}, SRS {table['srsId']}.", "",
            *table_md(["Column", "Type", "Width", "May be blank", "Default",
                       "Drop-down", "Notes"], rows), "",
            *rules_md(table)]


def note_md(text):
    """A list's note as a blockquote, set apart from the generated text."""
    return [f"> {line}".rstrip() for line in text.splitlines()] + [""]


def value_md(value):
    return "blank" if value in (None, "") else code(value)


def when_md(value, blank_as):
    """A value of a column the allowed values follow."""
    if value is not None and value == blank_as:
        return f"{code(value)} or blank"
    return value_md(value)


def use_md(use):
    by = f", by {' and '.join(use['dependsOn'])}" if use["dependsOn"] else ""
    return f"{use['table']} / {use['column']}{by}"


def views(uses):
    """A list's drop-downs, those that allow the same values together."""
    found = {}
    for use in uses:
        same = json.dumps([use["groups"], use["rule"], len(use["dependsOn"]),
                           [use["blankAs"].get(name)
                            for name in use["dependsOn"]]])
        found.setdefault(same, []).append(use)
    return list(found.values())


def grid_md(items, columns=GRID_COLUMNS):
    """Items as a table of up to `columns` columns with an empty header,
    which the page leaves out, read down each column and then across.
    A short list takes fewer columns, so no column is empty."""
    rows = math.ceil(len(items) / columns)
    columns = math.ceil(len(items) / rows)
    cells = [item.replace("|", "\\|") for item in items]
    def row_md(row):
        return "|" + "|".join(f" {value} " if value else " "
                              for value in row) + "|"

    lines = [row_md([""] * columns), row_md(["---"] * columns)]
    for row in range(rows):
        lines.append(row_md([cells[column * rows + row]
                             if column * rows + row < len(cells) else ""
                             for column in range(columns)]))
    return lines


def a_to_z(values):
    """Values in alphabetical order, a blank first, to be found by eye."""
    return sorted(values, key=lambda value: (value is not None,
                                             (value or "").casefold()))


def groups_md(groups, heading, blank_as):
    """The values allowed by one column's values, the longer side of each
    group as a grid (grid_md). Where the column's values are the longer, as
    the habitat types that allow Yes or No are, each set of allowed values
    is followed by them, A to Z, the smallest set first, so a few notable
    ones are not lost below a long one. Where the allowed values are, as a
    broad habitat's habitat types are, each of the column's values is
    followed by them, in the template's order."""
    longest = max(len(group["when"][0]) for group in groups)
    if longest >= max(len(group["values"]) for group in groups):
        lines = []
        for group in sorted(groups, key=lambda group: len(group["when"][0])):
            firsts = group["when"][0]
            allowed = ", ".join(value_md(value) for value in group["values"])
            which = ("is" if len(firsts) == 1
                     else f"is one of these {len(firsts)}")
            lines += [f"**Allowed: {allowed}**, when {heading} {which}:", "",
                      *grid_md([when_md(value, blank_as)
                                for value in a_to_z(firsts)]), ""]
        return lines
    lines = []
    for group in sorted(groups, key=lambda group: [
            (value or "").casefold() for value in a_to_z(group["when"][0])]):
        which = ", ".join(when_md(value, blank_as)
                          for value in a_to_z(group["when"][0]))
        lines += [f"**When {heading} is {which}**, allowed:", "",
                  *grid_md([value_md(value) for value in group["values"]]),
                  ""]
    return lines


def tick_columns(groups):
    """Every value a view allows, in the template's order: those of the
    group that allows the most first, so a scale such as Good to Poor
    keeps its order and Yes comes before No."""
    found = []
    for group in sorted(groups, key=lambda group: -len(group["values"])):
        found += [value for value in group["values"] if value not in found]
    return found


def suits_ticks(groups):
    values = tick_columns(groups)
    return (1 < len(values) <= MAX_TICK_COLUMNS
            and sum(len(value or "") for value in values) <= MAX_TICK_HEADINGS)


def tick_rows(groups, blank_as=None):
    """One row for each combination of the values a view follows, with the
    values it allows: by one column, A to Z; by more, in the template's
    order of the later columns, then of the first, whose values that are
    also allowed values keep their order, as Good to Poor does, and whose
    blank comes last."""
    rows = [([first, *group["when"][1:]], group["values"])
            for group in groups for first in group["when"][0]]
    if len(rows[0][0]) == 1:
        order = {value: at for at, value in
                 enumerate(a_to_z([when[0] for when, _ in rows]))}
        return sorted(rows, key=lambda row: order[row[0][0]])
    columns = tick_columns(groups)
    later, first = {}, {}
    for when, _ in rows:
        later.setdefault(tuple(when[1:]), len(later))
        first.setdefault(when[0], len(first))

    def first_rank(value):
        if value is None or value == blank_as:
            return (2, 0)
        if value in columns:
            return (0, columns.index(value))
        return (1, first[value])

    return sorted(rows, key=lambda row: (later[tuple(row[0][1:])],
                                         first_rank(row[0][0])))


def ticks_md(groups, headings, blank_as):
    """A table with a column for each allowed value and a tick where the
    values of the columns it follows allow it."""
    columns = tick_columns(groups)
    rows = [[*(when_md(value, blank) for value, blank
               in zip(when, blank_as)),
             *(TICK if column in values else "" for column in columns)]
            for when, values in tick_rows(groups, blank_as[0])]
    return [*table_md([*headings, *(value_md(value) for value in columns)],
                      rows, blank=""), ""]


def view_md(uses):
    """The values the drop-downs of one view allow: a line; for one column
    they follow, each set of values with a list of that column's values;
    for more, a table."""
    first = uses[0]
    headings = allowed_values.shared_names(
        [use["dependsOn"] for use in uses])
    blank_as = [first["blankAs"].get(name) for name in first["dependsOn"]]
    if not first["dependsOn"]:
        values = first["groups"][0]["values"] if first["groups"] else []
        lines = ["Allowed values: "
                 + ", ".join(value_md(value) for value in values) + ".", ""]
    elif suits_ticks(first["groups"]):
        lines = ticks_md(first["groups"], headings, blank_as)
    elif len(headings) == 1:
        lines = groups_md(first["groups"], headings[0], blank_as[0])
    else:
        rows = []
        for group in first["groups"]:
            firsts, *rest = group["when"]
            rows.append([
                ", ".join(when_md(value, blank_as[0])
                          for value in a_to_z(firsts)),
                *(when_md(value, blank) for value, blank
                  in zip(rest, blank_as[1:])),
                ", ".join(value_md(value) for value in group["values"])])
        lines = [*table_md([*headings, "Allowed values"], rows), ""]
    if first["rule"]:
        lines += ["The template also applies this rule, as a QGIS "
                  f"expression: {code(first['rule'])}", ""]
    return lines


def list_url(path):
    """Where a list's CSV file is on GitHub, its spaces encoded."""
    return (f"{REPO_URL}/blob/{REPO_BRANCH}/"
            + urllib.parse.quote(f"{TEMPLATE_FOLDER}{path}"))


def source_md(path):
    """The line that links a list to its CSV file in the QGIS template."""
    return [f"In the QGIS template: [{code(path)}]({list_url(path)}).", ""]


def list_md(described):
    notes = described.get("notes")
    lines = [f"### {list_name(described['list'])}", "",
             *(note_md(notes) if notes else [])]
    found = views(described["uses"])
    if len(found) == 1:
        lines += [f"Used by: {'; '.join(use_md(use) for use in found[0])}.",
                  "", *view_md(found[0])]
        return lines + source_md(described["list"])
    for uses in found:
        lines += [f"For {'; '.join(use_md(use) for use in uses)}:", "",
                  *view_md(uses)]
    return lines + source_md(described["list"])


def version_md(record):
    reference = record["reference"]
    return [
        "## Version record", "",
        "A file says which format it follows, and which version, in one row "
        "of the GeoPackage metadata extension, referenced to the whole "
        "GeoPackage. The BNG service refuses a file with none, with more "
        "than one, or with a version it does not support.", "",
        *table_md(["Table", "Column", "Value"], [
            ["gpkg_metadata", "md_scope", code(record["mdScope"])],
            ["gpkg_metadata", "md_standard_uri",
             code(record["mdStandardUri"])],
            ["gpkg_metadata", "mime_type", code(record["mimeType"])],
            ["gpkg_metadata", "metadata",
             code(json.dumps(record["metadata"]))],
            ["gpkg_metadata_reference", "reference_scope",
             code(reference["referenceScope"])],
        ]), "",
    ]


def scope_md():
    """What the page describes, and which part of the template each part of
    it comes from."""
    return [
        "## What this page covers", "",
        "This page describes the BNG Service GeoPackage format. It is "
        "generated from the BNG Service QGIS template, in "
        f"[{code(TEMPLATE_FOLDER)}]({TEMPLATE_URL}), using three parts of "
        "it:", "",
        *table_md(["Part", "File or folder", "Used for"], [
            ["The GeoPackage", code(GPKG_NAME),
             "Tables, columns, types, widths, required columns, coordinate "
             "system and version record"],
            ["The QGIS project", code(PROJECT_NAME),
             "Drop-downs, defaults and form rules"],
            ["The CSV lists", code(f"{LIST_FOLDER}/"),
             "The values each drop-down offers"],
        ]), "",
        "Some lists have a note, under their heading, on what their rows "
        "do not say on their own. The notes are not part of the template: "
        f"they are written by hand, in [{code(NOTES_FOLDER)}]({NOTES_URL}).",
        "",
        "The project and the CSV lists are included here because they show which values each "
        "column can hold, so a file written by any tool can match one made "
        "in QGIS.", "",
        "Defaults, locked or hidden columns and soft rules (warnings) come "
        "from the QGIS form. A tool that writes files directly should fill "
        "in those values itself.", "",
    ]


def tools_md():
    """Where someone building a tool for the format can start."""
    return [
        "## Building tools and integrations", "",
        "A tool that reads or writes files in this format can use "
        f"[{code(f'spec/{JSON_NAME}')}]({JSON_URL}), which also holds the "
        "expressions behind each default and drop-down filter.", "",
        f"For tools written in JavaScript, the [bng-library]({LIBRARY_URL}) "
        "repository, which the BNG service uses, can be installed from "
        "GitHub:", "",
        "```sh",
        "npm install github:DEFRA/bng-library",
        "```", "",
    ]


def render_markdown(spec):
    lines = [
        "# BNG Service template: GeoPackage specification", "",
        f"Version {spec['templateVersion']}", "",
        "> Generated by `python3 development/tools/gpkg_spec.py` from the "
        f"template in [bng-metric-template]({REPO_URL}). Do not edit by hand: "
        f"change the template, or a list's note in {code(NOTES_FOLDER)}, "
        "and regenerate.", "",
        *scope_md(),
        *tools_md(),
        *version_md(spec["versionRecord"]),
        "## Coordinate system", "",
        *table_md(["SRS id", "Name", "Organisation", "Code"], [
            [system["srsId"], system["name"], system["organization"],
             system["organizationCoordsysId"]]
            for system in spec["coordinateSystems"]]), "",
        "## Tables", "",
        *table_md(["Table", "Stage", "Geometry", "SRS"], [
            [table["name"], table["stage"], table["geometryType"],
             table["srsId"]] for table in spec["tables"]]), "",
        "## Lineage columns", "",
        "Each post-intervention row names the baseline feature it continues.",
        "",
        *table_md(["Column", "Tables", "What it holds"], [
            [code(entry["column"]), entry["stage"], entry["description"]]
            for entry in spec["lineageColumns"]]), "",
        "## Columns", "",
        "**May be blank**: no when the file or the template requires a "
        "value. **Default**: a fixed value, or one the template works out "
        "(its expression is in the JSON). **Drop-down**: the values a fixed "
        "list offers, or the section, under Allowed values, that gives the "
        "values the column allows, and the columns they depend on (the "
        "template's filter is in the JSON).", "",
    ]
    for table in spec["tables"]:
        lines += columns_md(table)
    lines += ["## Allowed values", "",
              "A column with a drop-down holds one of the values below, as "
              "text. Each section is named in the Drop-down column of the "
              "tables above, and says which columns it is used by.", "",
              "Where the values depend on other columns of the same feature "
              "and are few, a table has a column for each value and a tick "
              "where the other columns' values allow it. Where they are "
              "many, each value of the column they depend on is followed by "
              "the values it allows. Where more than one value is allowed, "
              "the "
              "surveyor chooses. Where one is, the column must hold it, and "
              "the template fills it in. Blank means the column the values "
              "follow is blank.", "",
              "A file should hold a value allowed for its feature's other "
              "columns. The BNG service refuses a file with a value that is "
              "not in its column's list at all.", "",
              "Each section ends with a link to the CSV file the QGIS "
              "template reads the values from, which has a row for each "
              "value a drop-down offers, keyed on the values of the other "
              f"columns. {code(f'spec/{JSON_NAME}')} holds each list as the "
              "template keeps it, and the values here as its uses.", ""]
    for described in spec["lists"]:
        lines += list_md(described)
    lines += ["## Extensions", "",
              *table_md(["Extension", "Table", "Column", "Scope"], [
                  [entry["extension"], entry["table"], entry["column"],
                   entry["scope"]] for entry in spec["extensions"]])]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Writing and checking
# ---------------------------------------------------------------------------

def outputs(spec):
    return {JSON_NAME: render_json(spec), MARKDOWN_NAME: render_markdown(spec)}


def differences(expected, spec_dir=SPEC_DIR):
    """A unified diff for each output that is not what the template gives."""
    found = []
    for name, text in expected.items():
        path = spec_dir / name
        current = path.read_text(encoding="utf-8") if path.exists() else ""
        if current != text:
            found.append("".join(difflib.unified_diff(
                current.splitlines(keepends=True),
                text.splitlines(keepends=True),
                f"committed spec/{name}", f"generated spec/{name}")))
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="write nothing; exit 1 if the files differ")
    args = parser.parse_args(argv)
    try:
        expected = outputs(build_spec())
    except SpecError as error:
        print(f"Cannot describe the template: {error}", file=sys.stderr)
        return 1
    if args.check:
        found = differences(expected)
        if found:
            print("The specification is out of date. Run "
                  "python3 development/tools/gpkg_spec.py and commit spec/.",
                  file=sys.stderr)
            print("\n".join(found), file=sys.stderr)
            return 1
        print("The specification is up to date.")
        return 0
    SPEC_DIR.mkdir(exist_ok=True)
    for name, text in expected.items():
        (SPEC_DIR / name).write_text(text, encoding="utf-8", newline="\n")
        print(f"Wrote spec/{name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
