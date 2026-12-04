'use strict';

// Small SQL helpers shared by the route modules. Table names are literals in the callers.

function byId(db, table, id) {
  return db.prepare(`SELECT * FROM ${table} WHERE id = ?`).get(Number(id)) || null;
}

// Updates the given columns of one row; keys that are not columns of the table are dropped.
function patchRow(db, table, id, fields) {
  const columns = db.prepare(`PRAGMA table_info(${table})`).all().map((c) => c.name);
  const keys = Object.keys(fields).filter((k) => k !== 'id' && columns.includes(k));
  if (keys.length === 0) return;
  const sets = keys.map((k) => `${k} = ?`).join(', ');
  db.prepare(`UPDATE ${table} SET ${sets} WHERE id = ?`).run(...keys.map((k) => fields[k]), Number(id));
}

module.exports = { byId, patchRow };
