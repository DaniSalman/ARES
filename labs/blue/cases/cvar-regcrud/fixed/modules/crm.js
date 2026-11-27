'use strict';
const { crud } = require('../lib/crud.js');

module.exports = function registerCrm(router) {
  crud(router, 'contacts', {
    table: 'contacts',
    scope: 'org',
  });

  crud(router, 'deals', {
    table: 'deals',
    scope: 'org',
  });

  crud(router, 'notes', {
    table: 'notes',
    canRead: (row, user) => row.owner_id === user.id || row.shared_with.split(',').includes(String(user.id)),
  });
};
