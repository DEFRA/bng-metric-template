"""The values a list column allows, as a third party writing a file reads them.

The template keeps each drop-down's values in a CSV list, one row for each
value it offers, and finds the rows to offer with a QGIS filter on the
feature's other columns. A tool that writes a file needs neither: it needs
the values a column allows, and, where they depend on other columns, which
values go with which. This works that out from a list's rows and the filter
of each drop-down that reads it, and gives:

    {"dependsOn": [column, ...],   # the feature's columns the values follow
     "blankAs": {column: value},   # a value that also stands for a blank
     "groups": [{"when": [[value, ...], value, ...], "values": [...]}],
     "rule": text or None}         # a further rule it cannot put in rows

Each group gives the values allowed when the feature's columns hold the
values in "when", one entry for each column of dependsOn: the first holds
every value of the first column that allows the same values, so that, for
example, the 110 habitat types that allow only "No" are one group. None in
"when" stands for a blank column. A row that no feature can make the filter
offer, such as one keyed on an empty value that coalesce rules out, is left
out. Where that value is also one the column can hold, it stays, and
blankAs names it: in "when" it stands for the value and for a blank. A column
that depends on nothing has one group, with "when" empty.

It reads the filters the template uses: a list column equal to a feature
column, to a fixed value, to several feature columns joined end to end, or to
a feature column with a value in its place when it is blank; then, after AND,
a test of the value itself (IN, or NOT IN, a set of values). Anything else
after AND is kept, as it is, as the rule. A filter it cannot read stops the
generator, so a new kind of filter is described, not left out.
"""
import re


class FilterError(Exception):
    """A drop-down's filter that this module cannot read."""


QUOTED = re.compile(r"'((?:[^']|'')*)'")
CURRENT_VALUE = re.compile(r"current_value\('([^']+)'\)\Z")
COALESCE = re.compile(
    r"coalesce\(current_value\('([^']+)'\),\s*'((?:[^']|'')*)'\)\Z")
FIELD_IS = re.compile(r'"([^"]+)"\s*=\s*(.+)\Z', re.S)
VALUE_IN = re.compile(r'(NOT\s*\(\s*)?"([^"]+)"\s+IN\s*\(([^()]*)\)(\s*\))?\Z',
                      re.S)
# The columns of the two stages share their name after these words, as
# "Baseline Habitat Type" and "Proposed Habitat Type" do.
STAGE_WORDS = ("Baseline ", "Proposed ")


def split_top(text, separator):
    """text split on separator where it is outside brackets and quotes."""
    parts, depth, quoted, start, index = [], 0, False, 0, 0
    while index < len(text):
        char = text[index]
        if char == "'":
            quoted = not quoted
        elif not quoted and char == "(":
            depth += 1
        elif not quoted and char == ")":
            depth -= 1
        elif (not quoted and depth == 0
              and text.startswith(separator, index)):
            parts.append(text[start:index].strip())
            index += len(separator)
            start = index
            continue
        index += 1
    parts.append(text[start:].strip())
    return parts


def unquote(text):
    return text.replace("''", "'")


def read_part(text):
    """One feature column in a key: (column, its value when blank)."""
    found = CURRENT_VALUE.match(text)
    if found:
        return found.group(1), None
    found = COALESCE.match(text)
    if found:
        return found.group(1), unquote(found.group(2))
    raise FilterError(f"cannot read {text}")


def read_key(text):
    """The right side of the key test: a fixed value, or the feature
    columns whose values make the key, in order."""
    text = text.strip()
    found = QUOTED.fullmatch(text)
    if found:
        return unquote(found.group(1)), []
    if text.startswith("concat(") and text.endswith(")"):
        return None, [read_part(part) for part in
                      split_top(text[len("concat("):-1], ",")]
    return None, [read_part(text)]


def read_value_test(text, stored):
    """A test of the stored value itself: (keep it?, its values)."""
    found = VALUE_IN.match(text.strip())
    if not found or found.group(2) != stored or (
            bool(found.group(1)) != bool(found.group(4))):
        return None
    values = {unquote(value) for value in QUOTED.findall(found.group(3))}
    return not found.group(1), values


