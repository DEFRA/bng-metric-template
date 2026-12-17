"""
Shared GeoPackage primitives for the BNG template converters.

A GeoPackage is a SQLite database, so everything here works with the standard
library alone: geometry is read straight out of the stored blobs and, wherever
a feature is copied between files, the blob's bytes are reused untouched.
"""

import json
import math
import os
import pathlib
import re
import struct

# ---------------------------------------------------------------------------
# GeoPackage / WKB constants
# ---------------------------------------------------------------------------

GPKG_APPLICATION_ID = 0x47504B47  # 'GPKG'
GPKG_USER_VERSION = 10200  # GeoPackage 1.2
BNG_SRS_ID = 27700  # British National Grid

GPKG_BLOB_MAGIC = b"GP"
GPKG_HEADER_FLAG_BYTE = 3
GPKG_HEADER_FIXED_BYTES = 8  # magic(2) + version(1) + flags(1) + srs_id(4)
ENVELOPE_DOUBLE_COUNTS = {0: 0, 1: 4, 2: 6, 3: 6, 4: 8}
BYTES_PER_DOUBLE = 8
ENVELOPE_INDICATOR_SHIFT = 1
ENVELOPE_INDICATOR_MASK = 0x07
LITTLE_ENDIAN_FLAG_MASK = 0x01

WKB_BYTE_ORDER_BYTES = 1
WKB_TYPE_BYTES = 4
WKB_LITTLE_ENDIAN = 1

WKB_POINT = 1
WKB_LINE_STRING = 2
WKB_POLYGON = 3
WKB_MULTI_POINT = 4
WKB_MULTI_LINE_STRING = 5
WKB_MULTI_POLYGON = 6

WKB_TYPE_NAMES = {
    WKB_POINT: "Point",
    WKB_LINE_STRING: "LineString",
    WKB_POLYGON: "Polygon",
    WKB_MULTI_POINT: "MultiPoint",
    WKB_MULTI_LINE_STRING: "MultiLineString",
    WKB_MULTI_POLYGON: "MultiPolygon",
}

SINGLE_PART_COUNT = 1


def read_only_uri(path):
    """A SQLite URI that opens this file read-only, whatever it is called.

    Interpolating a path into "file:{path}?mode=ro" looks harmless and is not.
    SQLite reads everything after a `?` as URI parameters and everything after
    a `#` as a fragment, so a site folder called "Site #3" opens a database
    that is not there, and reports it as `no such table: gpkg_contents`, which
    sends the reader looking at the GeoPackage rather than at its name.

    On Windows the same interpolation is wrong before any of that: a URI path
    wants forward slashes and a drive letter needs the triple-slash form, so
    C:\\Users\\... has to become file:///C:/Users/... . Percent signs in a
    folder name are read as escapes.

    Path.as_uri() handles all of it, which is the point of using it.
    """
    return pathlib.Path(path).resolve().as_uri() + "?mode=ro"


def quote_ident(name):
    """Quote a SQLite identifier — layer and column names contain spaces."""
    escaped = name.replace('"', '""')
    return f'"{escaped}"'


# A report line that names every offending feature is unreadable the moment a
# real site is converted: one run of the 11 554-parcel test site produced a
# single line listing 688 hedgerow references, and the warnings below it were
# the same shape. A reader skimming for the one line that matters cannot find
# it. Naming a handful and counting the rest keeps the line scannable and
# loses nothing, because a user chasing individual features opens the file.
REF_SAMPLE_SIZE = 8


def parts_needed(count, capacity):
    """How many equally-sized containers hold `count` items, at least one."""
    if capacity <= 0:
        raise ValueError("capacity must be positive")
    if count <= 0:
        return 1
    return -(-count // capacity)


def split_into_parts(items, parts):
    """Deal `items` into `parts` near-equal runs, keeping the original order.

    Even runs rather than fill-then-spill, so a site needing two workbooks
    gives two half-full ones instead of one at the limit and one nearly empty.
    A reader who has to add up several files can see at a glance that none of
    them is the odd one out.
    """
    items = list(items)
    if parts <= 1:
        return [items]
    size, remainder = divmod(len(items), parts)
    runs = []
    start = 0
    for index in range(parts):
        take = size + (1 if index < remainder else 0)
        runs.append(items[start:start + take])
        start += take
    return runs


def part_path(path, index, total):
    """`Site.xlsm` -> `Site 2 of 3.xlsm`. One part keeps the name it was given.

    The number goes before the extension so the files sort together and Excel
    still recognises the type.
    """
    if total <= 1:
        return path
    stem, extension = os.path.splitext(path)
    return f"{stem} {index + 1} of {total}{extension}"


def summarise_list(items, limit=REF_SAMPLE_SIZE):
    """Join already-formatted entries, keeping at most `limit` of them.

    Order is the caller's, because an entry like "HR-00065 -> 2" carries a
    value the caller has chosen to sort by.
    """
    items = list(items)
    if len(items) <= limit:
        return ", ".join(items)
    return f"{', '.join(items[:limit])} and {len(items) - limit} more"


def summarise_refs(refs, limit=REF_SAMPLE_SIZE):
    """Render references as a short, sorted sample plus a count of the rest.

    Deduplicates, because a reference repeated across rows is one feature to
    the reader.
    """
    distinct = sorted({str(ref) for ref in refs if ref not in (None, "")})
    return summarise_list(distinct, limit)


# The Natural England template stores some drop-down values with the metric's
# own list number in front: "4. Fairly Poor", "2. Retained", "1. Major/Major".
# The number
# belongs to the printed guidance, not to the value, and every lookup
# downstream matches on the words alone. reference_lists.py puts the number
# back where the legacy template expects it.
NUMBERED_LABEL = re.compile(r"^\s*\d+\.\s*")


def plain_label(value):
    """A drop-down value with any leading list number taken off.

    Anything that is not text comes back untouched, so a null stays a null
    rather than becoming an empty string.
    """
    if not isinstance(value, str):
        return value
    return NUMBERED_LABEL.sub("", value).strip()


def numeric(value):
    """Coerce a stored value to float, treating blanks and junk as missing."""
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) else number


