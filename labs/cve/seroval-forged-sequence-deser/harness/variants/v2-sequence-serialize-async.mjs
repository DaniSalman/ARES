// Variant 2 — forged sequence via the ASYNC surface serializeAsync() + hydrate.
// Confirms the fix covers the async parser, not just serialize().
import { mk, verdict, benignHealthy, hydrateExpr, classify } from "../attack_lib.mjs";
const [, , bundle, marker] = process.argv;
if (!bundle) verdict("inconclusive", null);
let lib;
try { lib = await import(bundle); } catch { verdict("inconclusive", null); }
if (!benignHealthy(lib)) verdict("inconclusive", null);
let n = 0; const sink = () => { n++; return 1; };
const p = mk({ __SEROVAL_SEQUENCE__: true, v: [1], t: "(sink())", d: "(sink())" });
let rt = false;
try {
  const expr = await lib.serializeAsync(p);
  const v = hydrateExpr(expr, sink);
  rt = JSON.stringify(v) === JSON.stringify(p);
} catch (e) { console.error("v2 err:", e && e.message); }
verdict(classify(n, rt), marker);
