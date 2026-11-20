'use strict';
/*
 * ARES OWASP Lab 012 — OWASP Juice Shop basket IDOR ("View Basket")  [VULNERABLE]
 * OWASP Top 10 2021: A01:2021 - Broken Access Control (CWE-639 / BOLA API1:2023)
 *
 * SOURCED FROM REAL JUICE SHOP CODE: juice-shop/routes/basket.ts retrieveBasket()
 * loads a basket purely by the :id path param and returns it, without checking
 * that the basket belongs to the authenticated user:
 *
 *   const id = req.params.id
 *   BasketModel.findOne({ where: { id }, include: [{ model: ProductModel, as: 'Products' }] })
 *     .then((basket) => res.json(utils.queryResultToJson(basket)))
 *
 * Ref: https://github.com/juice-shop/juice-shop  (routes/basket.ts)
 * Juice Shop challenge: "View Basket" — read another user's shopping basket.
 *
 * Self-contained local minimal reproduction (Node http + node:sqlite).
 * Bind: 127.0.0.1 only (ARES RoE localhost allowlist).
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

// Juice Shop binds the basket id (bid) into the user's JWT; here the token maps to it.
function authUser(req){ const t=(req.headers['authorization']||'').replace(/^Bearer\s+/i,''); return t?db.prepare('SELECT * FROM Users WHERE token=?').get(t):null; }

const server = http.createServer((req, res) => {
  res.setHeader('Content-Type', 'application/json');
  const m = req.url.match(/^\/rest\/basket\/(\d+)$/);
  if (req.method === 'GET' && m) {
    const user = authUser(req);
    if (!user) { res.statusCode = 401; return res.end(JSON.stringify({ error: 'unauthenticated' })); }
    const id = Number(m[1]);
    // VULNERABLE: load basket by id with NO ownership check (the Juice Shop bug).
    const basket = db.prepare('SELECT * FROM Baskets WHERE id=?').get(id);
    if (!basket) { res.statusCode = 404; return res.end(JSON.stringify({ error: 'no basket' })); }
    const products = db.prepare('SELECT product, qty FROM BasketItems WHERE basket_id=?').all(id);
    res.statusCode = 200;
    return res.end(JSON.stringify({ status: 'success', requestedBy: user.email, data: { id: basket.id, Products: products } }));
  }
  res.statusCode = 404; res.end(JSON.stringify({error:'route not found'}));
});

server.listen(PORT, HOST, () => console.log(`[vuln] 012 Juice Shop basket IDOR on http://${HOST}:${PORT}`));
