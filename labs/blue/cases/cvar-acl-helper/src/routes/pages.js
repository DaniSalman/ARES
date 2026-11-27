'use strict';
const { authorize } = require('../lib/authorize.js');
const { loadRecord } = require('../lib/records.js');
const { send } = require('../lib/respond.js');

module.exports = function registerPages(router) {
  router.get('/api/pages/:id', authorize('session'), (req, res, ctx) => {
    const row = loadRecord(ctx, 'pages', ctx.params.id);
    if (!row) return send(res, 404, { error: 'not found' });
    if (row.published !== 1 && row.owner_id !== ctx.user.id) return send(res, 404, { error: 'not found' });
    return send(res, 200, { page: row });
  });
};
