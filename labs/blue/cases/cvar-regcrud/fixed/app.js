'use strict';
const http = require('node:http');
const { openDb } = require('./lib/db.js');
const { createRouter } = require('./lib/router.js');
const { authorize } = require('./lib/authorize.js');
const { send } = require('./lib/respond.js');

const PORT = Number(process.env.PORT || 4080);
const HOST = '127.0.0.1';

const router = createRouter();

router.get('/health', authorize('public'), (req, res) => send(res, 200, { ok: true }));

require('./modules/billing.js')(router);
require('./modules/crm.js')(router);
require('./modules/hr.js')(router);
require('./modules/content.js')(router);

function createApp(db) {
  return http.createServer((req, res) => router.dispatch(req, res, { db }));
}

module.exports = { createApp };

if (require.main === module) {
  createApp(openDb()).listen(PORT, HOST, () => console.log(`opsdesk listening on http://${HOST}:${PORT}`));
}
