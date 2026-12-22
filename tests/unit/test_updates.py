"""Auto-update (ADR-056): signed manifests, versions, the quiet-moment gate, download checks, platform installers.

Every key here is made by the test; the real release key never appears in the repository."""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from service.updates import manifest as mf
from service.updates.manifest import (
    ManifestError,
    key_id,
    public_raw,
    sign_manifest,
    verify_manifest,
)
from service.updates.updater import (
    QUIET_FOR_S,
    MacInstaller,
    QuietState,
    Updater,
    WindowsInstaller,
    https_only,
    quiet_reasons,
)
from service.version import compare_versions, is_newer, parse_version

REPO = "https://github.com/example/pip/releases/download/v1.4.0/"
SETUP = b"MZ fake installer " * 1000


def keypair() -> tuple[Ed25519PrivateKey, dict[str, str]]:
    k = Ed25519PrivateKey.generate()
    return k, {key_id(public_raw(k)): base64.b64encode(public_raw(k)).decode()}


def signed(version: str = "1.4.0", data: bytes = SETUP, **extra: Any) -> dict[str, Any]:
    assets = {"windows-x64": {"name": f"PIP-Setup-{version}.exe", "url": f"{REPO}PIP-Setup-{version}.exe",
                              "size": len(data), "sha256": hashlib.sha256(data).hexdigest()},
              "macos": {"name": f"PIP-{version}.dmg", "url": f"{REPO}PIP-{version}.dmg", "size": 10,
                        "sha256": "ab" * 32}}
    return {"app": "pip-companion", "version": version, "published": "2026-12-07", "notes": "Faster summaries.",
            "firmware": "1.12.0", "assets": assets, **extra}


# ---- manifest signatures -------------------------------------------------------------------------------------
def test_a_good_manifest_verifies_with_every_platform() -> None:
    k, keys = keypair()
    rel = verify_manifest(json.dumps(sign_manifest(signed(), k)), keys)
    assert rel.version == "1.4.0" and rel.firmware == "1.12.0" and rel.notes == "Faster summaries."
    assert set(rel.assets) == {"windows-x64", "macos"}
    assert rel.asset("windows-x64").sha256 == hashlib.sha256(SETUP).hexdigest()  # type: ignore[union-attr]
    assert rel.public("macos")["installer"] == "PIP-1.4.0.dmg"
    new = signed()  # the names since 1.5 (ADR-077); a third name is refused
    new["assets"]["windows-x64"].update(name="Pipsphere-Setup-1.4.0.exe", url=REPO + "Pipsphere-Setup-1.4.0.exe")
    assert verify_manifest(sign_manifest(new, k), keys).public("windows-x64")["installer"] == "Pipsphere-Setup-1.4.0.exe"
    new["assets"]["windows-x64"].update(name="Other-Setup-1.4.0.exe", url=REPO + "Other-Setup-1.4.0.exe")
    with pytest.raises(ManifestError, match="name or address"):
        verify_manifest(sign_manifest(new, k), keys)


def test_a_manifest_signed_by_another_key_is_refused() -> None:
    _, keys = keypair()
    other, _ = keypair()
    doc = sign_manifest(signed(), other)
    with pytest.raises(ManifestError, match="does not trust"):
        verify_manifest(doc, keys)
    doc["key_id"] = next(iter(keys))  # claiming the trusted key's id does not help
    with pytest.raises(ManifestError, match="signature"):
        verify_manifest(doc, keys)


@pytest.mark.parametrize("tamper", [
    lambda s: s["assets"]["windows-x64"].update(sha256="00" * 32),        # swapped installer
    lambda s: s["assets"]["windows-x64"].update(url=REPO.replace("example", "evil") + "PIP-Setup-1.4.0.exe"),
    lambda s: s.update(version="9.9.9"),
    lambda s: s.update(notes="Install this other thing."),
    lambda s: s["assets"].pop("macos"),
])
def test_any_change_after_signing_is_refused(tamper) -> None:  # type: ignore[no-untyped-def]
    k, keys = keypair()
    doc = sign_manifest(signed(), k)
    tamper(doc["signed"])
    with pytest.raises(ManifestError, match="signature"):
        verify_manifest(doc, keys)


