# tools

Tools that maintain the template and check what it produces. Nothing here is
needed to use the template or the plugin.

| File | What it does |
| --- | --- |
| `qgz_actions.py` | Reads and writes the button code in a `.qgz` without a change to any other byte. The other tools use it |
| `rename_actions.py` | Removes the list numbers from the button names and puts the buttons in the order a user needs. Safe to run again |
| `patch_actions.py` | Makes text edits to the button code. Each edit is an exact piece of old text and its replacement, made in every button with that name. Safe to run again |
| `add_field.py` | Adds a column to layers of the template. It puts the column after a named one in each empty GeoPackage table, and copies each setting of the same field from another layer: the widget, alias, policies, default, constraints and table column. It checks the layer names before writing anything, and rebuilds each table in one transaction, so a failure leaves it as it was. Safe to run again |
| `drop_field.py` | Removes the configuration of a field from the layers of a project: the widget, alias, policies, default, constraints, table column and form settings. Use it after a column is dropped from the GeoPackage. Safe to run again |
| `run_actions_headless.py` | Runs a button outside QGIS against a real site, so that its logic can be tested |
| `reset_stale_dropdowns.py` | Gives each filtered drop-down a rule that clears its value when an earlier choice makes the value invalid. Without the rule, QGIS keeps the old value in brackets. On a post-intervention layer the rule also fills Retention Category and the Proposed values of a pasted feature. Safe to run again |
| `set_paste_defaults.py` | Gives the lineage columns of each post-intervention layer the default values that make a pasted feature get the lineage the Copy button writes. Safe to run again |
| `set_uuid_policies.py` | Gives each new baseline feature its own `feature_uuid`. Sets the split and duplicate policies of `feature_uuid` on every baseline layer to Default value, so a split part or a duplicated feature gets a new uuid, and gives the column a soft unique constraint, so a paste of a uuid the layer already holds gets a new one. Without them QGIS copies the uuid, and the service refuses a baseline that holds one twice. QGIS before 3.30 ignores the policies, but the constraint covers all three cases there (measured on 3.22.16). Safe to run again |
| `paste_lineage.py` | The rules that the two tools above share: which baseline layer each post-intervention layer is copied from, and the expressions that find the parent of a pasted feature |
| `allow_blank.py` | Gives every drop-down a blank choice: the `<NULL>` entry on a Value Map, and "Allow NULL value" on a Value Relation. Safe to run again |
| `set_field_rules.py` | Fills in and locks the columns a surveyor never chooses: Distinctiveness from the habitat type, Baseline Strategic Significance (`Low`) and Spatial risk category (`N/A`). Makes Proposed Strategic Significance a `Low`/`High` drop-down that starts at `Low`, is never blank, and is `Low` and greyed out on a Retained row. Makes each advance and delay drop-down a list of blank, `0` to `30` and `30+`, and clears a stored value that is not one of those years. Greys out years in advance while years of delay is a year above 0, and the other way round. Fills a blank years in advance with `30+` on an area, vertical area, hedgerow or individual tree row whose condition gets worse: `Created`, keeping its baseline type (a tree's Urban or Rural setting), in a condition ranked below the baseline's. Gives the field a soft constraint, a warning that does not stop a save, on a `30+` on any other row of those layers. Safe to run again. Run it before `reset_stale_dropdowns.py` |
| `rename_field.py` | Renames a field wherever the project names it as a whole, quoted name: settings, expressions and button code. Rename the GeoPackage column too. Safe to run again |
| `rename_table.py` | Points the layers at a GeoPackage table under its new name. Rename the table with GDAL too, which renames its index and triggers. Safe to run again |
| `require_shape.py` | Gives the ref column of each data layer a hard constraint that the row has a shape, so a paste of rows with no shape (what Copy Layer leaves on the clipboard) opens the Fix Pasted Features dialog instead of adding blank rows. Safe to run again |
| `order_dropdowns.py` | Makes each drop-down show its items in the order of the `Order` column of its reference list. Safe to run again |
| `limit_vertical_habitats.py` | Makes the Vertical Area Habitats layers offer only the broad habitats of the habitats the Metric counts by vertical area, Urban (green walls) and Intertidal hard structures: the Baseline Broad Habitat Type list on both layers, and the filter of Proposed Broad Habitat Type, whose list is shared with the area habitat layers. Takes Intertidal hard structures, whose every habitat is a vertical one, off both area habitat layers: their Baseline Broad Habitat Type list, and the filter of Proposed Broad Habitat Type. Run `reset_stale_dropdowns.py` after it. Safe to run again |
| `read_parent_baseline.py` | Makes each post-intervention layer read its baseline values from the row's parent (template version 1.1): the drop-down filters that read a baseline value read the parent's, through `parent_uuid` or else `Parent Ref`, and a row with no parent reads blank, so its lists offer every value the Metric allows a new habitat. Gives each layer read-only `Parent` fields (`Parent Habitat Type` and so on), expression fields of the project that the form shows and the attribute table hides. Safe to run again |
| `drop_to_be_created.py` | Takes `To be created` off the Baseline Hedge Type and Baseline River Type drop-downs of the hedgerow and watercourse layers. It is how the Natural England template recorded a new feature; the BNG Service template records a new feature on the Post-Intervention layer only, with no parent, and the service reads the value as no habitat type. The reference lists keep it. Safe to run again |
| `set_text_widths.py` | Declares the most characters each text column of the template's GeoPackage holds, as `TEXT(n)`, from `TEXT_LIMITS` in `plugin/bng_template_convert/gpkg_common.py`: 99 for refs, drop-downs and `Location`, 255 for `Spatial risk category`, whose list holds two intertidal values of 101 and 115 characters, and 999 for `Comment` and the other site details. Changes only the text of each table definition in `sqlite_master`, on a copy that must pass `PRAGMA integrity_check` before it replaces the file. Stops on a text column that is not in the list. Safe to run again |
| `set_template_version.py` | Records the template version in the template's GeoPackage: one row of the GeoPackage metadata extension, with the version in `TEMPLATE_VERSION` of `plugin/bng_template_convert/gpkg_common.py`. `MAINTAINERS.md` says when to raise it. Safe to run again |
| `gpkg_spec.py` | Generates the GeoPackage specification, `spec/gpkg-spec.json` and `spec/gpkg-spec.md`, from the template's GeoPackage and project: tables, columns, widths, defaults, drop-downs and their lists, the lineage columns and the version record. Gives the same bytes from the same template. With `--check` it writes nothing and prints how the committed copy differs; CI runs it so |
| `publish_spec.py` | Publishes `spec/gpkg-spec.md` to its Confluence page, converted by `markdown_to_confluence.py`. Run by `.github/workflows/publish-spec.yml`; `--dry-run` prints the page |
| `markdown_to_confluence.py` | Converts the specification's Markdown to Confluence storage format. A port of the backend's converter |
| `build_spec_site.py` | Builds the GitHub Pages site that publishes the specification to third parties, who cannot reach Confluence: `spec/gpkg-spec.md` as one HTML page with a table of contents, converted by `markdown_to_confluence.py`, and `spec/gpkg-spec.json` as it is committed. The page says when the specification last changed on `main`, from git, in place of the Markdown's note on how it is generated. Gives the same bytes from the same commit. Run by `.github/workflows/publish-spec-pages.yml`, and on every pull request by `tests.yml`, which uploads the site as the `specification-site` artifact for review before merge; `--out DIR` names the folder |
| `style_enhanced_trees.py` | Gives Individual Trees Post-Intervention an `Enhanced` rule for each `Retained` rule: the same shape and size for the tree's size and Urban or Rural setting, in Natural England's Enhanced purple. The tree style comes from Natural England, whose list has no `Enhanced`, so an Enhanced tree was not drawn. Changes only that renderer. Safe to run again |
| `build_labels_template.py` | Builds `templates/bng-service-labels/`: a copy of `templates/bng-service/` with a label on every habitat layer, the `Habitat Ref` on the baseline and the `Habitat Ref` with the Retention Category on the post-intervention, free to move clear of each other, with the post-intervention label first where they compete. Gives the same bytes from the same template. With `--check` it writes nothing and names each file out of step |
| `template_copy.py` | What the two `build_*_template.py` tools share: copies `templates/bng-service/` with a changed project, writes the `.qgz` with fixed dates so a build gives the same bytes, and compares a fresh build with the committed copy |
| `build_ukhab_template.py` | Builds `templates/bng-service-ukhab/`: a copy of `templates/bng-service/` with the map styles of the Natural England template. Replaces each data layer's renderer, opacity and labels with those of its Natural England layer, keeps the vertical area habitats' own, and adds the Natural England Condition, Distinctiveness and Retention view-only layers. Changes the values in the styles to the BNG Service ones: no list numbers and no `Lost`. Takes no labels. Gives the same bytes from the same templates. With `--check` it writes nothing and names each file out of step |
| `check_metric_lookups.py` | Checks each condition in a filled Metric workbook against the lookup rows of the same workbook |
| `check_legacy_template.py` | Checks the recorded findings about the Natural England template against `templates/legacy-ne/`. Put a fresh download there to check them again |

## Editing the buttons

**The four attribute-table buttons are Python stored as XML attributes in the
`.qgz`.** Do not save the project through QGIS to change them. QGIS drops the
button short titles and rewrites 3 MB of project.

`qgz_actions.py` changes the attribute in place. A round trip of all 20
action bodies gives the original bytes. Two rules are necessary for this:

- QGIS does not escape `>` in an attribute.
- An action body ends at the first raw double quote after `action="`. Only
  some actions have an `<actionScope>` child.

Each tool that writes a project first saves a copy beside it, named
`.backup-YYYYMMDD-HHMMSS`. A second copy made in the same second gets `-2`
added, and so on, so that no copy replaces another. Git ignores these copies.
The NSIP generator copies the whole template folder when it makes a new
working copy. Move the copies out of `templates/bng-service/` once a change is
checked.

**The same button is stored once for each layer.** The copies differ only in
the layer names and in a few lines. `patch_actions.py` therefore takes each
edit once and makes it in every copy. An old text that is not found exactly
once in a copy stops the run before anything is written. An edit whose new
text is already in place counts as made.

## Running the tools

Run these from the root of this repo:

```sh
python3 development/tools/rename_actions.py "templates/bng-service/BNG Service Habitat Mapping.qgz"
python3 development/tools/reset_stale_dropdowns.py "templates/bng-service/BNG Service Habitat Mapping.qgz"
python3 development/tools/patch_actions.py "templates/bng-service/BNG Service Habitat Mapping.qgz" edits.py
python3 development/tools/add_field.py "templates/bng-service/BNG Service Habitat Mapping.qgz" "<field>" --gpkg "templates/bng-service/Layers/BNG Service Layers.gpkg" --layer "<layer>" --like "<layer with the field>" --after "<field before it>"
python3 development/tools/drop_field.py "templates/bng-service/BNG Service Habitat Mapping.qgz" "<field>"
python3 development/tools/set_paste_defaults.py "templates/bng-service/BNG Service Habitat Mapping.qgz"
python3 development/tools/set_uuid_policies.py "templates/bng-service/BNG Service Habitat Mapping.qgz"
python3 development/tools/order_dropdowns.py "templates/bng-service/BNG Service Habitat Mapping.qgz"
python3 development/tools/set_field_rules.py "templates/bng-service/BNG Service Habitat Mapping.qgz"
python3 development/tools/rename_field.py "templates/bng-service/BNG Service Habitat Mapping.qgz" "<old>" "<new>"
python3 development/tools/rename_table.py "templates/bng-service/BNG Service Habitat Mapping.qgz" "<old>" "<new>"
python3 development/tools/allow_blank.py "templates/bng-service/BNG Service Habitat Mapping.qgz"
python3 development/tools/require_shape.py "templates/bng-service/BNG Service Habitat Mapping.qgz"
python3 development/tools/limit_vertical_habitats.py "templates/bng-service/BNG Service Habitat Mapping.qgz"
python3 development/tools/read_parent_baseline.py "templates/bng-service/BNG Service Habitat Mapping.qgz"
python3 development/tools/set_text_widths.py "templates/bng-service/Layers/BNG Service Layers.gpkg"
python3 development/tools/set_template_version.py "templates/bng-service/Layers/BNG Service Layers.gpkg"
python3 development/tools/check_metric_lookups.py "Filled metric.xlsm"
python3 development/tools/check_legacy_template.py
```

The edits file for `patch_actions.py` is Python that defines `EDITS`, a
list of `(button name, old text, new text)` tuples. The edits are made in list
order.

`drop_field.py` removes the field from every layer that configures it. Add
`--layer "<layer name>"` once for each layer to limit it. Drop the column from
`Layers/BNG Service Layers.gpkg` as well. The tool does not change button
code, so edit any button that reads the field first. It names any other
element that still refers to the field, and does not remove it.

`set_field_rules.py`, `reset_stale_dropdowns.py`, `set_paste_defaults.py`,
`order_dropdowns.py`, `allow_blank.py`, `require_shape.py`,
`set_uuid_policies.py` and `read_parent_baseline.py` take `--check` before
the project. With `--check` they
write nothing, list what they would change, and exit with 1 if a change is
needed. A template that is in step gives "no change needed" from all eight. `set_text_widths.py` and
`set_template_version.py` take `--check` too, before the GeoPackage. Run the eight in that order:
`reset_stale_dropdowns.py` manages only the filtered drop-downs that
`set_field_rules.py` leaves.

## Defaults for a pasted feature

A surveyor can fill a post-intervention layer with the Copy button, or by
copying baseline features and pasting them into the layer. The button writes
the lineage itself. A paste goes through QGIS, which fills each column from
its default value expression. The defaults make a paste write the same values
as the button:

- `Habitat Ref`, `Parent Ref`, `parent_uuid` and `parent_geom` come from the
  parent. `parent_geom` is the parent's shape as WKT at 3 decimal places,
  the same text that the button writes.
- `Retention Category` is `Retained`.
- Each `Proposed` value is the value of its `Baseline` twin, when
  `Retention Category` is `Retained`.
- On trees, `Category` is `Existing`. On hedgerows and watercourses,
  `Baseline Length` is the length rounded to 3 decimal places.

The `Baseline` values, `Irreplaceable Habitat` and the typed `Area`
of a vertical area habitat need no default. A paste matches columns by name,
so it carries every column that the two layers share.

The parent is the one baseline feature whose geometry is exactly the same as
the pasted feature: the same vertices in the same order. The expressions find
it with `overlay_equals` and refer to the baseline layer by its id, so a
renamed layer does not break them. When no baseline feature is the same, or
more than one is, the feature gets none of these values. A new feature drawn
exactly on a baseline feature, for example a tree placed by snapping, is the
same shape and gets the lineage. The surveyor guide tells the user to place a
replacement tree or hedge off the old one, or to turn snapping off.

The values are written only while a feature is created. QGIS fills the
columns of a new feature in column order, and a default sees NULL in its own
column and in every later one. `parent_uuid` is the second-last column of
each table, so it is NULL while the feature is created. The Retention and
Proposed defaults apply only while `parent_uuid` is NULL, so a value that the
surveyor clears later stays clear. The lineage columns are never recomputed on
an edit. A moved vertex makes the shape differ from the parent, and the lookup
then gives NULL.

QGIS keeps one default for each column. The filtered drop-downs already have
the reset rule of `reset_stale_dropdowns.py`, so that tool puts the pre-fill
into its rule: `if("F" IS NULL, <pre-fill>, <reset>)`. `set_paste_defaults.py`
writes the other columns. It refuses to replace a default that it did not
write, and then writes nothing. A `Proposed` pre-fill also needs
`"Retention Category" = 'Retained'`, because Copy writes the `Baseline` twins
only beside `Retained` (`paste_lineage.prefill_gate`). Run both tools after
any change to the fields of a post-intervention layer.

**The pasted feature gets no lineage when its shape changes on the way in.**
Avoid Overlap trims a polygon pasted over an existing post-intervention
feature. A paste from a layer in another coordinate reference system is
transformed. In both cases the shape no longer equals the baseline feature.

Three limits follow from the design:

- A hedgerow, tree, watercourse or vertical area habitat pasted twice gets
  two rows with the same `parent_uuid`. The service refuses a hedgerow, tree
  or vertical area habitat whose rows add up to more than the parent. It
  cannot tell a second watercourse row from a split. An area habitat pasted
  twice is different: Avoid Overlap trims the second paste to an empty
  geometry, which matches no baseline feature, so QGIS adds an empty row with
  no lineage.
- A paste from the baseline is not the only way that QGIS creates a feature
  column by column. Split Features, Duplicate Feature and a paste of a
  post-intervention row do the same: a paste into the same layer goes through
  Duplicate Feature, and a paste from another layer or file goes through the
  paste path. `parent_uuid` is NULL while each of them runs. So when the new
  shape equals one baseline feature, the gate is true, and a pre-fill that
  applies on update replaces the value that the row brought with it. The
  result depends on the type:
  - On hedgerows, trees and watercourses, `Retention Category` is itself such
    a pre-fill. The row becomes `Retained` and its filtered `Proposed` values
    take their `Baseline` twins. No column before `Retention Category` tells
    these cases apart from a paste from the baseline.
  - On area and vertical area habitats, the default of `Retention Category`
    applies only to a blank value, so the row keeps its own. An `Enhanced` or
    `Created` row then keeps its `Proposed` values. A `Retained` row takes the
    `Baseline` twins, which is what Copy writes.

  Typical cases are an unmoved enhanced hedgerow that is duplicated, or a
  copied hedge split at the same vertex as its baseline hedge. The surveyor
  guide tells the user to paste only from the Baseline layer of the same
  project, and to check `Retention Category` and the `Proposed` values after
  a split or paste whose result matches a baseline feature.
- A row with a NULL `parent_uuid` whose shape equals one baseline feature,
  such as a row linked only by `Parent Ref`, gets a blank filtered value
  filled on its next edit.

The behaviour was measured on QGIS 3.42.1 on macOS, with the desktop Paste
Features command. The split and duplicate cases were measured with the PyQGIS
calls that those commands use (`splitFeatures`, `duplicateFeature`). The test
for "being created" depends on the order in which QGIS fills the columns. It has not been measured on the long term releases or
on Windows.

## The order of a drop-down

QGIS shows the items of a drop-down sorted by their key, unless the drop-down
is set to sort by a column of its reference list. The Natural England
template numbers its condition, retention and riparian encroachment labels, as
`1. Good`, and the numbers set the order. The BNG Service template holds the
words only, so without help the items sort alphabetically, with `Fairly Good`
before `Good`. Each such list has an `Order` column. It holds the position of
each item in a sort by the numbered label, and the rows of the list are in
that order.
`order_dropdowns.py` sets each drop-down that reads such a list to sort by the
column. The column is read from the reference list, so the tool needs
the `CSV References` folder beside the project.

How QGIS uses the setting depends on the version:

| QGIS | Order shown |
| --- | --- |
| 3.44 and later | The `Order` column |
| 3.42 | The order of the rows in the file, measured on macOS. QGIS 3.42 accepts the setting but does not read the column |
| 3.40 and earlier | Alphabetical, because these versions do not have the setting |

## Testing a button

`run_actions_headless.py` needs the Python that comes with QGIS, because it
loads the project through PyQGIS. Its arguments are the project, the start of
the button name, and the layer:

```sh
/Applications/QGIS.app/Contents/MacOS/bin/python3 \
    development/tools/run_actions_headless.py \
    "<site>/BNG Service Habitat Mapping.qgz" "Copy baseline" \
    "Hedgerows Post-Intervention" --answer no
```

`--answer` sets the reply to any question that the button asks. The runner
replaces the message bar, the progress dialog and the question box. A change
to a button can then be tested against a site of 11,000 parcels in seconds,
not by hand.

**A button saves as it runs and has no undo. Run it only against a copy of a
site.**
