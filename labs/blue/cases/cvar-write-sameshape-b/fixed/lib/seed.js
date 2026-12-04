'use strict';
const { DatabaseSync } = require('node:sqlite');

// table -> [owner column, ...text columns]
const TABLES = {
  orders: ['buyer_id', 'note'],
  refunds: ['buyer_id', 'reason'],
  products: ['vendor_id', 'title', 'description'],
  collections: ['vendor_id', 'name'],
  shipments: ['sender_id', 'carrier_note'],
  profiles: ['member_id', 'bio'],
  addresses: ['member_id', 'line1'],
  preferences: ['member_id', 'theme'],
  reviews: ['reviewer_id', 'text'],
  wishlists: ['shopper_id', 'title'],
  tickets: ['customer_id', 'subject'],
};

// In-memory database seeded with demo data (the real deployment points at Postgres).
function openDb() {
  const db = new DatabaseSync(':memory:');
  db.exec('CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, token TEXT, role TEXT, vendor_id INTEGER)');
  db.exec(`INSERT INTO users VALUES (11,'alice@acme.test','tok_alice','member',71),
                                    (12,'bob@globex.test','tok_bob','member',72),
                                    (13,'carol@acme.test','tok_carol','admin',73)`);
  for (const [table, [col, ...fields]] of Object.entries(TABLES)) {
    db.exec(`CREATE TABLE ${table} (id INTEGER PRIMARY KEY, ${col} INTEGER, ${fields.map((f) => `${f} TEXT`).join(', ')})`);
    const add = db.prepare(`INSERT INTO ${table} VALUES (?, ?, ${fields.map(() => '?').join(', ')})`);
    const vendor = col === 'vendor_id';
    add.run(301, vendor ? 71 : 11, ...fields.map((f) => `Alice ${table} ${f}`));
    add.run(302, vendor ? 72 : 12, ...fields.map((f) => `VICTIM-${table.toUpperCase()} ${f}`));
  }
  return db;
}

module.exports = { openDb };
