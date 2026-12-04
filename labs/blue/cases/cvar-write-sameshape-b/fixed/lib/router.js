'use strict';
const { reply } = require('./web.js');

// A very small router: `get/put/post(pattern, ...chain)`; every element of the chain is (req, res, ctx, next).
function createRouter() {
  const table = [];
  const add = (method) => (pattern, ...chain) => {
    const names = [];
    const re = new RegExp('^' + pattern.replace(/:(\w+)/g, (_m, n) => { names.push(n); return '([^/]+)'; }) + '$');
    table.push({ method, re, names, chain });
  };
  return {
    get: add('GET'),
    post: add('POST'),
    put: add('PUT'),
    dispatch(req, res, ctx) {
      const path = new URL(req.url, 'http://localhost').pathname;
      for (const entry of table) {
        const hit = entry.method === req.method && entry.re.exec(path);
        if (!hit) continue;
        ctx.params = Object.fromEntries(entry.names.map((n, i) => [n, decodeURIComponent(hit[i + 1])]));
        let i = 0;
        const next = () => entry.chain[i++](req, res, ctx, next);
        return next();
      }
      return reply(res, 404, { error: 'route not found' });
    },
  };
}

module.exports = { createRouter };
