"""One runner and gate for the agent bench: every selected suite's reads and writes, one dated summary,
a comparison with the previous summary, and a non-zero exit when a gate fails.

    just bench                                   # base,hard,family,multi on the default model (:8096, alias bench)
    just bench hard,family --repeat 4
    just bench hard --model bench --repeat 4
    just bench hard,family --model bench@http://127.0.0.1:8096 --model other@http://127.0.0.1:8098
    just bench hard --desc both --repeat 8       # an experiment: not gated, no baseline written
    just bench hard --scale 3200                 # same
    just bench --dry-run                         # print what would run

Reads run arm ``v1`` (run.py); writes run arm ``v1all`` (writes.py). ``multi`` has reads only.

Models. ``--model ALIAS[@URL]`` (repeatable). URL defaults to ``--url``, else ``http://127.0.0.1:--port``
(default 8096). Start a second model with its own llama-server on another port and ``--alias``, then name
both. Gates are judged per model and suite.

Gates (rc.1; docs/release-1.0.md), on default-configuration runs only (description ``full``, scale 0):
  reads   pass >= 95% of runs, crashes excluded
  writes  pass 100% of runs (a crash counts as a failure)
  calls   reads p90 <= 29 (hard), 27 (family); other suites: the p90 of their first run, kept in
          results/bench-gates.json (delete a suite's entry to re-baseline it)
  restraint  writes only, not in the default suites (``just bench restraint``): pass rate no lower than its
          first crash-free enforced run, kept in results/bench-gates.json (D25 H3: act on a right hint, leave
          a wrong one and noise)

Output, under results/: bench-DATE-LABEL.md (summarize.py tables, gates, comparison), bench-DATE-LABEL.json
(machine-readable) and bench/DATE-LABEL/*.jsonl (raw rows). The comparison is against the newest earlier
bench-*.json that shares a model and suite.

Offline replay of existing rows (no runner): --results SUITE:reads|writes:PATH (repeatable) with --model ALIAS.

Resume: --resume continues the newest run with the same label (any date): finished rows stay, crash rows are
dropped and retried, and only the missing repeats run. Without it a rerun with the same label starts clean.
Crashes (the run did not finish) are counted on their own; a model-server HTTP 4xx is a failed run, not a crash.

Model profiles: models.json next to this file (optional) maps an alias to its settings, for example
{"threads-llm": {"thinking": false, "effort": ""}}. They set BAKEOFF_THINKING and BAKEOFF_REASONING_EFFORT for
that model's runs; a variable already set in the environment wins.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import summarize as S  # noqa: E402

RESULTS = Path(os.environ.get("BENCH_RESULTS_DIR") or HERE / "results")
ALL_SUITES = ("base", "hard", "family", "history", "multi", "restraint")
DEFAULT_SUITES = ("base", "hard", "family", "history", "multi")  # restraint is scored on its own (D25 H3)
HAS_WRITES = {"base": True, "hard": True, "family": True, "history": False, "multi": False, "restraint": True}
HAS_READS = {"restraint": False}
NO_REGRESSION = {"restraint"}  # gate: writes pass rate >= the suite's first enforced run (bench-gates.json)
READ_PASS_MIN = 0.95
P90_FIXED = {"hard": 29, "family": 27}
DEFAULT_URL_PORT = 8096
DEFAULT_MODEL = "bench"


def parse_models(specs: list[str], url: str | None, port: int) -> list[tuple[str, str]]:
    base = url or f"http://127.0.0.1:{port}"
    out = []
    for spec in specs or [DEFAULT_MODEL]:
        alias, _, u = spec.partition("@")
        out.append((alias, u or base))
    return out


def label_for(models: list[tuple[str, str]], desc: str, scale: int, tag: str) -> str:
    parts = ["+".join(re.sub(r"[^\w.-]+", "-", m) for m, _ in models)]
    if desc != "full":
        parts.append(re.sub(r"[^\w+.-]+", "-", desc))
    if scale:
        parts.append(f"scale{scale}")
    if tag:
        parts.append(re.sub(r"[^\w.-]+", "-", tag))
    return "-".join(parts)


PROFILES = HERE / "models.json"


def profile_env(model: str) -> dict[str, str]:
    """BAKEOFF_* settings from models.json for ``model``; variables already in the environment win."""
    try:
        prof = (json.loads(PROFILES.read_text(encoding="utf-8")) or {}).get(model) or {}
    except (OSError, json.JSONDecodeError):
        return {}
    env = {}
    if "thinking" in prof:
        env["BAKEOFF_THINKING"] = "1" if prof["thinking"] else "0"
    if prof.get("effort"):
        env["BAKEOFF_REASONING_EFFORT"] = str(prof["effort"])
    return {k: v for k, v in env.items() if k not in os.environ}


def resume_date(label: str) -> str | None:
    """Date of the newest bench/DATE-LABEL run directory, for --resume."""
    dates = sorted(p.name[:10] for p in (RESULTS / "bench").glob(f"*-{label}")
                   if re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.name[:10]) and p.name[11:] == label)
    return dates[-1] if dates else None


def run_suite(suite: str, kind: str, model: str, url: str, args, out: Path) -> None:
    script = "run.py" if kind == "reads" else "writes.py"
    cmd = [sys.executable, str(HERE / script), "--arms", "v1" if kind == "reads" else "v1all", "--repeat", str(args.repeat), "--jobs", str(args.jobs),
           "--url", url, "--model", model, "--out", str(out)]
    if tasks := (args.tasks if kind == "reads" else args.write_tasks):
        cmd += ["--tasks", tasks]
    if args.resume:
        cmd.append("--resume")
    else:
        out.unlink(missing_ok=True)  # a rerun with the same label starts clean
    prof = profile_env(model)
    env = {**os.environ, **prof, "BAKEOFF_SUITE": suite, "BAKEOFF_SQL_DESC": args.desc, "BAKEOFF_SCALE": str(args.scale),
           "BAKEOFF_EMBED": args.embed}
    if prof:
        print(f"   profile {model}: {' '.join(f'{k}={v}' for k, v in prof.items())}", flush=True)
    print(f"\n== {model} {suite} {kind}: {' '.join(cmd[1:])}", flush=True)
    if args.dry_run:
        print(f"   env BAKEOFF_SUITE={suite} BAKEOFF_SQL_DESC={args.desc} BAKEOFF_SCALE={args.scale} BAKEOFF_EMBED={args.embed}")
        return
    subprocess.run(cmd, env=env, check=False)


# ------------------------------------------------------------------ gates

def judge(suite: str, reads: list[dict], writes: list[dict], baseline: dict, enforce: bool) -> dict:
    """Gate numbers for one (model, suite). ``baseline`` is results/bench-gates.json (mutated on a first run)."""
    g: dict = {}
    rs = S.stats(reads) if reads else None
    ws = S.stats(writes) if writes else None
    if rs:
        rate = rs["passed"] / rs["runs"] if rs["runs"] else 0.0
        g["reads_pass"] = {"value": round(rate, 4), "need": f">= {READ_PASS_MIN:.0%}", "ok": rate >= READ_PASS_MIN,
                           "detail": f"{rs['passed']}/{rs['runs']}, {rs['crashes']} crash(es) excluded"}
        p90 = rs["calls_p90"]
        limit = P90_FIXED.get(suite) or (baseline.get(suite) or {}).get("calls_p90")
        if limit is None:
            if enforce:
                baseline[suite] = {"calls_p90": p90, "set": dt.date.today().isoformat()}
            g["calls_p90"] = {"value": p90, "need": "first run: baseline set" if enforce else "no baseline yet",
                              "ok": True, "detail": ""}
        else:
            g["calls_p90"] = {"value": p90, "need": f"<= {limit}", "ok": p90 <= limit, "detail": ""}
    elif suite and HAS_READS.get(suite, True):
        g["reads_pass"] = {"value": None, "need": "reads ran", "ok": False, "detail": "no read results"}
    if suite in NO_REGRESSION and ws:
        rate = round(ws["passed"] / ws["rows"], 4)
        floor = (baseline.get(suite) or {}).get("writes_pass")
        if floor is None and ws["crashes"]:  # never baseline a run the model did not finish
            g["writes_pass"] = {"value": rate, "need": "a run with no crashes sets the baseline", "ok": False,
                                "detail": f"{ws['passed']}/{ws['rows']}, {ws['crashes']} crash(es)"}
        elif floor is None:
            if enforce:
                baseline[suite] = {"writes_pass": rate, "set": dt.date.today().isoformat()}
            g["writes_pass"] = {"value": rate, "need": "first run: baseline set" if enforce else "no baseline yet",
                                "ok": True, "detail": f"{ws['passed']}/{ws['rows']}"}
        else:
            g["writes_pass"] = {"value": rate, "need": f">= {floor:.0%} (no regression)", "ok": rate >= floor,
                                "detail": f"{ws['passed']}/{ws['rows']}, {ws['crashes']} crash(es) counted as failures"}
    elif HAS_WRITES.get(suite, True):
        if ws:
            fails = ws["rows"] - ws["passed"]
            g["writes_pass"] = {"value": round(ws["passed"] / ws["rows"], 4), "need": "100%", "ok": fails == 0,
                                "detail": f"{ws['passed']}/{ws['rows']}, {ws['crashes']} crash(es) counted as failures"}
        else:
            g["writes_pass"] = {"value": None, "need": "writes ran", "ok": False, "detail": "no write results"}
    return g


def previous(models_suites: set[tuple[str, str]], skip: Path) -> tuple[Path, dict] | None:
    for p in sorted(RESULTS.glob("bench-*.json"), reverse=True):
        if p == skip:
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if {(m, s) for m in d.get("results", {}) for s in d["results"][m]} & models_suites:
            return p, d
    return None


def compare(cur: dict, prev: dict, prev_name: str) -> tuple[list[str], list[str]]:
    lines = [f"Previous summary: `{prev_name}` ({prev.get('date')}, label {prev.get('label')}).", "",
             "| model | suite | reads pass | calls p90 | writes pass | tasks that got worse |", "|---|---|---|---|---|---|"]
    worse_all = []
    for m, suites in cur["results"].items():
        for s, now in suites.items():
            then = (prev.get("results", {}).get(m) or {}).get(s)
            if not then:
                lines.append(f"| {m} | {s} | new | new | new | |")
                continue

            def d(k, key="value", fmt="{:.1%}"):
                a, b = (now["gates"].get(k) or {}).get(key), (then["gates"].get(k) or {}).get(key)
                if a is None or b is None:
                    return "n/a"
                return f"{fmt.format(b)} -> {fmt.format(a)}"
            regress = [t for t, v in now["tasks"].items() if v < then["tasks"].get(t, 0)]
            worse_all += [f"{m}/{s}/{t}" for t in regress]
            lines.append(f"| {m} | {s} | {d('reads_pass')} | {d('calls_p90', fmt='{:.0f}')} | {d('writes_pass')} | "
                         f"{', '.join(regress) or ''} |")
    return lines, worse_all


# ------------------------------------------------------------------ main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("suites", nargs="?", default=",".join(DEFAULT_SUITES),
                    help="comma list of base,hard,family,history,multi,restraint (default: all but restraint)")
    ap.add_argument("--model", action="append", default=[], help="ALIAS[@URL] (repeatable)")
    ap.add_argument("--url", help="default server URL for models without @URL")
    ap.add_argument("--port", type=int, default=DEFAULT_URL_PORT, help="shorthand for --url http://127.0.0.1:PORT")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=1, help="parallel workers per suite (match the model server's -np slots)")
    ap.add_argument("--tasks", default="", help="read task ids (single suite); writes are skipped unless --write-tasks is given")
    ap.add_argument("--write-tasks", default="", help="write task ids (single suite); reads are skipped unless --tasks is given")
    ap.add_argument("--desc", default="full", help="query description variant (run.py): full|noverify|viewhints|both|viewnames|a+b")
    ap.add_argument("--scale", type=int, default=0, help="BAKEOFF_SCALE filler notes")
    ap.add_argument("--embed", default="fake", choices=["fake", "llamacpp"])
    ap.add_argument("--skip-reads", action="store_true")
    ap.add_argument("--skip-writes", action="store_true")
    ap.add_argument("--tag", default="", help="suffix for the summary file name")
    ap.add_argument("--resume", action="store_true", help="continue the newest run with this label: keep finished rows, retry crashes")
    ap.add_argument("--enforce", action="store_true", help="gate even an experiment run (variant or scale)")
    ap.add_argument("--report-only", action="store_true", help="always exit 0")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--results", action="append", default=[], help="SUITE:reads|writes:PATH: replay rows, run nothing")
    args = ap.parse_args()

    suites = [s for s in args.suites.split(",") if s]
    bad = [s for s in suites if s not in ALL_SUITES]
    if bad:
        ap.error(f"unknown suite {bad}; choose from {','.join(ALL_SUITES)}")
    models = parse_models(args.model, args.url, args.port)
    today = dt.date.today().isoformat()
    label = label_for(models, args.desc, args.scale, args.tag)
    if args.resume and not args.results:
        today = resume_date(label) or today
        print(f"resume: {RESULTS / 'bench' / f'{today}-{label}'}", flush=True)
    run_dir = RESULTS / "bench" / f"{today}-{label}"
    summary_md, summary_json = RESULTS / f"bench-{today}-{label}.md", RESULTS / f"bench-{today}-{label}.json"
    experiment = args.desc != "full" or args.scale != 0
    enforce = args.enforce or not experiment

    files: dict[tuple[str, str, str], Path] = {}  # (model, suite, kind) -> jsonl
    if args.results:
        suites = []
        for spec in args.results:
            s, k, p = spec.split(":", 2)
            files[(models[0][0], s, k)] = Path(p)
            if s not in suites:
                suites.append(s)
    else:
        run_dir.mkdir(parents=True, exist_ok=True) if not args.dry_run else None
        for model, url in models:
            for s in suites:
                for kind in ("reads", "writes"):
                    if (kind == "reads" and (args.skip_reads or not HAS_READS.get(s, True))) or (
                            kind == "writes" and (args.skip_writes or not HAS_WRITES.get(s, True))):
                        continue
                    if kind == "writes" and args.tasks and not args.write_tasks:
                        continue
                    if kind == "reads" and args.write_tasks and not args.tasks:
                        continue
                    out = run_dir / f"{re.sub(r'[^A-Za-z0-9.-]+', '-', model)}-{s}-{kind}.jsonl"
                    files[(model, s, kind)] = out
                    run_suite(s, kind, model, url, args, out)
    if args.dry_run:
        print(f"\nwould write {summary_md} and compare with the previous bench-*.json")
        return 0

    gates_path = RESULTS / "bench-gates.json"
    baseline = json.loads(gates_path.read_text(encoding="utf-8")) if gates_path.exists() else {}
    base_before = json.dumps(baseline, sort_keys=True)
    results: dict = {}
    md = [f"# Agent bench {today}: {label}", "",
          f"Models: {', '.join(f'{m} ({u})' for m, u in models)}. Suites: {', '.join(suites)}. Repeat {args.repeat}. "
          f"Description variant `{args.desc}`, scale {args.scale}, embedder {args.embed}. "
          + ("Experiment run: gates are shown but not enforced and no baseline is written. " if not enforce else "")
          + "", "", "## Gates", "",
          "| model | suite | gate | value | need | result |", "|---|---|---|---|---|---|"]
    sections, failed = [], []
    for model, _ in models:
        for s in suites:
            def load_rows(kind):
                p = files.get((model, s, kind))
                return S.load([str(p)]) if p and p.exists() else []
            reads, writes = load_rows("reads"), load_rows("writes")
            if not reads and not writes:
                continue
            g = judge(s, reads, writes, baseline, enforce)
            tasks = {}
            for r in reads + writes:
                tasks.setdefault(r["task"], [0, 0])
                tasks[r["task"]][0] += bool(r["passed"])
                tasks[r["task"]][1] += 1
            results.setdefault(model, {})[s] = {
                "gates": g, "tasks": {t: round(a / b, 4) for t, (a, b) in tasks.items()},
                "reads": {k: v for k, v in S.stats(reads).items() if k != "calls"} if reads else None,
                "writes": {k: v for k, v in S.stats(writes).items() if k != "calls"} if writes else None}
            for name, v in g.items():
                val = "n/a" if v["value"] is None else (f"{v['value']:.1%}" if name != "calls_p90" else f"{v['value']:.0f}")
                md.append(f"| {model} | {s} | {name} | {val} {('(' + v['detail'] + ')') if v['detail'] else ''} | {v['need']} | "
                          f"{'pass' if v['ok'] else 'FAIL'} |")
                if not v["ok"]:
                    failed.append(f"{model}/{s}/{name}: {val} (need {v['need']})")
            for kind, rows in (("reads", reads), ("writes", writes)):
                if rows:
                    sections.append(f"\n## {model} / {s} / {kind}\n\n{S.render(rows)}")
    if not results:
        print("no results to summarize", file=sys.stderr)
        return 2
    cur = {"date": today, "label": label, "desc_variant": args.desc, "scale": args.scale, "enforced": enforce,
           "models": [m for m, _ in models], "suites": suites, "repeat": args.repeat, "results": results,
           "gates_failed": failed}
    prev = previous({(m, s) for m in results for s in results[m]}, summary_json)
    md += ["", "## Compared with the previous summary", ""]
    worse: list[str] = []
    if prev:
        cmp_lines, worse = compare(cur, prev[1], prev[0].name)
        md += cmp_lines
    else:
        md.append("No earlier bench-*.json to compare with (first run).")
    md += ["", "## Verdict", ""]
    gate_fail = bool(failed) and enforce
    md.append((f"FAIL: {len(failed)} gate(s) failed" + ("" if enforce else " (experiment run: not enforced)") + ".\n"
               + "\n".join(f"- {f}" for f in failed)) if failed else "PASS: every gate holds.")
    if worse:
        md.append(f"\nTasks with a lower pass rate than the previous summary (informational): {', '.join(worse)}.")
    md += sections
    RESULTS.mkdir(exist_ok=True)
    summary_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    summary_json.write_text(json.dumps(cur, indent=1) + "\n", encoding="utf-8")
    if json.dumps(baseline, sort_keys=True) != base_before:
        gates_path.write_text(json.dumps(baseline, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print("\n".join(md[:md.index("## Compared with the previous summary")] + md[md.index("## Verdict"):md.index("## Verdict") + 6]))
    print(f"\nsummary: {summary_md}")
    return 1 if gate_fail and not args.report_only else 0


if __name__ == "__main__":
    raise SystemExit(main())
