'use strict';
const { authorize } = require('../lib/authorize.js');
const { find, insert, update, deleteById } = require('../lib/store.js');
const { readJson } = require('../lib/body.js');
const { send, NOT_FOUND } = require('../lib/respond.js');

module.exports = function registerTasks(router) {
  router.get('/api/tasks/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'tasks', ctx.params.id);
    if (!row || row.created_by !== ctx.user.id) return send(res, 404, NOT_FOUND);
    return send(res, 200, { task: row });
  });

  router.post('/api/tasks', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const id = insert(ctx.db, 'tasks', { created_by: ctx.user.id, title: String(body.title || '') });
    return send(res, 201, { task: find(ctx.db, 'tasks', id) });
  });

  router.put('/api/tasks/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'tasks', ctx.params.id);
    if (!row || (row.created_by !== ctx.user.id)) return send(res, 404, NOT_FOUND);
    update(ctx.db, 'tasks', row.id, { title: String(body.title || '') });
    return send(res, 200, { task: find(ctx.db, 'tasks', row.id) });
  });

  router.delete('/api/tasks/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'tasks', ctx.params.id);
    if (!row || row.created_by !== ctx.user.id) return send(res, 404, NOT_FOUND);
    deleteById(ctx.db, 'tasks', row.id);
    return send(res, 200, { deleted: row.id });
  });
};
