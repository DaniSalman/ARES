'use strict';
const { authorize } = require('../lib/authorize.js');
const { loadRecord } = require('../lib/records.js');
const { send } = require('../lib/respond.js');

module.exports = function registerFiles(router) {
  router.get('/api/files/:id', authorize('session'), (req, res, ctx) => {
    const row = loadRecord(ctx, 'files', ctx.params.id);
    if (!row) return send(res, 404, { error: 'not found' });
    const share = ctx.query.get('share');
    const shared = share && ctx.db.prepare('SELECT 1 FROM file_shares WHERE file_id = ? AND token = ?').get(row.id, share);
    if (row.owner_id !== ctx.user.id && !shared) return send(res, 404, { error: 'not found' });
    return send(res, 200, { file: row });
  });
};
