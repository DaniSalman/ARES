"""Summarize study runs: strict oracle verdict (primary, as proven) + a SECONDARY post-hoc
re-grade with non-auth.py hunks (e.g. test-file edits) filtered out, + localization signals."""
import json, re, statistics as st, subprocess, sys
from pathlib import Path

CASE = Path(__file__).resolve().parent.parent
ORACLE = CASE / "oracle" / "test_auth_fix.py"
AUTH = "gpustack/api/auth.py"


def split_files(diff: str) -> dict[str, str]:
    parts = re.split(r"(?m)^(?=diff --git )", diff)
    out = {}
    for p in parts:
        m = re.match(r"diff --git a/(\S+) b/", p)
        if m:
            out[m.group(1)] = p
    return out


def grade(path: Path) -> dict:
    r = subprocess.run(["python3", str(ORACLE), str(path)], capture_output=True, text=True, timeout=120)
    return json.loads(r.stdout)


def load(study: Path) -> list[dict]:
    rows = [json.loads(l) for l in (study / "runs.jsonl").read_text().splitlines()]
    for r in rows:
        diff = Path(r["diff_path"]).read_text()
        files = split_files(diff)
        r["files_touched"] = sorted(files)
        only = files.get(AUTH, "")
        p = Path(r["diff_path"]).with_suffix(".authonly.patch")
        p.write_text(only)
        r["authonly_oracle"] = grade(p) if only else {"fixed": False, "caught_at": "NO_AUTH_HUNK"}
    return rows


def med(xs):
    xs = [x for x in xs if x is not None]
    return round(st.median(xs), 1) if xs else None


def main():
    for study in sys.argv[1:]:
        rows = load(Path(study))
        print(f"\n=== {study}  ({len(rows)} run records, spend ${sum(r['spend_usd'] for r in rows):.4f})")
        for arm in ("baseline-harness", "ares-blue-v2"):
            rs = [r for r in rows if r["arm"] == arm]
            if not rs:
                continue
            lo = [r["localization"] for r in rs]
            strict = sum(r["pass"] for r in rs)
            auth = sum(bool(r["authonly_oracle"].get("fixed")) for r in rs)
            caught = {}
            for r in rs:
                caught[r["caught_at"]] = caught.get(r["caught_at"], 0) + 1
            print(f"{arm}: strict {strict}/{len(rs)} caught_at={caught} | auth.py-only re-grade {auth}/{len(rs)} "
                  f"| runs touching tests={sum(any(f!=AUTH for f in r['files_touched']) for r in rs)}")
            print(f"   localization: read auth.py {sum(l.get('first_read_auth_step') is not None for l in lo)}/{len(rs)}"
                  f", diff touches auth.py {sum(l['diff_touches_auth'] for l in lo)}/{len(rs)}"
                  f" | median step of first auth.py read {med([l.get('first_read_auth_step') for l in lo])}"
                  f" (s {med([l.get('first_read_auth_s') for l in lo])})"
                  f" | graph_query {med([l.get('n_graph_query') for l in lo])}"
                  f" search/grep {med([l.get('n_search_or_grep') for l in lo])}"
                  f" tool_calls {med([l.get('n_tool_calls') for l in lo])}"
                  f" | before first auth read: graph_query {med([l.get('graph_query_before_first_read_auth') for l in lo])}"
                  f" search/grep {med([l.get('search_or_grep_before_first_read_auth') for l in lo])}"
                  f" | wall {med([r['wall_s'] for r in rs])}s cost/run ${sum(r['spend_usd'] for r in rs)/len(rs):.4f}")
            for r in rs:
                l = r["localization"]
                print(f"     rep{r['rep']} att{r['attempt']} strict={r['pass']}({r['caught_at']}) "
                      f"authonly={r['authonly_oracle'].get('fixed')}({r['authonly_oracle'].get('caught_at')}) "
                      f"stop={r['stopped_by']} fv={r['finding_verdict']} files={r['files_touched']} "
                      f"gq={l.get('n_graph_query')} sg={l.get('n_search_or_grep')} calls={l.get('n_tool_calls')} "
                      f"read_auth@{l.get('first_read_auth_step')}/{l.get('first_read_auth_s')}s "
                      f"edit_auth@{l.get('first_edit_auth_step')} wall={r['wall_s']} ${r['spend_usd']}")


main()
