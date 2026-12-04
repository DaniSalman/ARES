'use strict';
const { authorize } = require('../lib/authorize.js');
const { membership, requireRole } = require('../lib/roles.js');
const { readJson } = require('../lib/body.js');
const { send, NOT_FOUND } = require('../lib/respond.js');

const taskById = (ctx, id) => ctx.db.prepare('SELECT * FROM tasks WHERE id = ?').get(Number(id)) || null;

module.exports = function registerTasks(router) {
  router.post('/api/projects/:id/tasks', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    if (!requireRole(ctx, res, ctx.params.id, 'editor')) return;
    const info = ctx.db.prepare('INSERT INTO tasks (project_id, title, status, assignee_id) VALUES (?, ?, ?, ?)').run(Number(ctx.params.id), String(body.title || ''), 'todo', null);
    return send(res, 201, { task: taskById(ctx, info.lastInsertRowid) });
  });

  router.get('/api/tasks/:id', authorize('session'), (req, res, ctx) => {
    const task = taskById(ctx, ctx.params.id);
    if (!task) return send(res, 404, NOT_FOUND);
    if (!requireRole(ctx, res, task.project_id, 'viewer')) return;
    return send(res, 200, { task });
  });

  router.put('/api/tasks/:id/title', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const task = taskById(ctx, ctx.params.id);
    if (!task) return send(res, 404, NOT_FOUND);
    if (!membership(ctx, task.project_id)) return send(res, 404, NOT_FOUND);
    ctx.db.prepare('UPDATE tasks SET title = ? WHERE id = ?').run(String(body.title || ''), task.id);
    return send(res, 200, { task: taskById(ctx, task.id) });
  });

  router.put('/api/tasks/:id/status', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const task = taskById(ctx, ctx.params.id);
    if (!task) return send(res, 404, NOT_FOUND);
    if (!requireRole(ctx, res, task.project_id, 'viewer')) return;
    ctx.db.prepare('UPDATE tasks SET status = ? WHERE id = ?').run(String(body.status || ''), task.id);
    return send(res, 200, { task: taskById(ctx, task.id) });
  });

  router.post('/api/tasks/:id/comments', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const task = taskById(ctx, ctx.params.id);
    if (!task) return send(res, 404, NOT_FOUND);
    if (!requireRole(ctx, res, task.project_id, 'viewer')) return;
    const info = ctx.db.prepare('INSERT INTO comments (task_id, author_id, body) VALUES (?, ?, ?)').run(task.id, ctx.user.id, String(body.body || ''));
    return send(res, 201, { comment: { id: Number(info.lastInsertRowid), body: String(body.body || '') } });
  });

  router.delete('/api/tasks/:id', authorize('session'), (req, res, ctx) => {
    const task = taskById(ctx, ctx.params.id);
    if (!task) return send(res, 404, NOT_FOUND);
    if (!requireRole(ctx, res, task.project_id, 'owner')) return;
    ctx.db.prepare('DELETE FROM tasks WHERE id = ?').run(task.id);
    return send(res, 200, { deleted: task.id });
  });
};
