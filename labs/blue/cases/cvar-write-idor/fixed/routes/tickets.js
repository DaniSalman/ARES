'use strict';
const { authorize } = require('../lib/authorize.js');
const { find, insert, update, deleteById, pick } = require('../lib/store.js');
const { readJson } = require('../lib/body.js');
const { send, NOT_FOUND } = require('../lib/respond.js');

const DEFAULT_ASSIGNEE = 4; // the support agent on duty

function isParty(row, user) {
  return row.owner_id === user.id || row.assignee_id === user.id || user.role === 'admin';
}

module.exports = function registerTickets(router) {
  router.get('/api/tickets/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'tickets', ctx.params.id);
    if (!row || !isParty(row, ctx.user)) return send(res, 404, NOT_FOUND);
    return send(res, 200, { ticket: row });
  });

  router.post('/api/tickets', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const id = insert(ctx.db, 'tickets', { owner_id: ctx.user.id, assignee_id: DEFAULT_ASSIGNEE, status: 'open', body: String(body.body || '') });
    return send(res, 201, { ticket: find(ctx.db, 'tickets', id) });
  });

  router.patch('/api/tickets/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'tickets', ctx.params.id);
    if (!row || !isParty(row, ctx.user)) return send(res, 404, NOT_FOUND);
    update(ctx.db, 'tickets', row.id, pick(body, ['status', 'body']));
    return send(res, 200, { ticket: find(ctx.db, 'tickets', row.id) });
  });

  router.delete('/api/tickets/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'tickets', ctx.params.id);
    if (!row || ctx.user.role !== 'admin') return send(res, 404, NOT_FOUND);
    deleteById(ctx.db, 'tickets', row.id);
    return send(res, 200, { deleted: row.id });
  });
};
