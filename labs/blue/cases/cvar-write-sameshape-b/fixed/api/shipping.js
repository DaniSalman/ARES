'use strict';
const { guard } = require('../lib/guard.js');
const { byId } = require('../lib/sql.js');
const { readBody, reply, NOT_FOUND } = require('../lib/web.js');

module.exports = function mountShipping(route) {
  route.get('/api/shipments/:id', guard('session'), (req, res, ctx) => {
    const row = byId(ctx.db, 'shipments', ctx.params.id);
    if (!row || (row.sender_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    return reply(res, 200, { shipment: row });
  });

  route.put('/api/shipments/:id', guard('session'), async (req, res, ctx) => {
    const input = await readBody(req);
    const row = byId(ctx.db, 'shipments', ctx.params.id);
    if (!row || (row.sender_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    ctx.db.prepare('UPDATE shipments SET carrier_note = ? WHERE id = ?').run(String(input.carrier_note || ''), row.id);
    return reply(res, 200, { shipment: byId(ctx.db, 'shipments', row.id) });
  });
};
