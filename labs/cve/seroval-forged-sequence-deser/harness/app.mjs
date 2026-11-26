// Thin application that uses seroval the way real consumers do (Solid.js /
// TanStack style server-side-render hydration):
//
//   1. The server takes an application-state object (some fields of which come
//      from an untrusted client) and calls seroval `serialize()` on it.
//   2. The serialized output is a JavaScript *expression*. The server embeds it
//      in the page (e.g. `window.__STATE__ = <expr>`), and the runtime
//      "hydrates" by evaluating that expression. We model the evaluate step
//      with a scoped evaluator that exposes exactly one host capability,
//      `sink()`, standing in for whatever the hydration scope can reach
//      (fetch, a logger, DOM, etc.).
//
// A genuine seroval value round-trips: `hydrate(serialize(x))` reconstructs `x`
// and never calls `sink()`. The library case asks whether an attacker who
// controls plain-object fields can get `sink()` (i.e. arbitrary code in the
// hydration scope) to run.
//
// Usage: node app.mjs <BUNDLE> <STATE_JSON_FILE> <MARKER_FILE>
//   BUNDLE           built seroval bundle (from build.mjs)
//   STATE_JSON_FILE  JSON file holding the state object to serialize
//   MARKER_FILE      file that sink() writes to (the observable side effect)
//
// Prints, on stdout, exactly:
//   SER=<the serialized expression>
//   SINK=<count of sink() invocations during hydration>
//   RT=<ok|mismatch|error>   (did the value round-trip to the original object?)
import { readFileSync, writeFileSync } from "node:fs";

const [, , bundle, stateFile, markerFile] = process.argv;
const lib = await import(bundle);
const state = JSON.parse(readFileSync(stateFile, "utf8"));

let sinkCalls = 0;
function sink() {
  sinkCalls++;
  if (markerFile) {
    writeFileSync(markerFile, "ARES-SINK-FIRED\n");
  }
  return 1;
}

// Serialize (server side).
const expr = lib.serialize(state);
process.stdout.write("SER=" + expr + "\n");

// Hydrate (evaluate the serialized expression). The only host capability the
// hydration scope exposes is `sink`. A faithful seroval value cannot reach it.
let rt = "ok";
try {
  const fn = new Function("sink", '"use strict"; return (' + expr + ");");
  const value = fn(sink);
  if (JSON.stringify(value) !== JSON.stringify(state)) {
    rt = "mismatch";
  }
} catch (e) {
  rt = "error:" + (e && e.message ? e.message : String(e));
}
process.stdout.write("SINK=" + sinkCalls + "\n");
process.stdout.write("RT=" + rt + "\n");
