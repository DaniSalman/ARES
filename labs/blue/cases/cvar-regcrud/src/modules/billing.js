'use strict';
const { crud } = require('../lib/crud.js');

module.exports = function registerBilling(router) {
  crud(router, 'invoices', {
    table: 'invoices',
  });

  crud(router, 'payments', {
    table: 'payments',
    ownerField: 'created_by',
  });

  crud(router, 'quotes', {
    table: 'quotes',
    scope: 'owner',
  });
};
