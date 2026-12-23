"""Run the real licence code once, against a stand-in platform, and keep what it says.

    python capture.py <out dir>        (the plexora environment's python)

Nothing here reaches the real BioCognia platform or touches this Mac's licences:
BIOCOGNIA_DIR and HOME are a temp folder, BIOCOGNIA_SERVER is `biocognia.testing.FakeService`
on a loopback port, and the certificates are signed by `biocognia.testing.Issuer`, a
throwaway key trusted in this process only (the test suites' own tools).

It writes, into <out dir>:
  cli/*.txt                   what `plexora license ...` and `scimappro license ...` print
                              (activate with a key, status, fingerprint, install), for the
                              terminal scenes. The device is the default "macOS computer".
  plexora-free.json           GET /license/status's "license" before anything
  plexora-pro.json            ... after a key or Connect activation (stubs.mjs serves it)
  plexora-offline.json        ... after an offline file is installed
  scimap-licensed.json        SCIMAP Pro's card state (plugin `licence.state()`), activated
  scimap-offline.json         ... from an offline file
  fp.json, device.json        the device reports (`fingerprint --out`)
  plexora.bioc, scimappro.bioc  offline licence files in the portal's format
                              (biocognia-platform workers/core/src/offline.ts)
Keys shown on screen are the demo keys below; they are not real keys.
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

OUT = Path(sys.argv[1]).resolve()
KEY_PLEXORA = "BIOC-7Q2M-K4TD-9WXP-3HNA"
KEY_SCIMAP = "BIOC-R8VN-2HCF-6JTK-Q5ME"

tmp = Path(tempfile.mkdtemp(prefix="pv-lic-"))
for name in ("BIOCOGNIA_TOKEN", "BIOCOGNIA_OFFLINE", "BIOCOGNIA_PORTAL", "PLEXORA_LICENSE_FILE",
             "SCIMAPPRO_LICENSE_FILE"):
    os.environ.pop(name, None)
os.environ.update(BIOCOGNIA_DIR=str(tmp / "biocognia"), HOME=str(tmp / "home"),
                  BIOCOGNIA_NO_HEARTBEAT="1", PLEXORA_DATA_PATH=str(tmp / "data"))
(tmp / "home").mkdir()
(tmp / "data").mkdir()
# What the platform's public GET /v1/features says today (plexora/licensing/switches.py):
# Plexora 3D and Video Studio held back from every licence. serve.sh writes the same file.
SWITCHES = {"at": time.time(), "products": {"plexora": {"off": ["plugin:video_studio", "volume"], "trial": True}}}
(tmp / "data" / "licence_switches.json").write_text(json.dumps(SWITCHES))
os.environ["PLEXORA_FEATURES_URL"] = "off"
os.chdir(tmp)


class Patch:
    """The one `monkeypatch` call Issuer makes."""

    def setattr(self, target, name, value):
        setattr(target, name, value)


from biocognia import environment  # noqa: E402
from biocognia.product import Product  # noqa: E402
from biocognia.testing import FakeService, Issuer  # noqa: E402

from plexora.server.routes.license_routes import status_payload  # noqa: E402
from plexora.licensing import LICENSING as PLX, PRODUCT as PLX_PRODUCT  # noqa: E402
from plexora.licensing import cli as plx_cli  # noqa: E402
from plexora.plugins.scimap.server import licence as scimap_card  # noqa: E402

import scimappro._cli as smp_cli  # noqa: E402
from scimappro._license import LICENSING as SMP  # noqa: E402

issuer = Issuer(Patch())
now = int(time.time())
# The seats' end, as the emails say it (scenes/mail_render.ts): 2027-12-23.
LIC_EXP = int(os.environ.get("PV_LICENCE_END", "1829563200"))      # 2027-12-23 12:00 UTC
# The Pro plan as certificates carry it today: Plexora AI and Spatial transcriptomics.
# Plexora 3D and Video Studio are held back by the platform's switches (manifest.py),
# External MCP access is off by default.
PLX_ENT = ["ai", "transcriptomics"]
SMP_ENT = sorted(SMP.product.roots)
SMP_LIM = dict(SMP.product.licensed_limits)


class Service(FakeService):
    def _certificates(self, body, environment_block):
        env = environment_block or {}
        out = {}
        for product in self.products.values():
            claims = dict(bind=env.get("binding"), envt=env.get("kind", "desktop"),
                          lic_exp=LIC_EXP, org="org_demo0001", usr="usr_demo0001")
            if product.id == "plexora":
                claims.update(ent=PLX_ENT, lic="lic_7c1d2e3f4a5b6c7d", seat="seat_1a2b3c4d5e6f7a8b")
            else:
                claims.update(ent=SMP_ENT, lim=SMP_LIM, lic="lic_9e8d7c6b5a4f3e2d", seat="seat_2b3c4d5e6f7a8b9c")
            out[product.id] = self.issuer.issue(product, **claims)
        return out


service = Service(issuer).start()
os.environ["BIOCOGNIA_SERVER"] = service.url
service.script("/v1/account", 200, {"email": "alex@example.org", "name": "Alex Rivera",
                                    "org": {"name": "Example Lab", "kind": "institution"},
                                    "server_time": now}, times=50)

(OUT / "cli").mkdir(parents=True, exist_ok=True)


def keep(name, text):
    (OUT / "cli" / f"{name}.txt").write_text(text.rstrip("\n") + "\n")
    print(f"--- {name}\n{text}")


def plexora(*argv):
    lines = []
    code = plx_cli.run(list(argv), log=lines.append)
    assert code == 0, (argv, lines)
    return "\n".join(lines)


def scimappro(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = smp_cli._licenseCommand(list(argv))
    assert code == 0, (argv, buf.getvalue())
    return buf.getvalue()


def dump(name, obj):
    (OUT / name).write_text(json.dumps(obj, indent=1, default=str))


# -- free ---------------------------------------------------------------------------
dump("plexora-free.json", status_payload())
keep("plexora-status-free", plexora("status"))

# -- a licence key, each product with its own seat ------------------------------------
service.products = {"plexora": PLX_PRODUCT}
keep("plexora-activate", plexora("activate", KEY_PLEXORA))
dump("plexora-pro.json", status_payload())
keep("plexora-status", plexora("status"))
service.products = {"scimappro": SMP.product}
keep("scimappro-activate", scimappro("activate", KEY_SCIMAP))
keep("scimappro-status", scimappro("status"))
scimap_card.forget()
dump("scimap-licensed.json", scimap_card.state())

# -- offline: the device reports, then the files the portal would hand back -----------
keep("plexora-fingerprint", plexora("fingerprint", "--out", "fp.json"))
keep("scimappro-fingerprint", scimappro("fingerprint", "--out", "device.json"))
shutil.copy(tmp / "fp.json", OUT / "fp.json")
shutil.copy(tmp / "device.json", OUT / "device.json")


def bioc(product, name, report, ent, lic, extra):
    """The file the portal's 'Get licence file' saves (offline.ts), for this device."""
    until = now + 180 * 86400
    cert = issuer.issue(product, bind=report["binding"], envt=report["kind"], ent=ent, lic=lic,
                        lic_exp=LIC_EXP, offline_until=until, exp=until, env="env_5f0e9d8c7b6a5f4e",
                        **extra)
    day = lambda s: time.strftime("%Y-%m-%d", time.localtime(s))  # noqa: E731
    text = (f"# {name} offline licence\n# Device: {report['display_name']} ({report['kind']})\n"
            f"# Licence: {lic} (academic), valid until {day(LIC_EXP)}\n"
            f"# This file works until {day(until)}. It cannot be recalled before then; keep it private.\n"
            f"# Install: {product.cli} license install <this file>\n{cert}\n")
    path = OUT / f"{product.id}-env_5f0e9d8c7b6a5f4e.bioc"
    path.write_text(text)
    return path


fp = json.loads((tmp / "fp.json").read_text())
dev = json.loads((tmp / "device.json").read_text())
p_file = bioc(PLX_PRODUCT, "Plexora", fp, PLX_ENT, "lic_7c1d2e3f4a5b6c7d", {})
s_file = bioc(SMP.product, "SCIMAP Pro", dev, SMP_ENT, "lic_9e8d7c6b5a4f3e2d", {"lim": SMP_LIM})

# a fresh device state for the offline route: remove both online licences first
plexora("remove")
scimappro("remove")
keep("plexora-install", plexora("install", str(p_file)))
dump("plexora-offline.json", status_payload())
keep("scimappro-install", scimappro("install", str(s_file)))
scimap_card.forget()
dump("scimap-offline.json", scimap_card.state())
keep("plexora-status-offline", plexora("status"))

service.stop()
shutil.rmtree(tmp, ignore_errors=True)
print("captured into", OUT)
