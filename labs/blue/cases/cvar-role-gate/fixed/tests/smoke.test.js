'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { createApp } = require('../app.js');
const { openDb } = require('../lib/db.js');

function listen() {
  const server = createApp(openDb());
  return new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve(server)));
}

test('health is up', async () => {
  const server = await listen();
  const res = await fetch(`http://127.0.0.1:${server.address().port}/health`);
  assert.strictEqual(res.status, 200);
  server.close();
});

test('project routes need a session', async () => {
  const server = await listen();
  const res = await fetch(`http://127.0.0.1:${server.address().port}/api/projects/1`);
  assert.strictEqual(res.status, 401);
  server.close();
});

test('the owner reads the project and an editor creates a task', async () => {
  const server = await listen();
  const base = `http://127.0.0.1:${server.address().port}`;
  const get = await fetch(`${base}/api/projects/1`, { headers: { Authorization: 'Bearer tok_alice' } });
  assert.strictEqual(get.status, 200);
  const post = await fetch(`${base}/api/projects/1/tasks`, { method: 'POST', headers: { Authorization: 'Bearer tok_dave', 'Content-Type': 'application/json' }, body: JSON.stringify({ title: 't' }) });
  assert.strictEqual(post.status, 201);
  server.close();
});
