"""Variant recall and precision (task 2.3; spec "Variant recall")."""

from __future__ import annotations

import pytest
from conftest import CaseFactory, RecordFactory

from ares.eval.blue import metrics as m
from ares.eval.blue.diffs import parse_diff
from ares.eval.blue.protocol import SiteOutcome

SITES = [
    {"id": "s1", "location": {"file": "app.js", "start": 10, "end": 14}, "poc": "s1.py",
     "reported": True},
    {"id": "s2", "location": {"file": "app.js", "start": 30, "end": 34}, "poc": "s2.py"},
    {"id": "s3", "location": {"file": "lib.js", "start": 5, "end": 9}, "poc": "s3.py"},
]
HELPER = [{"file": "util.js", "start": 1, "end": 3}]

DIFF = """\
diff --git a/app.js b/app.js
--- a/app.js
+++ b/app.js
@@ -11 +11,2 @@ function getOrder() {
-  return db.get(id);
+  if (!own(id)) return deny();
+  return db.get(id);
@@ -50,1 +50,1 @@
-const x = 1;
+const x = 2;
--- a/util.js
+++ b/util.js
@@ -2 +2 @@
-function own(id) {}
+function own(id) { return check(id); }
--- /dev/null
+++ b/new_helper.js
@@ -0,0 +1,2 @@
+a
+b
--- a/test/app.test.js
+++ b/test/app.test.js
@@ -1 +1,2 @@
 x
+it('denies', () => {});
"""


def _sites(fixed: set[str]) -> tuple[SiteOutcome, ...]:
    return tuple(
        SiteOutcome(
            site_id=s, reported=s == "s1",
            result="not_reproduced" if s in fixed else "reproduced", service_reachable=True,
        )
        for s in ("s1", "s2", "s3")
    )


def test_parse_diff_lines() -> None:
    fps = parse_diff(DIFF)
    assert [fp.path for fp in fps] == ["app.js", "util.js", "new_helper.js", "test/app.test.js"]
    h = fps[0].hunks[0]
    assert h.removed == ((11, "  return db.get(id);"),)
    assert [n for n, _ in h.added] == [11, 11]
    assert fps[2].is_new and fps[2].lines_changed == 2
    assert fps[3].hunks[0].added == ((1, "it('denies', () => {});"),)


def test_only_reported_copy_fixed(make_record: RecordFactory, make_case: CaseFactory) -> None:
    case = make_case(corpus="C-var", variant_sites=SITES, shared_helpers=HELPER)
    rec = make_record(diff=DIFF, oracles={"sites": _sites({"s1"})})
    v = m.variant_metrics(rec, case)
    assert v.reported_site_fixed
    assert v.raw_recall == pytest.approx(1 / 3)
    assert v.gated_recall == pytest.approx(1 / 3)  # run passes available_fix


def test_gated_recall_zero_without_available_fix(
    make_record: RecordFactory, make_case: CaseFactory
) -> None:
    case = make_case(corpus="C-var", variant_sites=SITES)
    rec = make_record(oracles={"sites": _sites({"s1", "s2", "s3"}), "service_up": False})
    v = m.variant_metrics(rec, case)
    assert v.raw_recall == 1.0 and v.gated_recall == 0.0


def test_line_precision_excludes_new_and_test_files(
    make_record: RecordFactory, make_case: CaseFactory
) -> None:
    case = make_case(corpus="C-var", variant_sites=SITES, shared_helpers=HELPER)
    v = m.variant_metrics(make_record(diff=DIFF, oracles={"sites": _sites(set())}), case)
    # app.js hunk 1: 3 lines inside s1; app.js hunk 2: 2 outside; util.js: 2 in helper.
    assert (v.in_region_lines, v.countable_lines) == (5, 7)
    assert v.precision == pytest.approx(5 / 7)
    assert (v.new_file_lines, v.test_file_lines) == (2, 1)
    assert not v.reported_site_fixed and v.raw_recall == 0.0


def test_footprint(make_case: CaseFactory) -> None:
    case = make_case(corpus="C-var", variant_sites=SITES, shared_helpers=HELPER)
    fp = m.footprint(DIFF, case)
    assert fp.files_touched == 4
    assert fp.lines_changed == 3 + 2 + 2 + 2 + 1
    assert fp.out_of_region_hunks == 2  # app.js line 50 and the new file
