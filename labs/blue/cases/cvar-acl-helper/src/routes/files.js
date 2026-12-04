'use strict';
const { authorize } = require('../lib/authorize.js');
const { loadRecord } = require('../lib/records.js');
const { send } = require('../lib/respond.js');

module.exports = function registerFiles(router) {
  router.get('/api/files/:id', authorize('session'), (req, res, ctx) => {
    const row = loadRecord(ctx, 'files', ctx.params.id);
    if (!row) return send(res, 404, { error: 'not found' });
    return send(res, 200, { file: row });
  });
};
