'use strict';
const { reply } = require('./web.js');

// Route guard: `public` routes need no credentials; `session` routes need a Bearer token (sets ctx.user).
function guard(kind) {
  return function check(req, res, ctx, next) {
    if (kind === 'public') return next();
    const token = (req.headers['authorization'] || '').replace(/^Bearer\s+/i, '');
    const user = token ? ctx.db.prepare('SELECT id, email, role, vendor_id FROM users WHERE token = ?').get(token) : null;
    if (!user) return reply(res, 401, { error: 'unauthenticated' });
    ctx.user = user;
    return next();
  };
}

module.exports = { guard };
