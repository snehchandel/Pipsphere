"""Settings: environment / .env via pydantic-settings, Kimi key in the OS keyring (D13), user
preferences edited from the dashboard in data/settings.json (never in .env)."""
from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from . import paths

ROOT = paths.REPO_ROOT
DATA = paths.data_dir()
KEYRING_SERVICE = "pip-companion"
KEYRING_USER = "MOONSHOT_API_KEY"
log = logging.getLogger("pip.config")


def system_timezone() -> str:
    """The computer's time zone as an IANA name ("Europe/Paris"); UTC when it can't be told."""
    try:
        import tzlocal

        name = tzlocal.get_localzone_name()
        ZoneInfo(name)
        return str(name)
    except Exception as e:
        log.warning("this computer's time zone could not be read (%s) - using UTC; set PIP_TIMEZONE to choose one", e)
        return "UTC"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(paths.env_file()), env_file_encoding="utf-8", extra="ignore", validate_default=True)

    moonshot_api_key: str = ""
    moonshot_base_url: str = "https://api.moonshot.ai/v1"
    moonshot_model: str = "kimi-k2-0905-preview"

    pip_host_port: int = 18421
    pip_db_path: str = str(DATA / "pip.db")
    pip_timezone: str = ""  # IANA name; "" = this computer's own time zone
    pip_transport: str = "auto"  # auto (USB board, re-probed) | usb | sim | none
    pip_serial_port: str = ""
    pip_sim_addr: str = "127.0.0.1:18422"

    pip_stt_model: str = "small.en"
    pip_meeting_model: str = "small.en"  # faster-whisper model for meeting transcripts (e.g. medium.en: slower, better)
    pip_parakeet_dir: str = ""  # a fine-tuned Parakeet ONNX export to use for meetings instead of the stock model
    pip_speaker_model: str = "campplus"  # voiceprints for speaker detection (meetings/voice_embed.py); "" = MFCC (tests)
    pip_local_ai_url: str = "http://127.0.0.1:11434"  # Ollama: meeting summaries + questions on this PC (tests: a fake)
    pip_stt_preload: bool = True
    pip_piper_voice: str = ""
    pip_voices_dir: str = str(DATA / "voices")
    pip_prefs_path: str = str(DATA / "settings.json")
    pip_use_keyring: bool = True  # tests set this False so they never touch the real credential store
    pip_weather: bool = True  # outdoor weather via open-meteo.com (tests disable)
    pip_update_url: str = ""  # signed update manifest (ADR-056); "" = the GitHub release feed (updates/manifest.py)
    # where "Send to the developer" posts reports: tools/feedback_sheet.gs, can only add rows (ADR-078); "" = GitHub only
    pip_feedback_url: str = ("https://script.google.com/macros/s/"
                             "AKfycbyqrkhd0J0J1oMHl52oN50-DKh6kWjZlnIFMQtdkN1aHVCYoyW2wkIkzRLOPuiWqR0A/exec")
    pip_tutorial: bool = True  # write the Tutorial folder in Notes once (tests disable)
    pip_updates: bool = True  # look for updates in the background (tests and the E2E stack disable)

    @field_validator("pip_timezone", mode="after", check_fields=True)
    @classmethod
    def _timezone(cls, v: str) -> str:
        if not v.strip():
            return system_timezone()
        try:
            ZoneInfo(v.strip())
            return v.strip()
        except Exception:
            log.warning("PIP_TIMEZONE=%r is not a time zone name - using this computer's", v)
            return system_timezone()

    # ---- API key ---------------------------------------------------------------------------
    def api_key(self) -> str:
        if self.moonshot_api_key:
            return self.moonshot_api_key
        if not self.pip_use_keyring:
            return ""
        try:
            import keyring

            return keyring.get_password(KEYRING_SERVICE, KEYRING_USER) or ""
        except Exception:  # keyring backend unavailable
            return ""

    def api_key_source(self) -> str:
        if self.moonshot_api_key:
            return "env"
        return "keyring" if self.api_key() else "none"

    def set_api_key(self, key: str | None) -> None:
        """Store (or with None, delete) the key in Windows Credential Manager / OS keyring."""
        if not self.pip_use_keyring:
            raise RuntimeError("keyring disabled")
        import keyring

        if key:
            keyring.set_password(KEYRING_SERVICE, KEYRING_USER, key)
        else:
            try:
                keyring.delete_password(KEYRING_SERVICE, KEYRING_USER)
            except keyring.errors.PasswordDeleteError:
                pass

    # ---- Wi-Fi link token (HMAC key shared with PIP over USB) -------------------------------------
    def link_token(self, create: bool = False) -> bytes | None:
        """32-byte secret pairing this PC with PIP for the Wi-Fi link (OS keyring; prefs file when disabled)."""
        hexed = ""
        if self.pip_use_keyring:
            try:
                import keyring

                hexed = keyring.get_password(KEYRING_SERVICE, "PIP_LINK_TOKEN") or ""
            except Exception:
                hexed = ""
        else:
            hexed = str(self.prefs().get("link_token") or "")
        if not hexed and create:
            import secrets

            hexed = secrets.token_hex(32)
            if self.pip_use_keyring:
                try:
                    import keyring

                    keyring.set_password(KEYRING_SERVICE, "PIP_LINK_TOKEN", hexed)
                except Exception:
                    self.save_prefs(link_token=hexed)
            else:
                self.save_prefs(link_token=hexed)
        try:
            return bytes.fromhex(hexed) if len(hexed) == 64 else None
        except ValueError:
            return None

    def set_link_token(self, token: bytes) -> None:
        """Store the token PIP gave this PC when it was paired over Wi-Fi (device/pair.py, ADR-045)."""
        hexed = token.hex()
        if self.pip_use_keyring:
            try:
                import keyring

                keyring.set_password(KEYRING_SERVICE, "PIP_LINK_TOKEN", hexed)
                return
            except Exception:
                pass
        self.save_prefs(link_token=hexed)

    def relay_key(self) -> bytes | None:
        """Key that lets this PC park at the PIP relay (ADR-065; OS keyring, prefs file when the keyring is off)."""
        hexed = ""
        if self.pip_use_keyring:
            try:
                import keyring

                hexed = keyring.get_password(KEYRING_SERVICE, "PIP_RELAY_KEY") or ""
            except Exception:
                hexed = ""
        if not hexed:
            hexed = str(self.prefs().get("relay_key") or "")
        try:
            key = bytes.fromhex(hexed)
        except ValueError:
            return None
        return key if len(key) >= 16 else None

    def set_relay_key(self, key: bytes | None) -> None:
        hexed = key.hex() if key else ""
        if self.pip_use_keyring:
            try:
                import keyring

                if hexed:
                    keyring.set_password(KEYRING_SERVICE, "PIP_RELAY_KEY", hexed)
                else:
                    try:
                        keyring.delete_password(KEYRING_SERVICE, "PIP_RELAY_KEY")
                    except keyring.errors.PasswordDeleteError:
                        pass
                self.save_prefs(relay_key="")
                return
            except Exception:
                pass
        self.save_prefs(relay_key=hexed)

    def wifi_hosts(self) -> list[str]:
        """Where to find PIP on the LAN: last IP it reported, then its mDNS name."""
        net = self.prefs().get("device_net") or {}
        return [h for h in (net.get("ip"), net.get("host")) if h]

    # ---- dashboard preferences ---------------------------------------------------------------
    def prefs(self) -> dict[str, Any]:
        p = Path(self.pip_prefs_path)
        try:
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        except (OSError, ValueError):
            return {}

    def save_prefs(self, **updates: Any) -> dict[str, Any]:
        data = {**self.prefs(), **{k: v for k, v in updates.items() if v is not None}}
        p = Path(self.pip_prefs_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return data

    def piper_voice(self) -> str:
        return str(self.prefs().get("piper_voice") or self.pip_piper_voice)


@lru_cache
def get_settings() -> Settings:
    return Settings()
