"""Signed update manifests (ADR-056), one per release, covering every platform.

Every GitHub release of PIP carries the platform installers plus `PIP-update.json`:

    {"format": 2, "key_id": "<8 hex>", "signature": "<base64 Ed25519 signature>",
     "signed": {"app": "pip-companion", "version": "1.4.0", "published": "2026-12-07", "notes": "...",
                "firmware": "1.12.0",
                "assets": {"windows-x64": {"name": "PIP-Setup-1.4.0.exe", "url": "https://...", "size": 1, "sha256": "..."},
                           "macos":       {"name": "PIP-1.4.0.dmg",       "url": "https://...", "size": 1, "sha256": "..."}}}}

The signature covers the canonical JSON of "signed" (sorted keys, no spaces, UTF-8) - every platform's file, size and
checksum at once, so no asset can be swapped. A release may lack a platform (a Mac build added later re-signs the
manifest). The public keys PIP trusts are in TRUSTED_KEYS below; the private key never enters the repository
(tools/sign_release.py reads it from the OS credential store or the PIP_RELEASE_KEY environment variable). A manifest
that fails any check is refused whole.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from ..version import parse_version

FORMAT = 2
APP = "pip-companion"
MANIFEST_NAME = "PIP-update.json"
# GitHub serves the newest published (not draft, not pre-release) release's asset here.
DEFAULT_FEED = "https://github.com/snehchandel/Pipsphere/releases/latest/download/" + MANIFEST_NAME
ISSUES_URL = "https://github.com/snehchandel/Pipsphere/issues/new"

# key id -> raw Ed25519 public key (base64). Keep old keys here for a release or two when rotating.
TRUSTED_KEYS: dict[str, str] = {
    "fd75acb9": "QNNS+kbgjRFJuQd3uJ9onxIWUP0cmxDMJewPOBBj2xc=",
}
# platform -> the file names its asset may have
# (the PIP names are the ones 1.4 accepts: until those copies have updated, a release's manifest uses them, ADR-077)
ASSET_NAMES = {"windows-x64": ("Pipsphere-Setup-{version}.exe", "PIP-Setup-{version}.exe"),
               "macos": ("Pipsphere-{version}.dmg", "PIP-{version}.dmg")}
MAX_ASSET = 1_500_000_000
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class ManifestError(ValueError):
    """The manifest is malformed, unsigned, signed by an unknown key or tampered with."""


def current_platform() -> str:
    """This PC's asset key: "windows-x64", "macos", or "" (no packaged build for it)."""
    if sys.platform == "win32":
        return "windows-x64"
    if sys.platform == "darwin":
        return "macos"
    return ""


@dataclass(frozen=True)
class Asset:
    platform: str
    name: str
    url: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Release:
    version: str
    notes: str
    published: str
    firmware: str
    assets: dict[str, Asset]

    def asset(self, platform: str | None = None) -> Asset | None:
        return self.assets.get(current_platform() if platform is None else platform)

    def public(self, platform: str | None = None) -> dict[str, Any]:
        a = self.asset(platform)
        return {"version": self.version, "notes": self.notes, "published": self.published, "firmware": self.firmware,
                "installer": a.name if a else None, "size": a.size if a else None, "platforms": sorted(self.assets)}


def canonical(signed: dict[str, Any]) -> bytes:
    return json.dumps(signed, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def key_id(public_raw: bytes) -> str:
    return hashlib.sha256(public_raw).hexdigest()[:8]


def public_raw(key: Ed25519PrivateKey | Ed25519PublicKey) -> bytes:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    pub = key.public_key() if isinstance(key, Ed25519PrivateKey) else key
    return pub.public_bytes(Encoding.Raw, PublicFormat.Raw)


def sign_manifest(signed: dict[str, Any], private: Ed25519PrivateKey) -> dict[str, Any]:
    """The release side (tools/sign_release.py, tests)."""
    return {"format": FORMAT, "key_id": key_id(public_raw(private)),
            "signature": base64.b64encode(private.sign(canonical(signed))).decode(), "signed": signed}


def _asset(platform: str, version: str, raw: Any) -> Asset:
    if not isinstance(raw, dict):
        raise ManifestError(f"the {platform} file entry is malformed")
    name, url = str(raw.get("name") or ""), str(raw.get("url") or "")
    size, sha = raw.get("size"), str(raw.get("sha256") or "").lower()
    names = [n.format(version=version) for n in ASSET_NAMES[platform]]
    if name not in names or not url.startswith("https://") or not url.endswith("/" + name):
        raise ManifestError(f"the {platform} file's name or address is wrong")
    if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= MAX_ASSET or not _SHA256.match(sha):
        raise ManifestError(f"the {platform} file's size or checksum is missing")
    return Asset(platform=platform, name=name, url=url, size=size, sha256=sha)


def verify_manifest(data: bytes | str | dict[str, Any], keys: dict[str, str] | None = None) -> Release:
    """Check the signature first, then every field. Raises ManifestError."""
    keys = TRUSTED_KEYS if keys is None else keys
    try:
        doc = json.loads(data) if isinstance(data, (bytes, str)) else data
    except (ValueError, UnicodeDecodeError) as e:
        raise ManifestError("the update information is not valid JSON") from e
    if not isinstance(doc, dict) or doc.get("format") != FORMAT or not isinstance(doc.get("signed"), dict):
        raise ManifestError("unknown update information format")
    kid = str(doc.get("key_id") or "")
    if kid not in keys:
        raise ManifestError("the update is signed with a key this Pipsphere does not trust")
    try:
        pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(keys[kid], validate=True))
        sig = base64.b64decode(str(doc.get("signature") or ""), validate=True)
        pub.verify(sig, canonical(doc["signed"]))
    except (InvalidSignature, ValueError) as e:
        raise ManifestError("the update's signature does not match - it was not made by Pipsphere's release key") from e
    s = doc["signed"]
    raw_assets = s.get("assets")
    if s.get("app") != APP or not isinstance(raw_assets, dict) or not raw_assets:
        raise ManifestError("this update is not for Pipsphere")
    version = str(s.get("version") or "")
    try:
        parse_version(version)
    except ValueError as e:
        raise ManifestError(str(e)) from e
    # platforms this build does not know are skipped (a newer manifest may list more); known ones must be valid
    assets = {p: _asset(p, version, raw) for p, raw in raw_assets.items() if p in ASSET_NAMES}
    if not assets:
        raise ManifestError("this update has no installer Pipsphere knows")
    return Release(version=version, notes=str(s.get("notes") or "")[:20000], published=str(s.get("published") or ""),
                   firmware=str(s.get("firmware") or ""), assets=assets)
