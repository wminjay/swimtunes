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
  "$venv/bin/pip" install --quiet fastapi "uvicorn[standard]" pyinstaller "av>=17,<18" "requests>=2.32,<3"
  [[ -f "$musicdl/requirements.txt" ]] && "$venv/bin/pip" install --quiet -r "$musicdl/requirements.txt"
fi

# Audio conversion and QQ session validation are direct app features. Keep
# their libraries explicit instead of relying only on musicdl's dependencies.
"$venv/bin/python" -c 'import av, requests' 2>/dev/null || \
  "$venv/bin/pip" install --quiet "av>=17,<18" "requests>=2.32,<3"

echo "testing audio conversion ..."
PATH=/usr/bin:/bin:/usr/sbin:/sbin "$venv/bin/python" -m unittest discover -s tests

echo "freezing backend (onedir: fast startup, no per-launch unpack) ..."
rm -rf dist/swimtunes-backend
"$venv/bin/pyinstaller" --onedir --name swimtunes-backend \
  --collect-all musicdl --paths "$musicdl" \
  --add-data "$repo/web:static" \
  --add-data "$repo/assets:assets" \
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
