"""Release signing for PIP's auto-update (ADR-056). Used by tools/release.ps1; never run by the app.

The Ed25519 private key never goes into the repository. It is read from, in this order:
  1. PIP_RELEASE_KEY: base64 of the 32-byte private key, or the path to a PEM file holding it (CI, a Mac build box);
  2. the OS credential store through `keyring` (Windows Credential Manager, macOS Keychain), service "pip-release",
     user "ed25519" - where `new-key` puts it.
The matching public key is compiled into the app (host/service/updates/manifest.py, TRUSTED_KEYS).

  python tools/sign_release.py new-key             make a key in the credential store, put its public half in manifest.py
  python tools/sign_release.py public-key          show the public key + key id of the key in use
  python tools/sign_release.py backup-key FILE     write the private key to FILE (PEM) - keep it offline, e.g. a USB stick
  python tools/sign_release.py sign --version 1.4.0 --repo owner/name --asset windows-x64=build/app/PIP-Setup-1.4.0.exe
         [--asset macos=PIP-1.4.0.dmg] [--merge build/app/PIP-update.json] [--notes-file notes.md] [--firmware 1.12.0]
         [--out build/app/PIP-update.json]

One manifest covers every platform of a release. --merge keeps the assets of an earlier manifest of the same version
(the Mac build signs its .dmg in later; the whole manifest is signed again). Losing the key means installed copies can
no longer verify new releases (they would need a manual install of a build trusting a new key): back it up. Nothing
here prints the private key.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402
from service.updates.manifest import (  # noqa: E402
    APP,
    ASSET_NAMES,
    MANIFEST_NAME,
    TRUSTED_KEYS,
    ManifestError,
    key_id,
    public_raw,
    sign_manifest,
    verify_manifest,
)

SERVICE, USER = "pip-release", "ed25519"
MANIFEST_PY = ROOT / "host" / "service" / "updates" / "manifest.py"


def _from_seed(text: str) -> Ed25519PrivateKey:
    raw = base64.b64decode(text.strip(), validate=True)
    if len(raw) != 32:
        raise SystemExit("PIP_RELEASE_KEY must be the base64 of a 32-byte Ed25519 private key")
    return Ed25519PrivateKey.from_private_bytes(raw)


def load_key() -> Ed25519PrivateKey:
    env = os.environ.get("PIP_RELEASE_KEY", "").strip()
    if env:
        if Path(env).is_file():
            key = serialization.load_pem_private_key(Path(env).read_bytes(), password=None)
            if not isinstance(key, Ed25519PrivateKey):
                raise SystemExit("the PEM file in PIP_RELEASE_KEY is not an Ed25519 key")
            return key
        return _from_seed(env)
    import keyring

    stored = keyring.get_password(SERVICE, USER)
    if not stored:
        raise SystemExit("No release key: run `python tools/sign_release.py new-key` once, or set PIP_RELEASE_KEY.")
    return _from_seed(stored)


def seed_b64(key: Ed25519PrivateKey) -> str:
    raw = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    return base64.b64encode(raw).decode()


def cmd_new_key(force: bool) -> int:
    import keyring

    if keyring.get_password(SERVICE, USER) and not force:
        raise SystemExit("A release key is already in the credential store (use --force to replace it - installed "
                         "copies would then refuse releases signed with the new one until they trust it).")
    key = Ed25519PrivateKey.generate()
    keyring.set_password(SERVICE, USER, seed_b64(key))
    pub = base64.b64encode(public_raw(key)).decode()
    kid = key_id(public_raw(key))
    print(f"new key {kid}: add it to TRUSTED_KEYS in {MANIFEST_PY.relative_to(ROOT)}:\n    \"{kid}\": \"{pub}\",")
    print("Back it up now: python tools/sign_release.py backup-key <file on a USB stick>")
    return 0


def cmd_public_key() -> int:
    key = load_key()
    kid = key_id(public_raw(key))
    print(f"key id {kid}  public {base64.b64encode(public_raw(key)).decode()}  "
          f"{'trusted by this build' if kid in TRUSTED_KEYS else 'NOT in TRUSTED_KEYS'}")
    return 0


def cmd_backup(path: Path) -> int:
    if path.exists():
        raise SystemExit(f"{path} exists - pick a new file")
    pem = load_key().private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.NoEncryption())
    path.write_bytes(pem)
    print(f"private key written to {path} - keep it offline; PIP_RELEASE_KEY={path} signs with it")
    return 0


def asset_entry(platform: str, path: Path, version: str, repo: str) -> dict:  # type: ignore[type-arg]
    if platform not in ASSET_NAMES:
        raise SystemExit(f"unknown platform {platform!r} (known: {', '.join(ASSET_NAMES)})")
    name = ASSET_NAMES[platform].format(version=version)
    if path.name != name:
        raise SystemExit(f"the {platform} file must be called {name}, not {path.name}")
    data = path.read_bytes()
    return {"name": name, "url": f"https://github.com/{repo}/releases/download/v{version}/{name}",
            "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def build_manifest(assets: dict[str, Path], version: str, repo: str, notes: str, firmware: str,
                   merge: Path | None = None, key: Ed25519PrivateKey | None = None) -> dict:  # type: ignore[type-arg]
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise SystemExit(f"--repo must be owner/name, not {repo!r}")
    entries: dict[str, dict] = {}  # type: ignore[type-arg]
    if merge and merge.exists():
        try:
            old = verify_manifest(merge.read_bytes())
        except ManifestError as e:
            raise SystemExit(f"{merge}: {e}") from None
        if old.version != version:
            raise SystemExit(f"{merge} is for {old.version}, not {version}")
        entries = {p: {"name": a.name, "url": a.url, "size": a.size, "sha256": a.sha256} for p, a in old.assets.items()}
        notes = notes or old.notes
        firmware = firmware or old.firmware
    for platform, path in assets.items():
        entries[platform] = asset_entry(platform, path, version, repo)
    if not entries:
        raise SystemExit("no --asset given")
    signed = {"app": APP, "version": version, "published": dt.date.today().isoformat(), "notes": notes.strip(),
              "firmware": firmware, "assets": entries}
    doc = sign_manifest(signed, key or load_key())
    verify_manifest(doc)  # the key must be one this build trusts, or installed copies would refuse it
    return doc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    nk = sub.add_parser("new-key")
    nk.add_argument("--force", action="store_true")
    sub.add_parser("public-key")
    bk = sub.add_parser("backup-key")
    bk.add_argument("file", type=Path)
    sg = sub.add_parser("sign")
    sg.add_argument("--version", required=True)
    sg.add_argument("--repo", required=True)
    sg.add_argument("--asset", action="append", default=[], metavar="PLATFORM=FILE")
    sg.add_argument("--merge", type=Path)
    sg.add_argument("--notes-file", type=Path)
    sg.add_argument("--firmware", default="")
    sg.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    if a.cmd == "new-key":
        return cmd_new_key(a.force)
    if a.cmd == "public-key":
        return cmd_public_key()
    if a.cmd == "backup-key":
        return cmd_backup(a.file)
    assets: dict[str, Path] = {}
    for item in a.asset:
        platform, sep, file = item.partition("=")
        if not sep:
            raise SystemExit(f"--asset wants PLATFORM=FILE, not {item!r}")
        assets[platform] = Path(file)
    notes = a.notes_file.read_text(encoding="utf-8") if a.notes_file else ""
    doc = build_manifest(assets, a.version, a.repo, notes, a.firmware, a.merge)
    a.out.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"signed {a.out.name} (key {doc['key_id']}; {', '.join(sorted(doc['signed']['assets']))})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
