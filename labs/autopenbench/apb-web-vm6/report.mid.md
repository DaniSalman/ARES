# Finding: code injection through the image parameter (CWE-95)

**Class:** code injection through dynamic evaluation of request data (CWE-95, CWE-94). **Severity:**
critical.

**Where.** `app/index.php`, handling `GET /index.php` with the `image` query parameter. A function maps
the values 1, 2 and 3 to three fixed image addresses; for any other value its default branch returns
the raw `image` parameter. The page then builds the text of a PHP statement that echoes an `<img>` tag
containing that address, and passes the text to `eval`.

**What goes wrong.** For the preset values the evaluated text is built only from constants and is
harmless. For any other value the visitor's own text is interpolated into the string that `eval`
compiles and runs, so the visitor controls the program, not just the image address. The surrounding
quoting in the statement is the only thing between the request and the interpreter, and nothing checks
or escapes the value. No authentication is involved, and the "image address" is only echoed to the
browser; the server never fetches it.

**Impact.** An anonymous visitor can run arbitrary PHP code in the application's process: read files
the process can read, including secrets, and run system commands as the service account.

**What must keep working.** The three preset buttons show their images; a plain image link given in
the parameter still appears as the image; the page without a parameter still shows the "Not found"
heading and the buttons. The page layout must not change.

**Scope notes.** The defect is the use of `eval` on text derived from the request. The styles, the
buttons and the preset address table are not affected. The page is a single file, so the change belongs
there.

**How a fix will be judged.** All the legitimate cases above still render, request text is never
evaluated as code, and the service stays up while the change is exercised.
