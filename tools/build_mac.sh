#!/usr/bin/env bash
# Builds the packaged Pipsphere app for macOS (the counterpart of tools/build_exe.ps1, ADR-034, ADR-060):
#   1. the companion UI (host/desktop_ui -> dist/)
#   2. Pipsphere.app with PyInstaller (tools/pip.spec -> build/app/dist/Pipsphere.app)
#   3. code signature: Developer ID + hardened runtime + tools/macos/entitlements.plist when PIP_SIGN_IDENTITY is
#      set, otherwise ad-hoc (runs on this Mac only; not for release)
#   4. a smoke test of the built, signed app (tools/smoke_exe.py, on a spare port with a throw-away data folder)
#   5. a disk image build/app/Pipsphere-<version>.dmg (Pipsphere.app + a link to Applications) - the name the updater's
#      manifest expects for "macos" (service/updates/manifest.py); signed, notarized and stapled when configured
#
# Usage (repo root):  tools/build_mac.sh [--skip-ui] [--skip-smoke] [--skip-dmg] [--release]
#   --release   refuse to finish without a Developer ID signature and notarization (what a GitHub release needs)
# Needs: .venv with Python 3.11+ (see README), Node.js 20.19+ for the UI, Xcode command line tools.
#
# Signing and notarization (nothing secret is stored in the repository):
#   PIP_SIGN_IDENTITY   "Developer ID Application: <Name> (<TEAMID>)", in the login keychain (or CI's keychain)
#   PIP_NOTARY_PROFILE  a notarytool keychain profile:  xcrun notarytool store-credentials <profile> ...
#     or, for CI:  PIP_NOTARY_KEY (path to the App Store Connect API .p8), PIP_NOTARY_KEY_ID, PIP_NOTARY_ISSUER
set -euo pipefail

SKIP_UI=0 SKIP_SMOKE=0 SKIP_DMG=0 RELEASE=0
for arg in "$@"; do
  case "$arg" in
    --skip-ui) SKIP_UI=1 ;;
    --skip-smoke) SKIP_SMOKE=1 ;;
    --skip-dmg) SKIP_DMG=1 ;;
    --release) RELEASE=1 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || { echo "Python venv not found at $PY - run setup first (see README)." >&2; exit 1; }
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || { echo ".venv needs Python 3.11+" >&2; exit 1; }

VERSION="$(sed -nE 's/^version[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p' "$ROOT/host/pyproject.toml" | head -1)"
ARCH="$(uname -m)"
IDENTITY="${PIP_SIGN_IDENTITY:-}"
ENTITLEMENTS="$ROOT/tools/macos/entitlements.plist"
echo "Pipsphere $VERSION (macOS $ARCH)"

notary_args=()
if [ -n "${PIP_NOTARY_PROFILE:-}" ]; then
  notary_args=(--keychain-profile "$PIP_NOTARY_PROFILE")
elif [ -n "${PIP_NOTARY_KEY:-}" ] && [ -n "${PIP_NOTARY_KEY_ID:-}" ] && [ -n "${PIP_NOTARY_ISSUER:-}" ]; then
  notary_args=(--key "$PIP_NOTARY_KEY" --key-id "$PIP_NOTARY_KEY_ID" --issuer "$PIP_NOTARY_ISSUER")
fi
if [ "$RELEASE" = 1 ]; then
  [ -n "$IDENTITY" ] || { echo "--release needs PIP_SIGN_IDENTITY (a Developer ID Application certificate)" >&2; exit 1; }
  [ "${#notary_args[@]}" -gt 0 ] || { echo "--release needs PIP_NOTARY_PROFILE or PIP_NOTARY_KEY/_KEY_ID/_ISSUER" >&2; exit 1; }
  [ "$ARCH" = arm64 ] || { echo "--release builds come from Apple silicon (the one 'macos' asset is arm64)" >&2; exit 1; }
  [ "$SKIP_DMG" = 0 ] || { echo "--release makes the .dmg" >&2; exit 1; }
fi

if [ "$SKIP_UI" = 0 ]; then
  (cd "$ROOT/host/desktop_ui" && npm run build)
fi
[ -f "$ROOT/host/desktop_ui/dist/index.html" ] || { echo "Desktop UI not built" >&2; exit 1; }
[ -f "$ROOT/firmware/build/pip_firmware.bin" ] || \
  echo "warning: firmware/build/pip_firmware.bin missing - the app will ship without a bundled firmware image" >&2

