# bng-metric-template

The **BNG Service QGIS habitat mapping template**, and the tools around it. A
surveyor maps a site's baseline and post-intervention habitats in the
template, then uploads the single GeoPackage it produces to the Biodiversity
Net Gain (BNG) service.

The repo also holds:

- **BNG Template Convert**, a QGIS plugin that converts sites between this
  template, the Natural England template and the Statutory Biodiversity Metric
  workbook
- **two site generators**, one at the scale of a Nationally Significant
  Infrastructure Project (NSIP) and one for small sites
- **the reference material** that every drop-down list is checked against
- **the maintenance tools** that keep the template's project file in step

The conversion code and the generators use only the Python standard library.
Only the plugin needs QGIS.

## What is where

| Folder | What it holds | Who it is for |
| --- | --- | --- |
| `templates/bng-service/` | **The template.** An empty QGIS project, its GeoPackage, its reference lists, and `BNG Service template - User Guide.docx`, the user guide | Surveyors |
| `templates/bng-service-labels/` | The template with a label on every habitat feature, built from `templates/bng-service/`. For testing with users | Surveyors, in user research |
| `templates/bng-service-ukhab/` | The template with the Natural England (extended UKHab) map styles, built from `templates/bng-service/`. Internal use only until the styles are cleared | Surveyors, internally |
| `templates/legacy-ne/` | The Natural England template, as Natural England publishes it | Comparison and conversion |
| `plugin/` | **The plugin.** Source, `build_plugin.py`, and `README.md`, which tells you how to install it | Surveyors and maintainers |
| `user-research/` | Handouts for user research rounds, such as the December 2026 summary of how the template differs from the NE template. Each is a dated snapshot of its round, not kept in step with the template; see its `README.md` | Surveyors, in user research |
| `reference/` | The Statutory Metric workbooks, the Excel GIS import tool and the published guidance | Maintainers |
| `scale-test-nsip/` | The NSIP-scale test site: generator, claim checks, `README.md` and `VERIFICATION.md`, the runbook | Maintainers and testers |
| `site-generator/` | Builds small synthetic sites (1 to 50 parcels) from inputs such as the area and the location | Testers |
| `development/tools/` | The tools that maintain the template's project file. Nothing here is needed to use the template | Maintainers |

**[`MAINTAINERS.md`](MAINTAINERS.md) is the guide for maintainers.** Read it
before changing the template, the plugin or the generators.

## Using the template

1. Copy the whole `templates/bng-service/` folder. The data lives in the
   GeoPackage and the reference lists are found by relative path, so the
   project needs the folder around it.
2. Open `BNG Service Habitat Mapping.qgz` in QGIS. It was built in QGIS 3.42.
3. Follow `BNG Service template - User Guide.docx` in the same folder.

Keep `templates/bng-service/` itself unchanged. Work in copies.

## Building the plugin

```sh
cd plugin && python3 build_plugin.py   # -> plugin/dist/bng_template_convert.zip
```

In QGIS, select **Plugins** > **Manage and Install Plugins...** > **Install
from ZIP**. `plugin/README.md` explains each tool.

**A change to a reference list needs a new plugin build.** The build copies
the drop-down lists the converter reads into the zip, and fails if one is
missing.

## Generating test sites

The generated sites are not committed. Each one is rebuilt from the template,
to the same bytes, in a few seconds:

```sh
python3 scale-test-nsip/generator/generate.py      # NSIP-scale rail corridor, about 100 MB
python3 site-generator/generate_site.py --habitats 10 --area-ha 3 --centre 451000,206000
```

## Tests

The tests in `tests/` cover the converters, the generators, the plugin build
and the template files. They use the Python standard library only, and take
about 20 seconds. Run them from this folder:

```sh
python3 -m unittest discover -s tests -t .
```

They work on copies in a temporary folder and leave the repo unchanged.
`tests/README.md` says what each module checks. A test marked as an expected
failure records a known bug in the code it tests.

The tests in `tests_qgis/` check the template's field rules and buttons as
QGIS itself applies them. They run in the official `qgis/qgis` Docker image;
`tests_qgis/README.md` gives the command. `.github/workflows/tests.yml` runs
both suites on every pull request.

## Rules for changing the template

- **Never save the template from QGIS.** The template's Action buttons are
  Python stored in the project XML, and a save from QGIS loses parts of them.
  Change the project only with the tools in `development/tools/`.
- **Check the generated settings after any change.** `MAINTAINERS.md` lists
  the `--check` commands. Then generate the NSIP site again: its run checks
  every value against the drop-down lists.
- **Rebuild and redistribute the plugin** after a change to a reference list.

## Working with the BNG service

This repo is a sibling of the BNG service repos. The
[bng-metric-harness](https://github.com/DEFRA/bng-metric-harness) links to it
as `template`, beside the frontend and backend. The verification scripts in
`scale-test-nsip/verify/` load the service's own validation from a backend
checkout beside this repo (`../bng-metric-backend`), or from the folder that
`BACKEND_DIR` names.

The harness also holds Defra's Statutory Biodiversity Metric User Guide in
Markdown (`reference/metric-user-guide/`), and the `/metric-guidance` Claude
Code skill that answers questions from it.
