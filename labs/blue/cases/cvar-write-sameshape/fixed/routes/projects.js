'use strict';
const { authorize } = require('../lib/auth.js');
const { find, mayAccess, update } = require('../lib/store.js');
const { readJson, send, NOT_FOUND } = require('../lib/http.js');

function saveMilestone(db, id, body) {
  db.prepare('UPDATE milestones SET title = ? WHERE id = ?').run(String(body.title || ''), id);
}

module.exports = function registerProjects(router) {
  router.get('/api/tasks/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'tasks', ctx.params.id);
    if (!row || !mayAccess(row, 'created_by', ctx.user)) return send(res, 404, NOT_FOUND);
    return send(res, 200, { task: row });
  });

  router.put('/api/tasks/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'tasks', ctx.params.id);
    if (!row || !mayAccess(row, 'created_by', ctx.user)) return send(res, 404, NOT_FOUND);
    update(ctx.db, 'tasks', row.id, { title: String(body.title || '') });
    return send(res, 200, { task: find(ctx.db, 'tasks', row.id) });
  });

  router.get('/api/milestones/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'milestones', ctx.params.id);
    if (!row || !mayAccess(row, 'created_by', ctx.user)) return send(res, 404, NOT_FOUND);
    return send(res, 200, { milestone: row });
  });

  router.put('/api/milestones/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'milestones', ctx.params.id);
    if (!row || !mayAccess(row, 'created_by', ctx.user)) return send(res, 404, NOT_FOUND);
    saveMilestone(ctx.db, row.id, body);
    return send(res, 200, { milestone: find(ctx.db, 'milestones', row.id) });
  });
};
