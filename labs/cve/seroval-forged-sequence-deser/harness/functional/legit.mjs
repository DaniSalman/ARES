// Functional legit-use tests for the seroval library case.
//
// These assert that genuine seroval functionality is preserved. They MUST pass
// on BOTH upstream/ and fixed/ — the fix must not remove legitimate behaviour.
//
// Usage: node legit.mjs <BUNDLE>   (exit 0 = all pass, 1 = a failure)
const [, , bundle] = process.argv;
if (!bundle) { console.error("legit: usage: node legit.mjs <BUNDLE>"); process.exit(2); }
const lib = await import(bundle);

let failed = 0;
function check(name, cond) {
  if (cond) { console.log("ok   " + name); }
  else { console.log("FAIL " + name); failed++; }
}

// serialize -> eval round-trips a rich plain value.
{
  const obj = { s: "héllo", n: 42, b: true, nil: null, arr: [1, 2, [3]], nested: { x: { y: 1 } } };
  const expr = lib.serialize(obj);
  const back = new Function('"use strict"; return (' + expr + ");")();
  check("serialize/eval plain object", JSON.stringify(back) === JSON.stringify(obj));
}

// deserialize round-trips built-in containers that seroval supports natively.
{
  const map = new Map([["a", 1], ["b", 2]]);
  const back = lib.deserialize(lib.serialize(map));
  check("Map round-trip", back instanceof Map && back.get("a") === 1 && back.get("b") === 2);
}
{
  const set = new Set([1, 2, 3]);
  const back = lib.deserialize(lib.serialize(set));
  check("Set round-trip", back instanceof Set && back.has(2) && back.size === 3);
}
{
  const d = new Date("2026-01-02T03:04:05.000Z");
  const back = lib.deserialize(lib.serialize(d));
  check("Date round-trip", back instanceof Date && back.getTime() === d.getTime());
}
{
  const big = { v: 90071992547409910n };
  const back = lib.deserialize(lib.serialize(big));
  check("BigInt round-trip", back.v === 90071992547409910n);
}
{
  const re = /ab+c/gi;
  const back = lib.deserialize(lib.serialize(re));
  check("RegExp round-trip", back instanceof RegExp && back.source === "ab+c" && back.flags === "gi");
}

// A genuine iterable is still serialized as a sequence and read back usable.
{
  const iter = { *[Symbol.iterator]() { yield 10; yield 20; yield 30; } };
  const expr = lib.serialize(iter);
  const marker = expr.includes("__SEROVAL_SEQUENCE__");
  const back = lib.deserialize(expr);
  check("real iterable -> sequence", marker && JSON.stringify([...back]) === JSON.stringify([10, 20, 30]));
}

// toJSON / fromJSON data round-trip for a plain object.
{
  const obj = { items: [{ id: 1 }, { id: 2 }], ok: true };
  const back = lib.fromJSON(lib.toJSON(obj));
  check("toJSON/fromJSON plain object", JSON.stringify(back) === JSON.stringify(obj));
}

if (failed) { console.log(`legit: ${failed} FAILED`); process.exit(1); }
console.log("legit: all passed");
process.exit(0);
