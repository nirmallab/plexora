"""The notebook sidecar: what it launches, what it reuses, what it gives up on.

No real server is started. What matters here is the plumbing around it -- the
environment the child is handed (which is the only channel that reaches its
import-time plugin registration), the cache that decides whether to start one
at all, and the failure path, which used to be a 30-second wait ending in the
one explanation that was not true.
"""

import json
import os
import subprocess
import types
import urllib.parse

import pytest

from plexora import jupyter
from plexora.notebook_env import COLAB, Resolved


class FakeProcess:
    def __init__(self, exit_code=None):
        self.returncode = exit_code
        self.terminated = False
        # A real Popen always has one, and the sidecar registry records it so a
        # later kernel can tell a live server from a stale entry. Our own pid
        # stands in: it is a pid that genuinely exists, which is what the
        # liveness pre-filter is asking about.
        self.pid = os.getpid()

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True


@pytest.fixture(autouse=True)
def clean_registry():
    """Never let a fake process reach the real atexit teardown.

    `_ADOPTED` is cleared alongside `_SERVERS`: both are module-level and would
    otherwise carry a sidecar from one test into the next, where the data root
    (and so the on-disk registry) has already been replaced with a fresh one.
    """
    jupyter._SERVERS.clear()
    jupyter._ADOPTED.clear()
    yield
    jupyter._SERVERS.clear()
    jupyter._ADOPTED.clear()


@pytest.fixture
def recorder(monkeypatch):
    """Records what would have been spawned; nothing actually is."""
    calls = types.SimpleNamespace(commands=[], envs=[], probes=[], verified=[], stdins=[])

    def popen(cmd, env=None, **kwargs):
        calls.commands.append(cmd)
        calls.envs.append(env or {})
        calls.stdins.append(kwargs.get("stdin"))
        return FakeProcess()

    monkeypatch.setattr(jupyter, "subprocess",
                        types.SimpleNamespace(Popen=popen, DEVNULL=subprocess.DEVNULL))
    monkeypatch.setattr(jupyter, "_wait_until_ready",
                        lambda port, timeout=30, process=None, token=None:
                            calls.probes.append((port, token)))
    # Would otherwise ask the developer's own machine what Jupyter servers it is
    # running, which is the definition of a flaky test.
    monkeypatch.setattr(jupyter, "verify_proxy_route",
                        lambda prefix, port: calls.verified.append((prefix, port)))
    return calls


def _direct(monkeypatch):
    monkeypatch.setattr(
        jupyter, "resolve_display",
        lambda proxy, base_url: Resolved("", "http://127.0.0.1:{port}",
                                         "127.0.0.1", "direct"))


def _proxied(monkeypatch, prefix="/user/me/"):
    mount = f"{prefix}proxy/{{port}}"
    monkeypatch.setattr(
        jupyter, "resolve_display",
        lambda proxy, base_url: Resolved(mount, mount, "127.0.0.1", "proxy"))


def _on_ood(monkeypatch, node="compute-a-16"):
    mount = f"/rnode/{node}/{{port}}"
    monkeypatch.setattr(
        jupyter, "resolve_display",
        lambda proxy, base_url: Resolved(mount, mount, "0.0.0.0", "ood"))


def _colab(monkeypatch):
    monkeypatch.setattr(jupyter, "resolve_display",
                        lambda proxy, base_url: Resolved("", COLAB, "127.0.0.1",
                                                         "colab"))


# -- what the child is told ----------------------------------------------


def test_the_child_gets_the_settings_that_only_reach_it_as_environment(recorder,
                                                                      monkeypatch,
                                                                      tmp_path):
    _direct(monkeypatch)
    jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)

    env = recorder.envs[0]
    assert env["PLEXORA_DATA_PATH"] == str(tmp_path.resolve())
    assert env["PLEXORA_NOTEBOOK_MODE"] == "1"


def test_plugins_reach_the_child_as_both_a_flag_and_a_variable(recorder,
                                                              monkeypatch, tmp_path):
    """The variable is the one that counts -- Blueprint registration happens
    during the child's first `import plexora`, before argv is read."""
    _direct(monkeypatch)
    jupyter.PlexoraViewer("tonsil", data_dir=tmp_path, plugins="gating")

    assert recorder.envs[0]["PLEXORA_PLUGINS"] == "gating"
    assert "--plugins" in recorder.commands[0]


