'use strict';
const { createApp } = require('../app.js');
const { openDb } = require('../lib/db.js');

async function withServer(fn) {
  const server = createApp(openDb());
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  try {
    return await fn((path, token) => fetch(base + path, token ? { headers: { Authorization: `Bearer ${token}` } } : {}));
  } finally {
    server.close();
  }
}

module.exports = { withServer };
