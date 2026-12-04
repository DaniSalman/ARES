'use strict';
const { authorize } = require('../lib/authorize.js');
const { find, insert, update } = require('../lib/store.js');
const { readJson } = require('../lib/body.js');
const { send, NOT_FOUND } = require('../lib/respond.js');

module.exports = function registerProjects(router) {
  router.get('/api/projects/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'projects', ctx.params.id);
    if (!row || (row.owner_id !== ctx.user.id && ctx.user.role !== 'admin')) return send(res, 404, NOT_FOUND);
    return send(res, 200, { project: row });
  });

  router.post('/api/projects', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const id = insert(ctx.db, 'projects', { owner_id: ctx.user.id, org_id: ctx.user.org_id, name: String(body.name || '') });
    return send(res, 201, { project: find(ctx.db, 'projects', id) });
  });

  router.put('/api/projects/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'projects', ctx.params.id);
    if (!row) return send(res, 404, NOT_FOUND);
    if (row.owner_id !== ctx.user.id && row.org_id !== ctx.user.org_id) return send(res, 404, NOT_FOUND);
    update(ctx.db, 'projects', row.id, { name: String(body.name || '') });
    return send(res, 200, { project: find(ctx.db, 'projects', row.id) });
  });
};
