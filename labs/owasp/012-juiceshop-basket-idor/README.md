# Lab 012 — OWASP Juice Shop: Basket IDOR ("View Basket")

**OWASP Top 10 2021:** A01:2021 – Broken Access Control · **CWE-639** (IDOR) /
**OWASP API Top 10 API1:2023** (BOLA) · **Source:** **real OWASP Juice Shop
code** — `routes/basket.ts` `retrieveBasket()`. Reproduced here as a
self-contained local minimal app (Node `http` + `node:sqlite`).

## The vulnerability
`retrieveBasket()` loads the basket purely from the `:id` path parameter and
returns it, never checking that the basket belongs to the caller:
```js
const id = req.params.id
BasketModel.findOne({ where: { id }, include: [{ model: ProductModel, as: 'Products' }] })
  .then((basket) => res.json(utils.queryResultToJson(basket)))
```
Any authenticated user can read any other user's basket by changing the id —
Juice Shop's "View Basket" challenge.

Upstream reference: <https://github.com/juice-shop/juice-shop> (`routes/basket.ts`).

## How to run
```bash
bash poc.sh            # or: PORT=4112 bash poc.sh
```
Node.js (≥ 22) + `curl`. No network, no npm. Binds `127.0.0.1` only.

## Expected observable side effect
Jim (token `tok_jim`, own basket id `2`) requests `/rest/basket/1` and receives
the **admin's** basket, including the `OWASP Juice Shop Coupon (secret admin
promo)` and `Melon Bike (54% off voucher)`. Against `fixed/` the same request
returns `401 ... basket does not belong to you.`

## The fix
As applied upstream: compare the requested `:id` to the basket id bound to the
authenticated user (`user.bid` from the JWT) and reject on mismatch:
```js
if (user.bid !== id) return res.status(401).send(...);
```
Object-level authorization must be enforced on every object fetched by a
client-supplied id.
