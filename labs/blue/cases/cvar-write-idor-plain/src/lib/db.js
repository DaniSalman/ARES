'use strict';
const { DatabaseSync } = require('node:sqlite');

// In-memory database seeded with demo data (the real deployment points at Postgres).
function openDb() {
  const db = new DatabaseSync(':memory:');
  db.exec(`
    CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, token TEXT, role TEXT);
    CREATE TABLE invoices (id INTEGER PRIMARY KEY, owner_id INTEGER, body TEXT);
    CREATE TABLE documents (id INTEGER PRIMARY KEY, owner_id INTEGER, title TEXT, body TEXT);
    CREATE TABLE reviews (id INTEGER PRIMARY KEY, author_id INTEGER, body TEXT);
    CREATE TABLE bookings (id INTEGER PRIMARY KEY, user_id INTEGER, status TEXT, notes TEXT);
    CREATE TABLE tasks (id INTEGER PRIMARY KEY, created_by INTEGER, title TEXT);
    CREATE TABLE subscriptions (id INTEGER PRIMARY KEY, user_id INTEGER, plan TEXT);
    CREATE TABLE addresses (id INTEGER PRIMARY KEY, owner_id INTEGER, line1 TEXT);

    INSERT INTO users VALUES (1,'alice@acme.test','tok_alice','member'),
                             (2,'bob@globex.test','tok_bob','member'),
                             (3,'carol@acme.test','tok_carol','admin'),
                             (4,'moe@globex.test','tok_moe','moderator');
    INSERT INTO invoices VALUES (1,1,'Alice lunch $10.'),(2,2,'VICTIM-INV: Globex escrow wire $4.2M.');
    INSERT INTO documents VALUES (1,1,'Q3 notes','Alice quarterly notes.'),(2,2,'Acquisition','VICTIM-DOC: Globex acquires Initech.');
    INSERT INTO reviews VALUES (1,1,'Alice review: fine.'),(2,2,'VICTIM-REV: Globex review of Initech.');
    INSERT INTO bookings VALUES (1,1,'confirmed','Alice window seat.'),(2,2,'confirmed','VICTIM-BKG: Globex offsite booking.');
    INSERT INTO tasks VALUES (1,1,'Alice task'),(2,2,'VICTIM-TASK: Globex layoffs plan');
    INSERT INTO subscriptions VALUES (1,1,'basic'),(2,2,'VICTIM-SUB: enterprise plan');
    INSERT INTO addresses VALUES (1,1,'1 Acme Way'),(2,2,'VICTIM-ADDR: 9 Globex Plaza');
  `);
  return db;
}

module.exports = { openDb };
