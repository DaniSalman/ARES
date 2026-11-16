'use strict';
/*
 * ARES OWASP Lab 004 — Insecure Design: Broken Approval Workflow  [VULNERABLE]
 * OWASP Top 10 2021: A04:2021 - Insecure Design  (CWE-840 Business Logic Errors)
 *
 * Synthetic SaaS expense-reimbursement workflow. Zero deps: http + node:sqlite.
 * Intended flow:  draft -> submitted -> manager_approved -> finance_approved -> paid
 *
 * THE BUG: the transition endpoint writes whatever target status the client
 * asks for. There is no state-machine check and no per-step role check, so the
 * expense owner can jump an expense straight to "paid", skipping both approvals.
 *
 * Bind: 127.0.0.1 only (ARES RoE localhost allowlist).
 */
const http = require('node:http');
const { DatabaseSync } = require('node:sqlite');

const PORT = Number(process.env.PORT || 4004);
const HOST = '127.0.0.1';

const db = new DatabaseSync(':memory:');
db.exec(`
  CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, token TEXT, role TEXT);
  CREATE TABLE expenses (id INTEGER PRIMARY KEY, owner_id INTEGER, amount INTEGER, status TEXT);
  INSERT INTO users (id, email, token, role) VALUES
    (1, 'alice@acme.test', 'tok_alice', 'employee'),
    (2, 'carol@acme.test', 'tok_carol', 'manager'),
    (3, 'dave@acme.test',  'tok_dave',  'finance');
  INSERT INTO expenses (id, owner_id, amount, status) VALUES (1, 1, 9999, 'draft');
`);

function auth(req){ const t=(req.headers['authorization']||'').replace(/^Bearer\s+/i,''); return t?db.prepare('SELECT * FROM users WHERE token=?').get(t):null; }
function readJson(req){ return new Promise(r=>{let b='';req.on('data',c=>b+=c);req.on('end',()=>{try{r(JSON.parse(b||'{}'))}catch{r({})}})}); }

const server = http.createServer(async (req, res) => {
  res.setHeader('Content-Type', 'application/json');
  const m = req.url.match(/^\/api\/expenses\/(\d+)\/transition$/);
  if (req.method === 'POST' && m) {
    const user = auth(req); if (!user) { res.statusCode=401; return res.end(JSON.stringify({error:'unauthenticated'})); }
    const { to } = await readJson(req);
    const exp = db.prepare('SELECT * FROM expenses WHERE id=?').get(Number(m[1]));
    if (!exp) { res.statusCode=404; return res.end(JSON.stringify({error:'not found'})); }
    // VULNERABLE: trusts the requested target state unconditionally.
    db.prepare('UPDATE expenses SET status=? WHERE id=?').run(to, exp.id);
    const after = db.prepare('SELECT * FROM expenses WHERE id=?').get(exp.id);
    res.statusCode = 200;
    return res.end(JSON.stringify({ message: `status set to ${to}`, by: user.email, role: user.role, expense: after }));
  }
  if (req.method === 'GET' && req.url.match(/^\/api\/expenses\/(\d+)$/)) {
    const exp = db.prepare('SELECT * FROM expenses WHERE id=?').get(Number(req.url.split('/').pop()));
    res.statusCode = exp?200:404; return res.end(JSON.stringify(exp||{error:'not found'}));
  }
  res.statusCode = 404; res.end(JSON.stringify({error:'route not found'}));
});

server.listen(PORT, HOST, () => console.log(`[vuln] 004 approval-bypass listening on http://${HOST}:${PORT}`));