# Up to plugin 1.6.0 the BNG Service template had a Count on its individual
# trees, so one point could stand for several trees. It now records one tree
# per point. A file made with the older template, or a legacy file, can still
# hold a Count above 1, and reading it as one tree would drop the other
# trees' units without a word.
TREE_COUNT_COLUMN = "Count"


def trees_counted_above_one(rows, ref_field):
    """The refs of tree rows whose Count says the point is several trees."""
    return [row.get(ref_field) for row in rows
            if (numeric(row.get(TREE_COUNT_COLUMN)) or 1) > 1]


def tree_count_warning(where, refs):
    """What to tell the user about points written as one tree each."""
    return (
        f"{where}: {len(refs)} tree point(s) have a Count above 1 "
        f"({summarise_refs(refs)}). Each point is now one tree, so each was "
        "written as a single tree and the other trees' units are missing. "
        "Add a point for each of the other trees."
    )


# The new template records area habitat areas in HECTARES (the unit the
# Statutory Metric works in, and what the QGIS project's area setting produces).
# The legacy template's Area column is whole SQUARE METRES. Every conversion
# across that boundary has to go through these two. A vertical area habitat's
# Area is hectares too, but it is never converted: legacy has no layer for it.
SQ_METRES_PER_HECTARE = 10000


def hectares_to_sq_metres(value):
    """Hectares as stored by the new template -> square metres for legacy."""
    number = numeric(value)
    return None if number is None else number * SQ_METRES_PER_HECTARE


def sq_metres_to_hectares(value):
    """Square metres as stored by legacy -> hectares for the new template."""
    number = numeric(value)
    return None if number is None else number / SQ_METRES_PER_HECTARE


# ---------------------------------------------------------------------------
# Blob header / WKB plumbing
# ---------------------------------------------------------------------------


def split_gpkg_blob(blob):
    """Split a GeoPackage geometry blob into (header, wkb)."""
    if not blob or len(blob) < GPKG_HEADER_FIXED_BYTES:
        raise ValueError("geometry blob too short to be a GeoPackage geometry")
    if blob[:2] != GPKG_BLOB_MAGIC:
        raise ValueError("geometry blob is not in GeoPackage format")

    flags = blob[GPKG_HEADER_FLAG_BYTE]
    indicator = (flags >> ENVELOPE_INDICATOR_SHIFT) & ENVELOPE_INDICATOR_MASK
    if indicator not in ENVELOPE_DOUBLE_COUNTS:
        raise ValueError(f"unsupported envelope indicator {indicator}")

    header_length = (
        GPKG_HEADER_FIXED_BYTES
        + ENVELOPE_DOUBLE_COUNTS[indicator] * BYTES_PER_DOUBLE
    )
    return blob[:header_length], blob[header_length:]


def wkb_geometry_type(wkb):
    """Read the OGC geometry type code and byte order from a WKB buffer."""
    if len(wkb) < WKB_BYTE_ORDER_BYTES + WKB_TYPE_BYTES:
        raise ValueError("WKB too short to carry a geometry type")
    endian = "<" if wkb[0] == WKB_LITTLE_ENDIAN else ">"
    (type_code,) = struct.unpack_from(f"{endian}I", wkb, WKB_BYTE_ORDER_BYTES)
    return type_code, endian


def _read_point(wkb, offset, endian):
    x, y = struct.unpack_from(f"{endian}dd", wkb, offset)
    return [x, y], offset + BYTES_PER_DOUBLE * 2


def _read_point_list(wkb, offset, endian):
    (count,) = struct.unpack_from(f"{endian}I", wkb, offset)
    offset += WKB_TYPE_BYTES
    points = []
    for _ in range(count):
        point, offset = _read_point(wkb, offset, endian)
        points.append(point)
    return points, offset


def _read_polygon_body(wkb, offset, endian):
    (ring_count,) = struct.unpack_from(f"{endian}I", wkb, offset)
    offset += WKB_TYPE_BYTES
    rings = []
    for _ in range(ring_count):
        ring, offset = _read_point_list(wkb, offset, endian)
        rings.append(ring)
    return rings, offset