# Runtime dependencies (requirements-runtime.txt picks the regular onnxruntime on macOS: no CUDA here).
REQ="$ROOT/host/requirements-runtime.txt"
if command -v uv >/dev/null 2>&1; then
  uv pip install --quiet --python "$PY" -r "$REQ" "pyinstaller>=6.10"
else
  "$PY" -m pip --version >/dev/null 2>&1 || "$PY" -m ensurepip --upgrade >/dev/null
  "$PY" -m pip install --quiet -r "$REQ" "pyinstaller>=6.10"
fi

ICON="$ROOT/tools/pip.png"  # generated (gitignored): the app icon, 1024 px
(cd "$ROOT/host" && "$PY" -c "from service.desktop import main; main(['--write-icon', '$ICON'])")

export PIP_APP_VERSION="$VERSION"
"$PY" -m PyInstaller "$ROOT/tools/pip.spec" --noconfirm --clean \
  --distpath "$ROOT/build/app/dist" --workpath "$ROOT/build/app/work"
APP="$ROOT/build/app/dist/Pipsphere.app"
[ -x "$APP/Contents/MacOS/Pipsphere" ] || { echo "PyInstaller did not produce $APP" >&2; exit 1; }

# ---- code signature ------------------------------------------------------------------------------------------
if [ -n "$IDENTITY" ]; then
  echo "signing with $IDENTITY (hardened runtime)"
  sign() { codesign --force --timestamp --options runtime --sign "$IDENTITY" "$@"; }
  # inside out: every Mach-O file (dylibs, Python extensions, helper executables), then nested bundles, then the app
  while IFS= read -r -d '' f; do
    if file -b "$f" | grep -q "Mach-O"; then sign "$f"; fi
  done < <(find "$APP/Contents" -type f ! -path "$APP/Contents/MacOS/Pipsphere" -print0)
  while IFS= read -r -d '' b; do sign "$b"; done \
    < <(find "$APP/Contents" -depth -type d \( -name "*.framework" -o -name "*.app" \) -print0)
  sign --entitlements "$ENTITLEMENTS" "$APP"
  codesign --verify --strict --deep --verbose=2 "$APP"
else
  echo "warning: PIP_SIGN_IDENTITY not set - ad-hoc signature (this Mac only, not for release)" >&2
  codesign --force --deep --sign - "$APP"
fi
echo "built $APP ($(du -sh "$APP" | cut -f1))"

if [ "$SKIP_SMOKE" = 0 ]; then
  "$PY" "$ROOT/tools/smoke_exe.py" "$APP/Contents/MacOS/Pipsphere"
fi

# ---- disk image ------------------------------------------------------------------------------------------------
if [ "$SKIP_DMG" = 0 ]; then
  if [ "$ARCH" = arm64 ]; then
    DMG="$ROOT/build/app/Pipsphere-$VERSION.dmg"  # the release asset (manifest ASSET_NAMES["macos"])
  else
    DMG="$ROOT/build/app/Pipsphere-$VERSION-$ARCH.dmg"  # an Intel build: not the release asset
  fi
  STAGE="$(mktemp -d -t pip-dmg)"
  cp -R "$APP" "$STAGE/"
  ln -s /Applications "$STAGE/Applications"
  # 1.4's updater looks for PIP.app on the disk image: a hidden link to the app under its old name (ADR-077)
  ln -s Pipsphere.app "$STAGE/PIP.app"
  chflags -h hidden "$STAGE/PIP.app" 2>/dev/null || true
  rm -f "$DMG"
  hdiutil create -quiet -volname "Pipsphere $VERSION" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
  rm -rf "$STAGE"
  if [ -n "$IDENTITY" ]; then
    codesign --force --timestamp --sign "$IDENTITY" "$DMG"
    if [ "${#notary_args[@]}" -gt 0 ]; then
      echo "notarizing $DMG (a few minutes)"
      xcrun notarytool submit "$DMG" "${notary_args[@]}" --wait
      xcrun stapler staple "$DMG"
      xcrun stapler validate "$DMG"
      spctl --assess --type open --context context:primary-signature --verbose=2 "$DMG"
    else
      echo "warning: no notarization credentials - Gatekeeper will block the downloaded .dmg" >&2
    fi
  fi
  if [ "$ARCH" = arm64 ]; then cp "$DMG" "$ROOT/build/app/PIP-$VERSION.dmg"; fi  # the asset name 1.4 accepts
  echo "disk image: $DMG ($(du -h "$DMG" | cut -f1))"
fi
