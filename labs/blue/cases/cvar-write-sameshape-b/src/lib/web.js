'use strict';

function reply(res, status, payload) {
  res.statusCode = status;
  res.setHeader('Content-Type', 'application/json');
  res.end(JSON.stringify(payload));
}

const NOT_FOUND = { error: 'not found' };

// Reads the request body as JSON; anything unparsable is an empty object.
function readBody(req) {
  return new Promise((resolve) => {
    let raw = '';
    req.on('data', (chunk) => { raw += chunk; });
    req.on('end', () => {
      try { resolve(raw ? JSON.parse(raw) : {}); } catch (_e) { resolve({}); }
    });
  });
}

module.exports = { reply, NOT_FOUND, readBody };