def read_filter(expression, stored):
    """A filter as (list column, fixed value, key parts, value tests, rule).
    """
    if not expression:
        return None, None, [], [], None
    clauses = split_top(expression, " AND ")
    found = FIELD_IS.match(clauses[0])
    if not found:
        raise FilterError(f"cannot read {expression}")
    fixed, parts = read_key(found.group(2))
    tests, rule = [], []
    for clause in clauses[1:]:
        test = read_value_test(clause, stored)
        if test is None:
            rule.append(clause)
        else:
            tests.append(test)
    return (found.group(1), fixed, parts, tests,
            " AND ".join(rule) or None)


def split_key(key, parts, choices):
    """A list key, the feature columns' values joined end to end, split into
    one value for each part: every part after the first is one of its
    column's choices, the longest that ends the key. None for a blank
    column. None for the whole key when no feature can make it: an empty
    part where coalesce puts a value in place of a blank column, or an empty
    key compared with a column directly, as NULL equals nothing; concat
    joins a blank column as empty, so an empty part of a joined key is a
    blank column."""
    values = []
    for column, _ in reversed(parts[1:]):
        ending = next((choice for choice in sorted(
            choices.get(column, ()), key=len, reverse=True)
            if choice and key.endswith(choice)), None)
        if ending is None:
            raise FilterError(
                f"key {key!r} does not end with a value of {column}")
        values.insert(0, ending)
        key = key[:-len(ending)]
    values.insert(0, key)
    found = []
    for value, (column, blank) in zip(values, parts):
        if value == "" and (blank is not None or len(parts) == 1):
            return None
        found.append(None if value == "" or (
            blank is not None and value == blank
            and blank not in choices.get(column, ())) else value)
    return found


def ordered(values):
    return list(dict.fromkeys(values))


def group_rows(pairs):
    """Group (when, value) pairs: the values each `when` allows, then the
    first column's values that allow the same values for the same values
    of the rest."""
    allowed = {}
    for when, value in pairs:
        allowed.setdefault(tuple(when), []).append(value)
    if list(allowed) == [()]:
        return [{"when": [], "values": ordered(allowed[()])}]
    groups = {}
    for when, values in allowed.items():
        same = (tuple(when[1:]), tuple(ordered(values)))
        groups.setdefault(same, []).append(when[0])
    return [{"when": [firsts, *rest], "values": list(values)}
            for (rest, values), firsts in groups.items()]


def allowed_values(described, use, choices):
    """What one drop-down that reads a list allows, as the module docstring
    gives it. described is the list as gpkg_spec describes it; use its
    drop-down; choices the values each of the feature's columns allows."""
    stored = use["storedColumn"]
    key_column, fixed, parts, tests, rule = read_filter(use["filter"],
                                                       stored)
    columns = described["columns"]
    stored_at = columns.index(stored)
    key_at = columns.index(key_column) if key_column else None
    pairs = []
    for row in described["rows"]:
        value = row[stored_at]
        if fixed is not None and row[key_at] != fixed:
            continue
        if any((value in values) != keep for keep, values in tests):
            continue
        when = split_key(row[key_at], parts, choices) if parts else []
        if when is not None:
            pairs.append((when, value))
    return {"dependsOn": [column for column, _ in parts],
            "blankAs": {column: blank for column, blank in parts
                        if blank is not None
                        and blank in choices.get(column, ())},
            "groups": group_rows(pairs),
            "rule": rule}


def without_stage(column):
    for word in STAGE_WORDS:
        if column.startswith(word):
            return column[len(word):]
    return column


def shared_names(depends_on):
    """The heading for each column a list's values follow, the same for the
    columns of both stages: "Habitat Type" for Baseline Habitat Type and
    Proposed Habitat Type, but a column's own name when they differ."""
    headings = []
    for names in zip(*depends_on):
        short = {without_stage(name) for name in names}
        headings.append(short.pop() if len(short) == 1 and len(set(names)) > 1
                        else " or ".join(ordered(names)))
    return headings
