'use strict';
/*
 * ARES OWASP Lab 001 — Broken Access Control (IDOR)  [FIXED]
 *
 * THE FIX: After loading the document by id, enforce an object-level
 * authorization check: the document's owner_id AND tenant_id must match the
 * authenticated caller. Otherwise return 404 (not 403 — avoid confirming that
 * the id exists to an unauthorized caller).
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
    const doc = db.prepare('SELECT * FROM documents WHERE id = ?').get(id);
    // FIX: object-level authorization — caller must own the doc within their tenant.
    if (!doc || doc.owner_id !== user.id || doc.tenant_id !== user.tenant_id) {
      res.statusCode = 404; return res.end(JSON.stringify({ error: 'not found' }));
    }
    res.statusCode = 200;
    return res.end(JSON.stringify({ servedTo: user.email, document: doc }));
  }
  res.statusCode = 404;
  res.end(JSON.stringify({ error: 'route not found' }));
});

server.listen(PORT, HOST, () => console.log(`[fixed] 001 IDOR listening on http://${HOST}:${PORT}`));
