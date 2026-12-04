'use strict';
const { authorize } = require('../lib/authorize.js');
const { requireRole } = require('../lib/roles.js');
const { readJson } = require('../lib/body.js');
const { send, NOT_FOUND } = require('../lib/respond.js');

module.exports = function registerProjects(router) {
  router.get('/api/projects/:id', authorize('session'), (req, res, ctx) => {
    if (!requireRole(ctx, res, ctx.params.id, 'guest')) return;
    const row = ctx.db.prepare('SELECT id, name, archived FROM projects WHERE id = ?').get(Number(ctx.params.id));
    if (!row) return send(res, 404, NOT_FOUND);
    return send(res, 200, { project: row });
  });

  router.post('/api/projects', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const info = ctx.db.prepare('INSERT INTO projects (name, owner_id) VALUES (?, ?)').run(String(body.name || ''), ctx.user.id);
    const id = Number(info.lastInsertRowid);
    ctx.db.prepare('INSERT INTO project_members (project_id, user_id, role) VALUES (?, ?, ?)').run(id, ctx.user.id, 'owner');
    return send(res, 201, { project: { id, name: String(body.name || '') } });
  });

  router.patch('/api/projects/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    if (!requireRole(ctx, res, ctx.params.id, 'editor')) return;
    ctx.db.prepare('UPDATE projects SET name = ? WHERE id = ?').run(String(body.name || ''), Number(ctx.params.id));
    return send(res, 200, { project: { id: Number(ctx.params.id), name: String(body.name || '') } });
  });

  router.post('/api/projects/:id/archive', authorize('session'), (req, res, ctx) => {
    if (!requireRole(ctx, res, ctx.params.id, 'owner')) return;
    ctx.db.prepare('UPDATE projects SET archived = 1 WHERE id = ?').run(Number(ctx.params.id));
    return send(res, 200, { archived: Number(ctx.params.id) });
  });

  router.get('/api/projects/:id/export', authorize('session'), (req, res, ctx) => {
    if (!requireRole(ctx, res, ctx.params.id, 'viewer')) return;
    const project = ctx.db.prepare('SELECT id, name, archived FROM projects WHERE id = ?').get(Number(ctx.params.id));
    const tasks = ctx.db.prepare('SELECT id, title, status, assignee_id FROM tasks WHERE project_id = ?').all(Number(ctx.params.id));
    return send(res, 200, { project, tasks });
  });
};
