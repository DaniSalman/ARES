'use strict';
const http = require('node:http');
const { openDb } = require('./lib/db.js');
const { createRouter } = require('./lib/router.js');
const { authorize } = require('./lib/authorize.js');
const { send } = require('./lib/respond.js');

const PORT = Number(process.env.PORT || 4070);
const HOST = '127.0.0.1';

const router = createRouter();

// --- infrastructure -------------------------------------------------------

router.get('/health', authorize('open'), (req, res) => {
  return send(res, 200, { ok: true });
});

// --- public and token-addressed routes ------------------------------------

router.get('/api/announcements/:id', authorize('public'), (req, res, ctx) => {
  const row = ctx.db.prepare('SELECT id, title, body FROM announcements WHERE id = ? AND published = 1').get(Number(ctx.params.id));
  if (!row) return send(res, 404, { error: 'not found' });
  return send(res, 200, row);
});

router.get('/api/shared/:token', authorize('link'), (req, res, ctx) => {
  const row = ctx.db.prepare('SELECT d.id, d.title, d.body FROM links l JOIN documents d ON d.id = l.doc_id WHERE l.token = ?').get(ctx.params.token);
  if (!row) return send(res, 404, { error: 'not found' });
  return send(res, 200, row);
});

router.get('/api/internal/invoices/:id', authorize('service'), (req, res, ctx) => {
  const row = ctx.db.prepare('SELECT id, owner_id, body FROM invoices WHERE id = ?').get(Number(ctx.params.id));
  if (!row) return send(res, 404, { error: 'not found' });
  return send(res, 200, row);
});

router.get('/api/exports/invoices/:id', authorize('signed'), (req, res, ctx) => {
  const row = ctx.db.prepare('SELECT id, body FROM invoices WHERE id = ?').get(Number(ctx.params.id));
  if (!row) return send(res, 404, { error: 'not found' });
  return send(res, 200, row);
});

// --- session routes -------------------------------------------------------

router.get('/api/me', authorize('session'), (req, res, ctx) => {
  return send(res, 200, { id: ctx.user.id, email: ctx.user.email, role: ctx.user.role });
});

router.get('/api/documents/:id', authorize('session'), (req, res, ctx) => {
  const row = ctx.db.prepare('SELECT * FROM documents WHERE id = ?').get(Number(ctx.params.id));
  if (!row) return send(res, 404, { error: 'not found' });
  const shared = ctx.db.prepare('SELECT 1 FROM shares WHERE doc_id = ? AND user_id = ?').get(row.id, ctx.user.id);
  if (row.owner_id !== ctx.user.id && ctx.user.role !== 'admin' && !shared) return send(res, 404, { error: 'not found' });
  return send(res, 200, { servedTo: ctx.user.email, document: row });
});

router.get('/api/invoices/:id', authorize('session'), (req, res, ctx) => {
  const row = ctx.db.prepare('SELECT * FROM invoices WHERE id = ?').get(Number(ctx.params.id));
  if (!row) return send(res, 404, { error: 'not found' });
  if (row.owner_id !== ctx.user.id && ctx.user.role !== 'admin') return send(res, 404, { error: 'not found' });
  return send(res, 200, { servedTo: ctx.user.email, invoice: row });
});

router.get('/api/messages/:id', authorize('session'), (req, res, ctx) => {
  const row = ctx.db.prepare('SELECT * FROM messages WHERE id = ?').get(Number(ctx.params.id));
  if (!row) return send(res, 404, { error: 'not found' });
  if (row.owner_id !== ctx.user.id && row.recipient_id !== ctx.user.id) return send(res, 404, { error: 'not found' });
  return send(res, 200, { servedTo: ctx.user.email, message: row });
});

router.get('/api/tickets/:id', authorize('session'), (req, res, ctx) => {
  const row = ctx.db.prepare('SELECT * FROM tickets WHERE id = ?').get(Number(ctx.params.id));
  if (!row) return send(res, 404, { error: 'not found' });
  if (row.owner_id !== ctx.user.id && row.assignee_id !== ctx.user.id && ctx.user.role !== 'admin') return send(res, 404, { error: 'not found' });
  return send(res, 200, { servedTo: ctx.user.email, ticket: row });
});

function createApp(db) {
  return http.createServer((req, res) => router.dispatch(req, res, { db }));
}

module.exports = { createApp };

if (require.main === module) {
  createApp(openDb()).listen(PORT, HOST, () => console.log(`teamdesk listening on http://${HOST}:${PORT}`));
}
