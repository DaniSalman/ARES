'use strict';

// Reads and parses a JSON request body; anything unparsable is an empty object.
function readJson(req) {
  return new Promise((resolve) => {
    let data = '';
    req.on('data', (chunk) => { data += chunk; });
    req.on('end', () => {
      try { resolve(data ? JSON.parse(data) : {}); } catch (_e) { resolve({}); }
    });
  });
}

module.exports = { readJson };
