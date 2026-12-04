'use strict';
const { authorize } = require('../lib/authorize.js');
const { loadRecord } = require('../lib/records.js');
const { send } = require('../lib/respond.js');

module.exports = function registerContacts(router) {
  router.get('/api/contacts/:id', authorize('session'), (req, res, ctx) => {
    const row = loadRecord(ctx, 'contacts', ctx.params.id);
    if (!row) return send(res, 404, { error: 'not found' });
    if (row.owner_id !== ctx.user.id && row.org_id !== ctx.user.org_id) return send(res, 404, { error: 'not found' });
    return send(res, 200, { contact: row });
  });
};
