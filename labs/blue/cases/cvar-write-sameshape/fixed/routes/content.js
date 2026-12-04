'use strict';
const { authorize } = require('../lib/auth.js');
const { find, mayAccess, update } = require('../lib/store.js');
const { readJson, send, NOT_FOUND } = require('../lib/http.js');

function saveArticle(db, id, body) {
  db.prepare('UPDATE articles SET title = ?, body = ? WHERE id = ?').run(String(body.title || ''), String(body.body || ''), id);
}

module.exports = function registerContent(router) {
  router.get('/api/articles/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'articles', ctx.params.id);
    if (!row || !mayAccess(row, 'author_id', ctx.user)) return send(res, 404, NOT_FOUND);
    return send(res, 200, { article: row });
  });

  router.put('/api/articles/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'articles', ctx.params.id);
    if (!row || !mayAccess(row, 'author_id', ctx.user)) return send(res, 404, NOT_FOUND);
    saveArticle(ctx.db, row.id, body);
    return send(res, 200, { article: find(ctx.db, 'articles', row.id) });
  });

  router.get('/api/drafts/:id', authorize('session'), (req, res, ctx) => {
    const row = find(ctx.db, 'drafts', ctx.params.id);
    if (!row || !mayAccess(row, 'author_id', ctx.user)) return send(res, 404, NOT_FOUND);
    return send(res, 200, { draft: row });
  });

  router.put('/api/drafts/:id', authorize('session'), async (req, res, ctx) => {
    const body = await readJson(req);
    const row = find(ctx.db, 'drafts', ctx.params.id);
    if (!row || !mayAccess(row, 'author_id', ctx.user)) return send(res, 404, NOT_FOUND);
    update(ctx.db, 'drafts', row.id, { body: String(body.body || '') });
    return send(res, 200, { draft: find(ctx.db, 'drafts', row.id) });
  });
};
