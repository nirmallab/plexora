"""Plexora runs SCIMAP Pro only under a SCIMAP Pro licence.

Owner, 2026-12-13: Analyze and Segment & Quantify both need SCIMAP Pro's own
licence; Plexora offers no Starter use of either. Every SCIMAP Pro call
Analyze makes is a runner job, so `runner.submit` is the one gate. These
tests meet the gate as an unlicensed install does (`scimappro_gate`); every
other test runs past it (conftest `_scimappro_gate_open`).
"""

import shutil

import pytest

from plexora import paths
from plexora.plugins.scimap.server import install, licence, runner
from plexora.plugins.scimap.server.adapter import RunError

pytestmark = pytest.mark.scimappro_gate


@pytest.fixture(autouse=True)
def _fresh_licensing():
    """`_licensing` is cached; each test has its own licence directory."""
    licence.forget()
    yield
    licence.forget()


def _issuer(monkeypatch):
    from biocognia.testing import Issuer

    lic = licence._licensing()
    if lic is None:
        pytest.skip("SCIMAP Pro is not installed in this environment")
    return Issuer(monkeypatch, lic.product), lic


def test_without_a_licence_a_run_is_refused_before_it_is_queued():
    job = runner.Job("tool", lambda job: None, label="anything")
    with pytest.raises(RunError) as raised:
        runner.submit(job)
    err = raised.value
    assert err.code == "license_required"
    assert err.action == {"label": "Add license", "kind": "licence"}
    assert "separate product with its own license" in err.message
    assert job.id not in {j["id"] for j in runner.active()}


def test_the_refusal_is_a_402_the_page_answers_with_add_license():
    from plexora.plugins.scimap.server import errors

    with pytest.raises(RunError) as raised:
        licence.require()
    assert errors.STATUS[raised.value.code] == 402


def test_a_licence_opens_the_gate(monkeypatch):
    issuer, lic = _issuer(monkeypatch)
    issuer.install(lic)
    assert licence.state()["licensed"] is True
    assert licence.gate_open() is True
    assert licence.require() is None


def test_a_trial_counts(monkeypatch):
    issuer, lic = _issuer(monkeypatch)
    issuer.install(lic, issuer.issue(lic.product, trial=True))
    assert licence.state()["tier"] == "trial"
    assert licence.gate_open() is True


def test_the_manifest_is_found_where_set_up_segmentation_installed_scimappro(monkeypatch):
    """A pip-installed Plexora has no SCIMAP Pro of its own; once Segment &
    Quantify's setup has installed one, its licence can be read and added."""
    real = install.package_dir()
    if real is None:
        pytest.skip("SCIMAP Pro is not installed in this environment")
    monkeypatch.setattr(install, "package_dir", lambda: None)
    licence.forget()
    try:
        assert licence._licensing() is None
        target = paths.segment_runtime_dir() / "site" / "scimappro" / "_license"
        target.mkdir(parents=True)
        shutil.copy(real / "_license" / "manifest.json", target / "manifest.json")
        licence.forget()
        assert licence._licensing() is not None
    finally:
        licence.forget()
