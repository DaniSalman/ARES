'use strict';
const { send } = require('./http.js');

// A very small router: `get/put/post(pattern, ...chain)`, every element of the chain is (req, res, ctx, next).
function createRouter() {
  const routes = [];
  const add = (method) => (pattern, ...chain) => {
    const names = [];
    const re = new RegExp('^' + pattern.replace(/:(\w+)/g, (_m, n) => { names.push(n); return '([^/]+)'; }) + '$');
    routes.push({ method, re, names, chain });
  };
  return {
    get: add('GET'),
    post: add('POST'),
    put: add('PUT'),
    dispatch(req, res, ctx) {
      const path = new URL(req.url, 'http://localhost').pathname;
      for (const r of routes) {
        const m = r.method === req.method && r.re.exec(path);
        if (!m) continue;
        ctx.params = Object.fromEntries(r.names.map((n, i) => [n, decodeURIComponent(m[i + 1])]));
        let i = 0;
        const next = () => r.chain[i++](req, res, ctx, next);
        return next();
      }
      return send(res, 404, { error: 'route not found' });
    },
  };
}

module.exports = { createRouter };
