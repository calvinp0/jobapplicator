// `local.json` connects the extension to an app at a public address. Written
// by `make extension-connect`, ignored by git, read by the build:
//   {"app_url": "https://jobs.example.com", "client_id": "….access", "client_secret": "…"}
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";

/** Scripts that run inside web pages. They must never hold the key. */
export const PAGE_SCRIPTS = ["content.js", "application_fill.js", "app_bridge.js"];

/** The checked settings, or null when the app is on this computer. */
export function parseConnection(text) {
  const { app_url: url = "", client_id: id = "", client_secret: secret = "" } = JSON.parse(text);
  const parsed = URL.canParse(url) ? new URL(url) : null;
  // A manifest pattern with a port never matches in Firefox.
  if (!parsed || parsed.protocol !== "https:" || parsed.port || parsed.pathname !== "/" || parsed.search || parsed.hash || parsed.username) {
    throw new Error("local.json: app_url must be only an address, like https://jobs.example.com");
  }
  if (!/^[\w-]+\.access$/.test(id)) throw new Error("local.json: client_id must end in .access");
  if (!/^[\w-]{20,}$/.test(secret)) throw new Error("local.json: client_secret is missing or cut short");
  return { origin: parsed.origin, id, secret };
}

export async function readConnection(path) {
  let text;
  try {
    text = await readFile(path, "utf8");
  } catch (err) {
    if (err.code === "ENOENT") return null;
    throw err;
  }
  return parseConnection(text);
}

export function defines(connection) {
  return {
    __APP_ORIGIN__: JSON.stringify(connection?.origin ?? ""),
    __ACCESS_CLIENT_ID__: JSON.stringify(connection?.id ?? ""),
    __ACCESS_CLIENT_SECRET__: JSON.stringify(connection?.secret ?? ""),
  };
}

/** The manifest with the app's own address added, and no other. */
export function withAddress(manifest, connection) {
  if (!connection) return manifest;
  const pattern = `${connection.origin}/*`;
  const key = manifest.host_permissions ? "host_permissions" : "permissions";
  return {
    ...manifest,
    [key]: [...manifest[key], pattern],
    content_scripts: manifest.content_scripts.map((script) => ({ ...script, matches: [...script.matches, pattern] })),
  };
}

/** Stops the build when a script that runs in web pages holds the key. */
export async function checkScripts(outdir, connection) {
  if (!connection) return;
  for (const name of PAGE_SCRIPTS) {
    const code = await readFile(resolve(outdir, name), "utf8");
    if (code.includes(connection.secret) || code.includes(connection.id)) {
      throw new Error(`${name} would carry the Access key into web pages.`);
    }
  }
}
