'use strict';
const { authenticate, SERVICE_KEY } = require('./auth.js');
const { verify } = require('./signing.js');
const { send } = require('./respond.js');

// Route guard: `kind` says how a route authenticates (see docs/ACCESS.md).
//   open     nothing to check
//   public   no credentials; the handler only returns public data
//   link     the share-link token in the path is the credential (the handler checks it)
//   service  X-Service-Key header (nightly export job)
//   signed   ?sig= HMAC over "<resource>:<id>"
//   session  Bearer token; sets ctx.user
function authorize(kind) {
  return function guard(req, res, ctx, next) {
    if (kind === 'open' || kind === 'public' || kind === 'link') return next();
    if (kind === 'service') {
      if (req.headers['x-service-key'] !== SERVICE_KEY) return send(res, 401, { error: 'bad service key' });
      return next();
    }
    if (kind === 'signed') {
      const resource = ctx.path.split('/')[3];
      if (!verify(resource, ctx.params.id, ctx.query.get('sig'))) return send(res, 401, { error: 'bad signature' });
      return next();
    }
    const user = authenticate(ctx.db, req);
    if (!user) return send(res, 401, { error: 'unauthenticated' });
    ctx.user = user;
    return next();
  };
}

module.exports = { authorize };
