"""The Single-cell analysis section of the docs site.

The site documents what the free app shows. The notebook is in the free app,
but every run is a SCIMAP Pro call, a separate product with its own tiers, so
its pages are marked (`<ScimapBadge />`), say once what SCIMAP Pro's Starter
tier allows and link SCIMAP Pro's licensing page from the section's index
only. No page links a price or a trial. The names the pages quote (the guided
analyses, the export formats) are read from the app, so a rename there fails
here instead of leaving the page wrong.
"""

import re
from pathlib import Path

import yaml

from plexora import links
from plexora.plugins.scimap.server import licence

ROOT = Path(__file__).resolve().parents[1]
SECTION = ROOT / "website" / "content" / "docs" / "(guide)" / "analysis"
PLUGIN = ROOT / "plexora" / "plugins" / "scimap"


def _pages():
    pages = sorted(SECTION.glob("*.mdx"))
    assert pages, f"no pages under {SECTION}"
    return pages


def _body(name):
    return (SECTION / name).read_text(encoding="utf-8")


def test_every_page_carries_the_badge():
    for page in _pages():
        assert "<ScimapBadge" in page.read_text(encoding="utf-8"), f"{page.name}: no <ScimapBadge />"


def test_no_page_links_a_price_or_a_trial():
    priced = (licence.PURCHASE_URL, licence.TRIAL_URL, links.PRICING_URL, "/pricing", "/trial", "/checkout")
    for page in _pages():
        text = page.read_text(encoding="utf-8")
        for address in priced:
            assert address not in text, f"{page.name} links {address}"


def test_only_the_index_links_licensing():
    assert licence.DOCS_URL in _body("index.mdx")
    for page in _pages():
        if page.name != "index.mdx":
            assert licence.DOCS_URL not in page.read_text(encoding="utf-8"), f"{page.name} links licensing"


def test_the_guided_analyses_are_named_as_the_app_names_them():
    text = _body("guided.mdx")
    titles = [yaml.safe_load(path.read_text(encoding="utf-8"))["title"]
              for path in sorted((PLUGIN / "guides").glob("*.yaml"))]
    assert len(titles) == 6, titles
    for title in titles:
        # "{units}" is the data's own word (cells, spots); any one word stands in.
        pattern = re.escape(title).replace(re.escape("{units}"), r"\w+")
        assert re.search(pattern, text), f"guided.mdx does not name the guide '{title}'"


def test_the_export_formats_are_named_as_the_app_names_them():
    source = (PLUGIN / "static" / "scimapWorkspace.js").read_text(encoding="utf-8")
    dialog = source[source.index("async exportDialog()"):]
    formats = re.findall(r'\["(ipynb|py|html|scimap)", "([^"]+)", "(\.[a-z]+)"', dialog)[:4]
    levels = re.findall(r'\["(workflow|results|data)", "([^"]+)"', dialog)[:3]
    assert [f[0] for f in formats] == ["ipynb", "py", "html", "scimap"], formats
    assert [lv[0] for lv in levels] == ["workflow", "results", "data"], levels
    text = _body("export.mdx")
    for _, name, ext in formats:
        assert f"**{name}**" in text and ext in text, f"export.mdx does not name '{name}' ({ext})"
    for _, name in levels:
        assert f"**{name}**" in text, f"export.mdx does not name the level '{name}'"
