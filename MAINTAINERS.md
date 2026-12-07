# Maintaining the template

The BNG Service QGIS habitat mapping template and a QGIS plugin that converts
sites into and out of it. Also a generated example site at the scale of a
Nationally Significant Infrastructure Project (NSIP), and a generator for
small sites.

The conversion code uses only the Python standard library. Only the plugin
needs QGIS.

## What is where

| Folder | What it holds |
| --- | --- |
| `templates/bng-service/` | **The template.** An empty QGIS project, its reference lists, and `BNG Service template - User Guide.docx`, the user guide |
| `templates/legacy-ne/` | The Natural England template as it ships |
| `templates/bng-service-labels/` | `templates/bng-service/` with a label on every habitat feature, built by `development/tools/build_labels_template.py`. For testing with users. `templates/README.md` describes the labels |
| `templates/bng-service-ukhab/` | `templates/bng-service/` with the Natural England map styles, built by `development/tools/build_ukhab_template.py`. Internal use only until the styles are cleared. `templates/README.md` lists its differences and gaps |
| `plugin/` | **The plugin.** Source, `build_plugin.py`, and `plugin/README.md`, the installation page |
| `reference/` | The Statutory Metric workbooks, the Excel GIS import tool and the user guide. Every reference list in the template is checked against these |
| `scale-test-nsip/` | The example site: generator, claim checks, `README.md`, `VERIFICATION.md` and the generated output |
| `site-generator/` | **The site generator.** Builds a small synthetic site from inputs such as the number of parcels, the area and the location. See its `README.md` |
| `development/tools/` | Tools that maintain the template. Nothing here is needed to use it |
| `user-research/` | Handouts for user research rounds. Each is a dated snapshot of its round, not kept in step with the template; see [The user guide](#the-user-guide) |
| `spec/` | **The GeoPackage specification**, generated from the template: `gpkg-spec.md` for people, `gpkg-spec.json` for tools; `list-notes/` holds the hand-written notes on its lists. See [The GeoPackage specification](#the-geopackage-specification) |

**This file is for maintainers.** Users get `BNG Service template - User Guide.docx`
with the template and the example site, and `plugin/README.md`, which
points to it, with the plugin.

## The user guide

**`templates/bng-service/BNG Service template - User Guide.docx` is the one source of the user
guide.** It covers the template and the plugin, and it follows the sections of
Natural England's guide JP039 (`reference/Biodiversity Metric and SSM - GIS
tools User Guide.pdf`). Edit it in Word.

When you change the template or the plugin in a way that a user sees, update
the guide in the same pull request: a layer, a column, a list value, a button,
a plugin tool or a step. Its Appendix A lists every column of every layer, so
a new or renamed column always needs an edit there. Update the version table in
section 1.2 when the plugin version or the template format version changes.

**The handouts in `user-research/` are dated snapshots, not part of the
guide.** Each describes the template and plugin versions of its research
round, which `user-research/README.md` lists, and a later change does not
update it. Before a new round, check each handout against the current
template and plugin, or write a new one.

After the merge, publish the guide to Confluence: replace the content of the
page *DRAFT: Service Template User Guide* (BMD space) and attach the new
`.docx`.

## The plugin

**Edit the code only in `plugin/bng_template_convert/`.** It is the only
copy. The build zips it with `plugin/README.md`, so the plugin carries its
installation page. The build also copies into the zip each drop-down list that the
converter reads from `templates/bng-service/CSV References` and
`templates/legacy-ne/CSV References`, and fails if one is missing. A change to
one of those lists therefore needs a new build, and the new zip must be sent
to the users of the plugin.

```sh
cd plugin && python3 build_plugin.py   # -> plugin/dist/bng_template_convert.zip
```

To install, in QGIS select **Plugins** > **Manage and Install Plugins...** >
**Install from ZIP**, then select the zip and **Install Plugin**. Accept the
untrusted source warning. The tools show under **Plugins** > **BNG Template
Convert** and in the **Processing Toolbox**.

**An export to the Metric and a conversion into the template each need an
empty copy of the target file.** Users most often get this wrong.

### Running the conversions without QGIS

The modules also run from the command line:

```sh
cd plugin/bng_template_convert

python3 new_to_old.py INPUT.gpkg -o OUT_DIR
        [--format gpkg|csv|both] [--consolidate] [--merge-irreplaceable]
        [--carry-lineage] [--dry-run]

python3 old_to_new.py --baseline BASE.gpkg [--post-intervention PI.gpkg]
        -o OUT_DIR [--into TEMPLATE.gpkg [--force]] [--dry-run]

python3 to_metric.py INPUT.gpkg --metric METRIC.xlsm|.xlsx -o OUT
        [--consolidate] [--allow-occupied]
```

## What conversion to legacy loses

The converter gives a warning for each of these:

- **Vertical area habitats are not in the legacy GeoPackages.** Legacy has
  no layer for them, so a calculation from those files leaves out their
  units. `Habitats.csv` for the GIS import tool does hold them, in square
  metres, after the area habitats.
- **Irreplaceable habitat flags are dropped.** Legacy has no column for them,
  so the converter lists area habitats in `Irreplaceable habitats.csv` and
  names irreplaceable trees in a warning.
- **Lineage keys are dropped**, unless lineage is recorded in comments. The
  plugin records it by default. The command line needs `--carry-lineage`.
- **Split features are flagged.** When a baseline hedgerow, watercourse or
  tree becomes several features, each converted row repeats the parent
  reference. Legacy expects one row for each reference, so its result can
  differ.
- **Enhanced trees keep `Enhanced`.** The Natural England tree list offers
  only `Retained` and `Lost`, so their template shows it in brackets.
- **An existing tree that gets worse keeps `Created`,** and its baseline tree
  gets a `Lost` row, as the Metric records it as lost and created again. The
  Natural England list offers `Created` only for a newly planted tree, so
  their template shows it in brackets.
- **Baseline comments are not in the import tool CSVs,** which hold one row
  for each post-intervention feature. Merging CSV rows replaces their
  comments with a note.
- **Loss rows copy the parent shape.** Legacy cannot record a removal by
  absence, so the conversion writes a loss row with the baseline shape. The
  length removed is exact. The stretch removed is not known. A tree is kept
  or felled whole: each legacy tree row has a `Count` of 1.

Conversion back from legacy drops the loss rows, because the template records a
removal by leaving the feature out.

**The BNG Service template stores list labels without a list number**, as
`Fairly Poor`. The Natural England template stores the numbered form, as
`4. Fairly Poor`. Conversion from legacy removes the number. Conversion to
legacy adds it back from the legacy list, for the same habitat or watercourse
type, with three exceptions:

- `Created` on an existing watercourse becomes `4. Created`. The Natural
  England list does not offer this value: its fourth option for an existing
  watercourse is `4. Lost`.
- A watercourse loss row that the conversion adds is written as `Lost`. The
  Natural England list offers it only as `4. Lost`.
- A tree's proposed condition gets no number, because the Natural England
  template stores the words alone.

The Metric workbook holds only the words. In the import tool CSVs, conditions
and retention categories have no number, but riparian encroachment keeps it.
Hedgerow lists have no numbers.

**Template areas are in hectares**, as in the Metric. Legacy areas are whole
square metres. The conversion changes the unit in both directions.

**A vertical area habitat's `Area` is in hectares too**, labelled
`Area (ha)`. The surveyor estimates it on site and types it in: QGIS cannot
measure a face from a line, and a length × height leaves in windows, doors and
other gaps. The conversion to legacy writes it to `Habitats.csv` in square
metres, like any area. The legacy GeoPackages do not hold vertical area
habitats, so it is not converted for them.

## The example site

`scale-test-nsip/hs2-phase2a-subsection/` is a generated rail corridor at NSIP
scale: 34,847 features across 11 layers, of which 11,554 are baseline area
habitats. It is a full copy of the template with data in it.

**The site is generated, not committed.** It is approximately 100 MB. The
generator rebuilds it to the same bytes in approximately seven seconds. Run
these from this folder:

```sh
python3 scale-test-nsip/generator/generate.py                  # whole corridor
python3 scale-test-nsip/generator/generate.py --fraction 0.12  # one section
```

The 12% section fits in one Metric workbook and goes to
`scale-test-nsip/hs2-phase2a-subsection-12pc/`.

**The template is always the source.** Each run copies the project file, the
reference lists and the surveyor's guide from `templates/bng-service/`.

**Every value in the site is one that a drop-down offers.** The generator does
not use the drop-downs, so each run ends with a check of every value against
the filtered list that QGIS shows for that row. The run fails on a value that
is not in the list. To check any site folder:

```sh
python3 scale-test-nsip/generator/dropdown_check.py <site folder>
```

`scale-test-nsip/VERIFICATION.md` is the runbook for the template, each
plugin tool and the service, with the measured results. The checks it uses are
in `scale-test-nsip/verify/`.

**Never edit the site by hand.** Change the template or the generator, and
generate again.

## Maintenance tools

**The template buttons are Python stored in the `.qgz` project XML.** Edit
them only with the tools in `development/tools/`, which change no other byte.
A project saved from QGIS loses the button short titles.
`development/tools/README.md` describes each tool.

**The same tools keep the field settings of the template in step.** Each
tool that writes the project first saves a timestamped copy beside it. Move
the copies out of `templates/bng-service/` before a new example site is
generated: the first run of the generator copies the whole folder.

| Change | Tool |
| --- | --- |
| Edit the code of a button | `patch_actions.py` |
| Rename the buttons or change their order | `rename_actions.py` |
| Add a column to the layers | `add_field.py`, with `--gpkg`. It adds the column to the empty tables and copies its settings from a layer that has it |
| Remove a column from the layers | `drop_field.py`, after the column is dropped from `Layers/BNG Service Layers.gpkg` and no button reads it |
| Change a filtered drop-down, or a field of a post-intervention layer | `reset_stale_dropdowns.py`, then `set_paste_defaults.py` |
| Add an `Order` column to a reference list | `order_dropdowns.py` |
| Change which habitats the Vertical Area Habitats layers offer | The lists in `CSV References/Vertical Area Habitats/`, then `limit_vertical_habitats.py`, then `reset_stale_dropdowns.py`. Keep those habitats out of the area habitat lists in `CSV References/Habitats/` (Options, Distinctiveness and Condition); the tests check it |
| Keep `To be created` off the baseline hedgerow and watercourse type lists | `drop_to_be_created.py`. The reference lists keep it, as the key of a Created feature's lists |
| Change a reference list of either template | `plugin/build_plugin.py`, then send the new zip to the users of the plugin |
| Test a button against a site | `run_actions_headless.py`, with the Python that comes with QGIS |
| Change the map styles of the UKHab symbology copy | `build_ukhab_template.py`. The copy is never edited by hand: its styles come from `templates/legacy-ne/` |
| Change the most characters a text column holds, or add a text column | `TEXT_LIMITS` in `plugin/bng_template_convert/gpkg_common.py`, then `set_text_widths.py`. Make the same change in bng-metric-backend `src/validation/geopackage/text-limits.js`, sync the schema into bng-library and pin it again (see [Text widths](#text-widths)) |

**A paste gives a post-intervention row the same lineage as the Copy
button.** The lineage comes from default value expressions on the
post-intervention layers. `set_paste_defaults.py` and
`reset_stale_dropdowns.py` write them from the rules in `paste_lineage.py`.
The parent is the one baseline feature whose shape is exactly the shape of the
pasted feature.

**A hedge whose condition gets worse is `Created`, on purpose.** It is the
same hedge, in effect retained in a worse condition. But a retained habitat
cannot get worse, and no other Retention Category fits, so the Metric team
asks ecologists to record it as `Created`. The Metric then counts the whole
baseline hedge as lost and the new hedge as created. The Statutory
Biodiversity Metric User Guide (June 2026), section 5, *Habitat retention*,
also asks for it to be created 30 or more years in advance: record "the
same area and habitat type as created in a lower condition" and "set the
'habitat created in advance' function to 30 plus years". The rule covers
the area and hedgerow modules. So `set_field_rules.py` fills a blank **Habitat created in advance/years** with
`30+` on an area, vertical area, hedgerow or individual tree row that is `Created`, has a
baseline type, keeps that type, and has a Proposed Condition ranked below
its Baseline Condition (Good, Fairly Good, Moderate, Fairly Poor, Poor;
hedgerows use three of these in the same order). The same or a better
condition gets no default: a same-type `Created` row such as grassland
stripped for temporary works and reseeded is a new creation, and keeps its
temporal risk. An N/A condition has no rank and gets no default. A change of
type, such as built-on ground, gets no default, and nor does a watercourse,
which follows the Metric's own creation rules. **A `30+` on any other row is
kept, with a warning.** The Metric allows creation in advance in general,
for example for habitat banking, so the template does not refuse `30+`
elsewhere. But a default expression cannot tell a `30+` it filled from one
the surveyor chose, so it cannot clear one left behind on a row changed,
for example, to `Enhanced`, where it would credit the habitat at once with
gains it has not made. A soft constraint on the field shows a warning in the
form instead, and the row still saves. `DegradedAdvance` in
`tests_qgis/test_template_behaviour.py` checks it.

Every advance and delay drop-down offers blank, `0` to `30` and `30+`.
`set_field_rules.py` writes that list. A value outside it is cleared when
the row is saved, and it does not count as a year above 0. Only a blank
becomes `30+`: a text value cleared on that save stays blank.

The surveyor keeps the
copied row, so the hedge keeps its link to its baseline parent, and its own
hedge type. That is why `Hedgerow Habitat Options - post.csv` offers each
hedge type its own type when `Created`, and not `N/A`. With `N/A`, a
surveyor could save a Created hedge with no type, which the Metric cannot
count; a lost hedge is recorded by deleting its row. It is an edge case for
the Metric calculation. Keep those rows: `DegradedHedgeListsTest` in
`tests/test_reference_lists.py` checks them, and `DegradedHedgerowTest` in
`tests/test_to_metric.py` checks what the Metric makes of such a hedge.

**A tree whose condition gets worse is `Created` too.** A tree is an area
habitat in the Metric, so the same rule applies: lost, and created again in
the same size class and setting, in a lower condition, 30+ years in advance.
The surveyor keeps the copied tree, which stays `Existing` and linked to its
parent, and sets it to `Created`. So `Individual tree Retention.csv` offers
`Existing,Created`; the condition options offer every condition, Good to
Poor, for an existing tree that is `Created`; and the size, type and setting
options offer each tree its own value when `Created`, not `N/A`, which the
Metric cannot count. A newly planted tree (`N/A` at baseline) still offers
every choice. `set_field_rules.py` fills `30+` on an `Existing` tree that
keeps its Urban or Rural setting, the Metric's habitat type for a tree, in a
worse condition; a `Newly Planted` tree is planting, as the BNG service
reads it. Convert to legacy writes the baseline tree as a `Lost` row and
warns, as the Natural England list has no `Created` for an existing tree. `DegradedTreeListsTest` in `tests/test_reference_lists.py`
checks the lists, `DegradedTreeTest` in `tests/test_to_metric.py` what the
Metric makes of such a tree, and `DegradedTrees` in
`tests_qgis/test_template_behaviour.py` the form.

**An existing watercourse set to `Created` keeps its own type, too.** The
Metric team asks for an existing watercourse to be recordable as `Created`,
as a hedge is. `Watercourse Habitat Options - post.csv` therefore offers each
watercourse type its own type when `Created`, and not `N/A`, which has no
condition or encroachment and which the Metric cannot count. Its own type
offers every condition and encroachment of the type, so the encroachment can
be worse than the baseline's. Unlike a hedge, the template has no recipe for
a watercourse that gets worse: the surveyor applies the Metric's own
watercourse rules, including its years created in advance. A culvert offers
only `Poor` and no encroachment, so a `Created` culvert is never worse.
`DegradedWatercourseListsTest` in `tests/test_reference_lists.py` checks the
lists, and `CreatedExistingWatercourseTest` in `tests/test_to_metric.py`
checks what the Metric makes of such a watercourse.

After any change to the template, check that the nine generated settings,
the Enhanced tree style, the text widths and the template version record are in step. Each command gives "no change
needed" on a template that is in step, and exits with 1 otherwise:

```sh
P="templates/bng-service/BNG Service Habitat Mapping.qgz"
python3 development/tools/set_field_rules.py --check "$P"
python3 development/tools/reset_stale_dropdowns.py --check "$P"
python3 development/tools/set_paste_defaults.py --check "$P"
python3 development/tools/order_dropdowns.py --check "$P"
python3 development/tools/allow_blank.py --check "$P"
python3 development/tools/require_shape.py --check "$P"
python3 development/tools/limit_vertical_habitats.py --check "$P"
python3 development/tools/style_enhanced_trees.py --check "$P"
python3 development/tools/drop_to_be_created.py --check "$P"
python3 development/tools/set_text_widths.py --check "templates/bng-service/Layers/BNG Service Layers.gpkg"
python3 development/tools/set_template_version.py --check "templates/bng-service/Layers/BNG Service Layers.gpkg"
```

Then build the UKHab symbology and labelled copies again, which take every
change to `templates/bng-service/`, and commit them with the change:

```sh
python3 development/tools/build_ukhab_template.py
python3 development/tools/build_labels_template.py
```

Then generate the example site again. Its run ends with `dropdown_check.py`.

## Text widths

**Each text column of the template's GeoPackage declares the most characters
it holds**, as `TEXT(n)`. GDAL, and so QGIS, reads `n` as the field width. A
character is a Unicode code point, not a byte. The limits are those of the
Natural England template:

| Columns | Characters |
| --- | --- |
| `Habitat Ref`, `Parent Ref`, every drop-down and filled-in column of a habitat layer, `Location` | 99 |
| `Spatial risk category` | 255 |
| `Comment` on every habitat layer; `Site Name`, `Survey Details`, `Mapped by`, `Company` and `Base Map` on the Red Line Boundary | 999 |
| `feature_uuid`, `parent_uuid`, `parent_geom` | No limit (`TEXT`) |

**`Spatial risk category` is the one exception to 99.** Two values of the
intertidal habitats in `CSV References/Habitats/Habitats Spatial Risk.csv` are
101 and 115 characters long. The Natural England template declares 99 and
offers them all the same. The field is locked at `N/A` today, but its width
must hold every value of its list. `DropDownsFitTest` in
`tests/test_text_widths.py` checks every value of every drop-down against the
width of its column.

**`TEXT_LIMITS` in `plugin/bng_template_convert/gpkg_common.py` is the
template's one list of the limits.** `set_text_widths.py` writes it into the
template. Convert from legacy declares it in each GeoPackage it creates, and
warns about a value over it. A new text column must go into the list first:
`set_text_widths.py` stops on a text column that is not in it.

**The BNG service enforces the same limits**, in bng-metric-backend
`src/validation/geopackage/text-limits.js`, and refuses a file with a value
over its limit. It reads the widths through bng-library's synced copy of the
template schema. A backend test checks that the limit of each limited column
equals the width the template declares. So make a change to a limit there
too, then sync the schema into bng-library again and pin the new version.

**SQLite does not enforce a declared width.** QGIS does it in the form: its
text editor stops typing at the width, on a single-line field and on
`Comment` alike, so the template has no constraint for it. GDAL writes a
longer value from elsewhere, such as the field calculator, with a warning in
the log. The form shows such a value whole, and cuts it to the width when an
edit of the row is saved. Convert from legacy writes a longer legacy value
whole, and names it, for the surveyor to shorten. Like the service, it does not
count the spaces at the start and end of a value. `TextLimits` in
`tests_qgis/test_template_behaviour.py` checks the form.

The two ref buttons never write a ref over 99 characters. `Tidy PI refs after
splitting` leaves a ref of 99 characters, which has no space for its letter,
and names it. `Rename a ref` refuses a new ref over 99 characters. With a new
ref of exactly 99 characters, it changes `Parent Ref` but not the lettered
`Habitat Ref` of a split row, and names that row.

**The widths did not raise the template version from 1.0.** A width does not
change what the GeoPackage holds: `TEXT(n)` has the same type affinity as
`TEXT`, SQLite does not enforce it, and the service reads `TEXT(n)` as `TEXT`.
So a 1.0 file from before the widths is still a valid 1.0 file, and every
reader of 1.0 reads a file with the widths as before. The template was not
released before the change.

## Template version

**The template's GeoPackage records which format it follows, and which
version.** The BNG service reads the record to know how to read a file, and
refuses a file that has none, or a version it does not support. A surveyor's
file keeps the version of the template copy it started from.

The record is one row of the GeoPackage metadata extension, referenced to the
whole GeoPackage:

| Column of `gpkg_metadata` | Value |
| --- | --- |
| `md_scope` | `dataset` |
| `md_standard_uri` | `tag:defra.gov.uk,2026:bng-metric/gpkg-format` |
| `mime_type` | `application/json` |
| `metadata` | `{"format": "bng-service", "version": "1.0"}` |

To read it, select the `metadata` of the row with that `md_standard_uri`.
GDAL shows it as the dataset metadata item `GPKG_METADATA_ITEM_1`.
`read_template_version()` in `plugin/bng_template_convert/gpkg_common.py`
reads it, and refuses a file that records it more than once.

**Another tool can write a file in this format.** It must write this record,
as well as the template's tables, columns and values. The service checks the
whole file, not only the record: the record says which version the file
claims to be, and the service checks the file against that version.

**It is not a row of its own in `gpkg_extensions`.** GDAL, and so QGIS,
warns about an extension that it does not know: on every open of the file
when its scope is `read-write`, and on every edit when it is `write-only`.
GDAL knows the metadata extension, gives no warning, and keeps the record
when the layers are edited or when it writes its own metadata.

**The version is `TEMPLATE_VERSION` in `gpkg_common.py`.** The plugin writes
it into each GeoPackage that Convert from legacy creates, and
`set_template_version.py` writes it into the template. The generators copy
the template, so their sites carry it too.

**Raise the version for every change to what the GeoPackage holds:** a
table, a column, a geometry type, a value that a drop-down offers, or the
meaning of a value. A change only to the project, such as a button, a style
or a form, does not change it.

- Raise the second number (1.0 to 1.1) for an addition that a reader of the
  earlier version can ignore, such as a new column that can be blank.
- Raise the first number (1.4 to 2.0) for any other change.

To raise it:

1. Change `TEMPLATE_VERSION` in `plugin/bng_template_convert/gpkg_common.py`.
2. Write it into the template:

   ```sh
   python3 development/tools/set_template_version.py "templates/bng-service/Layers/BNG Service Layers.gpkg"
   ```

3. Raise the plugin version, with a changelog line, and rebuild the plugin.
4. Regenerate the GeoPackage specification (below), which records the
   version.
5. Tell the BNG service team. The service refuses the new version until it
   supports it.

## The GeoPackage specification

**Third parties that write BNG plans in the template's format read
`spec/gpkg-spec.md`, or `spec/gpkg-spec.json` in a tool.** It is generated
from the template, `templates/bng-service/`, so it says what the template
holds:

- every table, with its geometry type and coordinate system;
- every column, with its type, its width, whether it may be blank, its
  default, the rule the form holds it to, and its drop-down;
- the values each drop-down column allows, under "Allowed values", and,
  where they depend on other columns of the feature, which go with which;
- the lineage columns, and the version record with the template version.

It reads three parts of the template: the GeoPackage, the QGIS project and
the CSV lists in `CSV References` that the project's drop-downs read. Its
"What this page covers" section says so, and that the project and the
lists are there for the values they allow. Each list is headed by its file name
without `.csv`, so no two lists the drop-downs read may share a file name;
the generator stops if they do.

**Allowed values are shown as a third party needs them, not as QGIS keeps
them.** A list keeps one row for each value a drop-down offers, keyed on the
feature's other columns by the drop-down's filter. A tool that writes a file
uses neither, so `development/tools/allowed_values.py` reads each filter
back into the feature's columns and groups the values each combination of
them allows. Where a column allows at most seven values, short enough to
head a column each (`MAX_TICK_COLUMNS`, `MAX_TICK_HEADINGS`), it is a table
of ticks: a row for each value of the column it depends on, A to Z, and a
column for each value it allows; where it depends on two, the rows follow
the template's order of the second, then of the first, with a scale such as
Good to Poor kept in order and blank last, so Irreplaceable Habitat is a row for each
habitat type under `Yes` and `No`. Where it allows more, as a broad
habitat's habitat types are, each value of the column it depends on is
followed by them in a grid of three columns with an empty header, which the
page leaves out. The site centres each tick. Each list's section ends
with a link to its CSV file on GitHub, for a reader who wants the rows as
QGIS reads them. The JSON keeps each list's rows, and adds the same
values as its `uses`. It reads the filters the template uses now: a list
column equal to a feature column, a fixed value, feature columns joined end
to end, a value in place of a blank column, and a test of the value itself.
Anything else after `AND` is shown as a rule, in the template's own
expression, which a note can put in plain words. A filter it cannot read
stops the generator: teach `allowed_values.py` to read it.

**A list can carry a note** for what its values do not say on their own,
such as why a habitat type allows both `Yes` and `No` in `Habitat
Irreplaceable`. Write it, in
Markdown and without headings, in `spec/list-notes/`, named after the list:
`spec/list-notes/Habitat Irreplaceable.md`. The generator puts it under the
list's heading, above its values, as a blockquote, which the GitHub Pages
site shows as a highlighted "Note" box; and in the JSON as the list's `notes`; a
list with no note has `notes: null`. The note is the only part of a list
written by hand, so the values still come from the CSV. The generator stops
on a note for a list no drop-down reads, so rename or remove the note when
you rename or remove its list. Regenerate after editing a note, as after a
template change.

A "Building tools and integrations" section points third parties at
`spec/gpkg-spec.json` and at [bng-library](https://github.com/DEFRA/bng-library),
which carries a copy of the specification. The library copies it with its
own `npm run sync:template`, so after a template change, run that there too.
If the library's install command changes, update
`tools_md()` in `gpkg_spec.py`.

The hand-written [QGIS template schema and design](https://eaflood.atlassian.net/wiki/spaces/BMD/pages/6607277195/QGIS+template+schema+and+design)
page explains why the template is designed as it is, and links to the
specification for its tables and columns.

**Regenerate it with every change to the template**, of the GeoPackage or
the project, and commit `spec/` with the change:

```sh
python3 development/tools/gpkg_spec.py
```

It reads no clock, so an unchanged template gives the same bytes. The
Converters, generators and template files job of `tests.yml` runs it with
`--check`, after the tests, which writes nothing and prints how the
committed copy differs. A pull request whose specification is out of date
fails it.

**Previewing.** Every pull request also builds the GitHub Pages site from
the branch, as `publish-spec-pages.yml` will on merge, and uploads it as the
`specification-site` artifact, kept for 14 days. The run's summary links to
it: download it, unzip it and open `index.html`.

**Publishing.** On a merge to `main` that changes `spec/gpkg-spec.md`, or
`publish_spec.py` or `markdown_to_confluence.py`, which turn it into the
page, `.github/workflows/publish-spec.yml` publishes it to its Confluence
page, with `development/tools/publish_spec.py`, as the backend publishes its
data dictionary. After its introduction, the page has a table of contents
of its sections and of each table and list, which Confluence builds from the
headings. An unchanged page is not republished. The job is skipped until
these repository settings are set, under Settings → Secrets and variables →
Actions:

| Setting | Kind | Value |
| --- | --- | --- |
| `CONFLUENCE_BASE_URL` | Variable | `https://eaflood.atlassian.net/wiki`, the wiki the backend publishes to |
| `CONFLUENCE_GPKG_SPEC_PAGE_ID` | Variable | `6650628812`, the ID of [BNG Service Template GeoPackage Specification](https://eaflood.atlassian.net/wiki/spaces/BMD/pages/6650628812/BNG+Service+Template+GeoPackage+Specification), under 3rd Party Interoperability in the BMD space |
| `CONFLUENCE_USER_EMAIL` | Secret | The email of an Atlassian account that can edit that page |
| `CONFLUENCE_API_TOKEN` | Secret | An Atlassian API token for that account |

The page must exist before the first publish: the script updates it by its
ID, keeps its title, and replaces its whole body, so anything written on it
by hand is lost at the next publish. To set the settings again, for a new
page or a rotated token, with an account that administers the repository:

```sh
gh variable set CONFLUENCE_BASE_URL -R DEFRA/bng-metric-template --body "https://eaflood.atlassian.net/wiki"
gh variable set CONFLUENCE_GPKG_SPEC_PAGE_ID -R DEFRA/bng-metric-template --body "6650628812"
gh secret set CONFLUENCE_USER_EMAIL -R DEFRA/bng-metric-template   # prompts for the value
gh secret set CONFLUENCE_API_TOKEN -R DEFRA/bng-metric-template    # prompts for the value
```

The workflow runs only when those files change, so start it by hand for
the first publish once the settings are set, or after a change to the
settings:

```sh
gh workflow run publish-spec.yml -R DEFRA/bng-metric-template
```

(or Actions → Publish GeoPackage specification → Run workflow). The
command returns before GitHub creates the run, so wait a few seconds, then
find the run and watch it by its ID:

```sh
gh run list --workflow publish-spec.yml -R DEFRA/bng-metric-template --limit 1
gh run watch <run-id> -R DEFRA/bng-metric-template
```

To see the page it would publish, without Confluence:

```sh
python3 development/tools/publish_spec.py --dry-run
```

**A change the generator cannot describe stops it**, naming the table and
column: a drop-down widget it does not know, a list it cannot find or read,
a list without a column a drop-down stores, shows or filters on, or the
lineage columns on the wrong stage. Teach the generator the change, then
regenerate.
