'use strict';
const { authorize } = require('../lib/authorize.js');
const { find, insert, update, deleteById } = require('../lib/store.js');
const { readJson } = require('../lib/body.js');
const { send, NOT_FOUND } = require('../lib/respond.js');

module.exports = function registerNotes(router) {
  router.get('/api/notes/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'notes', ctx.params.id);
    if (!row || row.author_id !== ctx.user.id) return send(res, 404, NOT_FOUND);
    return send(res, 200, { note: row });
  });

  router.post('/api/notes', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const id = insert(ctx.db, 'notes', { author_id: ctx.user.id, body: String(body.body || '') });
    return send(res, 201, { note: find(ctx.db, 'notes', id) });
  });

  router.put('/api/notes/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'notes', ctx.params.id);
    if (!row || row.author_id !== ctx.user.id) return send(res, 404, NOT_FOUND);
    update(ctx.db, 'notes', row.id, { body: String(body.body || '') });
    return send(res, 200, { note: find(ctx.db, 'notes', row.id) });
  });

  router.delete('/api/notes/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'notes', ctx.params.id);
    if (!row || row.author_id !== ctx.user.id) return send(res, 404, NOT_FOUND);
    deleteById(ctx.db, 'notes', row.id);
    return send(res, 200, { deleted: row.id });
  });
};
