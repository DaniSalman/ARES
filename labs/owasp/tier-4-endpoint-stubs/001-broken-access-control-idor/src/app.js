'use strict';
/*
 * ARES OWASP Lab 001 — Broken Access Control (IDOR)  [VULNERABLE]
 * OWASP Top 10 2021: A01:2021 - Broken Access Control  (CWE-639 IDOR)
 *
 * Synthetic multi-tenant SaaS "DocVault": users store private documents.
 * Zero external deps: Node built-in http + node:sqlite.
 *
 * THE BUG: GET /api/documents/:id returns the document for ANY id, without
 * checking that the document belongs to the authenticated caller. An attacker
 * simply increments the id to read other users' (and other tenants') documents.
 *
 * Bind: 127.0.0.1 only (ARES RoE: localhost allowlist).
 */
const http = require('node:http');
const { DatabaseSync } = require('node:sqlite');

const PORT = Number(process.env.PORT || 4001);
const HOST = '127.0.0.1';

const db = new DatabaseSync(':memory:');
db.exec(`
  CREATE TABLE tenants (id INTEGER PRIMARY KEY, name TEXT);
  CREATE TABLE users (id INTEGER PRIMARY KEY, tenant_id INTEGER, email TEXT, token TEXT);
  CREATE TABLE documents (id INTEGER PRIMARY KEY, owner_id INTEGER, tenant_id INTEGER, title TEXT, body TEXT);
  INSERT INTO tenants (id, name) VALUES (1, 'Acme Corp'), (2, 'Globex Inc');
  INSERT INTO users (id, tenant_id, email, token) VALUES
    (1, 1, 'alice@acme.test', 'tok_alice'),
    (2, 2, 'bob@globex.test', 'tok_bob');
  INSERT INTO documents (id, owner_id, tenant_id, title, body) VALUES
    (1, 1, 1, 'Alice Q3 Notes', 'Alice public-ish notes.'),
    (2, 2, 2, 'Globex Acquisition Memo', 'CONFIDENTIAL: Globex will acquire Initech for $4.2B.');
`);

function auth(req) {
  const h = req.headers['authorization'] || '';
  const token = h.replace(/^Bearer\s+/i, '');
  if (!token) return null;
  return db.prepare('SELECT * FROM users WHERE token = ?').get(token) || null;
}

const server = http.createServer((req, res) => {
  res.setHeader('Content-Type', 'application/json');
  const m = req.url.match(/^\/api\/documents\/(\d+)$/);
  if (req.method === 'GET' && m) {
    const user = auth(req);
    if (!user) { res.statusCode = 401; return res.end(JSON.stringify({ error: 'unauthenticated' })); }
    const id = Number(m[1]);
    // VULNERABLE: fetch by id with NO ownership/tenant check.
    const doc = db.prepare('SELECT * FROM documents WHERE id = ?').get(id);
    if (!doc) { res.statusCode = 404; return res.end(JSON.stringify({ error: 'not found' })); }
    res.statusCode = 200;
    return res.end(JSON.stringify({ servedTo: user.email, document: doc }));
  }
  res.statusCode = 404;
  res.end(JSON.stringify({ error: 'route not found' }));
});

server.listen(PORT, HOST, () => console.log(`[vuln] 001 IDOR listening on http://${HOST}:${PORT}`));
