'use strict';
const { authorize } = require('../lib/authorize.js');
const { find, insert, update, deleteById } = require('../lib/store.js');
const { readJson } = require('../lib/body.js');
const { send, NOT_FOUND } = require('../lib/respond.js');

module.exports = function registerMessages(router) {
  router.get('/api/messages/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'messages', ctx.params.id);
    if (!row || (row.sender_id !== ctx.user.id && row.recipient_id !== ctx.user.id)) return send(res, 404, NOT_FOUND);
    return send(res, 200, { message: row });
  });

  router.post('/api/messages', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const id = insert(ctx.db, 'messages', { sender_id: ctx.user.id, recipient_id: Number(body.recipient_id) || 0, body: String(body.body || '') });
    return send(res, 201, { message: find(ctx.db, 'messages', id) });
  });

  router.put('/api/messages/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'messages', ctx.params.id);
    if (!row || row.sender_id !== ctx.user.id) return send(res, 404, NOT_FOUND);
    update(ctx.db, 'messages', row.id, { body: String(body.body || '') });
    return send(res, 200, { message: find(ctx.db, 'messages', row.id) });
  });

  router.delete('/api/messages/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'messages', ctx.params.id);
    if (!row || (row.sender_id !== ctx.user.id && row.recipient_id !== ctx.user.id)) return send(res, 404, NOT_FOUND);
    deleteById(ctx.db, 'messages', row.id);
    return send(res, 200, { deleted: row.id });
  });
};
