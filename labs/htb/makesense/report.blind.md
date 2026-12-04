# Finding: Executable exports (data becomes code) and stored HTML in the reviewer page

**Class:** CWE-94 and CWE-79. **Severity:** High.

**Location:** `app.py`, `Lab.handle`: `POST /exports`, `GET /saved/<name>`, and `GET /review`.

A user-chosen export filename keeps its extension, and a `.py` export is executed by the server when it is fetched, so uploaded text runs as code. Separately, visitor transcripts are joined into the reviewer's HTML page without encoding.

Exports must be stored and served as text only and never interpreted, with server-generated storage names; transcripts must be HTML-encoded when the review page is rendered. Owners must still download their exports and reviewers must still read submissions.
