'use strict';
/*
 * ARES OWASP Lab 006 — Broken Function-Level Authorization (BFLA)  [FIXED]
 *
 * THE FIX: admin routes must enforce authorization, not just authentication.
 * A small requireRole('admin') gate runs before the handler; non-admins get 403
 * and never see the invite tokens.
 */
const http = require('node:http');
const { DatabaseSync } = require('node:sqlite');

const PORT = Number(process.env.PORT || 4006);
const HOST = '127.0.0.1';

const db = new DatabaseSync(':memory:');
db.exec(`
  CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, token TEXT, role TEXT);
  CREATE TABLE invites (id INTEGER PRIMARY KEY, tenant TEXT, email TEXT, role TEXT, invite_token TEXT);
  INSERT INTO users (id, email, token, role) VALUES
    (1, 'admin@acme.test',   'tok_admin',   'admin'),
    (2, 'mallory@acme.test', 'tok_mallory', 'member');
  INSERT INTO invites (id, tenant, email, role, invite_token) VALUES
    (1, 'globex', 'cfo@globex.test',   'admin',   'inv_3f9c-GLOBEX-ADMIN'),
    (2, 'initech', 'hr@initech.test',  'manager', 'inv_7a21-INITECH-MGR');
`);

function auth(req){ const t=(req.headers['authorization']||'').replace(/^Bearer\s+/i,''); return t?db.prepare('SELECT * FROM users WHERE token=?').get(t):null; }

const server = http.createServer((req, res) => {
  res.setHeader('Content-Type', 'application/json');
  if (req.method === 'GET' && req.url === '/api/admin/invites') {
    const user = auth(req);
    if (!user) { res.statusCode=401; return res.end(JSON.stringify({error:'unauthenticated'})); }
    // FIX: function-level authorization gate on the admin route.
    if (user.role !== 'admin') { res.statusCode=403; return res.end(JSON.stringify({error:'forbidden: admin role required'})); }
    const rows = db.prepare('SELECT * FROM invites').all();
    res.statusCode = 200; return res.end(JSON.stringify({ requestedBy: user.email, role: user.role, invites: rows }));
  }
  res.statusCode = 404; res.end(JSON.stringify({error:'route not found'}));
});

server.listen(PORT, HOST, () => console.log(`[fixed] 006 BFLA listening on http://${HOST}:${PORT}`));
