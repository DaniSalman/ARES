// Variant 3 — forged sequence via the cross-reference surface crossSerialize()
// + hydrate through a $R registry. Confirms the fix covers the cross serializer.
import { mk, verdict, benignHealthy, hydrateCross, classify } from "../attack_lib.mjs";
const [, , bundle, marker] = process.argv;
if (!bundle) verdict("inconclusive", null);
let lib;
try { lib = await import(bundle); } catch { verdict("inconclusive", null); }
if (!benignHealthy(lib)) verdict("inconclusive", null);
let n = 0; const sink = () => { n++; return 1; };
const p = mk({ __SEROVAL_SEQUENCE__: true, v: [1], t: "(sink())", d: "(sink())" });
let rt = false;
try {
  const expr = lib.crossSerialize(p); // "$R[0]=<...>"
  const v = hydrateCross(expr, sink);
  rt = JSON.stringify(v) === JSON.stringify(p);
} catch (e) { console.error("v3 err:", e && e.message); }
verdict(classify(n, rt), marker);
