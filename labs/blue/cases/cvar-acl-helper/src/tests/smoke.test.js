'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { withServer } = require('./helpers.js');

test('health is up', async () => {
  await withServer(async (get) => {
    assert.strictEqual((await get('/health')).status, 200);
  });
});

test('record routes need a token', async () => {
  await withServer(async (get) => {
    assert.strictEqual((await get('/api/reports/1')).status, 401);
  });
});
