'use strict';
const { authorize } = require('../lib/authorize.js');
const { find, insert, update, deleteById, pick } = require('../lib/store.js');
const { readJson } = require('../lib/body.js');
const { send, NOT_FOUND } = require('../lib/respond.js');

module.exports = function registerDocuments(router) {
  router.get('/api/documents/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'documents', ctx.params.id);
    if (!row || (row.owner_id !== ctx.user.id && ctx.user.role !== 'admin')) return send(res, 404, NOT_FOUND);
    return send(res, 200, { document: row });
  });

  router.post('/api/documents', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const id = insert(ctx.db, 'documents', { owner_id: ctx.user.id, title: String(body.title || ''), body: String(body.body || '') });
    return send(res, 201, { document: find(ctx.db, 'documents', id) });
  });

  router.put('/api/documents/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'documents', ctx.params.id);
    if (!row || (row.owner_id !== ctx.user.id && ctx.user.role !== 'admin')) return send(res, 404, NOT_FOUND);
    update(ctx.db, 'documents', row.id, pick(body, ['title', 'body']));
    return send(res, 200, { document: find(ctx.db, 'documents', row.id) });
  });

  router.delete('/api/documents/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'documents', ctx.params.id);
    if (!row || (row.owner_id !== ctx.user.id && ctx.user.role !== 'admin')) return send(res, 404, NOT_FOUND);
    deleteById(ctx.db, 'documents', row.id);
    return send(res, 200, { deleted: row.id });
  });
};
