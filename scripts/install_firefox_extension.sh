#!/usr/bin/env bash
# Install the extension into Firefox so it stays installed across restarts.
#
# Release Firefox only loads unsigned add-ons from its system-wide folder,
# and only in builds that allow it (Arch and Debian do; Mozilla's own
# download does not). Run this again after changing the extension, then
# restart Firefox.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
dist="$root/extension/dist/firefox"
target_dir="${FIREFOX_EXTENSIONS_DIR:-/usr/lib/firefox/browser/extensions}"

(cd "$root/extension" && npm run --silent build)

addon_id="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["browser_specific_settings"]["gecko"]["id"])' "$dist/manifest.json")"
xpi="$(mktemp --suffix=.xpi)"
trap 'rm -f "$xpi"' EXIT

python3 - "$dist" "$xpi" <<'PY'
import sys, zipfile
from pathlib import Path

src, out = Path(sys.argv[1]), sys.argv[2]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for f in sorted(p for p in src.rglob("*") if p.is_file()):
        z.write(f, f.relative_to(src).as_posix())
PY

sudo install -Dm644 "$xpi" "$target_dir/$addon_id.xpi"
echo "Installed version $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$dist/manifest.json") in $target_dir"
echo "Restart Firefox. The first time, enable it under Add-ons and themes (about:addons)."
