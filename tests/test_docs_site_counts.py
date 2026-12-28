"""What the documentation site counts about its own use, in a real Chrome
(tests/browser/docs_site.mjs): totals only, sent when the page is left, and
nothing with Do Not Track, Global Privacy Control or on a copy of the site.

Needs Chrome, node, playwright-core and the built site (`npm run build
--prefix website`); skipped, saying which, without them.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_browser_ai import CHROME, PLAYWRIGHT, ROOT


def test_the_docs_site_counts_totals_and_says_nothing_about_who():
    playwright = Path(os.environ.get("PLEXORA_PLAYWRIGHT_MODULES") or PLAYWRIGHT.parent) / "playwright-core"
    missing = [what for what, there in (("Chrome", CHROME.exists()), ("node", shutil.which("node")),
                                        ("openssl", shutil.which("openssl")), ("playwright-core", playwright.exists()),
                                        ("the built site", (ROOT / "website" / "out" / "index.html").exists())) if not there]
    if missing:
        pytest.skip(f"needs {', '.join(missing)} (see this file's docstring)")
    done = subprocess.run(["node", str(ROOT / "tests" / "browser" / "docs_site.mjs")], cwd=ROOT, capture_output=True,
                          text=True, encoding="utf-8", timeout=180)
    out = json.loads(done.stdout) if done.stdout.strip() else {}
    assert done.returncode == 0 and out.get("ok"), json.dumps(out, indent=1)[-4000:] + done.stderr[-2000:]
