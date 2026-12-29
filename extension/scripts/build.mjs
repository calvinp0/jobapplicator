import { build } from "esbuild";
import { cp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { readVersion } from "./version.mjs";
import { checkScripts, defines, readConnection, withAddress } from "./connection.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..");
const dist = resolve(root, "dist");

const SHARED_ENTRIES = [
  "src/background.js",
  "src/content.js",
  "src/application_fill.js",
  "src/app_bridge.js",
  "src/chat_page.js",
  "src/jobify_page.js",
  "src/popup.js",
  "src/options.js",
];

const SHARED_STATIC = [
  ["src/popup.html", "popup.html"],
  ["src/options.html", "options.html"],
];

const { version } = await readVersion();
const connection = await readConnection(resolve(root, "local.json"));

async function buildVariant({ name, manifest, target }) {
  const outdir = resolve(dist, name);
  await rm(outdir, { recursive: true, force: true });
  await mkdir(outdir, { recursive: true });

  await build({
    entryPoints: SHARED_ENTRIES.map((rel) => resolve(root, rel)),
    bundle: true,
    format: "iife",
    target,
    outdir,
    define: defines(connection),
    minifySyntax: true, // drops the constants a script does not use
    logLevel: "info",
  });

  await checkScripts(outdir, connection);

  const text = await readFile(resolve(root, manifest), "utf8");
  await writeFile(
    resolve(outdir, "manifest.json"),
    JSON.stringify(withAddress({ ...JSON.parse(text), version }, connection), null, 2) + "\n",
  );
  for (const [src, dst] of SHARED_STATIC) {
    await cp(resolve(root, src), resolve(outdir, dst));
  }

  console.log(`Built ${name} extension to ${outdir}`);
}

await rm(dist, { recursive: true, force: true });
await mkdir(dist, { recursive: true });

await buildVariant({
  name: "chrome",
  manifest: "manifest.json",
  target: ["chrome114"],
});

await buildVariant({
  name: "firefox",
  manifest: "manifest.firefox.json",
  target: ["firefox115"],
});

console.log(`Version ${version}`);
console.log(connection ? `For the app at ${connection.origin}` : "For the app on this computer (no local.json)");
