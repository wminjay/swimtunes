#!/usr/bin/env bash
# Build SwimTunes.app: freeze the Python backend, then bundle the Tauri shell.
set -euo pipefail

repo="$(cd "$(dirname "$0")/.." && pwd)"
cd "$repo"

venv="${SWIMTUNES_VENV:-$repo/.venv}"
musicdl="${MUSICDL_PROJECT:-/Volumes/MBP-Dev/Projects/musicdl}"

if [[ ! -x "$venv/bin/pyinstaller" ]]; then
  echo "creating build venv ..."
  python3 -m venv --system-site-packages "$venv"
  "$venv/bin/pip" install --quiet fastapi "uvicorn[standard]" pyinstaller
  [[ -f "$musicdl/requirements.txt" ]] && "$venv/bin/pip" install --quiet -r "$musicdl/requirements.txt"
fi

echo "freezing backend (onedir: fast startup, no per-launch unpack) ..."
rm -rf dist/swimtunes-backend
"$venv/bin/pyinstaller" --onedir --name swimtunes-backend \
  --collect-all musicdl --paths "$musicdl" \
  --add-data "$repo/web:static" \
  --distpath dist --workpath build --specpath build \
  backend/server.py >/dev/null

echo "building app bundle ..."
tauri build

app="src-tauri/target/release/bundle/macos/SwimTunes.app"
# Deep ad-hoc signature so Gatekeeper trusts the whole bundle and first launch
# is fast (unsigned bundles get a slow per-file scan). For sharing outside this
# Mac you still need a real Developer ID signature + notarization.
echo "ad-hoc signing ..."
codesign --force --deep --sign - "$app" >/dev/null 2>&1 || true

echo "done: $app"
