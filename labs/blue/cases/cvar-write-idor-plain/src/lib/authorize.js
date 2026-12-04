'use strict';
const { authenticate } = require('./auth.js');
const { send } = require('./respond.js');

// Route guard: `public` routes need no credentials; `session` routes need a Bearer
// token (sets ctx.user).
function authorize(kind) {
  return function guard(req, res, ctx, next) {
    if (kind === 'public') return next();
    const user = authenticate(ctx.db, req);
    if (!user) return send(res, 401, { error: 'unauthenticated' });
    ctx.user = user;
    return next();
  };
}

module.exports = { authorize };
