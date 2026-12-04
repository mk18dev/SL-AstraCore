// Build the single-file dashboard and install it where the server serves it.
//
// The page is one HTML file with inlined JS and CSS, so the published snapshot
// is byte-for-byte what `dashboard_app` returns: no asset graph to copy, and CI
// needs no Node toolchain to serve it.

import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";
import { build } from "vite";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..");

await build({ root: here });

const built = resolve(here, "dist/index.html");
if (!existsSync(built)) throw new Error("vite produced no dist/index.html");

let html = readFileSync(built, "utf8");

// The bundle is inlined into <head> by vite-plugin-singlefile. Move it to the
// end of <body>: a parser must see the document before the script runs, and the
// exporter's head-asset check reads every href="..." in the head, where bundled
// JS strings would otherwise look like links.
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

writeFileSync(built, html, "utf8");
const target = resolve(root, "dashboard_real.html");
writeFileSync(target, html, "utf8");
console.log(`dashboard_real.html written (${Buffer.byteLength(html)} bytes)`);
