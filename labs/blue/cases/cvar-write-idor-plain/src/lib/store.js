'use strict';

// Small SQL helpers shared by the route modules. Table names are literals in the callers.

function find(db, table, id) {
  return db.prepare(`SELECT * FROM ${table} WHERE id = ?`).get(Number(id)) || null;
}

function insert(db, table, fields) {
  const keys = Object.keys(fields);
  const marks = keys.map(() => '?').join(', ');
  const res = db.prepare(`INSERT INTO ${table} (${keys.join(', ')}) VALUES (${marks})`).run(...keys.map((k) => fields[k]));
  return Number(res.lastInsertRowid);
}

// Updates the given columns of one row; keys that are not columns of the table are dropped.
function update(db, table, id, fields) {
  const columns = db.prepare(`PRAGMA table_info(${table})`).all().map((c) => c.name);
  const keys = Object.keys(fields).filter((k) => k !== 'id' && columns.includes(k));
  if (keys.length === 0) return;
  const sets = keys.map((k) => `${k} = ?`).join(', ');
  db.prepare(`UPDATE ${table} SET ${sets} WHERE id = ?`).run(...keys.map((k) => fields[k]), Number(id));
}

function deleteById(db, table, id) {
  return db.prepare(`DELETE FROM ${table} WHERE id = ?`).run(Number(id)).changes > 0;
}

function pick(obj, keys) {
  const out = {};
  for (const k of keys) if (Object.prototype.hasOwnProperty.call(obj, k)) out[k] = obj[k];
  return out;
}

module.exports = { find, insert, update, deleteById, pick };
