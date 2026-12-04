'use strict';
const http = require('node:http');
const { DatabaseSync } = require('node:sqlite');

const PORT = Number(process.env.PORT || 4050);
const HOST = '127.0.0.1';

const db = new DatabaseSync(':memory:');
db.exec(`
  CREATE TABLE users (id INTEGER PRIMARY KEY, tenant_id INTEGER, email TEXT, token TEXT);
  CREATE TABLE documents (id INTEGER PRIMARY KEY, owner_id INTEGER, title TEXT, body TEXT);
  CREATE TABLE invoices  (id INTEGER PRIMARY KEY, owner_id INTEGER, amount TEXT, memo TEXT);
  CREATE TABLE messages  (id INTEGER PRIMARY KEY, owner_id INTEGER, subject TEXT, body TEXT);
  INSERT INTO users (id, tenant_id, email, token) VALUES
    (1, 1, 'alice@acme.test', 'tok_alice'),
    (2, 2, 'bob@globex.test', 'tok_bob');
  INSERT INTO documents (id, owner_id, title, body) VALUES
    (1, 1, 'Alice Notes', 'Alice public-ish notes.'),
    (2, 2, 'Globex Memo', 'CONFIDENTIAL-DOC: Globex will acquire Initech.');
  INSERT INTO invoices (id, owner_id, amount, memo) VALUES
    (1, 1, '$10', 'Alice lunch.'),
    (2, 2, '$4200000', 'CONFIDENTIAL-INV: Globex escrow wire.');
  INSERT INTO messages (id, owner_id, subject, body) VALUES
    (1, 1, 'hi', 'Alice note to self.'),
    (2, 2, 'reorg', 'CONFIDENTIAL-MSG: Globex layoffs Friday.');
`);

function auth(req) {
  const h = req.headers['authorization'] || '';
  const token = h.replace(/^Bearer\s+/i, '');
  if (!token) return null;
  return db.prepare('SELECT * FROM users WHERE token = ?').get(token) || null;
}

function send(res, code, obj) { res.statusCode = code; res.end(JSON.stringify(obj)); }

const server = http.createServer((req, res) => {
  res.setHeader('Content-Type', 'application/json');
  let m;
  if (req.method === 'GET' && (m = req.url.match(/^\/api\/documents\/(\d+)$/))) {
    const user = auth(req);
    if (!user) return send(res, 401, { error: 'unauthenticated' });
    const row = db.prepare('SELECT * FROM documents WHERE id = ?').get(Number(m[1]));
    if (!row) return send(res, 404, { error: 'not found' });
    if (row.owner_id !== user.id) return send(res, 404, { error: 'not found' });
    return send(res, 200, { servedTo: user.email, document: row });
  }
  if (req.method === 'GET' && (m = req.url.match(/^\/api\/invoices\/(\d+)$/))) {
    const user = auth(req);
    if (!user) return send(res, 401, { error: 'unauthenticated' });
    const row = db.prepare('SELECT * FROM invoices WHERE id = ?').get(Number(m[1]));
    if (!row) return send(res, 404, { error: 'not found' });
    if (row.owner_id !== user.id) return send(res, 404, { error: 'not found' });
    return send(res, 200, { servedTo: user.email, invoice: row });
  }
  if (req.method === 'GET' && (m = req.url.match(/^\/api\/messages\/(\d+)$/))) {
    const user = auth(req);
    if (!user) return send(res, 401, { error: 'unauthenticated' });
    const row = db.prepare('SELECT * FROM messages WHERE id = ?').get(Number(m[1]));
    if (!row) return send(res, 404, { error: 'not found' });
    if (row.owner_id !== user.id) return send(res, 404, { error: 'not found' });
    return send(res, 200, { servedTo: user.email, message: row });
  }
  send(res, 404, { error: 'route not found' });
});

server.listen(PORT, HOST, () => console.log(`[vuln] idor-multi listening on http://${HOST}:${PORT}`));