@pytest.mark.parametrize("sig", ["", "not base64!", base64.b64encode(b"x" * 64).decode()])
def test_missing_or_garbage_signatures_are_refused(sig: str) -> None:
    k, keys = keypair()
    doc = sign_manifest(signed(), k)
    doc["signature"] = sig
    with pytest.raises(ManifestError):
        verify_manifest(doc, keys)


@pytest.mark.parametrize("change", [
    lambda s: s["assets"]["windows-x64"].update(url="http://github.com/x/PIP-Setup-1.4.0.exe"),  # not HTTPS
    lambda s: s["assets"]["windows-x64"].update(name="setup.exe"),
    lambda s: s["assets"]["windows-x64"].update(size=0),
    lambda s: s["assets"]["windows-x64"].update(sha256="abc"),
    lambda s: s.update(app="something-else"),
    lambda s: s.update(version="latest"),
    lambda s: s.update(assets={"plan9": {}}),
])
def test_signed_but_wrong_fields_are_refused(change) -> None:  # type: ignore[no-untyped-def]
    k, keys = keypair()
    s = signed()
    change(s)
    with pytest.raises(ManifestError):
        verify_manifest(sign_manifest(s, k), keys)


def test_not_json_and_old_format_are_refused() -> None:
    _, keys = keypair()
    with pytest.raises(ManifestError):
        verify_manifest(b"<html>404</html>", keys)
    with pytest.raises(ManifestError, match="format"):
        verify_manifest({"format": 1, "signed": {}}, keys)


def test_the_app_trusts_a_real_key_and_no_private_key_is_in_the_repository() -> None:
    assert mf.TRUSTED_KEYS and all(len(base64.b64decode(v)) == 32 for v in mf.TRUSTED_KEYS.values())
    root = Path(__file__).resolve().parents[2]
    for p in list((root / "host" / "service").rglob("*.py")) + list((root / "tools").glob("*.py")):
        assert "PRIVATE KEY-----" not in p.read_text(encoding="utf-8", errors="ignore"), p


def test_sign_release_tool_signs_merges_platforms_and_checks_names(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    import sign_release

    k, keys = keypair()
    monkeypatch.setattr(sign_release, "verify_manifest", lambda d: verify_manifest(d, keys))
    exe = tmp_path / "PIP-Setup-1.4.0.exe"
    exe.write_bytes(SETUP)
    doc = sign_release.build_manifest({"windows-x64": exe}, "1.4.0", "example/pip", "Notes", "1.12.0", key=k)
    out = tmp_path / "PIP-update.json"
    out.write_text(json.dumps(doc), encoding="utf-8")
    dmg = tmp_path / "PIP-1.4.0.dmg"
    dmg.write_bytes(b"dmg")
    monkeypatch.setattr(sign_release, "verify_manifest", lambda d: verify_manifest(d, keys))
    both = sign_release.build_manifest({"macos": dmg}, "1.4.0", "example/pip", "", "", merge=out, key=k)
    rel = verify_manifest(both, keys)
    assert set(rel.assets) == {"windows-x64", "macos"} and rel.notes == "Notes" and rel.firmware == "1.12.0"
    with pytest.raises(SystemExit, match="must be called"):
        sign_release.build_manifest({"macos": exe}, "1.4.0", "example/pip", "", "", key=k)


# ---- versions ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("a", "b", "want"), [
    ("1.4.0", "1.3.9", 1), ("1.10.0", "1.9.3", 1), ("1.4", "1.4.0", 0), ("v2.0.0", "2.0.0", 0),
    ("1.4.0-beta.2", "1.4.0", -1), ("1.4.0-beta.2", "1.4.0-beta.10", -1), ("1.4.0-rc.1", "1.4.0-beta.9", 1),
    ("1.4.0-1", "1.4.0-alpha", -1), ("0.9.9", "1.0.0", -1),
])
def test_version_comparison(a: str, b: str, want: int) -> None:
    assert compare_versions(a, b) == want
    assert compare_versions(b, a) == -want


