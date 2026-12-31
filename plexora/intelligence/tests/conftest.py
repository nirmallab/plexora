"""Fixtures for the intelligence engine's tests, on top of the suite-wide ones (the repository's `conftest.py`, which
points Plexora's data, licence, marker graph and shared workspaces into the test's own folder).

The rig (`_cases.py`) runs real SCIMAP Pro functions, so what SCIMAP Pro keeps per user is moved too: its config folder,
its sessions, its licence. The licence is a test certificate signed by a throwaway key, as SCIMAP Pro's own suite does.
"""

from __future__ import annotations

import importlib.util
import os
import socket
from pathlib import Path

import pytest

# Before scimappro is imported, and in every process a test starts: a test run never reports usage.
os.environ.setdefault("SCIMAPPRO_TESTING", "1")

DATA = Path(__file__).parent / "_data"

# Without SCIMAP Pro only the tests that read the source can run (`test_boundaries.py`).
SCIMAPPRO = importlib.util.find_spec("scimappro") is not None
collect_ignore_glob = [] if SCIMAPPRO else ["test_record_*.py"]

_SCIMAPPRO_VARIABLES = ("SCIMAPPRO_LICENSE_FILE", "SCIMAPPRO_LICENSE_JOB_CERT", "SCIMAPPRO_INQUIRY_WAL")


@pytest.fixture(autouse=True)
def contained_scimappro(tmp_path, monkeypatch, _isolated_license):
    """SCIMAP Pro's per-user folders inside the test, its background baseline off, and stray plots kept out of the
    checkout (a plot that names no folder lands in the working directory)."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SCIMAPPRO_CONFIG_DIR", str(tmp_path / "_scimappro"))
    monkeypatch.setenv("SCIMAPPRO_AI_SESSION_DIR", str(tmp_path / "_sessions"))
    monkeypatch.setenv("SCIMAPPRO_INVESTIGATION", "off")
    for name in _SCIMAPPRO_VARIABLES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def scimappro_license(monkeypatch, contained_scimappro):
    """A Pro test licence for SCIMAP Pro: every root but those off by default."""
    if not SCIMAPPRO:
        yield None
        return
    from biocognia.testing import Issuer

    from scimappro._license import LICENSING, PRODUCT, _policy

    LICENSING.reset()
    issuer = Issuer(monkeypatch, PRODUCT)
    issuer.install(LICENSING, issuer.issue(PRODUCT, ent=sorted(set(PRODUCT.roots) - set(_policy.OFF_BY_DEFAULT))))
    yield issuer
    LICENSING.reset()


@pytest.fixture(autouse=True)
def contained_engine(tmp_path, monkeypatch):
    """What the engine keeps per person (notes, preferences, the lookup cache), the folders commands work in and the
    environments they make: inside the test, never the ones of whoever runs it."""
    from plexora.intelligence import folders, paths

    monkeypatch.setenv(paths.ENV, str(tmp_path / "_intelligence"))
    monkeypatch.delenv("PLEXORA_AI_SEARCH", raising=False)
    monkeypatch.setattr(folders, "DEFAULT_ROOT", str(tmp_path / "Biocognia"))
    monkeypatch.setenv("WORKON_HOME", str(tmp_path / "virtualenvs"))


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Refuse any connection that leaves this machine; loopback stays open for the fake gateway."""
    connect, connect_ex, getaddrinfo = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo

    def check(host):
        name = host.decode("ascii", "replace") if isinstance(host, bytes) else host
        if name in ("localhost", "::1", "", None) or str(name).startswith("127."):
            return
        raise OSError(f"the test suite must not touch the network (tried {name!r})")

    def guarded(real):
        def call(self, address):
            if self.family in (socket.AF_INET, socket.AF_INET6):
                check(address[0])
            return real(self, address)
        return call

    def lookup(host, *args, **kwargs):
        check(host)
        return getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded(connect))
    monkeypatch.setattr(socket.socket, "connect_ex", guarded(connect_ex))
    monkeypatch.setattr(socket, "getaddrinfo", lookup)


@pytest.fixture
def example_adata():
    """One imaged tissue: 11,201 cells, nine markers, `phenotype` and `ROI` (SCIMAP Pro's example data, without its
    log layer, embedding and stored results)."""
    import anndata as ad

    return ad.read_h5ad(DATA / "cohort.h5ad")
