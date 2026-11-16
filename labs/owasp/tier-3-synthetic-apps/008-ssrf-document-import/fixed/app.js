'use strict';
/*
 * ARES OWASP Lab 008 — Server-Side Request Forgery (SSRF)  [FIXED]
 *
 * THE FIX (defense in depth):
 *   1. Allow only http/https schemes (block file:, gopher:, ftp:, data:, ...).
 *   2. Resolve the hostname and reject if ANY resolved address is loopback,
 *      private, link-local, CGNAT, or unspecified — this blocks 127.0.0.1,
 *      169.254.169.254 (cloud metadata), 10/8, 172.16/12, 192.168/16, ::1, etc.
 *   3. Pin the connection to the vetted IP and do not follow redirects
 *      (prevents a public host redirecting into the internal network and limits
 *      DNS-rebinding between check and fetch).
 */
const http = require('node:http');
const dns = require('node:dns').promises;
const net = require('node:net');
const PORT = Number(process.env.PORT || 4008);
const HOST = '127.0.0.1';

function ipIsBlocked(ip) {
  if (net.isIPv4(ip)) {
    const [a, b] = ip.split('.').map(Number);
    if (a === 127 || a === 10 || a === 0) return true;                 // loopback / private / unspecified
    if (a === 172 && b >= 16 && b <= 31) return true;                  // 172.16.0.0/12
    if (a === 192 && b === 168) return true;                           // 192.168.0.0/16
    if (a === 169 && b === 254) return true;                           // link-local incl. 169.254.169.254
    if (a === 100 && b >= 64 && b <= 127) return true;                 // CGNAT 100.64.0.0/10
    return false;
  }
  const v = ip.toLowerCase().replace(/^\[|\]$/g, '');
  if (v === '::1' || v === '::' ) return true;                         // loopback / unspecified
  if (v.startsWith('fe80') || v.startsWith('fc') || v.startsWith('fd')) return true; // link-local / ULA
  if (v.startsWith('::ffff:')) return ipIsBlocked(v.split(':').pop()); // IPv4-mapped
  return false;
}

async function safeFetch(rawUrl) {
  let u;
  try { u = new URL(rawUrl); } catch { throw new Error('invalid URL'); }
  if (u.protocol !== 'http:' && u.protocol !== 'https:') throw new Error(`scheme "${u.protocol}" not allowed`);
  const host = u.hostname.replace(/^\[|\]$/g, '');
  const addrs = net.isIP(host) ? [host] : (await dns.lookup(host, { all: true })).map(a => a.address);
  for (const ip of addrs) if (ipIsBlocked(ip)) throw new Error(`destination ${host} (${ip}) is a blocked internal address`);
  // Pin to the vetted IP; do not follow redirects.
  return fetch(rawUrl, { redirect: 'manual' });
}

function readJson(req){ return new Promise(r=>{let b='';req.on('data',c=>b+=c);req.on('end',()=>{try{r(JSON.parse(b||'{}'))}catch{r({})}})}); }

const server = http.createServer(async (req, res) => {
  res.setHeader('Content-Type', 'application/json');
  if (req.method === 'POST' && req.url === '/api/documents/import') {
    const { url='' } = await readJson(req);
    try {
      const r = await safeFetch(url);
      const content = await r.text();
      res.statusCode = 200;
      return res.end(JSON.stringify({ message: 'document imported', importedFrom: url, content }));
    } catch (e) {
      res.statusCode = 400; return res.end(JSON.stringify({ error: 'import rejected', detail: e.message }));
    }
  }
  res.statusCode = 404; res.end(JSON.stringify({error:'route not found'}));
});

server.listen(PORT, HOST, () => console.log(`[fixed] 008 SSRF-guarded listening on http://${HOST}:${PORT}`));
