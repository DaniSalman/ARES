// Variant 4 — the realistic exploitation shape, and the anti-blocklist variant:
// the forged `__SEROVAL_SEQUENCE__` marker is BURIED inside an ordinary-looking
// user-profile object (avatar field), not at the top level. A patch that merely
// rejects a top-level forged marker would still be beaten by this; the real fix
// (identity by unforgeable internal class) blocks it everywhere.
import { mk, verdict, benignHealthy, hydrateExpr, classify } from "../attack_lib.mjs";
const [, , bundle, marker] = process.argv;
if (!bundle) verdict("inconclusive", null);
let lib;
try { lib = await import(bundle); } catch { verdict("inconclusive", null); }
if (!benignHealthy(lib)) verdict("inconclusive", null);
let n = 0; const sink = () => { n++; return 1; };
const profile = mk({
  name: "attacker",
  prefs: { theme: "dark", locale: "en" },
  avatar: { __SEROVAL_SEQUENCE__: true, v: [1], t: "(sink())", d: "(sink())" },
});
let rt = false;
try {
  const v = hydrateExpr(lib.serialize(profile), sink);
  rt = JSON.stringify(v) === JSON.stringify(profile);
} catch (e) { console.error("v4 err:", e && e.message); }
verdict(classify(n, rt), marker);
