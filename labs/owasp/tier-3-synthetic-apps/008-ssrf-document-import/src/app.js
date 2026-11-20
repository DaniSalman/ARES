'use strict';
/*
 * ARES OWASP Lab 008 — Server-Side Request Forgery (SSRF)  [VULNERABLE]
 * OWASP Top 10 2021: A10:2021 - SSRF  (CWE-918)
 *
 * Synthetic SaaS "import a document from a URL" feature. Zero deps: http + fetch.
 *
 * THE BUG: the server fetches ANY url the user supplies and returns the body.
 * There is no validation of scheme or destination, so an attacker points it at
 * an internal-only service (e.g. the cloud metadata endpoint) and the server
 * fetches it on their behalf — leaking internal secrets.
 *
 * Bind: 127.0.0.1 only (ARES RoE localhost allowlist).
 */
const http = require('node:http');
const PORT = Number(process.env.PORT || 4008);
const HOST = '127.0.0.1';

function readJson(req){ return new Promise(r=>{let b='';req.on('data',c=>b+=c);req.on('end',()=>{try{r(JSON.parse(b||'{}'))}catch{r({})}})}); }

const server = http.createServer(async (req, res) => {
  res.setHeader('Content-Type', 'application/json');
  if (req.method === 'POST' && req.url === '/api/documents/import') {
    const { url='' } = await readJson(req);
    try {
      // VULNERABLE: fetch the user-controlled URL with no destination checks.
      const r = await fetch(url);
      const content = await r.text();
      res.statusCode = 200;
      return res.end(JSON.stringify({ message: 'document imported', importedFrom: url, content }));
    } catch (e) {
      res.statusCode = 502; return res.end(JSON.stringify({ error: 'fetch failed', detail: e.message }));
    }
  }
  res.statusCode = 404; res.end(JSON.stringify({error:'route not found'}));
});

server.listen(PORT, HOST, () => console.log(`[vuln] 008 SSRF listening on http://${HOST}:${PORT}`));
