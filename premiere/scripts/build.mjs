import { execFileSync } from "node:child_process";
import { cp, mkdir, readFile, rename, rm } from "node:fs/promises";
import { resolve } from "node:path";
import { build } from "vite";

const root = resolve(import.meta.dirname, "..");
const dist = resolve(root, "dist");
const files = ["manifest.json", "index.html", "styles.css", "index.js"];

await rm(dist, { recursive: true, force: true });
await build({ root, configFile: resolve(root, "vite.config.ts") });
for (const file of files.filter((name) => name !== "index.js")) {
  await cp(resolve(root, "public", file), resolve(dist, file));
}

const manifest = JSON.parse(await readFile(resolve(dist, "manifest.json"), "utf8"));
if (manifest.main !== "index.html" || !manifest.entrypoints?.length) {
  throw new Error("Built manifest is missing its panel entrypoint.");
}
if (JSON.stringify(manifest.requiredPermissions) !== JSON.stringify({ localFileSystem: "request" })) {
  throw new Error("The panel may only request operator-picked files; network or wider file access is not allowed.");
}
const css = await readFile(resolve(dist, "styles.css"), "utf8");
if (/display:\s*grid|grid-template|--uxp-host-|\bgap:|transition:|animation:|@keyframes/.test(css)) {
  throw new Error("Built CSS contains layout/theme features unsupported by Premiere UXP.");
}
const bundle = await readFile(resolve(dist, "index.js"), "utf8");
if (/Object\.defineProperty\(exports\b|\bmodule\.exports\b/.test(bundle)) {
  throw new Error("Built UXP panel script requires unavailable CommonJS export globals.");
}

if (process.argv.includes("--package")) {
  // A .ccx is a zip archive; Windows' own tar writes it without another dependency.
  const release = resolve(root, "release");
  await rm(release, { recursive: true, force: true });
  await mkdir(release);
  const zip = resolve(release, "panel.zip");
  execFileSync(resolve(process.env.SystemRoot, "System32", "tar.exe"), ["-a", "-c", "-f", zip, "-C", dist, ...files]);
  const target = resolve(release, `ShuffleCut-Premiere-${manifest.version}.ccx`);
  await rename(zip, target);
  console.log(`Packaged ${target}`);
}
