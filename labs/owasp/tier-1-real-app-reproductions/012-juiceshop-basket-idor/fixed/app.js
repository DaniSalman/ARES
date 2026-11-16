'use strict';
/*
 * ARES OWASP Lab 012 — OWASP Juice Shop basket IDOR ("View Basket")  [FIXED]
 *
 * THE FIX (as applied upstream in juice-shop/routes/basket.ts): compare the
 * requested basket :id against the basket id bound to the authenticated user
 * (user.bid from the JWT). If they differ, reject with 401 instead of returning
 * another user's basket:
 *
 *   const user = security.authenticatedUsers.from(req)
 *   if (user && id && user.bid != id) { res.status(401).send('...') }
 *   else { ...findOne... }
 */
const http = require('node:http');
const { DatabaseSync } = require('node:sqlite');

const PORT = Number(process.env.PORT || 4012);
const HOST = '127.0.0.1';

const db = new DatabaseSync(':memory:');
db.exec(`
  CREATE TABLE Users   (id INTEGER PRIMARY KEY, email TEXT, token TEXT, bid INTEGER);
  CREATE TABLE Baskets (id INTEGER PRIMARY KEY, user_id INTEGER);
  CREATE TABLE BasketItems (basket_id INTEGER, product TEXT, qty INTEGER);
  INSERT INTO Users (id,email,token,bid) VALUES
    (1,'admin@juice-sh.op','tok_admin',1),
    (2,'jim@juice-sh.op','tok_jim',2);
  INSERT INTO Baskets (id,user_id) VALUES (1,1),(2,2);
  INSERT INTO BasketItems (basket_id,product,qty) VALUES
    (1,'OWASP Juice Shop Coupon (secret admin promo)',1),
    (1,'Melon Bike (54% off voucher)',1),
    (2,'Apple Juice (1000ml)',2);
`);

function authUser(req){ const t=(req.headers['authorization']||'').replace(/^Bearer\s+/i,''); return t?db.prepare('SELECT * FROM Users WHERE token=?').get(t):null; }

const server = http.createServer((req, res) => {
  res.setHeader('Content-Type', 'application/json');
  const m = req.url.match(/^\/rest\/basket\/(\d+)$/);
  if (req.method === 'GET' && m) {
    const user = authUser(req);
    if (!user) { res.statusCode = 401; return res.end(JSON.stringify({ error: 'unauthenticated' })); }
    const id = Number(m[1]);
    // FIX: the basket id in the path must match the one bound to this user.
    if (user.bid !== id) {
      res.statusCode = 401; return res.end(JSON.stringify({ error: 'Malicious activity detected: basket does not belong to you.' }));
    }
    const basket = db.prepare('SELECT * FROM Baskets WHERE id=?').get(id);
    if (!basket) { res.statusCode = 404; return res.end(JSON.stringify({ error: 'no basket' })); }
    const products = db.prepare('SELECT product, qty FROM BasketItems WHERE basket_id=?').all(id);
    res.statusCode = 200;
    return res.end(JSON.stringify({ status: 'success', requestedBy: user.email, data: { id: basket.id, Products: products } }));
  }
  res.statusCode = 404; res.end(JSON.stringify({error:'route not found'}));
});

server.listen(PORT, HOST, () => console.log(`[fixed] 012 Juice Shop basket (ownership-checked) on http://${HOST}:${PORT}`));