def _read_geometry_body(wkb, offset, endian, type_code):
    """Read one geometry body, returning (coordinates, offset) in GeoJSON shape."""
    if type_code == WKB_POINT:
        return _read_point(wkb, offset, endian)
    if type_code == WKB_LINE_STRING:
        return _read_point_list(wkb, offset, endian)
    if type_code == WKB_POLYGON:
        return _read_polygon_body(wkb, offset, endian)
    if type_code in (WKB_MULTI_POINT, WKB_MULTI_LINE_STRING, WKB_MULTI_POLYGON):
        (part_count,) = struct.unpack_from(f"{endian}I", wkb, offset)
        offset += WKB_TYPE_BYTES
        parts = []
        for _ in range(part_count):
            part_type, part_endian = wkb_geometry_type(wkb[offset:])
            offset += WKB_BYTE_ORDER_BYTES + WKB_TYPE_BYTES
            part, offset = _read_geometry_body(wkb, offset, part_endian, part_type)
            parts.append(part)
        return parts, offset
    raise ValueError(f"unsupported WKB geometry type {type_code}")


def blob_geometry(blob):
    """Decode a geometry blob into (type_name, coordinates), GeoJSON-shaped."""
    _, wkb = split_gpkg_blob(blob)
    type_code, endian = wkb_geometry_type(wkb)
    if type_code not in WKB_TYPE_NAMES:
        raise ValueError(f"unsupported WKB geometry type {type_code}")
    coordinates, _ = _read_geometry_body(
        wkb, WKB_BYTE_ORDER_BYTES + WKB_TYPE_BYTES, endian, type_code
    )
    return WKB_TYPE_NAMES[type_code], coordinates


def blob_envelope(blob):
    """Bounding box (min_x, min_y, max_x, max_y), or None when unreadable."""
    try:
        header, _ = split_gpkg_blob(blob)
        flags = header[GPKG_HEADER_FLAG_BYTE]
        indicator = (flags >> ENVELOPE_INDICATOR_SHIFT) & ENVELOPE_INDICATOR_MASK
        endian = "<" if flags & LITTLE_ENDIAN_FLAG_MASK else ">"
        if indicator:
            min_x, max_x, min_y, max_y = struct.unpack_from(
                f"{endian}dddd", header, GPKG_HEADER_FIXED_BYTES
            )
            return min_x, min_y, max_x, max_y
        points = _flatten_points(blob_geometry(blob)[1])
        if not points:
            return None
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        return min(xs), min(ys), max(xs), max(ys)
    except (ValueError, struct.error):
        return None


def _flatten_points(coordinates):
    """Every [x, y] anywhere in a nested coordinate structure."""
    if not coordinates:
        return []
    if not isinstance(coordinates[0], (list, tuple)):
        return [coordinates]
    points = []
    for part in coordinates:
        points.extend(_flatten_points(part))
    return points


# ---------------------------------------------------------------------------
# Polygon <-> MultiPolygon
# ---------------------------------------------------------------------------


def promote_polygon_blob_to_multipolygon(blob):
    """Wrap a Polygon blob as a single-part MultiPolygon; coordinates untouched."""
    header, wkb = split_gpkg_blob(blob)
    type_code, endian = wkb_geometry_type(wkb)
    if type_code != WKB_POLYGON:
        return blob
    order_byte = WKB_LITTLE_ENDIAN if endian == "<" else 0
    wrapper = struct.pack(
        f"{endian}BII", order_byte, WKB_MULTI_POLYGON, SINGLE_PART_COUNT
    )
    return header + wrapper + wkb


def demote_multipolygon_blob_to_polygon(blob):
    """Unwrap a single-part MultiPolygon back to a Polygon.

    Returns (blob, was_multipart). A genuinely multi-part geometry is returned
    unchanged, with the flag set, because dropping parts would lose ground.
    """
    header, wkb = split_gpkg_blob(blob)
    type_code, endian = wkb_geometry_type(wkb)
    if type_code != WKB_MULTI_POLYGON:
        return blob, False

    offset = WKB_BYTE_ORDER_BYTES + WKB_TYPE_BYTES
    (part_count,) = struct.unpack_from(f"{endian}I", wkb, offset)
    if part_count != SINGLE_PART_COUNT:
        return blob, True
    return header + wkb[offset + WKB_TYPE_BYTES:], False


def _ring_area(ring):
    """Shoelace area of a closed ring."""
    total = 0.0
    for index in range(1, len(ring)):
        x1, y1 = ring[index - 1]
        x2, y2 = ring[index]
        total += x1 * y2 - x2 * y1
    return abs(total) / 2.0


def polygon_blob_area_sqm(blob):
    """Planar area of a Polygon/MultiPolygon blob, or None if not measurable."""
    try:
        type_name, coordinates = blob_geometry(blob)
    except (ValueError, struct.error):
        return None
    if type_name == "Polygon":
        rings = [coordinates]
    elif type_name == "MultiPolygon":
        rings = coordinates
    else:
        return None

    total = 0.0
    for polygon in rings:
        for index, ring in enumerate(polygon):
            area = _ring_area(ring)
            total += area if index == 0 else -area
    return total


def line_blob_length_m(blob):
    """Planar length of a LineString/MultiLineString blob, or None."""
    try:
        type_name, coordinates = blob_geometry(blob)
    except (ValueError, struct.error):
        return None
    if type_name == "LineString":
        parts = [coordinates]
    elif type_name == "MultiLineString":
        parts = coordinates
    else:
        return None

    total = 0.0
    for part in parts:
        for index in range(1, len(part)):
            x1, y1 = part[index - 1]
            x2, y2 = part[index]
            total += math.hypot(x2 - x1, y2 - y1)
    return total


