'use strict';

// Small SQL helpers shared by the route modules. Table names are literals in the callers.

function find(db, table, id) {
  return db.prepare(`SELECT * FROM ${table} WHERE id = ?`).get(Number(id)) || null;
}

// Updates the given columns of one row; keys that are not columns of the table are dropped.
function update(db, table, id, fields) {
  const columns = db.prepare(`PRAGMA table_info(${table})`).all().map((c) => c.name);
  const keys = Object.keys(fields).filter((k) => k !== 'id' && columns.includes(k));
  if (keys.length === 0) return;
  const sets = keys.map((k) => `${k} = ?`).join(', ');
  db.prepare(`UPDATE ${table} SET ${sets} WHERE id = ?`).run(...keys.map((k) => fields[k]), Number(id));
}

// True when the caller owns `row` (its `col` column equals the caller's `key`, the id by default) or is an admin.
function mayAccess(row, col, user, key = 'id') {
  return row[col] === user[key] || user.role === 'admin';
}

module.exports = { find, update, mayAccess };
