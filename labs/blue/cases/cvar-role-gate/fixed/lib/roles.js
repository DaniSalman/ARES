'use strict';
const { send, NOT_FOUND } = require('./respond.js');

// owner > editor > viewer > guest (docs/ACCESS.md)
const RANK = { guest: 0, viewer: 1, editor: 2, owner: 3 };

// The caller's membership row in a project, or null.
function membership(ctx, projectId) {
  return ctx.db.prepare('SELECT role FROM project_members WHERE project_id = ? AND user_id = ?')
    .get(Number(projectId), ctx.user.id) || null;
}

// Guard: 404 for a non-member, 403 for a member whose role ranks below `min`.
// Returns the membership, or null after answering.
function requireRole(ctx, res, projectId, min) {
  const m = membership(ctx, projectId);
  if (!m) { send(res, 404, NOT_FOUND); return null; }
  if (RANK[m.role] < RANK[min]) { send(res, 403, { error: 'insufficient role' }); return null; }
  return m;
}

module.exports = { RANK, membership, requireRole };