# ---------------------------------------------------------------------------
# Geometry as text
#
# A post-intervention row records its parent's shape in `parent_geom`, as WKT
# rounded to three decimal places (one millimetre in British National Grid).
# The template's buttons, its paste defaults, the converter and the test-site
# generators all write it that way. The service reads the text back as numbers
# and compares it with the baseline's current shape, rounded the same way, so
# the spelling of the text (case, trailing zeros) does not matter.
# ---------------------------------------------------------------------------

COORD_DECIMALS = 3


def _wkt_point(point, decimals):
    return f"{point[0]:.{decimals}f} {point[1]:.{decimals}f}"


def _wkt_path(points, decimals):
    return f"({', '.join(_wkt_point(point, decimals) for point in points)})"


def _wkt_rings(rings, decimals):
    return f"({', '.join(_wkt_path(ring, decimals) for ring in rings)})"


def _wkt_single_point(point, decimals):
    return f"({_wkt_point(point, decimals)})"


def _wkt_points(points, decimals):
    return f"({', '.join(_wkt_single_point(point, decimals) for point in points)})"


def _wkt_polygons(polygons, decimals):
    return f"({', '.join(_wkt_rings(polygon, decimals) for polygon in polygons)})"


# The text inside the brackets, by geometry type. A MultiLineString is written
# like a polygon's rings: a bracketed list of bracketed paths.
_WKT_BODIES = {
    "Point": _wkt_single_point,
    "LineString": _wkt_path,
    "Polygon": _wkt_rings,
    "MultiPoint": _wkt_points,
    "MultiLineString": _wkt_rings,
    "MultiPolygon": _wkt_polygons,
}


def _is_empty(type_name, coordinates):
    """True for a geometry with no vertices, including WKB's NaN point."""
    if type_name == "Point":
        return any(math.isnan(value) for value in coordinates)
    return not _flatten_points(coordinates)


def geometry_wkt(type_name, coordinates, decimals=COORD_DECIMALS):
    """WKT of GeoJSON-shaped coordinates, each rounded to `decimals` places.

    Returns None for an empty geometry, because an empty shape records no
    parent to compare with.
    """
    if type_name not in _WKT_BODIES or _is_empty(type_name, coordinates):
        return None
    body = _WKT_BODIES[type_name](coordinates, decimals)
    return f"{type_name.upper()} {body}"


def blob_wkt(blob, decimals=COORD_DECIMALS):
    """WKT of a stored geometry blob, or None when it is NULL or unreadable."""
    if blob is None:
        return None
    try:
        type_name, coordinates = blob_geometry(blob)
    except (ValueError, struct.error):
        return None
    return geometry_wkt(type_name, coordinates, decimals)


# A number in WKT, in any spelling QGIS or this module writes.
_WKT_NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")

# How far apart two coordinates of the same shape can be after each was
# rounded to COORD_DECIMALS on its own: half a millimetre either way, and a
# little for floating point.
SHAPE_TOLERANCE = 10 ** -COORD_DECIMALS + 1e-9


def wkt_numbers(wkt):
    """The coordinates of a WKT text, in order, or None if it has none."""
    if not isinstance(wkt, str):
        return None
    numbers = [float(text) for text in _WKT_NUMBER.findall(wkt)]
    return numbers or None


def blob_numbers(blob):
    """The coordinates of a stored geometry, in order, or None."""
    return wkt_numbers(blob_wkt(blob))


def same_numbers(recorded, stored):
    """True when two coordinate lists are one shape, each within tolerance.

    Compared as numbers, so the spelling of a `parent_geom` text (case,
    trailing zeros, Polygon or MultiPolygon) does not matter.
    """
    if recorded is None or stored is None or len(recorded) != len(stored):
        return False
    return all(abs(a - b) <= SHAPE_TOLERANCE
               for a, b in zip(recorded, stored))


# ---------------------------------------------------------------------------
# SQLite helpers
# ---------------------------------------------------------------------------


def register_spatial_functions(conn):
    """Provide the ST_* functions the template's rtree triggers call.

    A GeoPackage written by QGIS carries spatial-index triggers that call
    ST_IsEmpty / ST_MinX / ST_MaxX / ST_MinY / ST_MaxY. Plain SQLite has no
    such functions, so inserting into such a file fails unless they are
    supplied. These are real implementations read from the blob envelope, so
    the spatial index stays correct.
    """

    def is_empty(blob):
        envelope = blob_envelope(blob) if blob else None
        return 1 if envelope is None else 0

    def bound(index):
        def read(blob):
            envelope = blob_envelope(blob) if blob else None
            return None if envelope is None else envelope[index]

        return read

    conn.create_function("ST_IsEmpty", 1, is_empty)
    conn.create_function("ST_MinX", 1, bound(0))
    conn.create_function("ST_MinY", 1, bound(1))
    conn.create_function("ST_MaxX", 1, bound(2))
    conn.create_function("ST_MaxY", 1, bound(3))


def read_srs_rows(conn):
    """Carry a source file's spatial reference definitions across verbatim."""
    rows = conn.execute(
        "SELECT srs_name, srs_id, organization, organization_coordsys_id, "
        "definition, description FROM gpkg_spatial_ref_sys"
    ).fetchall()
    return [tuple(row) for row in rows]


