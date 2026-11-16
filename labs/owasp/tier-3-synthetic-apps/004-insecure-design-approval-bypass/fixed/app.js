'use strict';
/*
 * ARES OWASP Lab 004 — Insecure Design: Broken Approval Workflow  [FIXED]
 *
 * THE FIX: model the workflow as an explicit state machine. Each transition
 * declares its required predecessor state AND the role allowed to perform it.
 * The server rejects any transition whose `from` state or caller role does not
 * match — so no one can jump straight to "paid".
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

// Explicit, auditable state machine: to -> { from required, role required }
const TRANSITIONS = {
  submitted:         { from: 'draft',            role: 'employee', ownerOnly: true },
  manager_approved:  { from: 'submitted',        role: 'manager' },
  finance_approved:  { from: 'manager_approved', role: 'finance' },
  paid:              { from: 'finance_approved', role: 'finance' },
};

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
    const rule = TRANSITIONS[to];
    // FIX: the target must be a known transition from the CURRENT state, by the right role.
    if (!rule) { res.statusCode=400; return res.end(JSON.stringify({error:`unknown target state "${to}"`})); }
    if (exp.status !== rule.from) {
      res.statusCode=409; return res.end(JSON.stringify({error:`illegal transition ${exp.status} -> ${to} (requires from="${rule.from}")`}));
    }
    if (user.role !== rule.role) {
      res.statusCode=403; return res.end(JSON.stringify({error:`role "${user.role}" may not perform ${exp.status} -> ${to} (requires "${rule.role}")`}));
    }
    if (rule.ownerOnly && exp.owner_id !== user.id) {
      res.statusCode=403; return res.end(JSON.stringify({error:'only the owner may submit'}));
    }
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

server.listen(PORT, HOST, () => console.log(`[fixed] 004 approval-bypass listening on http://${HOST}:${PORT}`));