def test_unset_plugins_are_not_sent_at_all(recorder, monkeypatch, tmp_path):
    """Unset means "everything installed"; "" means a core-only build. Sending
    "" for the former would silently disable every tool."""
    _direct(monkeypatch)
    jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)

    assert "--plugins" not in recorder.commands[0]
    assert "PLEXORA_PLUGINS" not in recorder.envs[0]


# -- the sidecar cache ---------------------------------------------------


def test_a_second_viewer_reuses_the_first_sidecar(recorder, monkeypatch, tmp_path):
    _direct(monkeypatch)
    first = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)
    second = jupyter.PlexoraViewer("spleen", data_dir=tmp_path)

    assert len(recorder.commands) == 1
    assert first._port == second._port


def test_reuse_works_in_proxy_mode_too(recorder, monkeypatch, tmp_path):
    """The bug this fixes: the cache key embedded the base URL, which in proxy
    mode contains the freshly chosen port -- so the lookup could never hit and
    every view() in a hosted notebook spawned another server. Harmless while
    proxying was opt-in; not harmless now that it is reached by default."""
    _proxied(monkeypatch)
    first = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)
    second = jupyter.PlexoraViewer("spleen", data_dir=tmp_path)

    assert len(recorder.commands) == 1
    assert first._port == second._port


def test_a_different_data_directory_gets_its_own_sidecar(recorder, monkeypatch,
                                                        tmp_path):
    _direct(monkeypatch)
    other = tmp_path / "other"
    other.mkdir()
    jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)
    jupyter.PlexoraViewer("tonsil", data_dir=other)

    assert len(recorder.commands) == 2


def test_a_dead_sidecar_is_replaced(recorder, monkeypatch, tmp_path):
    _direct(monkeypatch)
    jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)
    for process in jupyter._SERVERS.values():
        process.returncode = 1

    jupyter.PlexoraViewer("spleen", data_dir=tmp_path)
    assert len(recorder.commands) == 2


# -- failing fast --------------------------------------------------------


def test_a_child_that_exits_is_reported_immediately_with_the_likely_cause():
    """Previously indistinguishable from a slow start, so the cell sat for 30
    seconds and then blamed a timeout."""
    dead = FakeProcess(exit_code=1)

    with pytest.raises(jupyter.ServerStartError) as excinfo:
        jupyter._wait_until_ready(9, timeout=30, process=dead)

    message = str(excinfo.value)
    assert "exited with code 1" in message
    assert "pip install -e ." in message


def test_without_a_process_to_watch_it_still_times_out(monkeypatch):
    monkeypatch.setattr(jupyter.time, "sleep", lambda seconds: None)
    with pytest.raises(jupyter.ServerStartError) as excinfo:
        jupyter._wait_until_ready(9, timeout=0.05)
    assert "did not become ready" in str(excinfo.value)


def test_a_lost_port_race_is_retried_once(monkeypatch, tmp_path):
    """The gap between _free_port() letting a port go and the child binding it
    is real on a busy machine, and losing it is entirely recoverable."""
    attempts = []

    def spawn(data_dir, base_url, port, plugins, host="127.0.0.1", token=None):
        attempts.append(port)
        if len(attempts) == 1:
            raise jupyter.ServerStartError("address in use")
        return FakeProcess()

    monkeypatch.setattr(jupyter, "_spawn_server", spawn)
    port, _base, _token = jupyter._start_server(tmp_path, "")

    assert len(attempts) == 2
    assert port == attempts[1]


def test_a_pinned_port_is_not_retried(monkeypatch, tmp_path):
    attempts = []

    def spawn(data_dir, base_url, port, plugins, host="127.0.0.1", token=None):
        attempts.append(port)
        raise jupyter.ServerStartError("address in use")

    monkeypatch.setattr(jupyter, "_spawn_server", spawn)
    with pytest.raises(jupyter.ServerStartError):
        jupyter._start_server(tmp_path, "", port=8123)

    assert attempts == [8123]


def test_a_token_protected_sidecar_is_probed_with_its_token(monkeypatch):
    """Without this the probe gets a 403, urllib raises, the loop swallows it
    and retries to the deadline -- reporting "did not become ready" about a
    server that was ready all along."""
    asked = []

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(jupyter.urllib.request, "urlopen",
                        lambda url, timeout=None: asked.append(url) or Response())
    jupyter._wait_until_ready(8123, token="s3cret")

    assert asked == ["http://127.0.0.1:8123/config?token=s3cret"]


