'use strict';
const { crud } = require('../lib/crud.js');

module.exports = function registerContent(router) {
  crud(router, 'kb_articles', {
    table: 'kb_articles',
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
