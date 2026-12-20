// Build the dashboard shell and install it where the server serves it.
//
// The page is a small HTML shell plus content-hashed JS and CSS under
// static/assets. The hashed files can be cached for a year (Vercel sets that
// header) while the shell revalidates with its ETag; a source change produces
// new asset names, so a stale cache can never pair old JS with new HTML.
//
// Both files are committed: astra serve, the snapshot exporter and the wheel
// load them by path and none of them require a Node toolchain at runtime.

import { readFileSync, writeFileSync, existsSync, rmSync, mkdirSync, cpSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";
import { build } from "vite";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..");

await build({ root: here });

const built = resolve(here, "dist/index.html");
if (!existsSync(built)) throw new Error("vite produced no dist/index.html");

let html = readFileSync(built, "utf8");

// Move the module script to the end of <body>: the document (and the snapshot
// banner the exporter injects at the marker) is parsed before the app runs.
const moduleScript = /<script type="module"[^>]*>[\s\S]*?<\/script>/;
const script = html.match(moduleScript);
if (!script) throw new Error("the built page has no module script to move");
// Function replacements: the bundle is full of `$` sequences, which a string
// replacement would interpret as match references and duplicate the payload.
html = html.replace(moduleScript, () => "");
html = html.replace("</body>", () => `${script[0]}\n</body>`);

if (!html.includes("<!--ASTRA_SNAPSHOT-->")) {
  throw new Error("the snapshot marker was stripped from the build; export would break");
}

// Replace static/assets with the fresh hashed set; a stale hash from an older
// build must not stay on disk where git or the deploy could pick it up.
const distAssets = resolve(here, "dist/static/assets");
const targetAssets = resolve(root, "static/assets");
rmSync(targetAssets, { recursive: true, force: true });
mkdirSync(targetAssets, { recursive: true });
if (!existsSync(distAssets)) throw new Error("vite emitted no static/assets directory");
cpSync(distAssets, targetAssets, { recursive: true });

const refs = [...html.matchAll(/(?:src|href)="(?:\.\/)?(static\/assets\/[^"]+)"/g)].map((match) => match[1]);
if (!refs.some((ref) => ref.endsWith(".js"))) throw new Error("the shell references no JavaScript asset");
if (!refs.some((ref) => ref.endsWith(".css"))) throw new Error("the shell references no stylesheet");
for (const ref of refs) {
  if (!existsSync(resolve(root, ref))) throw new Error(`the shell references a missing asset: ${ref}`);
}

writeFileSync(built, html, "utf8");
const target = resolve(root, "dashboard_real.html");
writeFileSync(target, html, "utf8");
const assets = refs
  .map((ref) => `${ref} (${(statSync(resolve(root, ref)).size / 1024).toFixed(1)} KB)`)
  .join(", ");
console.log(`dashboard_real.html written (${Buffer.byteLength(html)} bytes shell; ${assets})`);