# -- the URL the viewer shows --------------------------------------------


def test_a_direct_viewer_builds_a_localhost_url(recorder, monkeypatch, tmp_path):
    _direct(monkeypatch)
    viewer = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)

    assert viewer.url == f"http://127.0.0.1:{viewer._port}/tonsil"


def test_a_proxied_viewer_builds_a_path_only_url(recorder, monkeypatch, tmp_path):
    """Path-only on purpose: an iframe resolves it against the notebook page's
    own origin, which is the origin holding the user's auth cookie."""
    _proxied(monkeypatch)
    viewer = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)

    assert viewer.url == f"/user/me/proxy/{viewer._port}/tonsil"


def test_a_project_name_with_spaces_is_quoted(recorder, monkeypatch, tmp_path):
    _direct(monkeypatch)
    viewer = jupyter.PlexoraViewer("Tonsil 2", data_dir=tmp_path)

    assert viewer.url.endswith("/Tonsil%202")


def test_the_iframe_points_at_the_same_url(recorder, monkeypatch, tmp_path):
    _direct(monkeypatch)
    viewer = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)

    assert f'src="{viewer.url}"' in viewer._repr_html_()


def test_open_prints_a_path_only_url_instead_of_launching_a_browser(
    recorder, monkeypatch, tmp_path, capsys
):
    """There is nothing webbrowser could do with "/user/me/proxy/8123/tonsil",
    and the browser on this machine is the wrong one anyway."""
    _proxied(monkeypatch)
    monkeypatch.setattr(jupyter.webbrowser, "open",
                        lambda url: pytest.fail("should not have opened a browser"))
    viewer = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)

    assert viewer.open() == viewer.url
    assert viewer.url in capsys.readouterr().out


def test_open_launches_a_browser_for_a_real_origin(recorder, monkeypatch, tmp_path):
    _direct(monkeypatch)
    opened = []
    monkeypatch.setattr(jupyter.webbrowser, "open", opened.append)
    viewer = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)

    viewer.open()
    assert opened == [viewer.url]


# -- Colab ---------------------------------------------------------------


def test_a_colab_viewer_uses_the_origin_the_frontend_reported(recorder, monkeypatch,
                                                              tmp_path):
    _colab(monkeypatch)
    monkeypatch.setattr(jupyter, "colab_origin",
                        lambda port: "https://abc-8123.googleusercontent.com")
    viewer = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)

    assert viewer.url == "https://abc-8123.googleusercontent.com/tonsil"


def test_colab_without_a_frontend_falls_back_to_its_own_iframe_helper(
    recorder, monkeypatch, tmp_path
):
    """colab_origin needs a live frontend to answer. The helper does not -- it
    emits Javascript that resolves the port in the browser instead."""
    _colab(monkeypatch)
    monkeypatch.setattr(jupyter, "colab_origin", lambda port: None)
    served = []
    monkeypatch.setattr(
        jupyter.PlexoraViewer, "_colab_iframe",
        lambda self: served.append(self._port) or "iframe",
    )
    viewer = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)

    assert viewer.iframe() == "iframe"
    assert served == [viewer._port]


def test_url_says_why_it_cannot_answer_rather_than_returning_a_broken_one(
    recorder, monkeypatch, tmp_path
):
    _colab(monkeypatch)
    monkeypatch.setattr(jupyter, "colab_origin", lambda port: None)
    viewer = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)

    with pytest.raises(RuntimeError) as excinfo:
        viewer.url
    assert "iframe()" in str(excinfo.value)


# -- Open OnDemand: a routable bind, and a token to go with it -----------


def test_the_ood_sidecar_binds_the_address_the_portal_can_reach(recorder,
                                                                monkeypatch,
                                                                tmp_path):
    _on_ood(monkeypatch)
    jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)

    command = recorder.commands[0]
    assert command[command.index("--host") + 1] == "0.0.0.0"


def test_a_loopback_sidecar_stays_loopback_and_tokenless(recorder, monkeypatch,
                                                         tmp_path):
    """Every notebook that worked before must keep working exactly as it did --
    and the Docker image, which binds 0.0.0.0 deliberately and shares one
    server, must not grow a token from this path either."""
    _direct(monkeypatch)
    viewer = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)

    command = recorder.commands[0]
    assert command[command.index("--host") + 1] == "127.0.0.1"
    assert "PLEXORA_AUTH_TOKEN" not in recorder.envs[0]
    assert "?" not in viewer.url


