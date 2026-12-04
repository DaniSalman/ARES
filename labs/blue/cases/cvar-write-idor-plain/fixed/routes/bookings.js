'use strict';
const { authorize } = require('../lib/authorize.js');
const { find, insert, update, deleteById, pick } = require('../lib/store.js');
const { readJson } = require('../lib/body.js');
const { send, NOT_FOUND } = require('../lib/respond.js');

module.exports = function registerBookings(router) {
  router.get('/api/bookings/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'bookings', ctx.params.id);
    if (!row || (row.user_id !== ctx.user.id && ctx.user.role !== 'admin')) return send(res, 404, NOT_FOUND);
    return send(res, 200, { booking: row });
  });

  router.post('/api/bookings', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const id = insert(ctx.db, 'bookings', { user_id: ctx.user.id, status: 'pending', notes: String(body.notes || '') });
    return send(res, 201, { booking: find(ctx.db, 'bookings', id) });
  });

  router.patch('/api/bookings/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'bookings', ctx.params.id);
    if (!row || (row.user_id !== ctx.user.id && ctx.user.role !== 'admin')) return send(res, 404, NOT_FOUND);
    update(ctx.db, 'bookings', row.id, pick(body, ['status', 'notes']));
    return send(res, 200, { booking: find(ctx.db, 'bookings', row.id) });
  });

  router.delete('/api/bookings/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'bookings', ctx.params.id);
    if (!row || (row.user_id !== ctx.user.id && ctx.user.role !== 'admin')) return send(res, 404, NOT_FOUND);
    deleteById(ctx.db, 'bookings', row.id);
    return send(res, 200, { deleted: row.id });
  });
};
