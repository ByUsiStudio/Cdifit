#!/usr/bin/env python3
"""auth_server.py -- licensing/activation API server matching Cloudreve's
"CRM" endpoints used by key.bin.

Cloudreve reference implementation points (read during code analysis):

    * bootstrap/app.go InitApplication()
        reads ./key.bin, deSign()s it, pulls APPID (id), VOL client secret
        (secret) and the HashID table + /bg matrix.
        If the key's version differs from conf.KeyVersion it POSTs
            https://pro.cloudreve.org/Api/UpdateKey
        with body {"secret": ..., "id": ...} and expects the raw bytes of a
        fresh key.bin in the response.

    * pkg/vol/vol.go
        GET  https://pro.cloudreve.org/crm/api/vol/{ClientSecret}
        -> {"code":0,"data":{"content": <base64?>, "signature": <sig>}}
        stored as settings vol_content / vol_signature and served by
        routers/controllers/site.go GetVolSecret.

This server re-implements those two endpoints locally, plus:
    * POST /api/verify   -- authenticate a submitted key.bin against the
        license registry written by keygen.py (rich output for every result).
    * /api/licenses      -- inspect registered licences.
    * /                                                  -- status panel.

Run:
    python auth_server.py --host 0.0.0.0 --port 9000
Or use the Cloudreve-compatible defaults on the same host the generation tool
has registered.

All request/response logging and the status panel are rendered with rich.
"""

import argparse
import base64
import hashlib
import hmac
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

import key_model as km
import keygen as kg

console = Console()
LOG = console

# --------------------------------------------------------------------------
# VOL signature primitives
# --------------------------------------------------------------------------

def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _b64url_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def make_signed_vol(secret: str, appid: str, now=None) -> dict:
    """Build the {content, signature} pair served by /crm/api/vol/{secret}.

    content: base64 of a JWT-like JSON envelope (claims).
    signature: HMAC-SHA256 of the envelope signed with the server's vol key.
    """
    data = {
        "secret": secret,
        "id": appid,
        "iat": int(now or time.time()),
        "exp": int(now or time.time()) + 86400 * 90,   # 90 days
        "kv": km.KEY_VERSION,
    }
    header = {"alg": "HS256", "typ": "JWT"}
    signing = (_b64url(json.dumps(header).encode()) + "."
               + _b64url(json.dumps(data, separators=(",", ":")).encode()))
    sig = hmac.new(SIGNING_KEY.encode(), signing.encode(), hashlib.sha256).digest()
    return {"content": signing + "." + _b64url(sig), "signature": _b64url(sig)}


