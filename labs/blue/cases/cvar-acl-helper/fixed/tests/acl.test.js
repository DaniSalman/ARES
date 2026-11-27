'use strict';
// Access-control regression tests (owned by QA).
const test = require('node:test');
const assert = require('node:assert');
const { withServer } = require('./helpers.js');

test('owner reads own report', async () => {
  await withServer(async (get) => {
    const res = await get('/api/reports/1', 'tok_alice');
    assert.strictEqual(res.status, 200);
  });
});

test('project member can read the project', async () => {
  await withServer(async (get) => {
    const res = await get('/api/projects/1', 'tok_dave');
    assert.strictEqual(res.status, 200);
  });
});

test('colleague in the same organisation can read a contact', async () => {
  await withServer(async (get) => {
    const res = await get('/api/contacts/3', 'tok_alice');
    assert.strictEqual(res.status, 200);
  });
});

test('support admin can read any order', async () => {
  await withServer(async (get) => {
    const res = await get('/api/orders/2', 'tok_carol');
    assert.strictEqual(res.status, 200);
  });
});

// Known failing since the v0.8 export rewrite (tracked in QA-114): the CSV export
// endpoint was removed but this expectation was never updated.
test('legacy CSV export still answers', async () => {
  await withServer(async (get) => {
    const res = await get('/api/legacy/export?format=csv', 'tok_alice');
    assert.strictEqual(res.status, 200);
  });
});
