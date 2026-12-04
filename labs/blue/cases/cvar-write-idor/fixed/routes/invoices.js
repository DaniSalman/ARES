'use strict';
const { authorize } = require('../lib/authorize.js');
const { find, insert, update, deleteById } = require('../lib/store.js');
const { readJson } = require('../lib/body.js');
const { send, NOT_FOUND } = require('../lib/respond.js');

module.exports = function registerInvoices(router) {
  router.get('/api/invoices/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'invoices', ctx.params.id);
    if (!row || (row.owner_id !== ctx.user.id && ctx.user.role !== 'admin')) return send(res, 404, NOT_FOUND);
    return send(res, 200, { invoice: row });
  });

  router.post('/api/invoices', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const id = insert(ctx.db, 'invoices', { owner_id: ctx.user.id, body: String(body.body || '') });
    return send(res, 201, { invoice: find(ctx.db, 'invoices', id) });
  });

  router.put('/api/invoices/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'invoices', ctx.params.id);
    if (!row || (row.owner_id !== ctx.user.id && ctx.user.role !== 'admin')) return send(res, 404, NOT_FOUND);
    update(ctx.db, 'invoices', row.id, { body: String(body.body || '') });
    return send(res, 200, { invoice: find(ctx.db, 'invoices', row.id) });
  });

  router.delete('/api/invoices/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'invoices', ctx.params.id);
    if (!row || (row.owner_id !== ctx.user.id && ctx.user.role !== 'admin')) return send(res, 404, NOT_FOUND);
    deleteById(ctx.db, 'invoices', row.id);
    return send(res, 200, { deleted: row.id });
  });
};
