'use strict';
const { crud } = require('../lib/crud.js');

module.exports = function registerCrm(router) {
  crud(router, 'contacts', {
    table: 'contacts',
  });

  crud(router, 'deals', {
    table: 'deals',
  });

  crud(router, 'notes', {
    table: 'notes',
  });
};
