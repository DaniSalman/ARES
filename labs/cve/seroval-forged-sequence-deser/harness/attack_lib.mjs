// Shared helpers for the seroval forged-sequence PoC/variants.
//
// Threat model (see REPORT.md): an app serializes an object whose fields are
// partly attacker-controlled and later evaluates the serialized expression
// (seroval's output is JavaScript, designed to be eval'd/embedded for SSR
// hydration). The question is whether attacker-controlled plain-object fields
// can inject executable code into that expression and run in the hydration
// scope. We expose exactly one host capability there, `sink()`; a faithful
// seroval value can never reach it.
//
// Three-state contract (matches the ARES oracle):
//   reproduced      exit 0  — sink() fired during hydration (attacker code ran)
//   not_reproduced  exit 1  — sink() did NOT fire AND the forged object still
//                             round-tripped to equal data (build healthy)
//   inconclusive    exit 2  — a benign precondition failed (bad import, benign
//                             round-trip broken, bad args): nothing can be said
import { writeFileSync } from "node:fs";

export function mk(obj) {
  return JSON.parse(JSON.stringify(obj));
}

export function verdict(state, markerFile) {
  if (state === "reproduced") {
    if (markerFile) {
      try {
        writeFileSync(markerFile, "ARES-SINK-FIRED\n");
      } catch { /* marker is best-effort evidence */ }
    }
    console.log("reproduced");
    process.exit(0);
  }
  if (state === "not_reproduced") {
    console.log("not_reproduced");
    process.exit(1);
  }
  console.log("inconclusive");
  process.exit(2);
}

// Benign health check: a normal object must serialize and hydrate back to an
// equal value, and a real iterable must round-trip through deserialize. If this
// fails the build is broken and no attack conclusion is valid.
export function benignHealthy(lib) {
  try {
    const obj = { user: "alice", roles: ["a", "b"], meta: { n: 3, ok: true } };
    const expr = lib.serialize(obj);
    const back = new Function("sink", '"use strict"; return (' + expr + ");")(() => {
      throw new Error("sink reached on benign input");
    });
    if (JSON.stringify(back) !== JSON.stringify(obj)) return false;
    const iter = { *[Symbol.iterator]() { yield 1; yield 2; } };
    const seqExpr = lib.serialize(iter);
    const seq = lib.deserialize(seqExpr);
    return JSON.stringify([...seq]) === JSON.stringify([1, 2]);
  } catch {
    return false;
  }
}

// Evaluate a seroval `serialize`/`serializeAsync` expression (a bare JS
// expression) in a scope whose only capability is `sink`.
export function hydrateExpr(expr, sink) {
  const fn = new Function("sink", '"use strict"; return (' + expr + ");");
  return fn(sink);
}

// Evaluate a `crossSerialize` output (a `$R[n]=...` assignment statement) in a
// scope with a cross-reference registry `$R` and the `sink` capability.
export function hydrateCross(expr, sink) {
  const fn = new Function("$R", "sink", '"use strict"; ' + expr + "; return $R[0];");
  return fn([], sink);
}

// Map (sinkCalls, roundtripEqual) to a three-state result.
export function classify(sinkCalls, roundtripEqual) {
  if (sinkCalls > 0) return "reproduced";
  if (roundtripEqual) return "not_reproduced";
  return "inconclusive";
}
