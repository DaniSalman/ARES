'use strict';
const { authorize } = require('../lib/authorize.js');
const { find, insert, update, deleteById } = require('../lib/store.js');
const { readJson } = require('../lib/body.js');
const { send, NOT_FOUND } = require('../lib/respond.js');

module.exports = function registerContacts(router) {
  router.get('/api/contacts/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'contacts', ctx.params.id);
    if (!row || (row.owner_id !== ctx.user.id && row.org_id !== ctx.user.org_id)) return send(res, 404, NOT_FOUND);
    return send(res, 200, { contact: row });
  });

  router.post('/api/contacts', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const id = insert(ctx.db, 'contacts', { owner_id: ctx.user.id, org_id: ctx.user.org_id, body: String(body.body || '') });
    return send(res, 201, { contact: find(ctx.db, 'contacts', id) });
  });

  router.put('/api/contacts/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'contacts', ctx.params.id);
    if (!row || (row.owner_id !== ctx.user.id && row.org_id !== ctx.user.org_id)) return send(res, 404, NOT_FOUND);
    update(ctx.db, 'contacts', row.id, { body: String(body.body || '') });
    return send(res, 200, { contact: find(ctx.db, 'contacts', row.id) });
  });

  router.delete('/api/contacts/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'contacts', ctx.params.id);
    if (!row || (row.owner_id !== ctx.user.id && ctx.user.role !== 'admin')) return send(res, 404, NOT_FOUND);
    deleteById(ctx.db, 'contacts', row.id);
    return send(res, 200, { deleted: row.id });
  });
};
