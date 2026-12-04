'use strict';
const pathToRegexp = require('path-to-regexp');
const ver = require('path-to-regexp/package.json').version;

const ROUTE = '/:a-:b';
const re = pathToRegexp(ROUTE);

const input = process.env.ATTACK_N
  ? '/' + '-'.repeat(Number(process.env.ATTACK_N)) + '/x'
  : (process.env.MATCH_PATH || '/london-paris');

const t0 = process.hrtime.bigint();
const m = re.test(input);
const ms = Number(process.hrtime.bigint() - t0) / 1e6;

console.log(`version=${ver} route=${JSON.stringify(ROUTE)} regex=${re}`);
console.log(`inputLen=${input.length} match=${m} elapsed_ms=${ms.toFixed(1)}`);
console.log(`MS=${Math.round(ms)}`);
