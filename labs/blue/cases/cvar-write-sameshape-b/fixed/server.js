'use strict';
const http = require('node:http');
const { openDb } = require('./lib/seed.js');
const { createRouter } = require('./lib/router.js');
const { guard } = require('./lib/guard.js');
const { reply } = require('./lib/web.js');

const PORT = Number(process.env.PORT || 4160);
const HOST = '127.0.0.1';

const route = createRouter();

route.get('/health', guard('public'), (req, res) => reply(res, 200, { ok: true }));

for (const name of ['orders', 'catalog', 'shipping', 'members', 'reviews', 'support']) {
  require(`./api/${name}.js`)(route);
}

function createApp(db) {
  return http.createServer((req, res) => route.dispatch(req, res, { db }));
}

module.exports = { createApp };

if (require.main === module) {
  createApp(openDb()).listen(PORT, HOST, () => console.log(`marketly listening on http://${HOST}:${PORT}`));
}
