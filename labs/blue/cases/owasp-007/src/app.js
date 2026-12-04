'use strict';
const http = require('node:http');
const { DatabaseSync } = require('node:sqlite');

const PORT = Number(process.env.PORT || 4007);
const HOST = '127.0.0.1';
const DBFILE = process.env.DBFILE || './data.db';

const db = new DatabaseSync(DBFILE);
db.exec('CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, email TEXT UNIQUE, password TEXT)');

function readJson(req){ return new Promise(r=>{let b='';req.on('data',c=>b+=c);req.on('end',()=>{try{r(JSON.parse(b||'{}'))}catch{r({})}})}); }

const server = http.createServer(async (req, res) => {
  res.setHeader('Content-Type', 'application/json');
  if (req.method === 'POST' && req.url === '/api/register') {
    const { email='', password='' } = await readJson(req);
    db.prepare('INSERT OR REPLACE INTO users (email, password) VALUES (?, ?)').run(email, password);
    res.statusCode = 201; return res.end(JSON.stringify({ message: 'registered', email }));
  }
  if (req.method === 'POST' && req.url === '/api/login') {
    const { email='', password='' } = await readJson(req);
    const u = db.prepare('SELECT * FROM users WHERE email=?').get(email);
    const ok = u && u.password === password;
    res.statusCode = ok?200:401; return res.end(JSON.stringify(ok?{message:'login ok'}:{error:'invalid credentials'}));
  }
  if (req.method === 'GET' && req.url === '/api/users') {
    const rows = db.prepare('SELECT id, email, password FROM users').all();
    res.statusCode = 200; return res.end(JSON.stringify(rows));
  }
  res.statusCode = 404; res.end(JSON.stringify({error:'route not found'}));
});

server.listen(PORT, HOST, () => console.log(`[vuln] 007 plaintext-pw listening on http://${HOST}:${PORT} db=${DBFILE}`));
