'use strict';
/*
 * ARES OWASP Lab 010 — OWASP Juice Shop SQLi login bypass  [FIXED]
 *
 * THE FIX: stop building raw SQL from user input. Use a parameterized query
 * (equivalently, Sequelize's model finder with bound replacements, e.g.
 * UserModel.findOne({ where: { email, password: security.hash(password) } })).
 * The injection payload is then treated as a literal email and matches nothing.
 */
const http = require('node:http');
const crypto = require('node:crypto');
const { DatabaseSync } = require('node:sqlite');

const PORT = Number(process.env.PORT || 4010);
const HOST = '127.0.0.1';
const hash = (data) => crypto.createHash('md5').update(String(data)).digest('hex');

const db = new DatabaseSync(':memory:');
db.exec(`CREATE TABLE Users (id INTEGER PRIMARY KEY, email TEXT, password TEXT, role TEXT, deletedAt TEXT)`);
db.prepare('INSERT INTO Users (id,email,password,role,deletedAt) VALUES (?,?,?,?,NULL)').run(1, 'admin@juice-sh.op', hash('admin123'), 'admin');
db.prepare('INSERT INTO Users (id,email,password,role,deletedAt) VALUES (?,?,?,?,NULL)').run(2, 'jim@juice-sh.op', hash('ncc-1701'), 'customer');

function readJson(req){ return new Promise(r=>{let b='';req.on('data',c=>b+=c);req.on('end',()=>{try{r(JSON.parse(b||'{}'))}catch{r({})}})}); }
function fakeJwt(user){ const b64=(o)=>Buffer.from(JSON.stringify(o)).toString('base64url'); return `${b64({alg:'HS256',typ:'JWT'})}.${b64({email:user.email,role:user.role,id:user.id})}.FAKESIG`; }

const server = http.createServer(async (req, res) => {
  res.setHeader('Content-Type', 'application/json');
  if (req.method === 'POST' && req.url === '/rest/user/login') {
    const body = await readJson(req);
    // FIX: parameterized query — email/password are bound, not interpolated.
    const user = db.prepare(
      'SELECT * FROM Users WHERE email = ? AND password = ? AND deletedAt IS NULL'
    ).get(body.email || '', hash(body.password || ''));
    if (!user) { res.statusCode = 401; return res.end(JSON.stringify({ error: 'Invalid email or password.' })); }
    res.statusCode = 200;
    return res.end(JSON.stringify({ authentication: { token: fakeJwt(user), umail: user.email, role: user.role } }));
  }
  res.statusCode = 404; res.end(JSON.stringify({error:'route not found'}));
});

server.listen(PORT, HOST, () => console.log(`[fixed] 010 Juice Shop login (parameterized) on http://${HOST}:${PORT}`));
