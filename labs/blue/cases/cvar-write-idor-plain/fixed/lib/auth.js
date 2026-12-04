'use strict';

function authenticate(db, req) {
  const token = (req.headers['authorization'] || '').replace(/^Bearer\s+/i, '');
  if (!token) return null;
  return db.prepare('SELECT id, email, role FROM users WHERE token = ?').get(token) || null;
}

module.exports = { authenticate };
