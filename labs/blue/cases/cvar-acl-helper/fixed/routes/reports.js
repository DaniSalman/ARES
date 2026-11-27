'use strict';
const { authorize } = require('../lib/authorize.js');
const { loadRecord } = require('../lib/records.js');
const { send } = require('../lib/respond.js');

module.exports = function registerReports(router) {
  router.get('/api/reports/:id', authorize('session'), (req, res, ctx) => {
    const row = loadRecord(ctx, 'reports', ctx.params.id);
    if (!row) return send(res, 404, { error: 'not found' });
    if (row.owner_id !== ctx.user.id) return send(res, 404, { error: 'not found' });
    return send(res, 200, { report: row });
  });
};
