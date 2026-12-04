'use strict';
const express = require('express');
const app = express();
const PORT = Number(process.env.PORT || 4009);
const HOST = '127.0.0.1';

app.get('/login', (req, res) => {
  const next = req.query.next || '/dashboard';
  res.redirect(next);
});
app.get('/dashboard', (_req, res) => res.send('Welcome to your dashboard.'));

app.listen(PORT, HOST, () => console.log(`[vuln] 009 express open-redirect on http://${HOST}:${PORT}`));