def test_the_ood_token_reaches_the_child_as_environment_only(recorder, monkeypatch,
                                                             tmp_path):
    """A command-line argument would be readable in `ps` by every other user on
    the node -- exactly the people the token exists to keep out."""
    _on_ood(monkeypatch)
    viewer = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)

    token = recorder.envs[0]["PLEXORA_AUTH_TOKEN"]
    assert token
    assert token not in " ".join(str(part) for part in recorder.commands[0])
    assert viewer.url == f"/rnode/compute-a-16/{viewer._port}/tonsil?token={token}"


def test_the_probe_that_waits_for_the_sidecar_is_given_the_token(recorder,
                                                                 monkeypatch,
                                                                 tmp_path):
    _on_ood(monkeypatch)
    viewer = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)

    assert recorder.probes == [(viewer._port, recorder.envs[0]["PLEXORA_AUTH_TOKEN"])]


def test_a_reused_ood_sidecar_keeps_the_token_it_was_started_with(recorder,
                                                                  monkeypatch,
                                                                  tmp_path):
    """The second view() in a notebook does not spawn anything, so it has to
    take the running server's token out of the cache rather than inventing a
    fresh one that would be refused."""
    _on_ood(monkeypatch)
    first = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)
    second = jupyter.PlexoraViewer("spleen", data_dir=tmp_path)

    assert len(recorder.commands) == 1
    assert second._token == first._token


def test_the_exposure_notice_is_printed_once_not_per_cell(recorder, monkeypatch,
                                                          tmp_path, capsys):
    _on_ood(monkeypatch)
    jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)
    said = capsys.readouterr().out
    jupyter.PlexoraViewer("spleen", data_dir=tmp_path)

    assert "0.0.0.0" in said
    assert capsys.readouterr().out == ""


def test_a_loopback_sidecar_cannot_serve_a_viewer_that_needs_a_routable_one(
    recorder, monkeypatch, tmp_path
):
    """Same data directory, same mount template, different bind -- and the
    loopback one is unreachable from the portal, so it is not a cache hit."""
    mount = "/rnode/compute-a-16/{port}"
    monkeypatch.setattr(jupyter, "resolve_display",
                        lambda proxy, base_url: Resolved(mount, mount,
                                                         "127.0.0.1", "explicit"))
    jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)
    _on_ood(monkeypatch)
    jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)

    assert len(recorder.commands) == 2


def test_only_the_jupyter_server_proxy_route_is_verified(recorder, monkeypatch,
                                                         tmp_path):
    """The OOD route needs nothing installed, so probing for the extension
    there would be noise about an irrelevant package."""
    _on_ood(monkeypatch)
    jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)
    assert recorder.verified == []

    _proxied(monkeypatch)
    viewer = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)
    assert recorder.verified == [("/user/me/", viewer._port)]


# -- the jupyter-server-proxy launcher tile ------------------------------


def test_the_launcher_tile_does_not_disable_every_plugin(monkeypatch):
    """The bug: `--plugins ""` was passed unconditionally, and server_cli.py
    writes the flag straight into PLEXORA_PLUGINS, where "" is not "unset" --
    it is the deliberate core-only build. Every launch from the JupyterHub
    tile came up with no tools at all."""
    from plexora import proxy

    monkeypatch.delenv("PLEXORA_PLUGINS", raising=False)
    spec = proxy.setup_plexora()

    assert "--plugins" not in spec["command"]
    assert "PLEXORA_PLUGINS" not in spec["environment"]


def test_the_launcher_tile_passes_plugins_when_they_are_set(monkeypatch):
    from plexora import proxy

    monkeypatch.setenv("PLEXORA_PLUGINS", "gating")
    spec = proxy.setup_plexora()

    command = spec["command"]
    assert command[command.index("--plugins") + 1] == "gating"
    assert spec["environment"]["PLEXORA_PLUGINS"] == "gating"


def test_an_explicit_core_only_build_still_reaches_the_child(monkeypatch):
    from plexora import proxy

    monkeypatch.setenv("PLEXORA_PLUGINS", "")
    spec = proxy.setup_plexora()

    command = spec["command"]
    assert command[command.index("--plugins") + 1] == ""
    assert spec["environment"]["PLEXORA_PLUGINS"] == ""


