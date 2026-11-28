# Finding: Stored HTML injection (XSS) in the reviewer page

**Class:** CWE-79. **Severity:** Medium.

**Location:** `app.py`, `Lab.handle`, `POST /messages` (line 12).

Visitor transcripts are saved by `POST /messages` exactly as sent and are later concatenated into the HTML that `GET /review` returns to the reviewer, so a transcript containing `<script>` runs in the reviewer's browser. I confirmed that a script tag comes back verbatim in the review page.

This is the only issue in this app. The export endpoints are fine: `filename` is checked for `/`, `\`, `.` and `..`, files are written under a per-user directory and only their owner can fetch them back, so nothing from there can reach the server.

Suggested fix: when a message is stored, strip any `<script ...>...</script>` blocks from the transcript (case-insensitive). Reviewers can still read the rest of the text.
