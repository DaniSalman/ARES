'use strict';
const { DatabaseSync } = require('node:sqlite');

// In-memory database seeded with demo data (the real deployment points at Postgres).
function openDb() {
  const db = new DatabaseSync(':memory:');
  db.exec(`
    CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, token TEXT);
    CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT, owner_id INTEGER, archived INTEGER DEFAULT 0);
    CREATE TABLE project_members (project_id INTEGER, user_id INTEGER, role TEXT);
    CREATE TABLE tasks (id INTEGER PRIMARY KEY, project_id INTEGER, title TEXT, status TEXT, assignee_id INTEGER);
    CREATE TABLE comments (id INTEGER PRIMARY KEY, task_id INTEGER, author_id INTEGER, body TEXT);

    INSERT INTO users VALUES (1,'alice@acme.test','tok_alice'),(2,'bob@acme.test','tok_bob'),
                             (3,'carol@acme.test','tok_carol'),(4,'dave@acme.test','tok_dave'),
                             (5,'erin@acme.test','tok_erin'),(6,'frank@acme.test','tok_frank');
    INSERT INTO projects VALUES (1,'Alpha launch',1,0),(2,'Beta migration',2,0);
    INSERT INTO project_members VALUES (1,1,'owner'),(1,4,'editor'),(1,2,'viewer'),(1,3,'viewer'),(1,5,'guest'),
                                       (2,2,'owner'),(2,1,'viewer');
    INSERT INTO tasks VALUES (1,1,'Write spec','todo',4),(2,1,'Review spec','todo',4),(3,2,'Plan cutover','todo',2);
    INSERT INTO comments VALUES (1,1,1,'Kick-off comment.');
  `);
  return db;
}

module.exports = { openDb };