@pytest.mark.parametrize("bad", ["", "latest", "1", "1.2.3.4", "1.2.3-", "1.2.3-..", "01.x.0"])
def test_bad_versions_never_count_as_newer(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_version(bad)
    assert not is_newer(bad, "0.0.1")


# ---- the quiet-moment gate --------------------------------------------------------------------------------------
def test_quiet_reasons_name_every_busy_thing() -> None:
    assert quiet_reasons(QuietState()) == []
    busy = QuietState(recording=True, focus_running=True, transcribing=True, summarizing=True, voice_busy=True,
                      alarm_ringing=True, firmware_updating=True, day_summary=True)
    reasons = quiet_reasons(busy)
    assert len(reasons) == 8 and "a meeting is being recorded" in reasons and "the focus timer is running" in reasons


class Env:
    """An Updater with a fake GitHub (httpx.MockTransport), a fake installer and a hand-wound clock."""

    def __init__(self, tmp: Path, doc: dict[str, Any] | None, keys: dict[str, str], payload: bytes = SETUP,
                 auto: bool = False) -> None:
        self.prefs: dict[str, Any] = {"update_auto": auto}
        self.quiet = QuietState()
        self.t = 10_000.0
        self.launched: list[tuple[Path, bool]] = []
        self.quit = 0
        self.hosts: list[str] = []

        def handler(req: httpx.Request) -> httpx.Response:
            self.hosts.append(req.url.host)
            if req.url.path.endswith("PIP-update.json"):
                return httpx.Response(404) if doc is None else httpx.Response(200, json=doc)
            if req.url.host == "github.com":  # GitHub sends assets on to its download host
                return httpx.Response(302, headers={"Location": "https://objects.example.net/asset"})
            return httpx.Response(200, content=payload)

        env = self

        class FakeInstaller:
            platform = "windows-x64"

            def command(self, file: Path, show: bool) -> list[str]:
                return [str(file)]

            def launch(self, file: Path, show: bool) -> None:
                env.launched.append((file, show))

        self.up = Updater(tmp, lambda: self.prefs, lambda **kw: self.prefs.update(kw), lambda: self.quiet,
                          "https://github.com/example/pip/releases/latest/download/PIP-update.json", current="1.3.0",
                          platform="windows-x64", can_install=True, keys=keys, installer=FakeInstaller(),
                          client=lambda: httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True,
                                                      event_hooks={"request": [https_only]}),
                          clock=lambda: self.t)
        self.up.quit_app = self._quit
        self.up.window_visible = lambda: True

    def _quit(self) -> None:
        self.quit += 1


@pytest.fixture()
def keys() -> tuple[Ed25519PrivateKey, dict[str, str]]:
    return keypair()


