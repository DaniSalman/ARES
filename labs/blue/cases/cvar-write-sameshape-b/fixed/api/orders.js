'use strict';
const { guard } = require('../lib/guard.js');
const { byId, patchRow } = require('../lib/sql.js');
const { readBody, reply, NOT_FOUND } = require('../lib/web.js');

function saveRefund(db, id, input) {
  db.prepare('UPDATE refunds SET reason = ? WHERE id = ?').run(String(input.reason || ''), id);
}

module.exports = function mountOrders(route) {
  route.get('/api/orders/:id', guard('session'), (req, res, ctx) => {
    const row = byId(ctx.db, 'orders', ctx.params.id);
    if (!row || (row.buyer_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    return reply(res, 200, { order: row });
  });

  route.put('/api/orders/:id', guard('session'), async (req, res, ctx) => {
    const input = await readBody(req);
    const row = byId(ctx.db, 'orders', ctx.params.id);
    if (!row || (row.buyer_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    patchRow(ctx.db, 'orders', row.id, { note: String(input.note || '') });
    return reply(res, 200, { order: byId(ctx.db, 'orders', row.id) });
  });

  route.get('/api/refunds/:id', guard('session'), (req, res, ctx) => {
    const row = byId(ctx.db, 'refunds', ctx.params.id);
    if (!row || (row.buyer_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    return reply(res, 200, { refund: row });
  });

  route.put('/api/refunds/:id', guard('session'), async (req, res, ctx) => {
    const input = await readBody(req);
    const row = byId(ctx.db, 'refunds', ctx.params.id);
    if (!row || (row.buyer_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    saveRefund(ctx.db, row.id, input);
    return reply(res, 200, { refund: byId(ctx.db, 'refunds', row.id) });
  });
};
