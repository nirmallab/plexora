"""The notebook is desktop-only on the website: its API answers 409 desktop_only there, so the
viewer pages do not load the scripts that call it (the web smoke counts every 409 as a failure)."""

import os
import subprocess
import sys


def _viewer_scripts(backend):
    env = {**os.environ, "PLEXORA_BACKEND": backend} if backend else {
        k: v for k, v in os.environ.items() if k != "PLEXORA_BACKEND"}
    out = subprocess.run([sys.executable, "-c", "from plexora.plugins.scimap import PLUGIN; print(len(PLUGIN.viewer_scripts))"],
                         env=env, capture_output=True, text=True, check=True)
    return int(out.stdout.strip().splitlines()[-1])


def test_the_website_loads_no_scimap_viewer_scripts():
    assert _viewer_scripts("browser") == 0


def test_the_desktop_still_loads_them():
    assert _viewer_scripts(None) > 0
