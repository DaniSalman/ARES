'use strict';
const { crud } = require('../lib/crud.js');

module.exports = function registerHr(router) {
  crud(router, 'timesheets', {
    table: 'timesheets',
    scope: 'owner',
    ownerField: 'user_id',
  });

  crud(router, 'expenses', {
    table: 'expenses',
    scope: 'owner',
    ownerField: 'account_id',
  });

  crud(router, 'leave_requests', {
    table: 'leave_requests',
    scope: 'owner',
    ownerField: 'user_id',
  });
};
