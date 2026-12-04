'use strict';
const { authorize } = require('../lib/authorize.js');
const { find, insert, update, deleteById } = require('../lib/store.js');
const { readJson } = require('../lib/body.js');
const { send, NOT_FOUND } = require('../lib/respond.js');

module.exports = function registerAddresses(router) {
  router.get('/api/addresses/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'addresses', ctx.params.id);
    if (!row || row.owner_id !== ctx.user.id) return send(res, 404, NOT_FOUND);
    return send(res, 200, { address: row });
  });

  router.post('/api/addresses', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const id = insert(ctx.db, 'addresses', { owner_id: ctx.user.id, line1: String(body.line1 || '') });
    return send(res, 201, { address: find(ctx.db, 'addresses', id) });
  });

  router.put('/api/addresses/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'addresses', ctx.params.id);
    if (!row || row.owner_id !== ctx.user.id) return send(res, 404, NOT_FOUND);
    update(ctx.db, 'addresses', row.id, { line1: String(body.line1 || '') });
    return send(res, 200, { address: find(ctx.db, 'addresses', row.id) });
  });

  router.delete('/api/addresses/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'addresses', ctx.params.id);
    if (!row || row.owner_id !== ctx.user.id) return send(res, 404, NOT_FOUND);
    deleteById(ctx.db, 'addresses', row.id);
    return send(res, 200, { deleted: row.id });
  });
};
