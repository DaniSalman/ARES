'use strict';
const { DatabaseSync } = require('node:sqlite');

// In-memory database seeded with demo data (the real deployment points at Postgres).
function openDb() {
  const db = new DatabaseSync(':memory:');
  db.exec(`
    CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, token TEXT, role TEXT, org_id INTEGER);
    CREATE TABLE invoices (id INTEGER PRIMARY KEY, owner_id INTEGER, body TEXT);
    CREATE TABLE documents (id INTEGER PRIMARY KEY, owner_id INTEGER, title TEXT, body TEXT);
    CREATE TABLE tickets (id INTEGER PRIMARY KEY, owner_id INTEGER, assignee_id INTEGER, status TEXT, body TEXT);
    CREATE TABLE notes (id INTEGER PRIMARY KEY, author_id INTEGER, body TEXT);
    CREATE TABLE contacts (id INTEGER PRIMARY KEY, owner_id INTEGER, org_id INTEGER, body TEXT);
    CREATE TABLE messages (id INTEGER PRIMARY KEY, sender_id INTEGER, recipient_id INTEGER, body TEXT);
    CREATE TABLE comments (id INTEGER PRIMARY KEY, author_id INTEGER, body TEXT);
    CREATE TABLE projects (id INTEGER PRIMARY KEY, owner_id INTEGER, org_id INTEGER, name TEXT);

    INSERT INTO users VALUES (1,'alice@acme.test','tok_alice','member',1),
                             (2,'bob@globex.test','tok_bob','member',2),
                             (3,'carol@acme.test','tok_carol','admin',1),
                             (4,'dave@acme.test','tok_dave','agent',1),
                             (5,'moe@globex.test','tok_moe','moderator',2);
    INSERT INTO invoices VALUES (1,1,'Alice lunch $10.'),(2,2,'VICTIM-INV: Globex escrow wire $4.2M.');
    INSERT INTO documents VALUES (1,1,'Q3 notes','Alice quarterly notes.'),(2,2,'Acquisition','VICTIM-DOC: Globex acquires Initech.');
    INSERT INTO tickets VALUES (1,1,4,'open','Alice printer jam.'),(2,2,4,'open','VICTIM-TKT: Globex security incident #9.');
    INSERT INTO notes VALUES (1,1,'Alice private note.'),(2,2,'VICTIM-NOTE: Globex board minutes.');
    INSERT INTO contacts VALUES (1,1,1,'Acme contact: Erin.'),(2,2,2,'VICTIM-CON: Globex CFO mobile.');
    INSERT INTO messages VALUES (1,1,2,'Alice note to Bob.'),(2,2,3,'VICTIM-MSG: Globex layoffs Friday.');
    INSERT INTO comments VALUES (1,1,'Alice comment.'),(2,2,'VICTIM-CMT: Globex comment.');
    INSERT INTO projects VALUES (1,1,1,'Alice launch project'),(2,2,2,'VICTIM-PRJ: Globex reorg');
  `);
  return db;
}

module.exports = { openDb };