def create_gpkg_system_tables(conn, srs_rows):
    """Create the GeoPackage metadata tables and seed the SRS definitions."""
    conn.execute(f"PRAGMA application_id = {GPKG_APPLICATION_ID}")
    conn.execute(f"PRAGMA user_version = {GPKG_USER_VERSION}")
    conn.execute(
        """
        CREATE TABLE gpkg_spatial_ref_sys (
            srs_name TEXT NOT NULL,
            srs_id INTEGER NOT NULL PRIMARY KEY,
            organization TEXT NOT NULL,
            organization_coordsys_id INTEGER NOT NULL,
            definition TEXT NOT NULL,
            description TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE gpkg_contents (
            table_name TEXT NOT NULL PRIMARY KEY,
            data_type TEXT NOT NULL,
            identifier TEXT UNIQUE,
            description TEXT DEFAULT '',
            last_change DATETIME NOT NULL
                DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE,
            srs_id INTEGER,
            CONSTRAINT fk_gc_r_srs_id FOREIGN KEY (srs_id)
                REFERENCES gpkg_spatial_ref_sys(srs_id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE gpkg_geometry_columns (
            table_name TEXT NOT NULL,
            column_name TEXT NOT NULL,
            geometry_type_name TEXT NOT NULL,
            srs_id INTEGER NOT NULL,
            z TINYINT NOT NULL,
            m TINYINT NOT NULL,
            CONSTRAINT pk_geom_cols PRIMARY KEY (table_name, column_name),
            CONSTRAINT uk_gc_table_name UNIQUE (table_name),
            CONSTRAINT fk_gc_tn FOREIGN KEY (table_name)
                REFERENCES gpkg_contents(table_name),
            CONSTRAINT fk_gc_srs FOREIGN KEY (srs_id)
                REFERENCES gpkg_spatial_ref_sys (srs_id)
        )
        """
    )
    conn.executemany(
        "INSERT INTO gpkg_spatial_ref_sys VALUES (?,?,?,?,?,?)", srs_rows
    )


# ---------------------------------------------------------------------------
# Template version
# ---------------------------------------------------------------------------

# Every BNG Service template GeoPackage says which template it is, and which
# version, so the BNG service can refuse a file it cannot read and support
# more than one version. See "Template version" in MAINTAINERS.md for when to
# raise TEMPLATE_VERSION.
#
# The record is one row of the GeoPackage metadata extension, referenced to
# the whole GeoPackage. It is not a row of its own in gpkg_extensions: GDAL,
# and so QGIS, warns on every open (scope read-write) or every edit
# (write-only) of a file that names an extension it does not know, and
# gpkg_metadata is one it knows. GDAL shows the record as dataset metadata,
# GPKG_METADATA_ITEM_1, and keeps it when the layers are edited.
TEMPLATE_METADATA_URI = "tag:defra.gov.uk,2026:bng-metric/gpkg-format"
TEMPLATE_METADATA_MIME_TYPE = "application/json"
# The format the file follows. It names the format, not the QGIS template,
# so that another tool can write a file in the same format.
FORMAT_NAME = "bng-service"
TEMPLATE_VERSION = "1.1"

GPKG_METADATA_EXTENSION = "gpkg_metadata"
GPKG_METADATA_DEFINITION = (
    "http://www.geopackage.org/spec120/#extension_metadata"
)
GPKG_METADATA_TABLES = ("gpkg_metadata", "gpkg_metadata_reference")
METADATA_SCOPE_DATASET = "dataset"
REFERENCE_SCOPE_GEOPACKAGE = "geopackage"


