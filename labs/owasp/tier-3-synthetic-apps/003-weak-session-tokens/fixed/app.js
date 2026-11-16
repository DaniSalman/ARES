'use strict';
/*
 * ARES OWASP Lab 003 — Identification & Authentication Failures  [FIXED]
 *
 * THE FIX: issue a cryptographically-random, high-entropy opaque token
 * (crypto.randomBytes(32)) and store the token -> user_id mapping server-side in
 * a `sessions` table. /api/me validates by looking the token up, never by
 * decoding structure out of it. Forged or guessed tokens are not in the table,
 * so they are rejected.
 */
const http = require('node:http');
const crypto = require('node:crypto');
const { DatabaseSync } = require('node:sqlite');

const PORT = Number(process.env.PORT || 4003);
const HOST = '127.0.0.1';

const db = new DatabaseSync(':memory:');
db.exec(`
  CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, password TEXT, role TEXT);
  CREATE TABLE sessions (token TEXT PRIMARY KEY, user_id INTEGER, created_at INTEGER);
  INSERT INTO users (id, email, password, role) VALUES
    (1, 'admin@acme.test', 'S3cret-Admin-Pw!', 'admin'),
    (2, 'mallory@acme.test', 'mallory-pw',      'member');
`);

function readJson(req) {
  return new Promise((resolve) => { let b=''; req.on('data',c=>b+=c); req.on('end',()=>{try{resolve(JSON.parse(b||'{}'))}catch{resolve({})}}); });
}

const server = http.createServer(async (req, res) => {
  res.setHeader('Content-Type', 'application/json');
  if (req.method === 'POST' && req.url === '/api/login') {
    const { email='', password='' } = await readJson(req);
    const u = db.prepare('SELECT * FROM users WHERE email=? AND password=?').get(email, password);
    if (!u) { res.statusCode = 401; return res.end(JSON.stringify({ error: 'invalid credentials' })); }
    // FIX: 256-bit random token, persisted server-side.
    const token = crypto.randomBytes(32).toString('hex');
    db.prepare('INSERT INTO sessions (token, user_id, created_at) VALUES (?,?,?)').run(token, u.id, Date.now());
    res.statusCode = 200;
    return res.end(JSON.stringify({ message: 'login ok', token }));
  }
  if (req.method === 'GET' && req.url === '/api/me') {
    const token = (req.headers['authorization']||'').replace(/^Bearer\s+/i,'');
    // FIX: opaque token resolved by a server-side lookup only.
    const s = db.prepare('SELECT user_id FROM sessions WHERE token=?').get(token);
    if (!s) { res.statusCode = 401; return res.end(JSON.stringify({ error: 'no session' })); }
    const u = db.prepare('SELECT id, email, role FROM users WHERE id=?').get(s.user_id);
    res.statusCode = 200;
    return res.end(JSON.stringify({ user: u }));
  }
  res.statusCode = 404;
  res.end(JSON.stringify({ error: 'route not found' }));
});

server.listen(PORT, HOST, () => console.log(`[fixed] 003 weak-session listening on http://${HOST}:${PORT}`));
