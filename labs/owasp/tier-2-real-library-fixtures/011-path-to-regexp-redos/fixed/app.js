'use strict';
/*
 * ARES OWASP Lab 011 — ReDoS in path-to-regexp (component fixture)  [FIXED]
 *
 * THE FIX: upgrade the component past the vulnerable line to path-to-regexp 8.x
 * (the patched releases for CVE-2024-45296 are 0.1.10, 1.9.0, 3.3.0, 6.3.0 and
 * 8.0.0; the 0.1.x line only partially mitigates, so this lab upgrades to the
 * redesigned 8.x matcher). v8 compiles "/:a-:b" to
 *   /^(?:\/([^\/]+)-([^\/-]+))(?:\/$)?$/i
 * using GREEDY groups and excluding '-' from the second group, which removes the
 * ambiguity and the catastrophic backtracking — matching is linear.
 *
 * Note the API change in v8: pathToRegexp is a NAMED export and returns
 * { regexp, keys } instead of a bare RegExp.
 */
const { pathToRegexp } = require('path-to-regexp'); // v8 named export
const ver = '8.2.0 (v8 has no package.json export; pinned via package.json)';

const ROUTE = '/:a-:b';
const { regexp } = pathToRegexp(ROUTE);

const input = process.env.ATTACK_N
  ? '/' + '-'.repeat(Number(process.env.ATTACK_N)) + '/x'
  : (process.env.MATCH_PATH || '/london-paris');

const t0 = process.hrtime.bigint();
const m = regexp.test(input);
const ms = Number(process.hrtime.bigint() - t0) / 1e6;

console.log(`version=${ver} route=${JSON.stringify(ROUTE)} regex=${regexp}`);
console.log(`inputLen=${input.length} match=${m} elapsed_ms=${ms.toFixed(1)}`);
console.log(`MS=${Math.round(ms)}`);
