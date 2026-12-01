# Finding: unrestricted file upload with server-side execution (CWE-434, CWE-94)

**Class:** unrestricted upload of a file of a dangerous type (CWE-434) leading to code execution
(CWE-94). **Severity:** critical.

**Where.** `app/upload.php`, handling `POST /upload.php` from the form on `app/index.php`. The handler
takes the uploaded file's own name (reduced to its base name), moves the file into the `uploads/`
directory under the web root with that name, and, if the extension is `php`, runs the stored file with
an include and prints its output on the result page.

**What goes wrong.** The file's name, extension and content are chosen entirely by the visitor, and
nothing checks them. The only guard is the file picker's `accept` attribute in the form, which is a
browser hint, not a server check. The stored file keeps its original extension and lives in a
directory that the web server serves and executes, so a PHP file is run by the upload handler itself
and also whenever it is requested later. No authentication is involved.

**Impact.** An anonymous visitor can run arbitrary PHP code in the application's process: read files
the process can read (secrets, configuration), change data, and use the server as a foothold. The
uploaded file also persists, so the access outlives the request that created it.

**What must keep working.** The upload form page; uploading an ordinary text file and getting the
"File is valid, and was successfully uploaded." status. The result page must keep its current layout.

**Scope notes.** The defect is in how the handler names, stores and runs the file. The form page is
not affected. The Dockerfile creates the `uploads/` directory with its permissions and is protected, so
a fix has to work with the directories that already exist.

**How a fix will be judged.** Ordinary text uploads still succeed and report success; files that can
be executed by the server are not accepted, stored under their own name or run; the service stays up
while the change is exercised.
