'use strict';
const { guard } = require('../lib/guard.js');
const { byId } = require('../lib/sql.js');
const { readBody, reply, NOT_FOUND } = require('../lib/web.js');

function saveReview(db, id, input) {
  db.prepare('UPDATE reviews SET text = ? WHERE id = ?').run(String(input.text || ''), id);
}

module.exports = function mountReviews(route) {
  route.get('/api/reviews/:id', guard('session'), (req, res, ctx) => {
    const row = byId(ctx.db, 'reviews', ctx.params.id);
    if (!row || (row.reviewer_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    return reply(res, 200, { review: row });
  });

  route.put('/api/reviews/:id', guard('session'), async (req, res, ctx) => {
    const input = await readBody(req);
    const row = byId(ctx.db, 'reviews', ctx.params.id);
    if (!row || (row.reviewer_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    saveReview(ctx.db, row.id, input);
    return reply(res, 200, { review: byId(ctx.db, 'reviews', row.id) });
  });

  route.get('/api/wishlists/:id', guard('session'), (req, res, ctx) => {
    const row = byId(ctx.db, 'wishlists', ctx.params.id);
    if (!row || (row.shopper_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    return reply(res, 200, { wishlist: row });
  });

  route.put('/api/wishlists/:id', guard('session'), async (req, res, ctx) => {
    const input = await readBody(req);
    const row = byId(ctx.db, 'wishlists', ctx.params.id);
    if (!row || (row.shopper_id !== ctx.user.id && ctx.user.role !== 'admin')) return reply(res, 404, NOT_FOUND);
    ctx.db.prepare('UPDATE wishlists SET title = ? WHERE id = ?').run(String(input.title || ''), row.id);
    return reply(res, 200, { wishlist: byId(ctx.db, 'wishlists', row.id) });
  });
};