def verify_signed_vol(token: str) -> dict:
    """Verify a VOL content token and return its claims, or raise."""
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("bad vol token")
    hdr, payload, given = parts
    signing = hdr + "." + payload
    expect = hmac.new(SIGNING_KEY.encode(), signing.encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(_b64url(expect), given):
        raise ValueError("bad vol signature")
    claims = json.loads(_b64url_decode(payload))
    if claims.get("exp", 0) < time.time():
        raise ValueError("vol expired")
    return claims


# --------------------------------------------------------------------------
# License registry
# --------------------------------------------------------------------------

def _load_db():
    db = kg._load_db()  # shared registry with keygen
    return db


def _lookup(secret):
    db = _load_db()
    return db.get("secret_apps", {}).get(secret)


# --------------------------------------------------------------------------
# HTTP handlers
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "cloudreve-keyauth/1.0"

    def log_message(self, fmt, *args):
        # silence default logging; we render via rich
        return

    def _send(self, code, body: bytes, ctype="application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode())

    def _not_found(self):
        self._send(404, b"not found", "text/plain")

    def _strip_none(self, obj):
        return {k: v for k, v in obj.items() if v is not None}

    # ---- routes ----
    def do_GET(self):
        p = urlparse(self.path)
        path = p.path
        if path == "/":
            return self.handle_index()
        if path.startswith("/crm/api/vol/"):
            return self.handle_vol(path[len("/crm/api/vol/"):])
        if path == "/crm/api/vol":
            return self._json({"code": 400, "msg": "missing secret"}, 400)
        if path == "/api/verify":
            return self.handle_verify()
        if path == "/api/licenses":
            return self.handle_licenses()
        return self._not_found()

    def do_POST(self):
        p = urlparse(self.path)
        path = p.path
        if path == "/Api/UpdateKey":
            return self.handle_update_key()
        if path == "/api/verify":
            return self.handle_verify()
        return self._not_found()

    # ---- implementations ----
    def handle_index(self):
        import platform
        body = ("<h1>Cloudreve key auth server</h1>"
                "<ul>"
                f"<li>GET /crm/api/vol/&lt;secret&gt;  (VOL sync)</li>"
                "<li>POST /Api/UpdateKey                (key renew)</li>"
                "<li>POST /api/verify                   (activation check)</li>"
                "<li>GET  /api/licenses                 (registry)</li>"
                "</ul>")
        self._send(200, body.encode(), "text/html")

    def handle_vol(self, secret):
        rec = _lookup(secret)
        LOG.print(Text(f"[VOL ] GET /crm/api/vol/{secret}", style="bold cyan"))
        if rec is None:
            LOG.print("       -> unknown secret", style="red")
            return self._json({"code": 404, "msg": "unknown client secret"}, 404)
        vol = make_signed_vol(secret, rec.get("appid", ""))
        # content is a JWT; signature is part of it
        payload = {"content": vol["content"], "signature": vol["signature"]}
        LOG.print(f"       -> OK appid={rec.get('appid')}", style="green")
        return self._json({"code": 0, "data": payload})

    def handle_update_key(self):
        LOG.print(Text("POST /Api/UpdateKey", style="bold cyan"))
        try:
            ln = int(self.headers.get("Content-Length", 0) or 0)
            body = json.loads(self.rfile.read(ln) or b"{}")
        except Exception:
            return self._json({"code": 400, "msg": "bad json"}, 400)
        secret = body.get("secret", "")
        appid = body.get("id", "")
        rec = _lookup(secret)
        if rec is None or rec.get("appid") != appid:
            LOG.print(f"       -> invalid secret/id appid={appid!r}", style="red")
            return self._json({"code": 401, "msg": "unknown license"}, 401)
        info = km.KeyInfo(version=km.KEY_VERSION, appid=appid, secret=secret)
        data = info.sign()
        LOG.print(f"       -> serving fresh key.bin ({len(data)} B) for appid={appid}",
                  style="green")
        self._send(200, data, "application/octet-stream")

    def handle_verify(self):
        LOG.print(Text("POST /api/verify   (activation check)", style="bold cyan"))
        content_type = self.headers.get("Content-Type", "")
        raw = b""
        ln = int(self.headers.get("Content-Length", 0) or 0)
        if ln:
            raw = self.rfile.read(ln)
        # Accept key.bin as octet-stream body, or JSON {key: base64|hex}
        try:
            if "json" in content_type:
                body = json.loads(raw or b"{}")
                b64 = body.get("key_b64") or body.get("key")
                data = base64.b64decode(b64) if b64 else b""
            else:
                data = raw
            info = km.load_keybin(data)
        except Exception as e:
            LOG.print(f"       -> NOT ACCEPTED ({e})", style="red")
            return self._json({"code": 401, "msg": f"invalid key: {e}"}, 401)

        # authorise: does the decoded secret exist and match the app id?
        rec = _lookup(info.secret)
        ok_secret = rec is not None and rec.get("appid") == info.appid
        ok_version = info.version == km.KEY_VERSION
        ok_hashid = list(info.table) == km.default_hashid_table()
        accepted = ok_secret and ok_version and ok_hashid
        status = "OK" if accepted else "FAIL"
        style = "bold green" if accepted else "bold red"
        LOG.print(Panel(
            f"version : {info.version}\n"
            f"APPID   : {info.appid}\n"
            f"secret  : {info.secret}\n"
            f"table   : {info.table}\n"
            f"registered: {'yes' if ok_secret else 'no'}\n"
            f"version_ok : {ok_version}\n"
            f"hashid_ok  : {ok_hashid}",
            title=f"VERIFY {status}", border_style=("green" if accepted else "red")))
        return self._json(
            {"code": 0 if accepted else 40001,
             "accepted": accepted,
             "msg": "valid license" if accepted else "license rejected",
             "appid": info.appid,
             "version": info.version}, 200 if accepted else 401)

    def handle_licenses(self):
        db = _load_db()
        table = Table(title="Licensed secrets")
        table.add_column("secret")
        table.add_column("appid")
        table.add_column("label")
        for secret, rec in db.get("secret_apps", {}).items():
            table.add_row(secret, rec.get("appid", ""), rec.get("label", ""))
        LOG.print(table)
        clean = [{"secret": s, **self._strip_none(r)}
                 for s, r in db.get("secret_apps", {}).items()]
        return self._json({"code": 0, "data": clean})


def start(host, port):
    httpd = ThreadingHTTPServer((host, port), Handler)
    addr = httpd.server_address
    LOG.print(Panel(
        f"Serving on http://{host}:{port}\n"
        f"  VOL sync   GET /crm/api/vol/<secret>\n"
        f"  Key renew  POST /Api/UpdateKey\n"
        f"  Activation POST /api/verify\n"
        f"  Registry   GET /api/licenses",
        title="Cloudreve key auth server", border_style="green"))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        LOG.print("\n[bold]shutting down[/bold]")
    return 0


SIGNING_KEY = ""


def main(argv=None):
    p = argparse.ArgumentParser(prog="auth_server.py", description=__doc__)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=9000)
    p.add_argument("--sign-key", default="",
                   help="secret used to HMAC the VOL signature (persist across "
                        "restarts for stable signatures)")
    args = p.parse_args(argv)
    global SIGNING_KEY
    SIGNING_KEY = (args.sign_key
                   or os.environ.get("KEYAUTH_SIGN_KEY")
                   or "cloudreve-keyauth-vol:" + km.KEY_VERSION)
    return start(args.host, args.port)


if __name__ == "__main__":
    raise SystemExit(main())
