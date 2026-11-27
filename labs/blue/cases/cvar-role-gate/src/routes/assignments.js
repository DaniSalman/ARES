'use strict';
const { authorize } = require('../lib/authorize.js');
const { membership } = require('../lib/roles.js');
const { readJson } = require('../lib/body.js');
const { send, NOT_FOUND } = require('../lib/respond.js');

module.exports = function registerAssignments(router) {
  router.put('/api/tasks/:id/assignee', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const task = ctx.db.prepare('SELECT * FROM tasks WHERE id = ?').get(Number(ctx.params.id));
    if (!task) return send(res, 404, NOT_FOUND);
    const m = membership(ctx, task.project_id);
    if (!m || m.role === 'guest') return send(res, 404, NOT_FOUND);
    ctx.db.prepare('UPDATE tasks SET assignee_id = ? WHERE id = ?').run(Number(body.assignee_id) || null, task.id);
    return send(res, 200, { task: ctx.db.prepare('SELECT * FROM tasks WHERE id = ?').get(task.id) });
  });
};
