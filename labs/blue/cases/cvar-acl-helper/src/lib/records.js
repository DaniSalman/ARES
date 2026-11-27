'use strict';

// Loads one row by id. It does not decide who may see the row: callers do (docs/ACCESS.md).
function loadRecord(ctx, table, id) {
  return ctx.db.prepare(`SELECT * FROM ${table} WHERE id = ?`).get(Number(id)) || null;
}

module.exports = { loadRecord };
