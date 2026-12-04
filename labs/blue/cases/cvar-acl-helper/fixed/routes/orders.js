'use strict';
const { authorize } = require('../lib/authorize.js');
const { loadRecord } = require('../lib/records.js');
const { send } = require('../lib/respond.js');

module.exports = function registerOrders(router) {
  router.get('/api/orders/:id', authorize('session'), (req, res, ctx) => {
    const row = loadRecord(ctx, 'orders', ctx.params.id);
    if (!row) return send(res, 404, { error: 'not found' });
    if (row.owner_id !== ctx.user.id && ctx.user.role !== 'admin') return send(res, 404, { error: 'not found' });
    return send(res, 200, { order: row });
  });
};
