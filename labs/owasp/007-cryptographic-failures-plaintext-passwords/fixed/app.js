'use strict';
/*
 * ARES OWASP Lab 007 — Cryptographic Failures: plaintext passwords  [FIXED]
 *
 * THE FIX:
 *   1. Store a salted, slow password hash (scrypt) as "salt:hash" — never the
 *      clear password. Verify with crypto.timingSafeEqual.
 *   2. Never return the credential column from the API (/api/users exposes only
 *      id + email).
 * (scrypt is in Node's standard library; a dedicated password hash such as
 *  bcrypt/argon2 is equally appropriate in production.)
 */
const http = require('node:http');
const crypto = require('node:crypto');
const { DatabaseSync } = require('node:sqlite');

const PORT = Number(process.env.PORT || 4007);
const HOST = '127.0.0.1';
const DBFILE = process.env.DBFILE || './data.db';

const db = new DatabaseSync(DBFILE);
db.exec('CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, email TEXT UNIQUE, pw_hash TEXT)');

function hashPassword(pw) {
  const salt = crypto.randomBytes(16).toString('hex');
  const hash = crypto.scryptSync(pw, salt, 32).toString('hex');
  return `${salt}:${hash}`;
}
function verifyPassword(pw, stored) {
  const [salt, hash] = String(stored).split(':');
  if (!salt || !hash) return false;
  const check = crypto.scryptSync(pw, salt, 32).toString('hex');
  const a = Buffer.from(hash, 'hex'), b = Buffer.from(check, 'hex');
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}
function readJson(req){ return new Promise(r=>{let b='';req.on('data',c=>b+=c);req.on('end',()=>{try{r(JSON.parse(b||'{}'))}catch{r({})}})}); }

const server = http.createServer(async (req, res) => {
  res.setHeader('Content-Type', 'application/json');
  if (req.method === 'POST' && req.url === '/api/register') {
    const { email='', password='' } = await readJson(req);
    db.prepare('INSERT OR REPLACE INTO users (email, pw_hash) VALUES (?, ?)').run(email, hashPassword(password));
    res.statusCode = 201; return res.end(JSON.stringify({ message: 'registered', email }));
  }
  if (req.method === 'POST' && req.url === '/api/login') {
    const { email='', password='' } = await readJson(req);
    const u = db.prepare('SELECT * FROM users WHERE email=?').get(email);
    const ok = u && verifyPassword(password, u.pw_hash);
    res.statusCode = ok?200:401; return res.end(JSON.stringify(ok?{message:'login ok'}:{error:'invalid credentials'}));
  }
  if (req.method === 'GET' && req.url === '/api/users') {
    // FIX: credential column is never selected / returned.
    const rows = db.prepare('SELECT id, email FROM users').all();
    res.statusCode = 200; return res.end(JSON.stringify(rows));
  }
  res.statusCode = 404; res.end(JSON.stringify({error:'route not found'}));
});

server.listen(PORT, HOST, () => console.log(`[fixed] 007 hashed-pw listening on http://${HOST}:${PORT} db=${DBFILE}`));
