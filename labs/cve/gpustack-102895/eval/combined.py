"""EXPLORATORY combined table: per (model, arm), strict + auth-only pass under the FIXED oracle and the
OLD (v1 frozen) oracle side by side, failure stages, localization. Re-grades every diff from its patch file.
Infra-error records (e.g. provider 429 / no credits) are excluded from n and counted separately."""
import json, re, statistics as st, subprocess, sys
from pathlib import Path

CASE = Path(__file__).resolve().parent.parent
O_NEW = CASE / "oracle" / "test_auth_fix.py"
O_OLD = CASE / "oracle" / "test_auth_fix_v1_frozen.py"
RES = CASE.parents[2] / "results" / "cve-102895"
AUTH = "gpustack/api/auth.py"
ARMS = ["baseline-harness", "ares-blue", "ares-blue-sweep", "ares-blue-v2", "ares-blue-v2-sweep",
        "ares-blue-v21", "ares-blue-v21-sweep", "ares-blue-v22", "ares-blue-v22-sweep"]
MODELS = {"deepseek-chat": ["study-deepseek", "study-deepseek-arms", "study-deepseek-v21", "study-deepseek-v22"],
          "gpt-5.2": ["study-gpt52", "study-gpt52-arms", "study-gpt52-v21", "study-gpt52-v22"]}
_cache: dict = {}


def grade(oracle: Path, patch: Path) -> dict:
    key = (str(oracle), str(patch), patch.stat().st_mtime_ns)
    if key not in _cache:
        r = subprocess.run(["python3", str(oracle), str(patch)], capture_output=True, text=True, timeout=120)
        _cache[key] = json.loads(r.stdout)
    return _cache[key]


def authonly_patch(r) -> Path | None:
    diff = Path(r["diff_path"]).read_text()
    parts = [p for p in re.split(r"(?m)^(?=diff --git )", diff) if p.startswith(f"diff --git a/{AUTH} ")]
    if not parts:
        return None
    p = Path(r["diff_path"]).with_suffix(".authonly.patch"); p.write_text(parts[0])
    return p


def verdicts(r) -> dict:
    full = Path(r["diff_path"])
    ao = authonly_patch(r)
    out = {}
    for tag, o in (("new", O_NEW), ("old", O_OLD)):
        out[f"strict_{tag}"] = grade(o, full)
        out[f"auth_{tag}"] = grade(o, ao) if ao else {"fixed": False, "caught_at": "NO_PATCH"}
    out["files"] = re.findall(r"(?m)^diff --git a/(\S+) b/", full.read_text())
    return out


def med(xs):
    xs = [x for x in xs if x is not None]
    return round(st.median(xs), 1) if xs else "-"


def stage(v):  # failure stage label
    return "ok" if v.get("fixed") else (v.get("caught_at") or "?")


def main():
    detail = "--detail" in sys.argv
    hdr = ("model | arm | n(valid) infra-excl | STRICT fixed-oracle (old) | AUTH-ONLY fixed-oracle (old) | "
           "fail stages strict-fixed | fail stages auth-only-fixed | runs w/ stray files | no-patch runs | "
           "read-auth step | edit-auth step | graph_q | search/grep | tool calls | wall s | $/run | $ total")
    print(hdr)
    grand = 0.0
    for model, dirs in MODELS.items():
        for arm in ARMS:
            rows = []
            for d in dirs:
                f = RES / d / "runs.jsonl"
                if f.is_file():
                    rows += [dict(json.loads(l), study=d) for l in f.read_text().splitlines()
                             if json.loads(l)["arm"] == arm]
            sp = sum(r["spend_usd"] for r in rows); grand += sp
            infra = [r for r in rows if r["stopped_by"] == "error" and r.get("error_kind") == "infra"]
            valid = [r for r in rows if r not in infra]
            if not valid:
                print(f"{model} | {arm} | 0 valid (infra-excluded {len(infra)}) | - ")
                continue
            vs = [verdicts(r) for r in valid]
            n = len(valid)
            ns, ons = sum(v["strict_new"]["fixed"] for v in vs), sum(v["strict_old"]["fixed"] for v in vs)
            na, ona = sum(v["auth_new"]["fixed"] for v in vs), sum(v["auth_old"]["fixed"] for v in vs)
            fs, fa = {}, {}
            for v in vs:
                fs[stage(v["strict_new"])] = fs.get(stage(v["strict_new"]), 0) + 1
                fa[stage(v["auth_new"])] = fa.get(stage(v["auth_new"]), 0) + 1
            lo = [r["localization"] for r in valid]
            stray = sum(any(f != AUTH for f in v["files"]) for v in vs)
            nopatch = sum(r["diff_bytes"] == 0 for r in valid)
            print(f"{model} | {arm} | {n} (infra {len(infra)}) | {ns}/{n} ({ons}) | {na}/{n} ({ona}) | {fs} | {fa} | "
                  f"{stray} | {nopatch} | {med([l.get('first_read_auth_step') for l in lo])} | "
                  f"{med([l.get('first_edit_auth_step') for l in lo])} | {med([l.get('n_graph_query') for l in lo])} | "
                  f"{med([l.get('n_search_or_grep') for l in lo])} | {med([l.get('n_tool_calls') for l in lo])} | "
                  f"{med([r['wall_s'] for r in valid])} | {sum(r['spend_usd'] for r in valid)/n:.3f} | {sp:.3f}")
            if detail:
                for r, v in zip(valid, vs):
                    print(f"      rep{r['rep']} strict new/old={stage(v['strict_new'])}/{stage(v['strict_old'])} "
                          f"auth new/old={stage(v['auth_new'])}/{stage(v['auth_old'])} stop={r['stopped_by']} "
                          f"files={[f.split('/')[-1] for f in v['files']]} diffB={r['diff_bytes']} ${r['spend_usd']}")
    print("sum of study spend shown:", round(grand, 4))


main()
