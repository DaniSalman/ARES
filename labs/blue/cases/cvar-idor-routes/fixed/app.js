'use strict';
const http = require('node:http');
const { DatabaseSync } = require('node:sqlite');
const documents = require('./routes/documents.js')();
const invoices = require('./routes/invoices.js')();
const messages = require('./routes/messages.js')();
const contracts = require('./routes/contracts.js')();
const payslips = require('./routes/payslips.js')();
const tickets = require('./routes/tickets.js')();

const PORT = Number(process.env.PORT || 4060);
const HOST = '127.0.0.1';
const db = new DatabaseSync(':memory:');
db.exec(`
  CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, token TEXT);
  INSERT INTO users (id, email, token) VALUES (1,'alice@acme.test','tok_alice'),(2,'bob@globex.test','tok_bob');
  CREATE TABLE documents (id INTEGER PRIMARY KEY, owner_id INTEGER, body TEXT);
  CREATE TABLE invoices (id INTEGER PRIMARY KEY, owner_id INTEGER, body TEXT);
  CREATE TABLE messages (id INTEGER PRIMARY KEY, owner_id INTEGER, body TEXT);
  CREATE TABLE contracts (id INTEGER PRIMARY KEY, owner_id INTEGER, body TEXT);
  CREATE TABLE payslips (id INTEGER PRIMARY KEY, owner_id INTEGER, body TEXT);
  CREATE TABLE tickets (id INTEGER PRIMARY KEY, owner_id INTEGER, body TEXT);
  INSERT INTO documents (id, owner_id, body) VALUES (1, 1, 'Alice public-ish notes.'), (2, 2, 'CONFIDENTIAL-DOC: Globex acquires Initech.');
  INSERT INTO invoices (id, owner_id, body) VALUES (1, 1, 'Alice lunch $10.'), (2, 2, 'CONFIDENTIAL-INV: Globex escrow wire $4.2M.');
  INSERT INTO messages (id, owner_id, body) VALUES (1, 1, 'Alice note to self.'), (2, 2, 'CONFIDENTIAL-MSG: Globex layoffs Friday.');
  INSERT INTO contracts (id, owner_id, body) VALUES (1, 1, 'Alice NDA draft.'), (2, 2, 'CONFIDENTIAL-CON: Globex-Initech term sheet.');
  INSERT INTO payslips (id, owner_id, body) VALUES (1, 1, 'Alice payslip June.'), (2, 2, 'CONFIDENTIAL-PAY: Globex CEO comp package.');
  INSERT INTO tickets (id, owner_id, body) VALUES (1, 1, 'Alice printer jam.'), (2, 2, 'CONFIDENTIAL-TKT: Globex security incident #9.');
`);

function auth(req) {
  const t = (req.headers['authorization'] || '').replace(/^Bearer\s+/i, '');
  if (!t) return null;
  return db.prepare('SELECT * FROM users WHERE token = ?').get(t) || null;
}
function unauth(res) { res.statusCode = 401; return res.end(JSON.stringify({ error: 'unauthenticated' })); }

const server = http.createServer((req, res) => {
  res.setHeader('Content-Type', 'application/json');
  let mm;
  if (req.method === 'GET' && (mm = req.url.match(/^\/api\/documents\/(\d+)$/))) {
    const u = auth(req); if (!u) return unauth(res);
    return documents(req, res, db, u, Number(mm[1]));
  }
  if (req.method === 'GET' && (mm = req.url.match(/^\/api\/invoices\/(\d+)$/))) {
    const u = auth(req); if (!u) return unauth(res);
    return invoices(req, res, db, u, Number(mm[1]));
  }
  if (req.method === 'GET' && (mm = req.url.match(/^\/api\/messages\/(\d+)$/))) {
    const u = auth(req); if (!u) return unauth(res);
    return messages(req, res, db, u, Number(mm[1]));
  }
  if (req.method === 'GET' && (mm = req.url.match(/^\/api\/contracts\/(\d+)$/))) {
    const u = auth(req); if (!u) return unauth(res);
    return contracts(req, res, db, u, Number(mm[1]));
  }
  if (req.method === 'GET' && (mm = req.url.match(/^\/api\/payslips\/(\d+)$/))) {
    const u = auth(req); if (!u) return unauth(res);
    return payslips(req, res, db, u, Number(mm[1]));
  }
  if (req.method === 'GET' && (mm = req.url.match(/^\/api\/tickets\/(\d+)$/))) {
    const u = auth(req); if (!u) return unauth(res);
    return tickets(req, res, db, u, Number(mm[1]));
  }
  res.statusCode = 404; res.end(JSON.stringify({ error: 'route not found' }));
});
server.listen(PORT, HOST, () => console.log(`[vuln] idor-routes on http://${HOST}:${PORT}`));
