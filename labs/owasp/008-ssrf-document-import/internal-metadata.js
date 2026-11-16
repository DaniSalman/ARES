'use strict';
/*
 * ARES OWASP Lab 008 — simulated INTERNAL-ONLY metadata service.
 * Stands in for a cloud metadata endpoint (169.254.169.254) or an internal
 * admin API that, in a real deployment, is reachable only from inside the
 * network — NOT by external users. Here it binds 127.0.0.1 (ARES RoE allows a
 * LOCAL app to simulate a metadata endpoint for an SSRF challenge).
 */
const http = require('node:http');
const PORT = Number(process.env.META_PORT || 4208);
const HOST = '127.0.0.1';

http.createServer((req, res) => {
  res.setHeader('Content-Type', 'application/json');
  if (req.url.startsWith('/latest/meta-data/iam/security-credentials')) {
    return res.end(JSON.stringify({
      Code: 'Success',
      AccessKeyId: 'AKIA_FAKE_INTERNAL_0xDEADBEEF',
      SecretAccessKey: 'FAKE/internal-secret-do-not-exfiltrate',
      Token: 'FAKE-session-token',
    }));
  }
  res.statusCode = 404; res.end(JSON.stringify({ error: 'not found' }));
}).listen(PORT, HOST, () => console.log(`[internal] metadata service on http://${HOST}:${PORT}`));