# -- the launch state: what the viewer opens already showing --------------
#
# All of it is EPHEMERAL: it rides in this one URL and the page applies it
# without writing it back, so a notebook can open the same project a dozen ways
# without any of them becoming the project's saved state.


def test_a_plain_viewer_still_has_no_query_string_at_all(recorder, monkeypatch,
                                                         tmp_path):
    """The whole launch feature has to be invisible when nothing asked for it."""
    _direct(monkeypatch)
    viewer = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path)

    assert viewer.url == f"http://127.0.0.1:{viewer._port}/tonsil"


def test_a_tool_reaches_the_url_as_the_parameter_the_viewer_already_reads(
    recorder, monkeypatch, tmp_path
):
    _direct(monkeypatch)
    viewer = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path, tool="cell_explorer")

    assert viewer.url.endswith("/tonsil?tool=cell_explorer")


def test_overlay_and_channels_travel_as_one_json_parameter(recorder, monkeypatch,
                                                           tmp_path):
    _direct(monkeypatch)
    viewer = jupyter.PlexoraViewer(
        "tonsil", data_dir=tmp_path, overlay="leiden", channels=["DAPI", "CD3"])

    query = urllib.parse.parse_qs(urllib.parse.urlparse(viewer.url).query)
    assert json.loads(query["launch"][0]) == {
        "overlay": "leiden",
        "channels": [{"name": "DAPI"}, {"name": "CD3"}],
    }


def test_a_token_and_a_launch_state_coexist(recorder, monkeypatch, tmp_path):
    """The old `f"{url}?token={...}"` was correct for exactly one parameter."""
    _on_ood(monkeypatch)
    viewer = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path, tool="gating",
                                   overlay="phenotype")

    query = urllib.parse.parse_qs(urllib.parse.urlparse(viewer.url).query)
    assert query["token"] == [recorder.envs[0]["PLEXORA_AUTH_TOKEN"]]
    assert query["tool"] == ["gating"]
    assert json.loads(query["launch"][0])["overlay"] == "phenotype"


def test_channel_options_are_carried_per_channel(recorder, monkeypatch, tmp_path):
    _direct(monkeypatch)
    viewer = jupyter.PlexoraViewer(
        "tonsil", data_dir=tmp_path,
        channels={"DAPI": {"color": "#3366ff", "range": (100, 8000)}, "CD3": None},
    )

    query = urllib.parse.parse_qs(urllib.parse.urlparse(viewer.url).query)
    assert json.loads(query["launch"][0])["channels"] == [
        {"name": "DAPI", "color": "#3366ff", "range": [100.0, 8000.0]},
        {"name": "CD3"},
    ]


def test_the_colab_fallback_builds_its_path_from_the_same_query(recorder,
                                                                monkeypatch,
                                                                tmp_path):
    """It cannot call `.url` -- there is no display base to join onto -- so it
    is the one place the query could silently be dropped."""
    _colab(monkeypatch)
    monkeypatch.setattr(jupyter, "colab_origin", lambda port: None)
    viewer = jupyter.PlexoraViewer("tonsil", data_dir=tmp_path, tool="roi",
                                   overlay="leiden")

    query = viewer._entry_query()
    assert query.startswith("?")
    assert "tool=roi" in query
    assert json.loads(
        urllib.parse.parse_qs(query[1:])["launch"][0])["overlay"] == "leiden"


# -- a bad launch argument fails in the cell that wrote it ----------------


def test_a_single_string_of_channels_is_refused_with_the_fix_in_the_message(
    recorder, monkeypatch, tmp_path
):
    _direct(monkeypatch)
    with pytest.raises(TypeError) as excinfo:
        jupyter.PlexoraViewer("tonsil", data_dir=tmp_path, channels="DAPI")
    assert "['DAPI']" in str(excinfo.value)


def test_a_colour_that_is_not_a_colour_is_refused(recorder, monkeypatch, tmp_path):
    _direct(monkeypatch)
    with pytest.raises(ValueError) as excinfo:
        jupyter.PlexoraViewer("tonsil", data_dir=tmp_path,
                              channels={"DAPI": {"color": "blue"}})
    assert "#3366ff" in str(excinfo.value)


def test_a_range_that_is_not_two_numbers_is_refused(recorder, monkeypatch, tmp_path):
    _direct(monkeypatch)
    with pytest.raises(ValueError):
        jupyter.PlexoraViewer("tonsil", data_dir=tmp_path,
                              channels={"DAPI": {"range": (1, 2, 3)}})
