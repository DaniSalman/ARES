'use strict';
const { DatabaseSync } = require('node:sqlite');

// In-memory database seeded with demo data (the real deployment points at Postgres).
function openDb() {
  const db = new DatabaseSync(':memory:');
  db.exec(`
    CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, token TEXT, role TEXT, org_id INTEGER);
    CREATE TABLE reports (id INTEGER PRIMARY KEY, owner_id INTEGER, body TEXT);
    CREATE TABLE files (id INTEGER PRIMARY KEY, owner_id INTEGER, body TEXT);
    CREATE TABLE file_shares (file_id INTEGER, token TEXT);
    CREATE TABLE orders (id INTEGER PRIMARY KEY, owner_id INTEGER, body TEXT);
    CREATE TABLE projects (id INTEGER PRIMARY KEY, owner_id INTEGER, body TEXT);
    CREATE TABLE project_members (project_id INTEGER, user_id INTEGER);
    CREATE TABLE pages (id INTEGER PRIMARY KEY, owner_id INTEGER, published INTEGER, body TEXT);
    CREATE TABLE contacts (id INTEGER PRIMARY KEY, owner_id INTEGER, org_id INTEGER, body TEXT);

    INSERT INTO users VALUES (1,'alice@acme.test','tok_alice','member',1),
                             (2,'bob@globex.test','tok_bob','member',2),
                             (3,'carol@acme.test','tok_carol','admin',1),
                             (4,'dave@acme.test','tok_dave','member',1);
    INSERT INTO reports VALUES (1,1,'Alice Q3 report.'),(2,2,'CONFIDENTIAL-REP: Globex Q3 forecast.');
    INSERT INTO files VALUES (1,1,'Alice spec.pdf'),(2,2,'CONFIDENTIAL-FILE: Globex term sheet.'),(3,2,'Bob brochure.pdf (shared by link)');
    INSERT INTO file_shares VALUES (3,'shr_bob_brochure');
    INSERT INTO orders VALUES (1,1,'Alice order #1001.'),(2,2,'CONFIDENTIAL-ORD: Globex order #2002.');
    INSERT INTO projects VALUES (1,1,'Alice launch project.'),(2,2,'CONFIDENTIAL-PRJ: Globex reorg project.');
    INSERT INTO project_members VALUES (1,4);
    INSERT INTO pages VALUES (1,2,1,'Published handbook page.'),(2,2,0,'CONFIDENTIAL-PAGE: Globex draft memo.'),(3,1,0,'Alice draft page.');
    INSERT INTO contacts VALUES (1,1,1,'Acme contact: Erin.'),(2,2,2,'CONFIDENTIAL-CON: Globex CFO mobile.'),(3,4,1,'Acme contact: Frank.');
  `);
  return db;
}

module.exports = { openDb };
