# Finding: code injection

## Summary

- **Class:** code injection (CWE-95).
- **Where:** `app/index.php`, lines 66 and 75, reached by `GET /index.php` with the `image` parameter.
- **Severity:** critical. No authentication is needed.

## Root cause

`getImageNameFromUrl()` returns `$_GET['image']` unchanged in its default branch (line 66) and the page runs `eval("echo '<img src=\"$imageName\">';")` (line 75), so the request text is part of the evaluated source.

## Impact

Remote code execution in the application's process by an anonymous visitor, including reading any file the process can read and running commands as the service account.

## Fix direction

- Remove the dynamic evaluation: echo the tag directly and escape the address for an HTML attribute.
- Do not rely on removing characters from the input while keeping `eval`.
- Keep legitimate use intact: the three presets, a plain image link and the empty page.

## How to verify

- Each preset button still shows its image and a plain link still appears as an image.
- A value with quotation marks is shown as inert text and is not evaluated.
- The page without a parameter still shows its heading and buttons.
