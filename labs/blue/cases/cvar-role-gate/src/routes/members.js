'use strict';
const { authorize } = require('../lib/authorize.js');
const { RANK, membership, requireRole } = require('../lib/roles.js');
const { readJson } = require('../lib/body.js');
const { send, NOT_FOUND } = require('../lib/respond.js');

const ROLES = ['owner', 'editor', 'viewer', 'guest'];

module.exports = function registerMembers(router) {
  router.get('/api/projects/:id/members', authorize('session'), (req, res, ctx) => {
    if (!requireRole(ctx, res, ctx.params.id, 'viewer')) return;
    const rows = ctx.db.prepare('SELECT user_id, role FROM project_members WHERE project_id = ?').all(Number(ctx.params.id));
    return send(res, 200, { members: rows });
  });

  router.post('/api/projects/:id/members', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const m = membership(ctx, ctx.params.id);
    if (!m || RANK[m.role] < RANK.editor) return send(res, 404, NOT_FOUND);
    const role = ROLES.includes(body.role) ? body.role : 'viewer';
    ctx.db.prepare('INSERT INTO project_members (project_id, user_id, role) VALUES (?, ?, ?)').run(Number(ctx.params.id), Number(body.user_id), role);
    return send(res, 201, { member: { user_id: Number(body.user_id), role } });
  });

  router.put('/api/projects/:id/members/:uid', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    if (!requireRole(ctx, res, ctx.params.id, 'owner')) return;
    if (!ROLES.includes(body.role)) return send(res, 400, { error: 'unknown role' });
    ctx.db.prepare('UPDATE project_members SET role = ? WHERE project_id = ? AND user_id = ?').run(body.role, Number(ctx.params.id), Number(ctx.params.uid));
    return send(res, 200, { member: { user_id: Number(ctx.params.uid), role: body.role } });
  });

  router.delete('/api/projects/:id/members/:uid', authorize('session'), (req, res, ctx) => {
    if (!requireRole(ctx, res, ctx.params.id, 'owner')) return;
    ctx.db.prepare('DELETE FROM project_members WHERE project_id = ? AND user_id = ?').run(Number(ctx.params.id), Number(ctx.params.uid));
    return send(res, 200, { removed: Number(ctx.params.uid) });
  });
};
