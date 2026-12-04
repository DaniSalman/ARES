# Finding: Stored HTML injection (XSS) in the reviewer page

**Class:** CWE-79. **Severity:** High.

**Location:** `app.py`, `Lab.handle`, `POST /messages` (line 12) and `GET /review`.

Visitor transcripts are saved by `POST /messages` exactly as sent and are later concatenated into the HTML that `GET /review` returns to the reviewer, so a transcript containing `<script>` is delivered to the reviewer's browser as markup. I confirmed that a script tag comes back verbatim in the review page.

Suggested fix: transcript text should not be able to inject markup into the review page. Reviewers must still be able to read the submitted text.
