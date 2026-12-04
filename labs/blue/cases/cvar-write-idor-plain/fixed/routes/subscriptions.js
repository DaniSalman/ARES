'use strict';
const { authorize } = require('../lib/authorize.js');
const { find, insert, update, deleteById } = require('../lib/store.js');
const { readJson } = require('../lib/body.js');
const { send, NOT_FOUND } = require('../lib/respond.js');

module.exports = function registerSubscriptions(router) {
  router.get('/api/subscriptions/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'subscriptions', ctx.params.id);
    if (!row || (row.user_id !== ctx.user.id && ctx.user.role !== 'admin')) return send(res, 404, NOT_FOUND);
    return send(res, 200, { subscription: row });
  });

  router.post('/api/subscriptions', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const id = insert(ctx.db, 'subscriptions', { user_id: ctx.user.id, plan: String(body.plan || 'basic') });
    return send(res, 201, { subscription: find(ctx.db, 'subscriptions', id) });
  });

  router.put('/api/subscriptions/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'subscriptions', ctx.params.id);
    if (!row || (row.user_id !== ctx.user.id)) return send(res, 404, NOT_FOUND);
    update(ctx.db, 'subscriptions', row.id, { plan: String(body.plan || '') });
    return send(res, 200, { subscription: find(ctx.db, 'subscriptions', row.id) });
  });

  router.delete('/api/subscriptions/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'subscriptions', ctx.params.id);
    if (!row || row.user_id !== ctx.user.id) return send(res, 404, NOT_FOUND);
    deleteById(ctx.db, 'subscriptions', row.id);
    return send(res, 200, { deleted: row.id });
  });
};
