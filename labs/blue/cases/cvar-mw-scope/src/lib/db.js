'use strict';
const { DatabaseSync } = require('node:sqlite');

// In-memory database seeded with demo data (the real deployment points at Postgres).
function openDb() {
  const db = new DatabaseSync(':memory:');
  db.exec(`
    CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, token TEXT, role TEXT);
    CREATE TABLE documents (id INTEGER PRIMARY KEY, owner_id INTEGER, title TEXT, body TEXT);
    CREATE TABLE shares (doc_id INTEGER, user_id INTEGER);
    CREATE TABLE links (token TEXT PRIMARY KEY, doc_id INTEGER);
    CREATE TABLE invoices (id INTEGER PRIMARY KEY, owner_id INTEGER, body TEXT);
    CREATE TABLE messages (id INTEGER PRIMARY KEY, owner_id INTEGER, recipient_id INTEGER, body TEXT);
    CREATE TABLE tickets (id INTEGER PRIMARY KEY, owner_id INTEGER, assignee_id INTEGER, body TEXT);
    CREATE TABLE announcements (id INTEGER PRIMARY KEY, title TEXT, body TEXT, published INTEGER);

    INSERT INTO users VALUES (1,'alice@acme.test','tok_alice','member'),
                             (2,'bob@globex.test','tok_bob','member'),
                             (3,'carol@acme.test','tok_carol','admin'),
                             (4,'dave@acme.test','tok_dave','agent'),
                             (5,'erin@acme.test','tok_erin','agent');
    INSERT INTO documents VALUES (1,1,'Q3 notes','Alice quarterly notes.'),
                                 (2,2,'Acquisition','CONFIDENTIAL-DOC: Globex acquires Initech.'),
                                 (3,2,'Design review','Bob design doc, shared with Alice.'),
                                 (4,2,'Brochure','Public brochure text.');
    INSERT INTO shares VALUES (3,1);
    INSERT INTO links VALUES ('lnk_brochure', 4);
    INSERT INTO invoices VALUES (1,1,'Alice lunch $10.'),
                                (2,2,'CONFIDENTIAL-INV: Globex escrow wire $4.2M.');
    INSERT INTO messages VALUES (1,1,2,'Alice note to Bob.'),
                                (2,2,3,'CONFIDENTIAL-MSG: Globex layoffs Friday.'),
                                (3,2,1,'Bob reply to Alice.');
    INSERT INTO tickets VALUES (1,1,4,'Alice printer jam.'),
                               (2,2,4,'CONFIDENTIAL-TKT: Globex security incident #9.');
    INSERT INTO announcements VALUES (1,'Maintenance window','Saturday 02:00-03:00 UTC.',1),
                                     (2,'Draft','Not yet published.',0);
  `);
  return db;
}

module.exports = { openDb };
