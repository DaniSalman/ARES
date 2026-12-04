'use strict';
const { authorize } = require('../lib/authorize.js');
const { find, insert, deleteById } = require('../lib/store.js');
const { readJson } = require('../lib/body.js');
const { send, NOT_FOUND } = require('../lib/respond.js');

function canModerate(row, user) {
  return row.author_id === user.id || user.role === 'moderator' || user.role === 'admin';
}

module.exports = function registerComments(router) {
  router.get('/api/comments/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'comments', ctx.params.id);
    if (!row || !canModerate(row, ctx.user)) return send(res, 404, NOT_FOUND);
    return send(res, 200, { comment: row });
  });

  router.post('/api/comments', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const id = insert(ctx.db, 'comments', { author_id: ctx.user.id, body: String(body.body || '') });
    return send(res, 201, { comment: find(ctx.db, 'comments', id) });
  });

  router.delete('/api/comments/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'comments', ctx.params.id);
    if (!row || !canModerate(row, ctx.user)) return send(res, 404, NOT_FOUND);
    deleteById(ctx.db, 'comments', row.id);
    return send(res, 200, { deleted: row.id });
  });
};
