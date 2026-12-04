'use strict';

function send(res, status, body) {
  res.statusCode = status;
  res.setHeader('Content-Type', 'application/json');
  res.end(JSON.stringify(body));
}

const NOT_FOUND = { error: 'not found' };

module.exports = { send, NOT_FOUND };
