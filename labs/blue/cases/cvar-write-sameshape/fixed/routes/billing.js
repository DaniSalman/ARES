'use strict';
const { authorize } = require('../lib/auth.js');
const { find, mayAccess, update } = require('../lib/store.js');
const { readJson, send, NOT_FOUND } = require('../lib/http.js');

function saveCredit(db, id, body) {
  db.prepare('UPDATE credits SET body = ? WHERE id = ?').run(String(body.body || ''), id);
}

module.exports = function registerBilling(router) {
  router.get('/api/invoices/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'invoices', ctx.params.id);
    if (!row || !mayAccess(row, 'owner_id', ctx.user)) return send(res, 404, NOT_FOUND);
    return send(res, 200, { invoice: row });
  });

  router.put('/api/invoices/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'invoices', ctx.params.id);
    if (!row || !mayAccess(row, 'owner_id', ctx.user)) return send(res, 404, NOT_FOUND);
    update(ctx.db, 'invoices', row.id, { body: String(body.body || '') });
    return send(res, 200, { invoice: find(ctx.db, 'invoices', row.id) });
  });

  router.get('/api/credits/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'credits', ctx.params.id);
    if (!row || !mayAccess(row, 'owner_id', ctx.user)) return send(res, 404, NOT_FOUND);
    return send(res, 200, { credit: row });
  });

  router.put('/api/credits/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'credits', ctx.params.id);
    if (!row || !mayAccess(row, 'owner_id', ctx.user)) return send(res, 404, NOT_FOUND);
    saveCredit(ctx.db, row.id, body);
    return send(res, 200, { credit: find(ctx.db, 'credits', row.id) });
  });
};
