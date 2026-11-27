'use strict';
const { crud } = require('../lib/crud.js');

module.exports = function registerContent(router) {
  crud(router, 'kb_articles', {
    table: 'kb_articles',
    canRead: (row, user) => row.published === 1 || row.author_id === user.id,
  });

  crud(router, 'catalog', {
    table: 'catalog',
    scope: 'public',
  });

  crud(router, 'announcements', {
    table: 'announcements',
    scope: 'public',
    canRead: (row) => row.published === 1,
  });
};