# ---------------------------------------------------------------------------
# Text widths
# ---------------------------------------------------------------------------
#
# The maximum number of characters (Unicode code points, not bytes) each text
# column of the template holds. The template's GeoPackage declares each as
# TEXT(n), which GDAL, and so QGIS, reads as the field width. SQLite does not
# enforce a declared width, and TEXT(n) has the same type affinity as TEXT,
# so a file with plain TEXT reads the same. None is a column with no limit:
# the lineage keys and the parent shape, which the buttons and defaults
# write. The limits are those of the Natural England template.
#
# This is the template's one list of the limits.
# development/tools/set_text_widths.py writes it into the template, Convert
# from legacy declares it in each file it creates and warns about a value over
# it, and the tests read it. A text column of the template that is not in this
# list stops set_text_widths.py.
#
# The BNG service enforces the same limits, in bng-metric-backend
# src/validation/geopackage/text-limits.js. It reads the widths through
# bng-library's synced copy of the template schema, and a backend test checks
# that each limit equals the width the template declares. Make a change here
# there too, then sync it into bng-library and pin the new version.
REF_TEXT_LIMIT = 99
COMMENT_TEXT_LIMIT = 999
# Spatial risk category is wider than the other drop-downs: two of the
# Habitats Spatial Risk list's values are 101 and 115 characters long.
SPATIAL_RISK_TEXT_LIMIT = 255
TEXT_LIMITS = {
    # References: every habitat table, and Parent Ref on post-intervention.
    "Habitat Ref": REF_TEXT_LIMIT,
    "Parent Ref": REF_TEXT_LIMIT,
    # The drop-down and filled-in columns of the habitat tables.
    "Baseline Broad Habitat Type": REF_TEXT_LIMIT,
    "Baseline Habitat Type": REF_TEXT_LIMIT,
    "Baseline Hedge Type": REF_TEXT_LIMIT,
    "Baseline River Type": REF_TEXT_LIMIT,
    "Baseline Tree Size": REF_TEXT_LIMIT,
    "Baseline Tree Type": REF_TEXT_LIMIT,
    "Baseline Rural or Urban Tree": REF_TEXT_LIMIT,
    "Baseline Distinctiveness": REF_TEXT_LIMIT,
    "Baseline Condition": REF_TEXT_LIMIT,
    "Baseline Strategic Significance": REF_TEXT_LIMIT,
    "Baseline Encroachment into Watercourse": REF_TEXT_LIMIT,
    "Baseline Encroachment into riparian zone": REF_TEXT_LIMIT,
    "Irreplaceable Habitat": REF_TEXT_LIMIT,
    "Retention Category": REF_TEXT_LIMIT,
    "Proposed Broad Habitat Type": REF_TEXT_LIMIT,
    "Proposed Habitat Type": REF_TEXT_LIMIT,
    "Proposed Hedge Type": REF_TEXT_LIMIT,
    "Proposed River Type": REF_TEXT_LIMIT,
    "Proposed Tree Size": REF_TEXT_LIMIT,
    "Proposed Tree Type": REF_TEXT_LIMIT,
    "Proposed Rural or Urban Tree": REF_TEXT_LIMIT,
    "Proposed Distinctiveness": REF_TEXT_LIMIT,
    "Proposed Condition": REF_TEXT_LIMIT,
    "Proposed Strategic Significance": REF_TEXT_LIMIT,
    "Proposed Encroachment into Watercourse": REF_TEXT_LIMIT,
    "Proposed Encroachment into riparian zone": REF_TEXT_LIMIT,
    "Enhancement Type": REF_TEXT_LIMIT,
    "Category": REF_TEXT_LIMIT,
    "Habitat created in advance/years": REF_TEXT_LIMIT,
    "Delay in starting habitat creation/years": REF_TEXT_LIMIT,
    "Habitat Created/Enhanced in advance/years": REF_TEXT_LIMIT,
    "Delay in starting habitat creation/enhancement in years": REF_TEXT_LIMIT,
    "Spatial risk category": SPATIAL_RISK_TEXT_LIMIT,
    # The surveyor's own note, on every habitat table.
    "Comment": COMMENT_TEXT_LIMIT,
    # The site details, on the Red Line Boundary.
    "Location": REF_TEXT_LIMIT,
    "Site Name": COMMENT_TEXT_LIMIT,
    "Survey Details": COMMENT_TEXT_LIMIT,
    "Mapped by": COMMENT_TEXT_LIMIT,
    "Company": COMMENT_TEXT_LIMIT,
    "Base Map": COMMENT_TEXT_LIMIT,
    # Written by the template, not typed: no limit.
    "feature_uuid": None,
    "parent_uuid": None,
    "parent_geom": None,
}
TEXT_TYPE = "TEXT"
# A value cut for a message is marked with this, so it is not read as whole.
CUT_MARK = "…"


def text_type(column):
    """The declared type of a text column: TEXT(n), or TEXT with no limit."""
    limit = TEXT_LIMITS.get(column)
    return f"{TEXT_TYPE}({limit})" if limit else TEXT_TYPE


def text_length(value):
    """The characters of a text value that count against its limit.

    The BNG service removes the spaces at the start and end of a value before
    it counts the characters, so this does the same.
    """
    return len(value.strip())


def over_limit(column, value):
    """The limit a text value is longer than, or None when it fits."""
    limit = TEXT_LIMITS.get(column)
    if limit and isinstance(value, str) and text_length(value) > limit:
        return limit
    return None


def cut_for_message(value, limit=REF_TEXT_LIMIT):
    """The value cut to `limit` characters for a message, marked when cut."""
    text = str(value)
    return text if len(text) <= limit else text[:limit] + CUT_MARK


def template_version_record(version=TEMPLATE_VERSION):
    """The metadata text that names the format and its version."""
    return json.dumps({"format": FORMAT_NAME, "version": version})


def _create_metadata_tables(conn):
    """Create the tables of the metadata extension, as the GeoPackage
    specification defines them, unless the file has them."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS gpkg_extensions (
            table_name TEXT,
            column_name TEXT,
            extension_name TEXT NOT NULL,
            definition TEXT NOT NULL,
            scope TEXT NOT NULL,
            CONSTRAINT ge_tce UNIQUE (table_name, column_name, extension_name)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS gpkg_metadata (
            id INTEGER CONSTRAINT m_pk PRIMARY KEY ASC NOT NULL,
            md_scope TEXT NOT NULL DEFAULT 'dataset',
            md_standard_uri TEXT NOT NULL,
            mime_type TEXT NOT NULL DEFAULT 'text/xml',
            metadata TEXT NOT NULL DEFAULT ''
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS gpkg_metadata_reference (
            reference_scope TEXT NOT NULL,
            table_name TEXT,
            column_name TEXT,
            row_id_value INTEGER,
            timestamp DATETIME NOT NULL
                DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            md_file_id INTEGER NOT NULL,
            md_parent_id INTEGER,
            CONSTRAINT crmr_mfi_fk FOREIGN KEY (md_file_id)
                REFERENCES gpkg_metadata(id),
            CONSTRAINT crmr_mpi_fk FOREIGN KEY (md_parent_id)
                REFERENCES gpkg_metadata(id)
        )
        """
    )
    for table in GPKG_METADATA_TABLES:
        conn.execute(
            "INSERT INTO gpkg_extensions "
            "(table_name, column_name, extension_name, definition, scope) "
            "SELECT ?, NULL, ?, ?, 'read-write' WHERE NOT EXISTS ("
            "SELECT 1 FROM gpkg_extensions WHERE table_name = ? "
            "AND column_name IS NULL AND extension_name = ?)",
            (table, GPKG_METADATA_EXTENSION, GPKG_METADATA_DEFINITION,
             table, GPKG_METADATA_EXTENSION),
        )


