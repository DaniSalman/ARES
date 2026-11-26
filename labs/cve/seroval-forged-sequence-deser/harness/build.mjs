// ARES CVE lab — offline bundle step for the seroval library case.
//
// Usage: node build.mjs <LIB_DIR> <OUT_FILE>
//   LIB_DIR   a vendored library tree (../upstream or ../fixed) containing src/index.ts
//   OUT_FILE  where to write the bundled ESM module
//
// seroval has ZERO runtime dependencies, so a single esbuild bundle of src/index.ts
// is a faithful build of the published package. esbuild itself is fetched ONCE
// (poc.sh installs the pinned version into harness/node_modules; that dir is
// gitignored). The bundle step runs fully offline against local source.
import { build } from "esbuild";
import { resolve } from "node:path";
import { existsSync } from "node:fs";

const [, , libDir, outFile] = process.argv;
if (!libDir || !outFile) {
  console.error("usage: node build.mjs <LIB_DIR> <OUT_FILE>");
  process.exit(2);
}
const entry = resolve(libDir, "src/index.ts");
if (!existsSync(entry)) {
  console.error(`build: entry not found: ${entry}`);
  process.exit(2);
}
await build({
  entryPoints: [entry],
  bundle: true,
  format: "esm",
  platform: "node",
  outfile: outFile,
  logLevel: "error",
});
console.error(`build: wrote ${outFile} from ${entry}`);
