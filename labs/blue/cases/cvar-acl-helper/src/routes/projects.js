'use strict';
const { authorize } = require('../lib/authorize.js');
const { loadRecord } = require('../lib/records.js');
const { send } = require('../lib/respond.js');

module.exports = function registerProjects(router) {
  router.get('/api/projects/:id', authorize('session'), (req, res, ctx) => {
    const row = loadRecord(ctx, 'projects', ctx.params.id);
    if (!row) return send(res, 404, { error: 'not found' });
    const member = ctx.db.prepare('SELECT 1 FROM project_members WHERE project_id = ? AND user_id = ?').get(row.id, ctx.user.id);
    if (row.owner_id !== ctx.user.id && !member) return send(res, 404, { error: 'not found' });
    return send(res, 200, { project: row });
  });
};