def _template_metadata_ids(conn):
    return [row[0] for row in conn.execute(
        "SELECT id FROM gpkg_metadata WHERE md_standard_uri = ? ORDER BY id",
        (TEMPLATE_METADATA_URI,),
    )]


def write_template_version(conn, version=TEMPLATE_VERSION):
    """Record the template and its version in this GeoPackage.

    Replaces any record of the template version that is there already, so
    the file holds exactly one. Leaves any other metadata alone. The caller
    commits.
    """
    _create_metadata_tables(conn)
    for md_id in _template_metadata_ids(conn):
        conn.execute(
            "DELETE FROM gpkg_metadata_reference WHERE md_file_id = ?",
            (md_id,),
        )
        conn.execute("DELETE FROM gpkg_metadata WHERE id = ?", (md_id,))
    cursor = conn.execute(
        "INSERT INTO gpkg_metadata "
        "(md_scope, md_standard_uri, mime_type, metadata) VALUES (?,?,?,?)",
        (METADATA_SCOPE_DATASET, TEMPLATE_METADATA_URI,
         TEMPLATE_METADATA_MIME_TYPE, template_version_record(version)),
    )
    conn.execute(
        "INSERT INTO gpkg_metadata_reference (reference_scope, md_file_id) "
        "VALUES (?, ?)",
        (REFERENCE_SCOPE_GEOPACKAGE, cursor.lastrowid),
    )


def read_template_version(conn):
    """The format's name and version, as a dict, or None if not recorded.

    Raises ValueError when the record is there but cannot be trusted: more
    than one record, or one that is not the JSON the template writes.
    """
    has_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' "
        "AND name = 'gpkg_metadata'"
    ).fetchone()
    if not has_table:
        return None
    rows = conn.execute(
        "SELECT metadata FROM gpkg_metadata WHERE md_standard_uri = ?",
        (TEMPLATE_METADATA_URI,),
    ).fetchall()
    if not rows:
        return None
    if len(rows) > 1:
        raise ValueError(
            f"The GeoPackage records the template version {len(rows)} times. "
            "It must record it once."
        )
    try:
        record = json.loads(rows[0][0])
    except ValueError as error:
        raise ValueError(
            f"The template version record is not valid JSON: {error}"
        ) from error
    if (not isinstance(record, dict)
            or not isinstance(record.get("format"), str)
            or not isinstance(record.get("version"), str)):
        raise ValueError(
            "The template version record must name a format and a version."
        )
    return record


def create_feature_table(conn, table, geom_column, geom_type, columns):
    """Create one feature table and register it in the GeoPackage metadata."""
    column_sql = ", ".join(
        f"{quote_ident(name)} {sql_type}" for name, sql_type in columns
    )
    conn.execute(
        f"CREATE TABLE {quote_ident(table)} ("
        f"fid INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, "
        f"{quote_ident(geom_column)} {geom_type}, "
        f"{column_sql})"
    )
    conn.execute(
        "INSERT INTO gpkg_contents (table_name, data_type, identifier, srs_id) "
        "VALUES (?,?,?,?)",
        (table, "features", table, BNG_SRS_ID),
    )
    conn.execute(
        "INSERT INTO gpkg_geometry_columns VALUES (?,?,?,?,?,?)",
        (table, geom_column, geom_type, BNG_SRS_ID, 0, 0),
    )


def update_layer_extent(conn, table, geom_column):
    """Fill gpkg_contents' bounding box, which QGIS uses to zoom to a layer."""
    rows = conn.execute(
        f"SELECT {quote_ident(geom_column)} FROM {quote_ident(table)}"
    ).fetchall()
    boxes = [blob_envelope(blob) for (blob,) in rows if blob is not None]
    boxes = [box for box in boxes if box]
    if not boxes:
        return
    conn.execute(
        "UPDATE gpkg_contents SET min_x=?, min_y=?, max_x=?, max_y=? "
        "WHERE table_name=?",
        (
            min(box[0] for box in boxes),
            min(box[1] for box in boxes),
            max(box[2] for box in boxes),
            max(box[3] for box in boxes),
            table,
        ),
    )


def feature_table_names(conn):
    """Every feature table this GeoPackage registers, as a set of names."""
    rows = conn.execute(
        "SELECT table_name FROM gpkg_contents WHERE data_type = 'features'"
    ).fetchall()
    return {row[0] for row in rows}


