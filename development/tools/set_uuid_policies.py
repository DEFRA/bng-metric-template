"""Give each new baseline feature its own feature_uuid.

A post-intervention row names its baseline feature by `feature_uuid`, so the
service refuses a file in which two baseline features share one: it cannot
tell which of them is the parent. The default value `uuid('WithoutBraces')`
gives a drawn feature a new uuid, but QGIS does not use the default when it
makes a feature from another one. Measured on QGIS 3.42.1:

- Split Features gives every part the uuid of the feature that was split.
- Duplicate Feature, and a paste into the layer the features were copied
  from (QGIS duplicates them), give the copy the uuid of the original.
- A paste from another layer or file keeps the uuid that the pasted row
  brings with it, and a row pasted twice gets it twice.

The first two follow the field's split and duplicate policies, which were
"Duplicate". This sets both to "Default value", so each new part or copy gets
a new uuid and the feature that was split or copied keeps its own. QGIS reads
split policies from 3.30 and duplicate policies from 3.38. An older QGIS
ignores them and loads the project.

A paste from elsewhere follows neither policy. It follows the unique
constraint: QGIS replaces a pasted value that the layer already holds, or
that an earlier row of the same paste brought, with the default. This gives
`feature_uuid` a soft unique constraint. Soft, so a file that already holds a
shared uuid shows a warning on the row and still saves.

The constraint also covers a split or a copy in a QGIS that ignores the
policies. Measured on QGIS 3.22.16: the project loads with every layer valid,
and a split part, a duplicate and a paste each get a new uuid.

    python3 development/tools/set_uuid_policies.py [--check] <project.qgz>

Edits the policy and constraint elements in place and leaves every other byte
alone, for the same reasons as qgz_actions.py. Running it twice changes
nothing. It refuses a policy other than Duplicate or Default value, and then
writes nothing. With --check it writes nothing, lists what it would change,
and exits 1 if anything would change.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from qgz_actions import read_project, write_project     # noqa: E402

CHECK = "--check"
FIELD = "feature_uuid"
BASELINE_LAYERS = (
    "Area Habitats Baseline",
    "Vertical Area Habitats Baseline",
    "Hedgerows Baseline",
    "Watercourses Baseline",
    "Individual Trees Baseline",
)
POLICY_SECTIONS = ("splitPolicies", "duplicatePolicies")
DEFAULT_VALUE = "DefaultValue"
# The policy QGIS writes when none was chosen. Any other was chosen, so the
# tool will not replace it.
REPLACEABLE = ("Duplicate", DEFAULT_VALUE)
# QgsFieldConstraints: ConstraintUnique = 2, ConstraintStrengthSoft = 2.
UNIQUE_FLAG = 2
SOFT = "2"

MAPLAYER = re.compile(r"<maplayer\b.*?</maplayer>", re.S)
LAYER_NAME = re.compile(r"<layername>([^<]*)</layername>")
POLICY = re.compile(rf'<policy\b[^>]*\bfield="{FIELD}"[^>]*/>')
CONSTRAINT = re.compile(rf'<constraint\b[^>]*\bfield="{FIELD}"[^>]*/>')


def one_in(pattern, section, block):
    """(start, end, text) of the one match inside <section> of the block."""
    body = re.search(rf"<{section}>.*?</{section}>", block, re.S)
    if body is None:
        raise ValueError(f"no <{section}>")
    found = list(pattern.finditer(body.group(0)))
    if len(found) != 1:
        raise ValueError(f"{len(found)} {FIELD} entries in <{section}>")
    start = body.start() + found[0].start()
    return start, start + len(found[0].group(0)), found[0].group(0)


def set_attribute(tag, name, value):
    return re.sub(rf'\b{name}="[^"]*"', f'{name}="{value}"', tag, count=1)


def replace(block, start, end, text):
    return block[:start] + text + block[end:]


def set_policies(block, layer, errors):
    for section in POLICY_SECTIONS:
        start, end, tag = one_in(POLICY, section, block)
        current = re.search(r'\bpolicy="([^"]*)"', tag).group(1)
        if current not in REPLACEABLE:
            errors.append(f"{layer} / {FIELD}: {section} is {current}")
            continue
        block = replace(block, start, end,
                        set_attribute(tag, "policy", DEFAULT_VALUE))
    return block


def set_unique(block):
    start, end, tag = one_in(CONSTRAINT, "constraints", block)
    flags = int(re.search(r'\bconstraints="(\d+)"', tag).group(1))
    new_tag = set_attribute(tag, "constraints", flags | UNIQUE_FLAG)
    new_tag = set_attribute(new_tag, "unique_strength", SOFT)
    return replace(block, start, end, new_tag)


def rewrite(xml):
    """Return (xml, changed layers, errors). Use the xml only if no errors."""
    changed, errors, seen = [], [], set()

    def layer(match):
        block = match.group(0)
        name = LAYER_NAME.search(block)
        if name is None or name.group(1) not in BASELINE_LAYERS:
            return block
        seen.add(name.group(1))
        try:
            new_block = set_unique(set_policies(block, name.group(1), errors))
        except ValueError as error:
            errors.append(f"{name.group(1)}: {error}")
            return block
        if new_block != block:
            changed.append(name.group(1))
        return new_block

    new_xml = MAPLAYER.sub(layer, xml)
    errors += [f"no layer named {n!r}"
               for n in BASELINE_LAYERS if n not in seen]
    return new_xml, changed, errors


def main(argv):
    check = CHECK in argv
    paths = [a for a in argv if a != CHECK]
    if len(paths) != 1:
        print("usage: set_uuid_policies.py [--check] <project.qgz>",
              file=sys.stderr)
        return 2
    project = paths[0]
    qgs, payload = read_project(project)
    xml = payload[qgs].decode("utf-8")
    new_xml, changed, errors = rewrite(xml)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        print("nothing written", file=sys.stderr)
        return 1
    for name in changed:
        print(f"{name}: a split part or copy gets a new {FIELD}")
    if new_xml == xml:
        print(f"no change needed: {project}")
        return 0
    if check:
        print(f"{len(changed)} layer(s) copy {FIELD} to a new feature "
              f"in {project}")
        return 1
    backup = write_project(project, qgs, payload, new_xml)
    print(f"set the {FIELD} policies on {len(changed)} layer(s) in {project} "
          f"(backup: {backup})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
