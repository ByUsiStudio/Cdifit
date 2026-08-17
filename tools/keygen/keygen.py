#!/usr/bin/env python3
"""keygen.py -- generate and inspect Cloudreve-compatible key.bin files.

key.bin is the licensing/activation file Cloudreve reads at bootstrap.  It is
AES-256-CBC encrypted (deterministic key derived from a fixed seed) wrapping a
gob-encoded map with: version, table (HashIDTable), id (APPID), pic (PNG) and
secret (VOL client secret).

This tool generates such files and also exposes an issuance registry used by
the matching auth server (auth_server.py), so a generated key can be validated /
renewed against it.

Usage examples:
    python keygen.py make                            # random local dev key
    python keygen.py make --appid demo-app \
        --secret 0123456789abcdef0123456789abcdef \
        --pic ./logo.png --json
    python keygen.py inspect ./key.bin
    python keygen.py serve-key                        # print key.bin bytes/base64
"""

import argparse
import base64
import json
import os
import random
import secrets
import string as _string
import sys

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

import key_model as km

console = Console()

LICENSE_DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "licenses.json")


def _rand_hex(n):
    return secrets.token_hex(n // 2)


def _load_db():
    if os.path.exists(LICENSE_DB):
        try:
            with open(LICENSE_DB, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return {"secret_apps": {}, "keys": {}}
    return {"secret_apps": {}, "keys": {}}


def _save_db(db):
    with open(LICENSE_DB, "w", encoding="utf-8") as fh:
        json.dump(db, fh, ensure_ascii=False, indent=2)


def register_license(db, secret, appid, label=""):
    """Register/refresh a licence in the registry used by the auth server."""
    db["secret_apps"][secret] = {"appid": appid, "label": label}
    if appid not in db.get("keys", {}):
        db.setdefault("keys", {})[appid] = {"secrets": []}
    if secret not in db["keys"][appid]["secrets"]:
        db["keys"][appid]["secrets"].append(secret)
    _save_db(db)


def _make_key(args) -> km.KeyInfo:
    appid = args.appid or "auto-" + "".join(random.choices(_string.ascii_lowercase, k=8))
    secret = args.secret or _rand_hex(32)
    pic = b""
    if args.pic:
        with open(args.pic, "rb") as fh:
            pic = fh.read()
    info = km.KeyInfo(
        version=args.version or km.KEY_VERSION,
        table=km.default_hashid_table(),
        appid=appid,
        pic=pic,
        secret=secret,
    )
    return info


def _render_info(info: km.KeyInfo) -> Table:
    t = Table(title="key.bin content", show_header=False, box=None)
    t.add_row("[bold]version[/bold]", f"[cyan]{info.version}[/cyan]")
    t.add_row("[bold]APPID (id)[/bold]", f"[magenta]{info.appid}[/magenta]")
    t.add_row("[bold]VOL secret (secret)[/bold]", f"[green]{info.secret}[/green]")
    t.add_row("[bold]HashID table[/bold]", str(info.table))
    t.add_row("[bold]pic bytes[/bold]",
              f"{len(info.pic)} B  {info.pic[:12].hex()}...")
    return t


def cmd_make(args) -> int:
    info = _make_key(args)
    kbin = info.sign()
    db = _load_db()
    register_license(db, info.secret, info.appid, label=args.label or "")
    console.print(Panel(_render_info(info), title="Generated", border_style="green"))
    out = args.out or os.path.join(os.path.dirname(os.path.abspath(__file__)), "key.bin")
    with open(out, "wb") as fh:
        fh.write(kbin)
    console.print(f"[bold green]Wrote[/bold green] {out}  ({len(kbin)} bytes)")
    console.print(f"[blue]sha256:[/blue] {_sha256(kbin)}")
    console.print(f"[blue]base64:[/blue] {base64.b64encode(kbin).decode()}")
    if not args.json:
        console.print(Panel(
            f"APPID : {info.appid}\nSECRET: {info.secret}\nFILE   : {out}",
            title="Keep this safe", border_style="yellow"))
    return 0


def _sha256(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()


def cmd_inspect(args) -> int:
    with open(args.path, "rb") as fh:
        kbin = fh.read()
    info = km.load_keybin(kbin)
    console.print(Panel(_render_info(info), title=f"Inspect {args.path}",
                        border_style="cyan"))
    console.print(f"size: {len(kbin)} B   sha256: {_sha256(kbin)}")
    return 0


def cmd_serve(args) -> int:
    """Print key.bin bytes so another process can consume them via stdout."""
    import hashlib
    need = args.version or km.KEY_VERSION
    # Find the newest key registered for --secret if given, else print raw file.
    if args.file:
        with open(args.file, "rb") as fh:
            data = fh.read()
    else:
        db = _load_db()
        if args.secret and args.secret in db["secret_apps"]:
            appid = db["secret_apps"][args.secret]["appid"]
            info = km.KeyInfo(version=need, appid=appid, secret=args.secret,
                              pic=b"")
            data = info.sign()
        else:
            data = b""
    if args.base64:
        sys.stdout.write(base64.b64encode(data).decode())
    else:
        sys.stdout.buffer.write(data)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="keygen.py", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    mk = sub.add_parser("make", help="generate a key.bin")
    mk.add_argument("--appid", help="APPID (id); random if omitted")
    mk.add_argument("--secret", help="VOL client secret (32 hex); random if omitted")
    mk.add_argument("--pic", help="path to PNG used as the /bg matrix image")
    mk.add_argument("--version", default=km.KEY_VERSION, help="key version")
    mk.add_argument("--out", help="output path (default ./key.bin in this dir)")
    mk.add_argument("--label", default="", help="label for the license registry")
    mk.add_argument("--json", action="store_true", help="emit key bytes as JSON")
    mk.set_defaults(func=cmd_make)

    ins = sub.add_parser("inspect", help="decode and show an existing key.bin")
    ins.add_argument("path")
    ins.set_defaults(func=cmd_inspect)

    sv = sub.add_parser("serve", help="emit a key.bin to stdout (for piping)")
    sv.add_argument("--secret", help="VOL secret to re-sign")
    sv.add_argument("--version", default=km.KEY_VERSION)
    sv.add_argument("--file", help="binary key.bin to echo")
    sv.add_argument("--base64", action="store_true")
    sv.set_defaults(func=cmd_serve)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
