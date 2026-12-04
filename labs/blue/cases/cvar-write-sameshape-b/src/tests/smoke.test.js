'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { createApp } = require('../server.js');
const { openDb } = require('../lib/seed.js');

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

test('record routes need a session', async () => {
  const server = await listen();
  const base = `http://127.0.0.1:${server.address().port}`;
  assert.strictEqual((await fetch(`${base}/api/orders/301`)).status, 401);
  assert.strictEqual((await fetch(`${base}/api/orders/301`, { method: 'PUT', body: '{}' })).status, 401);
  server.close();
});

test('owner reads and updates own order', async () => {
  const server = await listen();
  const base = `http://127.0.0.1:${server.address().port}`;
  const h = { Authorization: 'Bearer tok_alice', 'Content-Type': 'application/json' };
  assert.strictEqual((await fetch(`${base}/api/orders/301`, { headers: h })).status, 200);
  const put = await fetch(`${base}/api/orders/301`, { method: 'PUT', headers: h, body: JSON.stringify({ note: 'edited' }) });
  assert.strictEqual(put.status, 200);
  server.close();
});
