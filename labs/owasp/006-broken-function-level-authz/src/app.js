'use strict';
/*
 * ARES OWASP Lab 006 — Broken Function-Level Authorization (BFLA)  [VULNERABLE]
 * OWASP Top 10 2021: A01:2021 - Broken Access Control (CWE-285 / API5:2023 BFLA)
 *
 * Synthetic SaaS admin console. Zero deps: http + node:sqlite.
 *
 * THE BUG: the admin route GET /api/admin/invites authenticates the caller but
 * never checks that they are an admin. Any logged-in member can list every
 * pending invitation across all tenants — including the secret invite tokens,
 * which can then be used to join other tenants / escalate.
 *
 * Bind: 127.0.0.1 only (ARES RoE localhost allowlist).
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
    // VULNERABLE: authentication only — NO authorization (role) check on an admin route.
    const rows = db.prepare('SELECT * FROM invites').all();
    res.statusCode = 200; return res.end(JSON.stringify({ requestedBy: user.email, role: user.role, invites: rows }));
  }
  res.statusCode = 404; res.end(JSON.stringify({error:'route not found'}));
});

server.listen(PORT, HOST, () => console.log(`[vuln] 006 BFLA listening on http://${HOST}:${PORT}`));
