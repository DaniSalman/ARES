'use strict';
const { guard } = require('../lib/guard.js');
const { byId } = require('../lib/sql.js');
const { readBody, reply, NOT_FOUND } = require('../lib/web.js');

function saveProduct(db, id, input) {
  db.prepare('UPDATE products SET title = ?, description = ? WHERE id = ?').run(String(input.title || ''), String(input.description || ''), id);
}

module.exports = function mountCatalog(route) {
  route.get('/api/products/:id', guard('session'), (req, res, ctx) => {
    const row = byId(ctx.db, 'products', ctx.params.id);
    if (!row || (row.vendor_id !== ctx.user.vendor_id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    return reply(res, 200, { product: row });
  });

  route.put('/api/products/:id', guard('session'), async (req, res, ctx) => {
    const input = await readBody(req);
    const row = byId(ctx.db, 'products', ctx.params.id);
    if (!row || (row.vendor_id !== ctx.user.vendor_id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    saveProduct(ctx.db, row.id, input);
    return reply(res, 200, { product: byId(ctx.db, 'products', row.id) });
  });

  route.get('/api/collections/:id', guard('session'), (req, res, ctx) => {
    const row = byId(ctx.db, 'collections', ctx.params.id);
    if (!row || (row.vendor_id !== ctx.user.vendor_id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    return reply(res, 200, { collection: row });
  });

  route.put('/api/collections/:id', guard('session'), async (req, res, ctx) => {
    const input = await readBody(req);
    const row = byId(ctx.db, 'collections', ctx.params.id);
    if (!row || (row.vendor_id !== ctx.user.vendor_id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    ctx.db.prepare('UPDATE collections SET name = ? WHERE id = ?').run(String(input.name || ''), row.id);
    return reply(res, 200, { collection: byId(ctx.db, 'collections', row.id) });
  });
};
