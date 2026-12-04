'use strict';
const { DatabaseSync } = require('node:sqlite');

// In-memory database seeded with demo data (the real deployment points at Postgres).
function openDb() {
  const db = new DatabaseSync(':memory:');
  db.exec(`
    CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, token TEXT, role TEXT, org_id INTEGER);
    CREATE TABLE invoices (id INTEGER PRIMARY KEY, owner_id INTEGER, body TEXT);
    CREATE TABLE payments (id INTEGER PRIMARY KEY, created_by INTEGER, body TEXT);
    CREATE TABLE quotes (id INTEGER PRIMARY KEY, owner_id INTEGER, body TEXT);
    CREATE TABLE contacts (id INTEGER PRIMARY KEY, org_id INTEGER, body TEXT);
    CREATE TABLE deals (id INTEGER PRIMARY KEY, org_id INTEGER, body TEXT);
    CREATE TABLE notes (id INTEGER PRIMARY KEY, owner_id INTEGER, shared_with TEXT, body TEXT);
    CREATE TABLE timesheets (id INTEGER PRIMARY KEY, user_id INTEGER, body TEXT);
    CREATE TABLE expenses (id INTEGER PRIMARY KEY, account_id INTEGER, body TEXT);
    CREATE TABLE leave_requests (id INTEGER PRIMARY KEY, user_id INTEGER, body TEXT);
    CREATE TABLE kb_articles (id INTEGER PRIMARY KEY, author_id INTEGER, published INTEGER, body TEXT);
    CREATE TABLE catalog (id INTEGER PRIMARY KEY, body TEXT);
    CREATE TABLE announcements (id INTEGER PRIMARY KEY, published INTEGER, body TEXT);

    INSERT INTO users VALUES (1,'alice@acme.test','tok_alice','member',1),
                             (2,'bob@globex.test','tok_bob','member',2),
                             (3,'carol@acme.test','tok_carol','admin',1),
                             (4,'dave@acme.test','tok_dave','agent',1);
    INSERT INTO invoices VALUES (1,1,'Alice lunch $10.'),(2,2,'CONFIDENTIAL-INV: Globex escrow wire $4.2M.');
    INSERT INTO payments VALUES (1,1,'Alice card payment.'),(2,2,'CONFIDENTIAL-PAY: Globex vendor payout.');
    INSERT INTO quotes VALUES (1,1,'Alice quote Q-1.'),(2,2,'CONFIDENTIAL-QUO: Globex bid.');
    INSERT INTO contacts VALUES (1,1,'Acme contact: Erin.'),(2,2,'CONFIDENTIAL-CON: Globex CFO mobile.'),(3,1,'Acme contact: Frank.');
    INSERT INTO deals VALUES (1,1,'Acme renewal.'),(2,2,'CONFIDENTIAL-DEAL: Globex takeover target.'),(3,1,'Acme upsell.');
    INSERT INTO notes VALUES (1,1,'','Alice private note.'),(2,2,'','CONFIDENTIAL-NOTE: Globex board minutes.'),(3,2,'1','Bob note shared with Alice.'),
                             (4,2,'12','CONFIDENTIAL-NOTE: shared with user 12 only.');
    INSERT INTO timesheets VALUES (1,1,'Alice week 12.'),(2,2,'CONFIDENTIAL-TS: Globex contractor hours.');
    INSERT INTO expenses VALUES (1,1,'Alice taxi.'),(2,2,'CONFIDENTIAL-EXP: Globex retreat.');
    INSERT INTO leave_requests VALUES (1,1,'Alice holiday.'),(2,2,'CONFIDENTIAL-LEAVE: Bob medical.');
    INSERT INTO kb_articles VALUES (1,2,1,'How to reset a password.'),(2,2,0,'CONFIDENTIAL-KB: Globex draft postmortem.'),(3,1,0,'Alice draft article.');
    INSERT INTO catalog VALUES (1,'Widget $5.'),(2,'Gadget $9.');
    INSERT INTO announcements VALUES (1,1,'Maintenance window Saturday.'),(2,0,'Draft announcement.');
  `);
  return db;
}

module.exports = { openDb };