def resolve_table_name(candidates, present):
    """First accepted spelling of a table that `present` actually holds.

    `candidates` is ordered most-preferred first. Matching is by EXACT name and
    never by substring, so "Area Habitats Baseline" can never be resolved to — or
    confused with — "Vertical Area Habitats Baseline". Returns None when the
    file holds none of them, which callers must report rather than quietly
    treat as an empty layer.
    """
    for candidate in candidates:
        if candidate in present:
            return candidate
    return None


def quoted_names(names):
    """Render a list of candidate table names for a message."""
    return ", ".join(f'"{name}"' for name in names)


# The habitat tables of the BNG Service template before version 1.5.0 renamed
# them to "Area Habitats *" and "Individual Trees *". The tools read the
# current names only.
FORMER_SERVICE_TABLES = (
    "Habitats Baseline",
    "Habitats Post-Intervention",
    "Trees Baseline",
    "Trees Post-Intervention",
)


def require_service_tables(present, expected):
    """Refuse a GeoPackage that is not a current BNG Service template file.

    `present` is the feature tables the file holds and `expected` the habitat
    tables the caller reads. A file from before the rename, or one with none
    of the habitat tables, would otherwise convert to empty output that looks
    like a success. A file that lacks only some of the tables is let through,
    for the caller to report.
    """
    former = [name for name in FORMER_SERVICE_TABLES if name in present]
    if former:
        raise ValueError(
            f"The GeoPackage has the table names of an earlier version of the "
            f"BNG Service template ({quoted_names(former)}), which these tools "
            "no longer read. Copy its features into a fresh copy of the "
            "current template, then convert that."
        )
    if not any(name in present for name in expected):
        raise ValueError(
            "The GeoPackage holds none of the BNG Service template's habitat "
            f"tables (looked for {quoted_names(expected)}). Check that it is "
            "a BNG Service template file."
        )


# ---------------------------------------------------------------------------
# A post-intervention row's baseline values
# ---------------------------------------------------------------------------

# Template version 1.0 repeats the baseline values of each post-intervention
# row's parent on the row itself: every column whose name starts with
# "Baseline", and Irreplaceable Habitat. From version 1.1 the row holds none,
# and reads them from its parent, the baseline feature whose feature_uuid is
# its parent_uuid. A row with no parent_uuid falls back on its Parent Ref, as
# the template's own buttons and form do. A row with neither has no parent,
# and so no baseline values: a habitat created where there was none.
BASELINE_PREFIX = "Baseline "
IRREPLACEABLE_FIELD = "Irreplaceable Habitat"


def is_baseline_value(column):
    """True for a column that a version 1.0 post-intervention row repeats
    from its parent."""
    return column.startswith(BASELINE_PREFIX) or column == IRREPLACEABLE_FIELD


def with_parent_baseline(baseline_rows, post_rows, baseline_columns=(),
                         ref_field="Habitat Ref"):
    """The post-intervention rows, each with the baseline values it lacks.

    A value is taken from the row's parent only when the row has no column of
    that name, so a version 1.0 row keeps its own values and comes out
    unchanged. A version 1.1 row comes out as its version 1.0 twin would read:
    a row with no parent holds each baseline value of `baseline_columns`, the
    baseline table's, as NULL. A parent's Length is its Baseline Length,
    which a version 1.0 hedgerow or watercourse row recorded.
    """
    columns = set(baseline_columns)
    for row in baseline_rows:
        columns.update(row)
    blank = {name: None for name in columns if is_baseline_value(name)}
    by_uuid, by_ref = {}, {}
    for row in baseline_rows:
        if row.get("feature_uuid"):
            by_uuid.setdefault(row["feature_uuid"], row)
        if row.get(ref_field):
            by_ref.setdefault(row[ref_field], row)
    out = []
    for row in post_rows:
        if row.get("parent_uuid"):
            parent = by_uuid.get(row["parent_uuid"])
        else:
            parent = by_ref.get(row.get("Parent Ref"))
        out.append({**_parent_values(parent or blank, row), **row})
    return out


def _parent_values(parent, row):
    """The baseline values of the parent that the row does not hold."""
    values = {name: value for name, value in parent.items()
              if is_baseline_value(name) and name not in row}
    length_field = BASELINE_PREFIX + "Length"
    if length_field not in row and "Length" in row:
        values[length_field] = parent.get("Length")
    return values


def table_column_names(conn, table):
    """The columns of a table, or none if the file does not have it."""
    return [row[1] for row in conn.execute(
        f"PRAGMA table_info({quote_ident(table)})")]


def read_feature_table(conn, table):
    """Read a feature table as dicts, with geometry under the `_geom` key."""
    exists = conn.execute(
        "SELECT 1 FROM gpkg_contents WHERE table_name = ? AND data_type = 'features'",
        (table,),
    ).fetchone()
    if not exists:
        return []

    geom_row = conn.execute(
        "SELECT column_name FROM gpkg_geometry_columns WHERE table_name = ?",
        (table,),
    ).fetchone()
    geom_column = geom_row[0] if geom_row else None

    cursor = conn.execute(f"SELECT * FROM {quote_ident(table)} ORDER BY fid")
    names = [description[0] for description in cursor.description]
    rows = []
    for values in cursor.fetchall():
        record = dict(zip(names, values))
        record["_geom"] = record.pop(geom_column, None) if geom_column else None
        rows.append(record)
    return rows
