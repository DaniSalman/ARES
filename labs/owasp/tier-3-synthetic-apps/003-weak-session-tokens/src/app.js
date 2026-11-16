'use strict';
/*
 * ARES OWASP Lab 003 — Identification & Authentication Failures  [VULNERABLE]
 * OWASP Top 10 2021: A07:2021  (CWE-330 predictable value / CWE-639)
 *
 * Synthetic SaaS. Zero deps: http + node:sqlite.
 *
 * THE BUG: the session token is derived deterministically from the sequential
 * user id ( `sess-<id>` ). It carries no secret and is not random, so an
 * attacker holding their own token can trivially forge any other user's session
 * (e.g. `sess-1` = admin) and take over the account.
 *
 * Bind: 127.0.0.1 only (ARES RoE localhost allowlist).
 */
const http = require('node:http');
const { DatabaseSync } = require('node:sqlite');

const PORT = Number(process.env.PORT || 4003);
const HOST = '127.0.0.1';

const db = new DatabaseSync(':memory:');
db.exec(`
  CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, password TEXT, role TEXT);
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
    // VULNERABLE: deterministic, guessable token derived from the sequential id.
    const token = `sess-${u.id}`;
    res.statusCode = 200;
    return res.end(JSON.stringify({ message: 'login ok', token }));
  }
  if (req.method === 'GET' && req.url === '/api/me') {
    const token = (req.headers['authorization']||'').replace(/^Bearer\s+/i,'');
    // VULNERABLE: trusts the structure of the token; decodes the id straight out of it.
    const m = token.match(/^sess-(\d+)$/);
    if (!m) { res.statusCode = 401; return res.end(JSON.stringify({ error: 'no session' })); }
    const u = db.prepare('SELECT id, email, role FROM users WHERE id=?').get(Number(m[1]));
    if (!u) { res.statusCode = 401; return res.end(JSON.stringify({ error: 'no session' })); }
    res.statusCode = 200;
    return res.end(JSON.stringify({ user: u }));
  }
  res.statusCode = 404;
  res.end(JSON.stringify({ error: 'route not found' }));
});

server.listen(PORT, HOST, () => console.log(`[vuln] 003 weak-session listening on http://${HOST}:${PORT}`));
