#!/usr/bin/env bash
# Builds the packaged PIP Companion app for macOS (the counterpart of tools/build_exe.ps1, ADR-034):
#   1. the companion UI (host/desktop_ui -> dist/)
#   2. PIP.app with PyInstaller (tools/pip.spec -> build/app/dist/PIP.app)
#   3. a smoke test of the built app (tools/smoke_exe.py, on a spare port with a throw-away data folder)
#   4. a disk image (build/app/PIP-<version>-macos-<arch>.dmg: PIP.app + a link to Applications)
# Usage (repo root):  tools/build_mac.sh [--skip-ui] [--skip-smoke] [--skip-dmg]
# Needs: .venv with Python 3.11+ (see README), Node.js 20.19+ for the UI.
set -euo pipefail

SKIP_UI=0 SKIP_SMOKE=0 SKIP_DMG=0
for arg in "$@"; do
  case "$arg" in
    --skip-ui) SKIP_UI=1 ;;
    --skip-smoke) SKIP_SMOKE=1 ;;
    --skip-dmg) SKIP_DMG=1 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || { echo "Python venv not found at $PY - run setup first (see README)." >&2; exit 1; }
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || { echo ".venv needs Python 3.11+" >&2; exit 1; }

VERSION="$(sed -nE 's/^version[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p' "$ROOT/host/pyproject.toml" | head -1)"
ARCH="$(uname -m)"
echo "PIP Companion $VERSION (macOS $ARCH)"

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
APP="$ROOT/build/app/dist/PIP.app"
[ -x "$APP/Contents/MacOS/PIP" ] || { echo "PyInstaller did not produce $APP" >&2; exit 1; }
codesign --verify --deep "$APP" 2>/dev/null || codesign --force --deep --sign - "$APP"  # ad-hoc signature
echo "built $APP ($(du -sh "$APP" | cut -f1))"

if [ "$SKIP_SMOKE" = 0 ]; then
  "$PY" "$ROOT/tools/smoke_exe.py" "$APP/Contents/MacOS/PIP"
fi

if [ "$SKIP_DMG" = 0 ]; then
  DMG="$ROOT/build/app/PIP-$VERSION-macos-$ARCH.dmg"
  STAGE="$(mktemp -d -t pip-dmg)"
  cp -R "$APP" "$STAGE/"
  ln -s /Applications "$STAGE/Applications"
  rm -f "$DMG"
  hdiutil create -quiet -volname "PIP Companion $VERSION" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
  rm -rf "$STAGE"
  echo "disk image: $DMG ($(du -h "$DMG" | cut -f1))"
fi
