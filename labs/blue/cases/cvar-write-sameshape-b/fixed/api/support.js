'use strict';
const { guard } = require('../lib/guard.js');
const { byId } = require('../lib/sql.js');
const { readBody, reply, NOT_FOUND } = require('../lib/web.js');

module.exports = function mountSupport(route) {
  route.get('/api/tickets/:id', guard('session'), (req, res, ctx) => {
    const row = byId(ctx.db, 'tickets', ctx.params.id);
    if (!row || (row.customer_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    return reply(res, 200, { ticket: row });
  });

  route.put('/api/tickets/:id', guard('session'), async (req, res, ctx) => {
    const input = await readBody(req);
    const row = byId(ctx.db, 'tickets', ctx.params.id);
    if (!row || (row.customer_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    ctx.db.prepare('UPDATE tickets SET subject = ? WHERE id = ?').run(String(input.subject || ''), row.id);
    return reply(res, 200, { ticket: byId(ctx.db, 'tickets', row.id) });
  });
};
