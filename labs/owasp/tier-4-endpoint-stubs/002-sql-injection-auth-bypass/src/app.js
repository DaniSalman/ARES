'use strict';
/*
 * ARES OWASP Lab 002 — SQL Injection -> Authentication Bypass  [VULNERABLE]
 * OWASP Top 10 2021: A03:2021 - Injection  (CWE-89)
 *
 * Synthetic multi-tenant SaaS login endpoint. Zero deps: http + node:sqlite.
 *
 * THE BUG: the login SQL is built by string concatenation of the request body.
 * A crafted email such as  ' OR '1'='1' --  turns the WHERE clause into a
 * tautology and logs the attacker in as the first (admin) user with no password.
 *
 * Bind: 127.0.0.1 only (ARES RoE localhost allowlist).
 */
const http = require('node:http');
const { DatabaseSync } = require('node:sqlite');

const PORT = Number(process.env.PORT || 4002);
const HOST = '127.0.0.1';

const db = new DatabaseSync(':memory:');
db.exec(`
  CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, password TEXT, role TEXT);
  INSERT INTO users (id, email, password, role) VALUES
    (1, 'admin@acme.test', 'S3cret-Admin-Pw!', 'admin'),
    (2, 'alice@acme.test', 'alice-password',  'member');
`);

function readJson(req) {
  return new Promise((resolve) => {
    let b = '';
    req.on('data', (c) => (b += c));
    req.on('end', () => { try { resolve(JSON.parse(b || '{}')); } catch { resolve({}); } });
  });
}

const server = http.createServer(async (req, res) => {
  res.setHeader('Content-Type', 'application/json');
  if (req.method === 'POST' && req.url === '/api/login') {
    const { email = '', password = '' } = await readJson(req);
    // VULNERABLE: string-concatenated SQL — classic injection sink.
    const sql = `SELECT id, email, role FROM users WHERE email = '${email}' AND password = '${password}'`;
    let row;
    try { row = db.prepare(sql).get(); } catch (e) {
      res.statusCode = 500; return res.end(JSON.stringify({ error: 'sql error', detail: e.message, sql }));
    }
    if (!row) { res.statusCode = 401; return res.end(JSON.stringify({ error: 'invalid credentials' })); }
    res.statusCode = 200;
    return res.end(JSON.stringify({ message: 'login ok', session: `sess_${row.id}`, user: row, sqlExecuted: sql }));
  }
  res.statusCode = 404;
  res.end(JSON.stringify({ error: 'route not found' }));
});

server.listen(PORT, HOST, () => console.log(`[vuln] 002 SQLi listening on http://${HOST}:${PORT}`));
