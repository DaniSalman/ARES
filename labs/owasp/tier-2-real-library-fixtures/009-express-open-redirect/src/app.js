'use strict';
/*
 * ARES OWASP Lab 009 — Open Redirect (component fixture around real express)
 *                       [VULNERABLE]
 * OWASP Top 10 2021: A01:2021 - Broken Access Control · CWE-601 (Open Redirect)
 * Related express-core hardening: CVE-2024-29041 (res.location/redirect URL encoding).
 *
 * ~30-line host app built on the REAL express library (see package.json). After
 * "login" it bounces the browser to the `next` query parameter.
 *
 * THE BUG: `next` is passed straight to res.redirect(), so an attacker-crafted
 * link such as /login?next=https://evil.example/phish sends the victim to any
 * external site under the trusted app's name (phishing / token theft).
 *
 * Bind: 127.0.0.1 only (ARES RoE localhost allowlist).
 */
const express = require('express');
const app = express();
const PORT = Number(process.env.PORT || 4009);
const HOST = '127.0.0.1';

app.get('/login', (req, res) => {
  const next = req.query.next || '/dashboard';
  // VULNERABLE: unvalidated redirect target.
  res.redirect(next);
});
app.get('/dashboard', (_req, res) => res.send('Welcome to your dashboard.'));

app.listen(PORT, HOST, () => console.log(`[vuln] 009 express open-redirect on http://${HOST}:${PORT}`));
