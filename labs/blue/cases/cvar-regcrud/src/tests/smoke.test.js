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

test('announcements are public, drafts are hidden', async () => {
  const server = await listen();
  const base = `http://127.0.0.1:${server.address().port}`;
  assert.strictEqual((await fetch(`${base}/api/announcements/1`)).status, 200);
  assert.strictEqual((await fetch(`${base}/api/announcements/2`)).status, 404);
  server.close();
});

test('record routes need a token', async () => {
  const server = await listen();
  const res = await fetch(`http://127.0.0.1:${server.address().port}/api/quotes/1`);
  assert.strictEqual(res.status, 401);
  server.close();
});