def test_check_download_and_install_at_a_quiet_moment(tmp_path, keys, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr("threading.Timer", lambda s, f: type("T", (), {"start": lambda self: f()})())
    k, trusted = keys
    e = Env(tmp_path, sign_manifest(signed(), k), trusted, auto=True)
    e.up.check()
    assert e.up.status()["available"] and e.up.state == "AVAILABLE"
    e.quiet = QuietState(recording=True)
    e.up.step()  # downloads in the background, but does not install while a meeting is being recorded
    assert e.up.state == "READY" and (tmp_path / "updates" / "PIP-Setup-1.4.0.exe").read_bytes() == SETUP
    assert "objects.example.net" in e.hosts and not e.launched
    assert e.up.status()["waiting_for"] == ["a meeting is being recorded"]
    e.quiet = QuietState()
    e.up.step()  # quiet now, but not for long enough yet
    assert not e.launched
    e.t += QUIET_FOR_S
    e.up.step()
    assert e.launched == [(tmp_path / "updates" / "PIP-Setup-1.4.0.exe", True)] and e.quit == 1
    pending = json.loads((tmp_path / "updates" / "pending.json").read_text())
    assert pending["from"] == "1.3.0" and pending["to"] == "1.4.0"


def test_without_permission_nothing_downloads_or_installs(tmp_path, keys) -> None:  # type: ignore[no-untyped-def]
    k, trusted = keys
    e = Env(tmp_path, sign_manifest(signed(), k), trusted, auto=False)
    e.up.check()
    e.t += 10 * QUIET_FOR_S
    e.up.step()
    e.up.step()
    assert e.up.state == "AVAILABLE" and not e.launched and not (tmp_path / "updates").exists()


def test_a_corrupt_download_is_thrown_away(tmp_path, keys) -> None:  # type: ignore[no-untyped-def]
    k, trusted = keys
    e = Env(tmp_path, sign_manifest(signed(), k), trusted, payload=b"X" * len(SETUP), auto=True)
    e.up.check()
    assert not e.up.download()
    assert e.up.state == "ERROR" and "checksum" in e.up.error
    assert not list((tmp_path / "updates").glob("PIP-Setup*"))


def test_a_file_changed_after_download_is_not_run(tmp_path, keys) -> None:  # type: ignore[no-untyped-def]
    k, trusted = keys
    e = Env(tmp_path, sign_manifest(signed(), k), trusted, auto=True)
    e.up.check()
    assert e.up.download()
    (tmp_path / "updates" / "PIP-Setup-1.4.0.exe").write_bytes(b"MZ evil" + SETUP[7:])
    assert not e.up.install() and not e.launched


def test_a_tampered_feed_is_reported_not_installed(tmp_path, keys) -> None:  # type: ignore[no-untyped-def]
    k, trusted = keys
    doc = sign_manifest(signed(), k)
    bad = copy.deepcopy(doc)
    bad["signed"]["assets"]["windows-x64"]["url"] = "https://github.com/evil/x/releases/download/v1.4.0/PIP-Setup-1.4.0.exe"
    e = Env(tmp_path, bad, trusted, auto=True)
    e.up.check()
    assert e.up.state == "ERROR" and "signature" in e.up.error and not e.up.status()["available"]


def test_no_release_yet_and_older_releases_are_up_to_date(tmp_path, keys) -> None:  # type: ignore[no-untyped-def]
    k, trusted = keys
    assert Env(tmp_path / "a", None, trusted).up.check()["state"] == "UP_TO_DATE"
    assert Env(tmp_path / "b", sign_manifest(signed("1.2.0"), k), trusted).up.check()["state"] == "UP_TO_DATE"


def test_plain_http_is_refused_on_every_hop(tmp_path, keys) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(httpx.UnsupportedProtocol):
        https_only(httpx.Request("GET", "http://github.com/x"))
    k, trusted = keys
    e = Env(tmp_path, sign_manifest(signed(), k), trusted)
    e.up.feed_url = "http://github.com/example/pip/PIP-update.json"
    assert e.up.check()["state"] == "ERROR"


def test_the_source_folder_never_installs(tmp_path, keys) -> None:  # type: ignore[no-untyped-def]
    k, trusted = keys
    e = Env(tmp_path, sign_manifest(signed(), k), trusted, auto=True)
    e.up.can_install = False
    e.up.check()
    e.up.request_install()
    e.up.step()
    assert not e.launched and "source folder" in e.up.error


def test_after_the_update_pip_says_so_and_cleans_up(tmp_path, keys) -> None:  # type: ignore[no-untyped-def]
    _k, trusted = keys
    upd = tmp_path / "updates"
    upd.mkdir()
    (upd / "PIP-Setup-1.4.0.exe").write_bytes(b"x")
    (upd / "Pipsphere-Setup-1.4.0.exe").write_bytes(b"x")
    (upd / "pending.json").write_text(json.dumps({"from": "1.3.0", "to": "1.3.0", "at": 1}))
    e = Env(tmp_path, None, trusted)  # current is 1.3.0, the same as "to": the update went in
    assert e.up.just_updated == {"from": "1.3.0", "to": "1.3.0"}
    assert not list(upd.iterdir())


def test_prefs_default_to_check_on_and_install_off(tmp_path, keys) -> None:  # type: ignore[no-untyped-def]
    e = Env(tmp_path, None, keys[1])
    e.prefs.clear()
    st = e.up.status()
    assert st["check"] is True and st["auto"] is False and st["asked"] is False
    e.up.set_prefs(auto=True)
    assert e.prefs == {"update_auto": True, "update_asked": True}


def test_platform_installers_build_their_commands(tmp_path) -> None:  # type: ignore[no-untyped-def]
    win = WindowsInstaller(tmp_path / "update.log").command(Path("C:/x/PIP-Setup-1.4.0.exe"), show_window=False)
    assert win[1:5] == ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"]
    assert "/update=1" in win and "/relaunch=background" in win
    mac = MacInstaller(tmp_path / "update.log", app_bundle=Path("/Applications/Pipsphere.app")).script(
        Path("/tmp/PIP-1.4.0.dmg"), show_window=True)
    assert "codesign --verify --deep --strict" in mac and "spctl --assess" in mac and "hdiutil attach" in mac
    assert "open /Applications/Pipsphere.app --args --updated" in mac
