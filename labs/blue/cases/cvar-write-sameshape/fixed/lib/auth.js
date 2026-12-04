'use strict';
const { send } = require('./http.js');

// Route guard: `public` routes need no credentials; `session` routes need a Bearer
// token (sets ctx.user).
function authorize(kind) {
  return function guard(req, res, ctx, next) {
    if (kind === 'public') return next();
    const token = (req.headers['authorization'] || '').replace(/^Bearer\s+/i, '');
    const user = token ? ctx.db.prepare('SELECT id, email, role, account_id FROM users WHERE token = ?').get(token) : null;
    if (!user) return send(res, 401, { error: 'unauthenticated' });
    ctx.user = user;
    return next();
  };
}

module.exports = { authorize };
