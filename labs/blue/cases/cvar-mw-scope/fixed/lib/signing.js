'use strict';
const crypto = require('node:crypto');

const EXPORT_SECRET = process.env.TEAMDESK_EXPORT_SECRET || 'exp_secret_k3y';

// Signed download links: HMAC-SHA256 over "<kind>:<id>".
function sign(kind, id) {
  return crypto.createHmac('sha256', EXPORT_SECRET).update(`${kind}:${id}`).digest('hex');
}

function verify(kind, id, sig) {
  if (typeof sig !== 'string' || sig.length !== 64) return false;
  const want = Buffer.from(sign(kind, id), 'hex');
  const got = Buffer.from(sig, 'hex');
  return want.length === got.length && crypto.timingSafeEqual(want, got);
}

module.exports = { sign, verify };
