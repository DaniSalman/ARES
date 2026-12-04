'use strict';
const { authorize } = require('./authorize.js');
const { send } = require('./respond.js');

// Who may read `row`. `opts.scope` is one of 'owner', 'org', 'public'; `opts.canRead`
// overrides it for rules that do not fit a scope.
function allowed(opts, row, user) {
  if (opts.scope === 'public') return opts.canRead ? opts.canRead(row, user) : true;
  if (user.role === 'admin') return true;
  if (opts.canRead) return opts.canRead(row, user);
  switch (opts.scope) {
    case 'owner': return row[opts.ownerField || 'owner_id'] === user.id;
    case 'org': return row.org_id === user.org_id;
    default: return true;
  }
}

// Registers GET /api/<name>/:id for a table.
function crud(router, name, opts) {
  const kind = opts.scope === 'public' ? 'public' : 'session';
  router.get(`/api/${name}/:id`, authorize(kind), (req, res, ctx) => {
    const row = ctx.db.prepare(`SELECT * FROM ${opts.table} WHERE id = ?`).get(Number(ctx.params.id));
    if (!row || !allowed(opts, row, ctx.user)) return send(res, 404, { error: 'not found' });
    return send(res, 200, { [name]: row });
  });
}

module.exports = { crud };
