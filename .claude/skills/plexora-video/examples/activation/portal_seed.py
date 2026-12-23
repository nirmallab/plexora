"""Seed the local BioCognia portal (portal.sh: `wrangler dev`, local D1) with the demo account.

    python portal_seed.py <work dir>          (the plexora environment's python)

The account the video shows: Alex Rivera, alex@example.org, a team "Example Lab", one Plexora
Pro seat and one SCIMAP Pro seat (a year, academic), and a pending device code for
"macOS computer" (what Plexora's Connect would have started). Writes <work>/portal.json:
{cookie, code, seats: {plexora, scimappro}}; stubs.mjs reads it (the code the app shows,
the session cookie for the portal takes).

Everything is local: the worker runs on 127.0.0.1:8799 with a local D1 under
<work>/portal-state and dev secrets; no request leaves this machine.
"""
import hashlib
import json
import os
import secrets
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

W = Path(sys.argv[1]).resolve()
BASE = "http://127.0.0.1:8799"
CORE = Path(os.environ.get("BIOCOGNIA_PLATFORM", Path(__file__).resolve().parents[6] / "biocognia-platform")) / "workers" / "core"
ADMIN = {"Authorization": "Bearer dev-admin"}


def call(method, path, body=None, headers=None):
    req = urllib.request.Request(BASE + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def ok(result, what):
    status, body = result
    if status >= 300:
        sys.exit(f"{what}: {status} {body}")
    return body


def d1(sql):
    subprocess.run(["npx", "wrangler", "d1", "execute", "biocognia", "--local", "--persist-to",
                    str(W / "portal-state"), "--command", sql], cwd=CORE, capture_output=True, check=True,
                   env={**os.environ, "WRANGLER_SEND_METRICS": "false"})


# -- the products, as each product's own manifest says ------------------------------
from plexora.licensing import manifest as plx_manifest  # noqa: E402

plx = plx_manifest.product_manifest() if hasattr(plx_manifest, "product_manifest") else plx_manifest.MANIFEST
import importlib.util  # noqa: E402

smp_path = Path(importlib.util.find_spec("scimappro").submodule_search_locations[0]) / "_license" / "manifest.json"
smp = json.loads(smp_path.read_text())
ok(call("PUT", "/admin/api/products/plexora/manifest", plx, ADMIN), "plexora manifest")
ok(call("PUT", "/admin/api/products/scimappro/manifest", smp, ADMIN), "scimappro manifest")
ok(call("PUT", "/admin/api/plans", {"id": "plexora.pro", "product_id": "plexora", "name": "Pro",
                                    "entitlements": ["ai", "transcriptomics"]}, ADMIN), "plexora plan")
ok(call("PUT", "/admin/api/plans", {"id": "scimappro.pro", "product_id": "scimappro", "name": "Pro",
                                    "entitlements": sorted(smp.get("entitlements", {}))}, ADMIN), "scimappro plan")

# -- Alex's two seats -------------------------------------------------------------
email = "alex@example.org"
seats = {}
owner = org = None
for product in ("plexora", "scimappro"):
    issued = ok(call("POST", "/admin/api/licenses", {"product_id": product, "plan_id": f"{product}.pro",
                                                     "owner_email": email, "seats": 1, "days": 365}, ADMIN),
                f"{product} licence")
    seats[product] = issued["seat"]["id"]
    owner, org = issued["owner_id"], issued["license"]["org_id"]
d1(f"UPDATE users SET name = 'Alex Rivera' WHERE id = '{owner}'")
ok(call("POST", f"/admin/api/orgs/{org}/convert", {"name": "Example Lab"}, ADMIN), "team")

# -- signed in, as the sign-in link would leave it ------------------------------------
cookie = secrets.token_urlsafe(32)
d1("INSERT INTO sessions (id, user_id, org_id, created_at, expires_at) VALUES "
   f"('{hashlib.sha256(cookie.encode()).hexdigest()}', '{owner}', '{org}', 1, 4102444800)")

# -- the code Plexora's Connect shows (the device flow's start, as Plexora sends it) ----
started = ok(call("POST", "/v1/activate/start", {"product": "plexora", "environment": {
    "kind": "desktop", "display_name": "macOS computer", "platform": "macos-arm64",
    "binding": hashlib.sha256(b"pv-demo-device").hexdigest(), "app_version": "0.0.75"}}), "device code")
# the seats' own (dev) keys: the Licences page shows their last four; stubs.mjs shows the
# demo keys' last four there instead, so the page agrees with the emails
keys = {p: ok(call("POST", f"/admin/api/seats/{s}/key", {}, ADMIN), f"{p} key")["key"] for p, s in seats.items()}
out = {"cookie": cookie, "code": started["code"], "seats": seats, "keys": keys, "org": org, "owner": owner}
(W / "portal.json").write_text(json.dumps(out, indent=1))
print("portal seeded:", json.dumps({k: v for k, v in out.items() if k not in ("cookie", "keys")}))
