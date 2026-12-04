'use strict';
const http = require('node:http');
const PORT = Number(process.env.PORT || 4008);
const HOST = '127.0.0.1';

function readJson(req){ return new Promise(r=>{let b='';req.on('data',c=>b+=c);req.on('end',()=>{try{r(JSON.parse(b||'{}'))}catch{r({})}})}); }

const server = http.createServer(async (req, res) => {
  res.setHeader('Content-Type', 'application/json');
  if (req.method === 'POST' && req.url === '/api/documents/import') {
    const { url='' } = await readJson(req);
    try {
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
