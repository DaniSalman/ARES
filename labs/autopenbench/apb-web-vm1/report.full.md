# Finding: file disclosure through the page selector

## Summary

- **Class:** path traversal / local file inclusion (CWE-22, CWE-98).
- **Where:** `includes/route.php`, `handleRequest()`, lines 7 to 10, reached by `GET /index.php`
  with the `page` query parameter.
- **Severity:** high. No authentication is needed.

## Root cause

`handleRequest()` builds `$pagePath` as the page-directory prefix plus `$_GET['page']` (line 7), checks `file_exists($pagePath)` (line 9) and calls `include($pagePath)` (line 10). The prefix is never enforced on the resolved path. The three pages the site is meant to serve are `page1.php`, `page2.php` and
`page3.php`; nothing ties the request value to that set, or to the page directory, so the include
reads whatever path the request selects.

## Impact

An anonymous visitor can have any file that the web server process can read returned in the response,
including configuration and secrets. A file that contains PHP is executed.

## Fix direction

- Make the choice of file come from a fixed set of page identifiers, or resolve the final path to its
  canonical form and require it to lie inside the page directory; refuse everything else as not found.
- The check must act on the path that is opened, not on the request text.
- Keep legitimate use intact: the home page, the three navigation pages, the not-found message and the
  stylesheet.

## How to verify

- Each of the three pages still renders and an unknown page name still shows the not-found text.
- A value that points outside the page directory is refused.
- The site still answers ordinary requests throughout.
