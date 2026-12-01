"""Build the GitHub Pages site that publishes the GeoPackage specification.

Third parties cannot reach the Confluence page publish_spec.py writes, so
.github/workflows/publish-spec-pages.yml also publishes the specification to
https://defra.github.io/bng-metric-template/ on a merge to main that changes
it. The site is two files:

    index.html      spec/gpkg-spec.md as a web page, converted by
                    markdown_to_confluence.py, as the Confluence page is
    gpkg-spec.json  spec/gpkg-spec.json, as it is committed, for tools

Pages serves them as they are, with nothing in between to change the text.
The same specification gives the same bytes. To build the site and open it:

    python3 development/tools/build_spec_site.py --out _site
"""
import argparse
import html
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from markdown_to_confluence import markdown_to_storage        # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SPEC_DIR = REPO_ROOT / "spec"
MARKDOWN_NAME = "gpkg-spec.md"
JSON_NAME = "gpkg-spec.json"

TITLE = re.compile(r"<h1>(.*?)</h1>")
SECTION = re.compile(r"<h([23])>(.*?)</h\1>")
TAG = re.compile(r"<[^>]+>")
NOT_SLUG = re.compile(r"[^a-z0-9]+")

STYLE = """
:root { color-scheme: light dark; --rule: #b1b4b6; --shade: #f3f2f1; }
@media (prefers-color-scheme: dark) {
  :root { --rule: #505a5f; --shade: #1d1f20; }
}
body { font: 16px/1.5 system-ui, sans-serif; max-width: 72rem;
       margin: 0 auto; padding: 1rem; }
code { font-size: 0.9em; }
table { border-collapse: collapse; display: block; overflow-x: auto;
        margin: 1rem 0; }
th, td { border: 1px solid var(--rule); padding: 0.25rem 0.5rem;
         text-align: left; vertical-align: top; }
th { background: var(--shade); }
blockquote { border-left: 4px solid var(--rule); margin: 1rem 0;
             padding: 0.25rem 1rem; background: var(--shade); }
nav li { margin: 0.1rem 0; }
"""


def slug(text, taken):
    """An anchor for a heading: its words, made unique on the page."""
    base = NOT_SLUG.sub("-", text.lower()).strip("-") or "section"
    anchor, number = base, 2
    while anchor in taken:
        anchor, number = f"{base}-{number}", number + 1
    taken.add(anchor)
    return anchor


def with_contents(body):
    """Give each section and subsection an anchor, and list them in a
    table of contents before the first section."""
    taken, entries = set(), []

    def anchor(match):
        level, inner = match.group(1), match.group(2)
        text = html.unescape(TAG.sub("", inner))
        name = slug(text, taken)
        entries.append((level, name, inner))
        return f'<h{level} id="{name}">{inner}</h{level}>'

    body = SECTION.sub(anchor, body)
    if not entries:
        return body
    items, open_list = [], False
    for level, name, inner in entries:
        link = f'<a href="#{name}">{inner}</a>'
        if level == "2":
            items.append("</ul></li>" if open_list else "")
            items.append(f"<li>{link}<ul>")
            open_list = True
        else:
            items.append(f"<li>{link}</li>")
    items.append("</ul></li>")
    contents = (f'<nav><h2>Contents</h2><ul>{"".join(items)}</ul></nav>'
                .replace("<ul></ul>", ""))
    split = body.find('<h2 id="')
    if split < 0:
        split = body.find('<h3 id="')
    return f"{body[:split]}{contents}\n{body[split:]}"


def page(markdown):
    body = with_contents(markdown_to_storage(markdown))
    found = TITLE.search(body)
    title = html.unescape(TAG.sub("", found.group(1))) if found else (
        "GeoPackage specification")
    return ("<!DOCTYPE html>\n"
            '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, '
            'initial-scale=1">\n'
            f"<title>{html.escape(title)}</title>\n"
            f"<style>{STYLE}</style>\n</head>\n<body>\n"
            f"{body}\n</body>\n</html>\n")


def build(out, spec_dir=SPEC_DIR):
    out.mkdir(parents=True, exist_ok=True)
    markdown = (spec_dir / MARKDOWN_NAME).read_text(encoding="utf-8")
    (out / "index.html").write_text(page(markdown), encoding="utf-8",
                                    newline="\n")
    shutil.copyfile(spec_dir / JSON_NAME, out / JSON_NAME)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True,
                        help="the folder to write the site to")
    args = parser.parse_args(argv)
    build(args.out)
    print(f"Wrote the specification site to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
