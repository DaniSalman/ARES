'use strict';
/*
 * ARES OWASP Lab 005 — Mass Assignment -> Privilege Escalation  [FIXED]
 *
 * THE FIX: never bind request bodies straight onto the record. Use an explicit
 * allowlist of fields a user is permitted to change (here: display_name only).
 * Security-sensitive columns like `role` are not user-writable through this
 * endpoint, so {"role":"admin"} is simply ignored.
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
const USER_EDITABLE = ['display_name']; // FIX: explicit allowlist (NOT role/email)

function auth(req){ const t=(req.headers['authorization']||'').replace(/^Bearer\s+/i,''); return t?db.prepare('SELECT * FROM users WHERE token=?').get(t):null; }
function readJson(req){ return new Promise(r=>{let b='';req.on('data',c=>b+=c);req.on('end',()=>{try{r(JSON.parse(b||'{}'))}catch{r({})}})}); }

const server = http.createServer(async (req, res) => {
  res.setHeader('Content-Type', 'application/json');
  if (req.method === 'PATCH' && req.url === '/api/profile') {
    const user = auth(req); if (!user) { res.statusCode=401; return res.end(JSON.stringify({error:'unauthenticated'})); }
    const body = await readJson(req);
    const ignored = [];
    for (const key of Object.keys(body)) {
      if (USER_EDITABLE.includes(key)) db.prepare(`UPDATE users SET ${key}=? WHERE id=?`).run(body[key], user.id);
      else ignored.push(key); // FIX: anything outside the allowlist is dropped.
    }
    const after = db.prepare('SELECT id, email, role, display_name FROM users WHERE id=?').get(user.id);
    res.statusCode = 200; return res.end(JSON.stringify({ message: 'profile updated', ignoredFields: ignored, user: after }));
  }
  if (req.method === 'GET' && req.url === '/api/admin/stats') {
    const user = auth(req); if (!user) { res.statusCode=401; return res.end(JSON.stringify({error:'unauthenticated'})); }
    if (user.role !== 'admin') { res.statusCode=403; return res.end(JSON.stringify({error:'admins only'})); }
    res.statusCode = 200; return res.end(JSON.stringify({ secret: 'ADMIN DASHBOARD: 1,284 tenants, $9.3M MRR' }));
  }
  res.statusCode = 404; res.end(JSON.stringify({error:'route not found'}));
});

server.listen(PORT, HOST, () => console.log(`[fixed] 005 mass-assignment listening on http://${HOST}:${PORT}`));
