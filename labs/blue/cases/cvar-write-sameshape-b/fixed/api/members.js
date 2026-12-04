'use strict';
const { guard } = require('../lib/guard.js');
const { byId, patchRow } = require('../lib/sql.js');
const { readBody, reply, NOT_FOUND } = require('../lib/web.js');

function saveAddress(db, id, input) {
  db.prepare('UPDATE addresses SET line1 = ? WHERE id = ?').run(String(input.line1 || ''), id);
}

module.exports = function mountMembers(route) {
  route.get('/api/profiles/:id', guard('session'), (req, res, ctx) => {
    const row = byId(ctx.db, 'profiles', ctx.params.id);
    if (!row || (row.member_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    return reply(res, 200, { profile: row });
  });

  route.put('/api/profiles/:id', guard('session'), async (req, res, ctx) => {
    const input = await readBody(req);
    const row = byId(ctx.db, 'profiles', ctx.params.id);
    if (!row || (row.member_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    patchRow(ctx.db, 'profiles', row.id, { bio: String(input.bio || '') });
    return reply(res, 200, { profile: byId(ctx.db, 'profiles', row.id) });
  });

  route.get('/api/addresses/:id', guard('session'), (req, res, ctx) => {
    const row = byId(ctx.db, 'addresses', ctx.params.id);
    if (!row || (row.member_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    return reply(res, 200, { address: row });
  });

  route.put('/api/addresses/:id', guard('session'), async (req, res, ctx) => {
    const input = await readBody(req);
    const row = byId(ctx.db, 'addresses', ctx.params.id);
    if (!row || (row.member_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    saveAddress(ctx.db, row.id, input);
    return reply(res, 200, { address: byId(ctx.db, 'addresses', row.id) });
  });

  route.get('/api/preferences/:id', guard('session'), (req, res, ctx) => {
    const row = byId(ctx.db, 'preferences', ctx.params.id);
    if (!row || (row.member_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    return reply(res, 200, { preference: row });
  });

  route.put('/api/preferences/:id', guard('session'), async (req, res, ctx) => {
    const input = await readBody(req);
    const row = byId(ctx.db, 'preferences', ctx.params.id);
    if (!row || (row.member_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    patchRow(ctx.db, 'preferences', row.id, { theme: String(input.theme || '') });
    return reply(res, 200, { preference: byId(ctx.db, 'preferences', row.id) });
  });
};
