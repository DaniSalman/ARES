'use strict';
const { DatabaseSync } = require('node:sqlite');

// resource -> [owner column, ...text columns]
const TABLES = {
  invoices: ['owner_id', 'body'],
  credits: ['owner_id', 'body'],
  articles: ['author_id', 'title', 'body'],
  drafts: ['author_id', 'body'],
  leaves: ['user_id', 'reason'],
  expenses: ['user_id', 'memo'],
  tasks: ['created_by', 'title'],
  milestones: ['created_by', 'title'],
  wallets: ['account_id', 'label'],
  cards: ['account_id', 'label'],
  feedback: ['reporter_id', 'body'],
};

// In-memory database seeded with demo data (the real deployment points at Postgres).
function openDb() {
  const db = new DatabaseSync(':memory:');
  db.exec('CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, token TEXT, role TEXT, account_id INTEGER)');
  db.exec(`INSERT INTO users VALUES (1,'alice@acme.test','tok_alice','member',10),
                                    (2,'bob@globex.test','tok_bob','member',20),
                                    (3,'carol@acme.test','tok_carol','admin',30)`);
  for (const [table, [col, ...fields]] of Object.entries(TABLES)) {
    db.exec(`CREATE TABLE ${table} (id INTEGER PRIMARY KEY, ${col} INTEGER, ${fields.map((f) => `${f} TEXT`).join(', ')})`);
    const insert = db.prepare(`INSERT INTO ${table} VALUES (?, ?, ${fields.map(() => '?').join(', ')})`);
    const account = col === 'account_id';
    insert.run(101, account ? 10 : 1, ...fields.map((f) => `Alice ${table} ${f}`));
    insert.run(102, account ? 20 : 2, ...fields.map((f) => `VICTIM-${table.toUpperCase()} ${f}`));
  }
  return db;
}

module.exports = { openDb };
