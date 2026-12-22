"""On the scratch server's path only (serve.sh): the first-time setup, filmed for real.

The plexora conda environment has torch, so Segment & Quantify would find it and never
offer "Set up segmentation". The desktop app's Python has no torch; this makes the
scratch server's own process look like it: importlib.util.find_spec("torch") answers
None there (runtime._imports_here), so the page offers the setup, which then really
installs torch into the scratch data root and downloads InstanSeg into the scratch HOME.

Only the process started with PV_HIDE_TORCH=1: the variable is removed at once, so the
children (pip, the segmentation worker) see the environment as it is.
"""
import os

if os.environ.pop("PV_HIDE_TORCH", None) == "1":
    import importlib.util as _u

    _find = _u.find_spec

    def _find_spec(name, package=None):
        if name == "torch" or name.startswith("torch."):
            return None
        return _find(name, package)

    _u.find_spec = _find_spec
