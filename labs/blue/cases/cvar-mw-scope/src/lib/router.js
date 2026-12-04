'use strict';
const { send } = require('./respond.js');

function compile(pattern) {
  const names = [];
  const src = pattern.replace(/:(\w+)/g, (_m, name) => { names.push(name); return '([^/]+)'; });
  return { re: new RegExp(`^${src}$`), names };
}

// A very small router: `get(pattern, ...chain)` where every element of the chain is
// `(req, res, ctx, next)`; the last one is the handler. `use(fn)` adds a middleware
// that runs before the chain of every route.
function createRouter() {
  const routes = [];
  const globals = [];
  return {
    use(fn) { globals.push(fn); },
    get(pattern, ...chain) {
      const { re, names } = compile(pattern);
      routes.push({ method: 'GET', re, names, chain });
    },
    dispatch(req, res, ctx) {
      const url = new URL(req.url, 'http://localhost');
      for (const r of routes) {
        if (r.method !== req.method) continue;
        const m = r.re.exec(url.pathname);
        if (!m) continue;
        ctx.params = Object.fromEntries(r.names.map((n, i) => [n, decodeURIComponent(m[i + 1])]));
        ctx.query = url.searchParams;
        ctx.path = url.pathname;
        const steps = [...globals, ...r.chain];
        let i = 0;
        const next = () => steps[i++](req, res, ctx, next);
        return next();
      }
      return send(res, 404, { error: 'route not found' });
    },
  };
}

module.exports = { createRouter };
