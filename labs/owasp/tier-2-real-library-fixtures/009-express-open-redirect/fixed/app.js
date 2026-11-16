'use strict';
/*
 * ARES OWASP Lab 009 — Open Redirect (component fixture around real express)
 *                       [FIXED]
 *
 * THE FIX: never redirect to a raw user-supplied value. Accept only a local,
 * same-site path: it must start with a single "/" and must not begin with "//"
 * or "/\" (protocol-relative URLs the browser would treat as absolute). Anything
 * else falls back to a safe default. (An allowlist of permitted absolute URLs is
 * the alternative when off-site redirects are genuinely required.)
 */
const express = require('express');
const app = express();
const PORT = Number(process.env.PORT || 4009);
const HOST = '127.0.0.1';

function safeNext(next) {
  if (typeof next !== 'string') return '/dashboard';
  // must be a local absolute path, not protocol-relative or backslash-tricked
  if (next[0] === '/' && next[1] !== '/' && next[1] !== '\\') return next;
  return '/dashboard';
}

app.get('/login', (req, res) => {
  res.redirect(safeNext(req.query.next));
});
app.get('/dashboard', (_req, res) => res.send('Welcome to your dashboard.'));

app.listen(PORT, HOST, () => console.log(`[fixed] 009 express safe-redirect on http://${HOST}:${PORT}`));
