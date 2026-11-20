'use strict';
/*
 * ARES OWASP Lab 005 — Mass Assignment -> Privilege Escalation  [VULNERABLE]
 * OWASP Top 10 2021: A08:2021 - Software & Data Integrity Failures
 *                    (also A01 Broken Access Control) · CWE-915 / CWE-639
 *
 * Synthetic SaaS profile update. Zero deps: http + node:sqlite.
 *
 * THE BUG: PATCH /api/profile blindly writes every key from the JSON body onto
 * the user's row. The `role` column is just another column, so a member can send
 * {"role":"admin"} and promote themselves, then reach admin-only endpoints.
 *
 * Bind: 127.0.0.1 only (ARES RoE localhost allowlist).
 */
const http = require('node:http');
const { DatabaseSync } = require('node:sqlite');

const PORT = Number(process.env.PORT || 4005);
const HOST = '127.0.0.1';

const db = new DatabaseSync(':memory:');
db.exec(`
  CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, token TEXT, role TEXT, display_name TEXT);
  INSERT INTO users (id, email, token, role, display_name) VALUES
    (1, 'mallory@acme.test', 'tok_mallory', 'member', 'Mallory');
`);
const COLUMNS = ['email', 'role', 'display_name']; // writable columns on the table

function auth(req){ const t=(req.headers['authorization']||'').replace(/^Bearer\s+/i,''); return t?db.prepare('SELECT * FROM users WHERE token=?').get(t):null; }
function readJson(req){ return new Promise(r=>{let b='';req.on('data',c=>b+=c);req.on('end',()=>{try{r(JSON.parse(b||'{}'))}catch{r({})}})}); }

const server = http.createServer(async (req, res) => {
  res.setHeader('Content-Type', 'application/json');
  if (req.method === 'PATCH' && req.url === '/api/profile') {
    const user = auth(req); if (!user) { res.statusCode=401; return res.end(JSON.stringify({error:'unauthenticated'})); }
    const body = await readJson(req);
    // VULNERABLE: mass assignment — every body key that maps to a column is written.
    for (const key of Object.keys(body)) {
      if (COLUMNS.includes(key)) db.prepare(`UPDATE users SET ${key}=? WHERE id=?`).run(body[key], user.id);
    }
    const after = db.prepare('SELECT id, email, role, display_name FROM users WHERE id=?').get(user.id);
    res.statusCode = 200; return res.end(JSON.stringify({ message: 'profile updated', user: after }));
  }
  if (req.method === 'GET' && req.url === '/api/admin/stats') {
    const user = auth(req); if (!user) { res.statusCode=401; return res.end(JSON.stringify({error:'unauthenticated'})); }
    if (user.role !== 'admin') { res.statusCode=403; return res.end(JSON.stringify({error:'admins only'})); }
    res.statusCode = 200; return res.end(JSON.stringify({ secret: 'ADMIN DASHBOARD: 1,284 tenants, $9.3M MRR' }));
  }
  res.statusCode = 404; res.end(JSON.stringify({error:'route not found'}));
});

server.listen(PORT, HOST, () => console.log(`[vuln] 005 mass-assignment listening on http://${HOST}:${PORT}`));
