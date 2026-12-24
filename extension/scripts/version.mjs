// The extension's version, kept with the app (frontend/src/lib) so that the page
// can compare the installed one with its own. `npm run bump` after a change;
// tests/version.test.js fails until then.
import { createHash } from "node:crypto";
import { readdir, readFile, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const file = resolve(root, "../frontend/src/lib/extensionVersion.json");

/** A fingerprint of everything that ends up in the built extension. */
export async function sourceHash() {
  const names = (await readdir(resolve(root, "src"), { recursive: true })).map((name) => `src/${name}`);
  const hash = createHash("sha256");
  for (const name of [...names.filter((n) => /\.(js|html)$/.test(n)), "manifest.json", "manifest.firefox.json"].sort()) {
    hash.update(name).update("\0").update(await readFile(resolve(root, name)));
  }
  return hash.digest("hex").slice(0, 16);
}

export const readVersion = async () => JSON.parse(await readFile(file, "utf8"));

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const old = await readVersion();
  const source = await sourceHash();
  if (old.source === source) {
    console.log(`Nothing changed since ${old.version}.`);
  } else {
    const [major, minor, patch] = old.version.split(".").map(Number);
    const version = `${major}.${minor}.${patch + 1}`;
    await writeFile(file, `${JSON.stringify({ version, source }, null, 2)}\n`);
    console.log(`${old.version} -> ${version}`);
  }
}
