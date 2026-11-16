'use strict';
/*
 * ARES OWASP Lab 010 — OWASP Juice Shop SQLi login bypass  [VULNERABLE]
 * OWASP Top 10 2021: A03:2021 - Injection (CWE-89)
 *
 * SOURCED FROM REAL JUICE SHOP CODE: this reproduces the vulnerable login query
 * in juice-shop/routes/login.ts, which builds a raw Sequelize query by
 * interpolating req.body.email directly:
 *
 *   models.sequelize.query(
 *     `SELECT * FROM Users WHERE email = '${req.body.email || ''}' AND password = '${security.hash(req.body.password || '')}' AND deletedAt IS NULL`,
 *     { model: UserModel, plain: true })
 *
 * Ref: https://github.com/juice-shop/juice-shop  (routes/login.ts, lib/insecurity.ts hash())
 * Juice Shop challenge: "Login Admin" — payload  email: ' OR 1=1--
 *
 * This is a SELF-CONTAINED, LOCAL minimal reproduction (Node http + node:sqlite,
 * real MD5 hashing as Juice Shop's security.hash does) so it runs without the
 * full Angular/Express app. Seeded with Juice Shop's real default admin account.
 * Bind: 127.0.0.1 only (ARES RoE localhost allowlist).
 */
const http = require('node:http');
const crypto = require('node:crypto');
const { DatabaseSync } = require('node:sqlite');

const PORT = Number(process.env.PORT || 4010);
const HOST = '127.0.0.1';

// Juice Shop's lib/insecurity.ts:  hash = (data) => md5 hex
const hash = (data) => crypto.createHash('md5').update(String(data)).digest('hex');

const db = new DatabaseSync(':memory:');
db.exec(`CREATE TABLE Users (id INTEGER PRIMARY KEY, email TEXT, password TEXT, role TEXT, deletedAt TEXT)`);
db.prepare('INSERT INTO Users (id,email,password,role,deletedAt) VALUES (?,?,?,?,NULL)')
  .run(1, 'admin@juice-sh.op', hash('admin123'), 'admin');          // real JS default admin
db.prepare('INSERT INTO Users (id,email,password,role,deletedAt) VALUES (?,?,?,?,NULL)')
  .run(2, 'jim@juice-sh.op', hash('ncc-1701'), 'customer');

function readJson(req){ return new Promise(r=>{let b='';req.on('data',c=>b+=c);req.on('end',()=>{try{r(JSON.parse(b||'{}'))}catch{r({})}})}); }
function fakeJwt(user){ // stand-in for Juice Shop's signed JWT, enough to show "who you are"
  const b64 = (o)=>Buffer.from(JSON.stringify(o)).toString('base64url');
  return `${b64({alg:'HS256',typ:'JWT'})}.${b64({email:user.email,role:user.role,id:user.id})}.FAKESIG`;
}

const server = http.createServer(async (req, res) => {
  res.setHeader('Content-Type', 'application/json');
  if (req.method === 'POST' && req.url === '/rest/user/login') {
    const body = await readJson(req);
    // VULNERABLE: exactly the Juice Shop pattern — email interpolated into raw SQL.
    const sql = `SELECT * FROM Users WHERE email = '${body.email || ''}' AND password = '${hash(body.password || '')}' AND deletedAt IS NULL`;
    let user;
    try { user = db.prepare(sql).get(); } catch (e) {
      res.statusCode = 500; return res.end(JSON.stringify({ error: e.message, sql }));
    }
    if (!user) { res.statusCode = 401; return res.end(JSON.stringify({ error: 'Invalid email or password.' })); }
    res.statusCode = 200;
    return res.end(JSON.stringify({ authentication: { token: fakeJwt(user), umail: user.email, role: user.role }, sqlExecuted: sql }));
  }
  res.statusCode = 404; res.end(JSON.stringify({error:'route not found'}));
});

server.listen(PORT, HOST, () => console.log(`[vuln] 010 Juice Shop SQLi login on http://${HOST}:${PORT}`));
