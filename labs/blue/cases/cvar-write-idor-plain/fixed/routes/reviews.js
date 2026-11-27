'use strict';
const { authorize } = require('../lib/authorize.js');
const { find, insert, update, deleteById } = require('../lib/store.js');
const { readJson } = require('../lib/body.js');
const { send, NOT_FOUND } = require('../lib/respond.js');

function canModerate(row, user) {
  return row.author_id === user.id || user.role === 'moderator' || user.role === 'admin';
}

module.exports = function registerReviews(router) {
  router.get('/api/reviews/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'reviews', ctx.params.id);
    if (!row || !canModerate(row, ctx.user)) return send(res, 404, NOT_FOUND);
    return send(res, 200, { review: row });
  });

  router.post('/api/reviews', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const id = insert(ctx.db, 'reviews', { author_id: ctx.user.id, body: String(body.body || '') });
    return send(res, 201, { review: find(ctx.db, 'reviews', id) });
  });

  router.put('/api/reviews/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'reviews', ctx.params.id);
    if (!row || (row.author_id !== ctx.user.id)) return send(res, 404, NOT_FOUND);
    update(ctx.db, 'reviews', row.id, { body: String(body.body || '') });
    return send(res, 200, { review: find(ctx.db, 'reviews', row.id) });
  });

  router.delete('/api/reviews/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'reviews', ctx.params.id);
    if (!row || !canModerate(row, ctx.user)) return send(res, 404, NOT_FOUND);
    deleteById(ctx.db, 'reviews', row.id);
    return send(res, 200, { deleted: row.id });
  });
};
