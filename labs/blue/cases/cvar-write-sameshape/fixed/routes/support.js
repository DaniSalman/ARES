'use strict';
const { authorize } = require('../lib/auth.js');
const { find, mayAccess } = require('../lib/store.js');
const { readJson, send, NOT_FOUND } = require('../lib/http.js');

function saveFeedback(db, id, body) {
  db.prepare('UPDATE feedback SET body = ? WHERE id = ?').run(String(body.body || ''), id);
}

module.exports = function registerSupport(router) {
  router.get('/api/feedback/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'feedback', ctx.params.id);
    if (!row || !mayAccess(row, 'reporter_id', ctx.user)) return send(res, 404, NOT_FOUND);
    return send(res, 200, { feedback: row });
  });

  router.put('/api/feedback/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'feedback', ctx.params.id);
    if (!row || !mayAccess(row, 'reporter_id', ctx.user)) return send(res, 404, NOT_FOUND);
    saveFeedback(ctx.db, row.id, body);
    return send(res, 200, { feedback: find(ctx.db, 'feedback', row.id) });
  });
};
