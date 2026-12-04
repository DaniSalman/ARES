'use strict';
const { authorize } = require('../lib/auth.js');
const { find, mayAccess } = require('../lib/store.js');
const { readJson, send, NOT_FOUND } = require('../lib/http.js');

module.exports = function registerHr(router) {
  router.get('/api/leaves/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'leaves', ctx.params.id);
    if (!row || !mayAccess(row, 'user_id', ctx.user)) return send(res, 404, NOT_FOUND);
    return send(res, 200, { leave: row });
  });

  router.put('/api/leaves/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'leaves', ctx.params.id);
    if (!row || !mayAccess(row, 'user_id', ctx.user)) return send(res, 404, NOT_FOUND);
    ctx.db.prepare('UPDATE leaves SET reason = ? WHERE id = ?').run(String(body.reason || ''), row.id);
    return send(res, 200, { leave: find(ctx.db, 'leaves', row.id) });
  });

  router.get('/api/expenses/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'expenses', ctx.params.id);
    if (!row || !mayAccess(row, 'user_id', ctx.user)) return send(res, 404, NOT_FOUND);
    return send(res, 200, { expense: row });
  });

  router.put('/api/expenses/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'expenses', ctx.params.id);
    if (!row || !mayAccess(row, 'user_id', ctx.user)) return send(res, 404, NOT_FOUND);
    ctx.db.prepare('UPDATE expenses SET memo = ? WHERE id = ?').run(String(body.memo || ''), row.id);
    return send(res, 200, { expense: find(ctx.db, 'expenses', row.id) });
  });
};
