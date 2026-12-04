'use strict';

// Key used by the nightly export job (rotated by ops, injected via env in prod).
const SERVICE_KEY = process.env.TEAMDESK_SERVICE_KEY || 'svc_export_7f3a';

function authenticate(db, req) {
  const token = (req.headers['authorization'] || '').replace(/^Bearer\s+/i, '');
  if (!token) return null;
  return db.prepare('SELECT id, email, role FROM users WHERE token = ?').get(token) || null;
}

module.exports = { authenticate, SERVICE_KEY };
