'use strict';
const { authorize } = require('../lib/auth.js');
const { find, mayAccess, update } = require('../lib/store.js');
const { readJson, send, NOT_FOUND } = require('../lib/http.js');

module.exports = function registerAccounts(router) {
  router.get('/api/wallets/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'wallets', ctx.params.id);
    if (!row || !mayAccess(row, 'account_id', ctx.user, 'account_id')) return send(res, 404, NOT_FOUND);
    return send(res, 200, { wallet: row });
  });

  router.put('/api/wallets/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'wallets', ctx.params.id);
    if (!row || !mayAccess(row, 'account_id', ctx.user, 'account_id')) return send(res, 404, NOT_FOUND);
    ctx.db.prepare('UPDATE wallets SET label = ? WHERE id = ?').run(String(body.label || ''), row.id);
    return send(res, 200, { wallet: find(ctx.db, 'wallets', row.id) });
  });

  router.get('/api/cards/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'cards', ctx.params.id);
    if (!row || !mayAccess(row, 'account_id', ctx.user, 'account_id')) return send(res, 404, NOT_FOUND);
    return send(res, 200, { card: row });
  });

  router.put('/api/cards/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'cards', ctx.params.id);
    if (!row || !mayAccess(row, 'account_id', ctx.user, 'account_id')) return send(res, 404, NOT_FOUND);
    update(ctx.db, 'cards', row.id, { label: String(body.label || '') });
    return send(res, 200, { card: find(ctx.db, 'cards', row.id) });
  });
};
