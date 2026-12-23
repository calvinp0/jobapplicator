#!/usr/bin/env bash
# Connect the extension to the app at its public address, then build it.
# The key is a Cloudflare Access service token. It is typed here, hidden, and
# kept in extension/local.json, which git ignores and only you can read.
set -euo pipefail
cd "$(dirname "$0")/.."
read -rp "The app's address (https://jobs.example.com): " url
read -rp "Client ID (ends in .access): " id
read -rsp "Client Secret (hidden): " secret; echo
# People paste the whole header line that Cloudflare shows.
id="${id#*: }"; secret="${secret#*: }"
new="$(umask 077 && mktemp local.json.XXXXXX)"
trap 'rm -f "$new"' EXIT
APP_URL="${url%/}" CLIENT_ID="${id//[[:space:]]/}" CLIENT_SECRET="${secret//[[:space:]]/}" node --input-type=module - "$new" <<'JS'
import { writeFileSync } from "node:fs";
import { parseConnection } from "./scripts/connection.mjs";
const text = JSON.stringify({ app_url: process.env.APP_URL, client_id: process.env.CLIENT_ID, client_secret: process.env.CLIENT_SECRET }, null, 2);
try { parseConnection(text); } catch (err) { console.error(`Nothing was changed. ${err.message}`); process.exit(1); }
writeFileSync(process.argv[2], text + "\n");
JS
mv "$new" local.json
npm run build
echo "Now load dist/firefox/manifest.json (Firefox) or dist/chrome (Chrome) again."
