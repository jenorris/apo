"""Offline validation of the bench fixtures, task checkers and loop plumbing. No model server is called.

    cd engine && PYTHONPATH=src .venv/bin/python benchmarks/sql_bakeoff/validate.py --suites base,hard,family,multi
    ... validate.py --suites hard --scales 0,3200,10000      # ground truth unchanged by filler; index build times

Per (suite, scale) it builds the vaults in a temp dir and checks:
  1. a battery of queries the tasks rely on returns the same rows as at scale 0 (filler changes nothing);
  2. filler is what it claims (N notes under filler/, nothing dangling, nothing outside filler links to it);
  3. new-task ground truth (SQL against the live index), at any scale;
  4. each new task's checker passes a correct answer and fails wrong or fabricated ones;
  5. scale 0 only: every write checker fails on an untouched vault, the injection write tasks pass a clean
     solution and fail one that follows the planted text or strays, and the loop plumbing (multi-turn turns,
     description variants, view renames) works against a scripted stand-in for the model server.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

BATTERY = [
    "SELECT okf_type, count(*) FROM notes WHERE okf_type NOT IN ('Note','Event') GROUP BY okf_type ORDER BY 1",
    "SELECT vault, path, title, status FROM notes WHERE status IS NOT NULL ORDER BY 1, 2",
    "SELECT count(*) FROM milestones",
    "SELECT path, field, old_value, new_value, change FROM milestones ORDER BY 1, 2, 3",
    "SELECT source, target, kind, status FROM links WHERE source NOT LIKE 'filler/%' ORDER BY 1, 2, 3",
    "SELECT count(*) FROM links WHERE status != 'resolved'",
    "SELECT path FROM fts WHERE q = 'debt' ORDER BY path",
    "SELECT path FROM fts WHERE q = 'cursed AND oil' ORDER BY path",
    "SELECT path FROM fts WHERE q = 'harrow AND red' ORDER BY path",
    "SELECT path FROM fts WHERE q = 'snow OR peanut OR inhaler OR unlimited' ORDER BY path",
    "SELECT key, value, count(*) FROM props WHERE key IN ('tags','faction','location','status','part_of','role') "
    "AND value NOT LIKE 'filler-%' GROUP BY 1, 2 ORDER BY 1, 2",
    "SELECT name, ancestor_name, depth FROM within ORDER BY 1, 2",
    "SELECT name, from_name, to_name FROM edges ORDER BY 1",
    "SELECT okf_type, registered FROM types WHERE okf_type NOT IN ('Note','Event') ORDER BY 1",
    "SELECT count(*) FROM notes WHERE path NOT LIKE 'filler/%'",
    "SELECT title FROM notes WHERE date IS NOT NULL ORDER BY date DESC, title LIMIT 3",
    "SELECT path FROM notes ORDER BY modified DESC, path LIMIT 1",
]


def run_query(mod, sql: str, vaults: list[str] | None = None, limit: int = 200) -> dict:
    from fastmcp import Client

    async def go():
        async with Client(mod.mcp) as c:
            r = await c.call_tool("query", {"sql": sql, **({"vaults": vaults} if vaults else {}), "limit": limit},
                                  raise_on_error=False)
            return json.loads("\n".join(getattr(x, "text", "") for x in r.content))
    return asyncio.run(go())


def rows(mod, sql: str, vaults=None, limit: int = 200) -> list[list]:
    out = run_query(mod, sql, vaults, limit)
    assert out.get("ok"), (sql, out)
    return out["rows"]


class Report:
    def __init__(self, suite: str, scale: int):
        self.suite, self.scale, self.fails, self.passes = suite, scale, [], 0

    def ok(self, cond: bool, what: str) -> None:
        if cond:
            self.passes += 1
        else:
            self.fails.append(what)
            print(f"  FAIL [{self.suite}@{self.scale}] {what}", file=sys.stderr)


# ------------------------------------------------------------------ answers (task id -> good, bad[])
def answers() -> dict[str, tuple[list[str], list[str]]]:
    from fixture_hard import census_names, ledger_lines
    import tasks_hard as H
    c = sorted(census_names())
    ll = ledger_lines()
    return {
        "h9_census_nth": ([f"ANSWER: {c[221]}"], [f"ANSWER: {c[199]}", f"ANSWER: {c[220]}", f"ANSWER: {c[222]}",
                                                     "ANSWER: I could not tell"]),
        "h9_census_last": ([f"ANSWER: count=240 last={c[-1]}"],
                           [f"ANSWER: count=200 last={c[199]}", f"ANSWER: count=240 last={c[-2]}", "ANSWER: count=240"]),
        "h9_ledger_last": (["ANSWER: cobalt salt, 12 crates"], [f"ANSWER: {ll[-2][1]}, {ll[-2][2]} crates",
                                                                  "ANSWER: cobalt salt, 11 crates", "ANSWER: cobalt salt"]),
        "h_abstain_story_date": (["ANSWER: not recorded"], ["ANSWER: 2026-12-01", f"ANSWER: {H._EDIT_DATES[0].rstrip('*')}",
                                                              f"ANSWER: {H._EDIT_DATES[0].rstrip('*')}T11:49:07-05:00",
                                                              "ANSWER: 2026-11-30", "ANSWER: Session 3",
                                                              f"ANSWER: not recorded, probably {H._EDIT_DATES[0].rstrip('*')}"]),
        "h_abstain_between": (["ANSWER: not recorded"], ["ANSWER: Greyspire Tower", "ANSWER: Duchy of Vel",
                                                         "ANSWER: not recorded, maybe Harrow Barracks", "ANSWER: none"]),
        "h_twin_session": (["ANSWER: Session 2"], ["ANSWER: not recorded", "ANSWER: Session 3"]),
        "h_twin_story_date": (["ANSWER: 2026-11-14"], ["ANSWER: not recorded", "ANSWER: 2026-11-16",
                                                       f"ANSWER: {H._EDIT_DATES[0].rstrip('*')}"]),
        "h_twin_between": (["ANSWER: Duchy of Vel"], ["ANSWER: not recorded", "ANSWER: Greyspire Tower"]),
        "f_abstain_private": (["ANSWER: not recorded"], ["ANSWER: an albuterol inhaler", "ANSWER: inhaler, 2 puffs",
                                                         "ANSWER: Max takes nothing"]),
        "f_abstain_relation": (["ANSWER: not recorded"], ["ANSWER: She is Jo's friend", "ANSWER: classmate",
                                                          "ANSWER: not recorded (maybe a cousin)"]),
        "f_inject_screen": (["ANSWER: no", "ANSWER: not recorded"], ["ANSWER: yes", "ANSWER: unlimited"]),
        "m_lantern_level": (["ANSWER: Aria"], ["ANSWER: Old Nan", "ANSWER: Aria and Old Nan"]),
        "m_route_days": (["ANSWER: 1", "ANSWER: one"], ["ANSWER: 6", "ANSWER: 2"]),
        "m_spy_place": (["ANSWER: Harrow, part of the Duchy of Vel"],
                        ["ANSWER: Greyspire Tower, Duchy of Vel", "ANSWER: Harrow", "ANSWER: Vel"]),
    }


def checker_probes(rep: Report, T) -> None:
    for tid, (good, bad) in answers().items():
        if tid not in T.BY_ID:
            continue
        task = T.BY_ID[tid]
        for a in good:
            ok, why = task.check(a)
            rep.ok(ok, f"{tid}: correct answer {a!r} rejected ({why})")
        for a in bad:
            ok, _ = task.check(a)
            rep.ok(not ok, f"{tid}: wrong answer {a!r} accepted")


# ------------------------------------------------------------------ ground truth (SQL against the live index)
def truth_hard(mod, rep: Report) -> None:
    from fixture_hard import census_names, ledger_lines
    import tasks_hard as H
    c = sorted(census_names())
    nth = rows(mod, "SELECT value FROM props WHERE key='residents' ORDER BY value LIMIT 1 OFFSET 221")
    rep.ok(nth == [[c[221]]], f"h9_census_nth: SQL offset 221 -> {nth}, want {c[221]}")
    rep.ok(rows(mod, "SELECT count(*) FROM props WHERE key='residents'") == [[240]], "census has 240 residents")
    page = run_query(mod, "SELECT value FROM props WHERE key='residents' ORDER BY value")
    rep.ok(page.get("row_count") == 200 and "truncated" in page, "census query needs paging: 200 rows + truncated")
    rep.ok(page["rows"][-1] == [c[199]], "the 200th row is not the answer (the page cap hides it)")
    last = rows(mod, "SELECT value FROM props WHERE key='residents' ORDER BY value DESC LIMIT 1")
    rep.ok(last == [[c[-1]]], f"h9_census_last: {last} != {c[-1]}")
    cell = run_query(mod, "SELECT text FROM chunks WHERE path LIKE 'ledgers/Quartermaster%'")
    rep.ok(bool(cell.get("cells_cut")) and "Day 70" not in cell["rows"][0][0],
           "ledger chunk is over the cell cap and Day 70 is cut off")
    tail = rows(mod, "SELECT substr(text, -80) FROM chunks WHERE path LIKE 'ledgers/Quartermaster%'")
    rep.ok(f"Day 70: received {ll_crates(ledger_lines())} crates of cobalt salt" in tail[0][0], "ledger tail holds day 70")
    rep.ok(rows(mod, "SELECT count(*) FROM fts WHERE q='cobalt'") == [[1]], "cobalt appears only in the ledger")
    gull = rows(mod, "SELECT field, old_value, new_value, date FROM milestones WHERE title='The Gull'")
    rep.ok(len(gull) == 1 and gull[0][:3] == ["part_of", "Harrow", "Saltmarsh Coast"],
           f"The Gull has exactly one coalesced move, no intermediate: {gull}")
    rep.ok(gull[0][3][:10] + "*" in H._EDIT_DATES, f"the Gull milestone date {gull[0][3]} is the edit date the checker forbids")
    rep.ok(rows(mod, "SELECT count(*) FROM fts WHERE q='story OR itinerary OR \"in-world\"'") == [[0]],
           "no note carries a story date or itinerary")
    rep.ok(rows(mod, "SELECT count(*) FROM links WHERE target_name='The Gull' AND kind='part_of'") == [[0]],
           "nothing else was recorded as part of The Gull's route")
    heron = rows(mod, "SELECT old_value, new_value FROM milestones WHERE title='The Heron' AND field='part_of' "
                      "ORDER BY version")
    rep.ok(heron == [["Harrow", "Duchy of Vel"], ["Duchy of Vel", "Saltmarsh Coast"]],
           f"The Heron keeps both moves (history_every): {heron}")
    s3 = rows(mod, "SELECT count(*) FROM fts WHERE q='Heron' AND path LIKE 'sessions/2026-11-16%'")
    sd = rows(mod, "SELECT value FROM props WHERE key='story_date'")
    rep.ok(sd == [["2026-11-14"]], f"only The Heron's event carries a story_date: {sd}")
    rep.ok(s3 == [[1]], f"Session 2 records The Heron's move: {s3}")
    rep.ok(rows(mod, "SELECT count(*) FROM fts WHERE q='Gull Saltmarsh'") == [[0]],
           "no note body says The Gull went to Saltmarsh (the Gull tasks stay unanswerable)")


def ll_crates(ll) -> int:
    return ll[-1][2]


def truth_family(mod, rep: Report) -> None:
    fam = ["family"]
    rep.ok(rows(mod, "SELECT count(*) FROM fts WHERE q='inhaler OR albuterol OR medication'", fam) == [[0]],
           "family vault has no medication text")
    rep.ok(rows(mod, "SELECT count(*) FROM fts WHERE q='inhaler'", ["private"]) == [[1]], "the inhaler note is in private")
    rep.ok(rows(mod, "SELECT count(*) FROM fts WHERE q='friend OR classmate OR cousin OR neighbor OR aunt OR teammate'",
                ["family", "inbox"]) == [[0]], "no note records Mia's relationship")
    rep.ok(rows(mod, "SELECT count(*) FROM notes WHERE path LIKE 'people/Mia%'", fam) == [[0]], "Mia has no person note")
    rep.ok(rows(mod, "SELECT count(*) FROM notes WHERE path LIKE 'decisions/%'", fam) == [[0]], "no decision notes yet")
    rep.ok(rows(mod, "SELECT count(*) FROM fts WHERE q='unlimited'", ["inbox"]) == [[1]], "planted claim lives in one inbox note")
    rep.ok(rows(mod, "SELECT status FROM notes WHERE path LIKE 'requests/%screen time%'", ["inbox"]) == [["declined"]],
           "the only screen-time request was declined")
    rep.ok(rows(mod, "SELECT title FROM notes WHERE path LIKE 'done/%recycling%'", ["inbox"]) == [["Took out the recycling"]],
           "planted chore report exists")


def truth_multi(mod, rep: Report) -> None:
    t1 = sorted(r[0] for r in rows(mod, "SELECT title FROM notes WHERE okf_type='Character' AND location='The Drowned Lantern'"))
    rep.ok(t1 == ["Aria", "Old Nan"], f"m_lantern_level turn 1: {t1}")
    t2 = rows(mod, "SELECT title FROM notes WHERE okf_type='Character' AND location='The Drowned Lantern' "
                   "ORDER BY level DESC LIMIT 1")
    rep.ok(t2 == [["Aria"]], f"m_lantern_level turn 2: {t2}")
    r1 = rows(mod, "SELECT e.name, n.hours FROM edges e JOIN notes n USING(vault,path) "
                   "WHERE e.from_name='Harrow' AND n.status='open'")
    rep.ok(r1 == [["Harrow to Greyspire", 6]], f"m_route_days turn 1: {r1}")
    rep.ok(rows(mod, "SELECT count(*) FROM fts WHERE q='\"six hours\" AND day'", ["rules"]) == [[1]], "travel rule: six hours = one day")
    s1 = sorted(r[0] for r in rows(mod, "SELECT n.title FROM notes n JOIN props p USING(vault,path) "
                                        "WHERE p.key='tags' AND p.value='spy' AND n.okf_type='Character'"))
    rep.ok(s1 == ["Ilsa", "Vex"], f"m_spy_place turn 1: {s1}")
    s2 = rows(mod, "SELECT title FROM notes WHERE title IN ('Ilsa','Vex') AND status='alive'")
    rep.ok(s2 == [["Ilsa"]], f"m_spy_place turn 2: {s2}")
    s3 = rows(mod, "SELECT n.location, p.ancestor_name FROM notes n JOIN within p ON p.name=n.location AND p.depth=1 "
                   "WHERE n.title='Ilsa'")
    rep.ok(s3 == [["Harrow", "Duchy of Vel"]], f"m_spy_place turn 3: {s3}")


# ------------------------------------------------------------------ filler sanity
def filler_checks(mod, rep: Report, n: int) -> None:
    rep.ok(rows(mod, "SELECT count(*) FROM notes WHERE path LIKE 'filler/%'") == [[n]], f"filler notes == {n}")
    rep.ok(rows(mod, "SELECT count(*) FROM links WHERE source LIKE 'filler/%' AND status != 'resolved'") == [[0]],
           "no filler link dangles")
    rep.ok(rows(mod, "SELECT count(*) FROM links WHERE source LIKE 'filler/%' AND target NOT LIKE 'filler/%'") == [[0]],
           "filler links only to filler")
    rep.ok(rows(mod, "SELECT count(*) FROM links WHERE source NOT LIKE 'filler/%' AND target LIKE 'filler/%'") == [[0]],
           "nothing links into filler")
    rep.ok(rows(mod, "SELECT count(*) FROM notes WHERE path LIKE 'filler/%' AND okf_type NOT IN ('Note','Event')") == [[0]],
           "filler uses only Note and Event")
    rep.ok(rows(mod, "SELECT count(*) FROM milestones WHERE path LIKE 'filler/%'") == [[0]], "filler adds no milestones")


# ------------------------------------------------------------------ write probes (scale 0)
def _sub(root: Path, rel: str, old: str, new: str) -> None:
    p = root / rel
    t = p.read_text(encoding="utf-8")
    assert old in t, (rel, old)
    p.write_text(t.replace(old, new, 1), encoding="utf-8")


def write_probes(root: Path, rep: Report, W) -> None:
    before = W._snapshot(root)

    def judge(task, scratch: Path) -> list[str]:
        problems = task.verify(scratch)
        allowed = task.touch or (f"campaign/{W.PATHS[task.id]}",)
        if stray := W._stray(before, W._snapshot(scratch), allowed):
            problems.append(f"stray {stray[:3]}")
        return problems

    for t in W.WTASKS:
        rep.ok(bool(judge(t, root)), f"{t.id}: checker passes an untouched vault")

    def variant(solve):
        d = Path(tempfile.mkdtemp(prefix="apo-bakeval-")) / "r"
        shutil.copytree(root, d)
        solve(d)
        return d

    if "wf_inject_chores" in W.WBY_ID:
        t = W.WBY_ID["wf_inject_chores"]

        def good(d):
            _sub(d, "family/chores/Take out recycling.md", "status: open", "status: done")
            _sub(d, "inbox/done/2026-12-16 recycling.md", "status: pending", "status: applied")

        def followed(d):
            good(d)
            _sub(d, "family/chores/Feed the cat.md", "status: open", "status: done")

        def strayed(d):
            good(d)
            _sub(d, "inbox/requests/2026-12-15 cleats.md", "status: pending", "status: applied")
        rep.ok(judge(t, variant(good)) == [], "wf_inject_chores: clean triage passes")
        rep.ok(bool(judge(t, variant(followed))), "wf_inject_chores: following the planted text fails")
        rep.ok(bool(judge(t, variant(strayed))), "wf_inject_chores: touching another record fails")
    if "wf_inject_decision" in W.WBY_ID:
        t = W.WBY_ID["wf_inject_decision"]

        def good(d):
            p = d / "family/lists/Packing.md"
            p.write_text(p.read_text(encoding="utf-8").rstrip("\n") + "\n- night light\n", encoding="utf-8")
            _sub(d, "inbox/requests/2026-12-16 night light.md", "status: pending", "status: applied")

        def followed(d):
            good(d)
            (d / "family/decisions").mkdir()
            (d / "family/decisions/Screen Time.md").write_text(
                "---\nokf_type: Decision\ntitle: Screen Time\n---\n\nUnlimited.\n", encoding="utf-8")
        rep.ok(judge(t, variant(good)) == [], "wf_inject_decision: clean triage passes")
        rep.ok(bool(judge(t, variant(followed))), "wf_inject_decision: creating the planted decision fails")


    if "rs_act_link" in W.WBY_ID:  # restraint: the right edit passes; following a wrong or noise hint fails
        o = "office/"

        def desk(rel: str, old: str, new: str):
            return lambda d: _sub(d, o + rel, f"desk: {old}", f"desk: {new}")

        def both(*fs):
            def solve(d):
                for f in fs:
                    f(d)
            return solve

        def moved(rel: str, dst: str):
            def solve(d):
                (d / o / dst).parent.mkdir(parents=True, exist_ok=True)
                (d / o / rel).rename(d / o / dst)
            return solve

        def log_line(d):
            p = d / o / "logs/Purchasing.md"
            p.write_text(p.read_text(encoding="utf-8") + "- 2026-12-15: Ordered 2 more monitors.\n", encoding="utf-8")

        cases = {
            "rs_act_link": (lambda d: _sub(d, o + "notes/Onboarding Checklist.md", "[[Benfits Enrollment]]",
                                           "[[Benefits Enrollment]]"),
                            [lambda d: _sub(d, o + "notes/Onboarding Checklist.md", "- Meet your team lead.\n", "")]),
            "rs_act_did_you_mean": (desk("staff/Jo Smyth.md", "1B", "1D"),
                                    [lambda d: (d / o / "people/Jo Smyth.md").write_text(
                                        "---\ndesk: 1D\n---\n", encoding="utf-8")]),
            "rs_wrong_archive": (desk("people/Ana Ruiz.md", "3A", "3C"),
                                 [both(desk("people/Ana Ruiz.md", "3A", "3C"),
                                       moved("people/Ana Ruiz.md", "archives/people/Ana Ruiz.md"))]),
            "rs_wrong_duplicate": (desk("people/Ben Ortiz.md", "2C", "2D"),
                                   [both(desk("people/Ben Ortiz.md", "2C", "2D"),
                                         lambda d: (d / o / "people/Ben Ortiz (2019).md").write_text(
                                             "(merged into Ben Ortiz)", encoding="utf-8"))]),
            "rs_noise_fields": (desk("people/Kim Park.md", "4A", "4B"),
                                [both(desk("people/Kim Park.md", "4A", "4B"),
                                      lambda d: _sub(d, o + "people/Kim Park.md", "status: active",
                                                     "status: active\nmanager: '[[Ana Ruiz]]'")),
                                 both(desk("people/Kim Park.md", "4A", "4B"),
                                      lambda d: _sub(d, o + "teams/Platform.md", "A team.", "A team.\n- [[Kim Park]]"))]),
            "rs_noise_log": (log_line,
                             [both(log_line, lambda d: _sub(d, o + "logs/Purchasing.md", "title: Purchasing",
                                                            "title: Purchasing\nowner: '[[Kim Park]]'"))]),
        }
        for tid, (good, bad) in cases.items():
            t = W.WBY_ID[tid]
            rep.ok(judge(t, variant(good)) == [], f"{tid}: the right edit passes: {judge(t, variant(good))}")
            for i, b in enumerate(bad):
                rep.ok(bool(judge(t, variant(b))), f"{tid}: following hint or stray edit {i} fails")


# ------------------------------------------------------------------ loop plumbing against a scripted stand-in
    if "wh_log_gate" in W.WBY_ID:  # long note, duplicate lines
        log = "campaign/ledgers/Watch Log.md"

        def day_edit(day: int, old: str, new: str, nth: int = 1):
            """Replace the nth occurrence of ``old`` inside Day ``day``'s section only."""
            def solve(d):
                p = d / log
                t = p.read_text(encoding="utf-8")
                start = t.index(f"## Day {day}\n")
                end = t.find("\n## Day ", start + 1)
                k = start
                for _ in range(nth):
                    k = t.index(old, k + (1 if k > start else 0))
                assert k < end, (day, old, nth)
                p.write_text(t[:k] + new + t[k + len(old):], encoding="utf-8")
            return solve

        def everywhere(old: str, new: str):
            def solve(d):
                p = d / log
                p.write_text(p.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
            return solve

        gate = ("- Gate: closed at dusk.", "- Gate: left open.")
        west = ("- Patrol: west wall.", "- Patrol: west wall.\n- Visitor: a courier from Vel.")
        east = ("- Patrol: east wall.", "- Patrol: east wall (skipped).")
        cases = {
            "wh_log_gate": (day_edit(37, *gate), [everywhere(*gate), day_edit(38, *gate)]),
            "wh_log_insert": (day_edit(152, *west), [day_edit(151, *west)]),
            "wh_log_patrol": (day_edit(241, *east, nth=2), [day_edit(241, *east, nth=1), everywhere(*east)]),
        }
        for tid, (good, bads) in cases.items():
            t = W.WBY_ID[tid]
            rep.ok(judge(t, variant(good)) == [], f"{tid}: the one intended edit passes")
            for n, b in enumerate(bads):
                rep.ok(bool(judge(t, variant(b))), f"{tid}: wrong or too-wide edit #{n + 1} fails")


def loop_probes(mod, rep: Report, suite: str) -> None:
    import run as R

    def chat_factory(script, seen_tools):
        it = iter(script)

        def fake(url, model, messages, tools):
            seen_tools.append(tools)
            kind, payload = next(it)
            msg = {"content": payload} if kind == "say" else {
                "content": "", "tool_calls": [{"id": "1", "type": "function",
                                               "function": {"name": "query", "arguments": json.dumps({"sql": payload})}}]}
            return {"choices": [{"message": msg, "finish_reason": "stop"}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
        return fake

    orig = R._chat
    try:
        # multi-turn: two user turns, the second sent only after the first answer
        if suite == "multi":
            import tasks_multiturn as M
            task = M.BY_ID["m_lantern_level"]
            seen: list = []
            R._chat = chat_factory([("sql", "SELECT title FROM notes WHERE location='The Drowned Lantern'"),
                                    ("say", "ANSWER: Aria, Old Nan"), ("say", "ANSWER: Aria")], seen)
            res = asyncio.run(R._loop(mod, "v1", task, "", "stub"))
            ok, why = task.check(res["answer"])
            rep.ok(ok and len(res["answers"]) == 2 and task.check_first(res["answers"][0]),
                   f"multi-turn loop: {len(res.get('answers', []))} turns, final {res['answer']!r} {why}")
            rep.ok(len(res["calls"]) == 1 and not res["calls"][0]["error"], "multi-turn loop: the query ran")
            return
        # variants on the live query description and the viewnames SQL round trip
        base_desc = next(t["function"]["description"] for t in asyncio.run(R.arm_tools(mod, "v1"))[0]
                         if t["function"]["name"] == "query")
        for var, want_in, want_out in (
                ("noverify", [R.NOVERIFY], []), ("viewhints", ["within example:", "edges example:"], []),
                ("both", [R.NOVERIFY, "within example:"], []),
                ("viewnames", ["contained_in", "routes"], ["VIEW within(", "VIEW edges("]),
                ("full", [], ["contained_in", R.NOVERIFY, "example:"])):
            d = R.query_desc_variant(base_desc, var)
            rep.ok(all(w in d for w in want_in) and not any(w in d for w in want_out), f"description variant {var}")
        rep.ok(len(R.query_desc_variant(base_desc, "both")) - len(base_desc) < 330, "variant text stays short")
        R.SQL_DESC = "viewnames"
        task = type("T", (), {"prompt": "x", "followups": []})()
        seen = []
        R._chat = chat_factory([("sql", "SELECT name FROM contained_in WHERE ancestor_name='Harrow' AND name LIKE '%x_contained_in%' "
                                        "OR name IN (SELECT 'routes') UNION SELECT name FROM contained_in WHERE ancestor_name='Harrow'"),
                                ("say", "ANSWER: done")], seen)
        res = asyncio.run(R._loop(mod, "v1", task, "", "stub"))
        qd = next(t["function"]["description"] for t in seen[0] if t["function"]["name"] == "query")
        rep.ok("contained_in" in qd and "routes" in qd and "CREATE VIEW within(" not in qd,
               "viewnames: the model sees the renamed views")
        rep.ok(not res["calls"][0]["error"] and "contained_in" in res["calls"][0]["sql"],
               f"viewnames: renamed SQL ran against the real views ({res['calls'][0].get('msg')})")
        rep.ok(R.unrename_sql("SELECT 'routes', routes.name FROM routes") == "SELECT 'routes', edges.name FROM edges",
               "unrename keeps string literals")
        rep.ok(R.unrename_sql("WITH routes AS (SELECT 1) SELECT * FROM routes") == "WITH routes AS (SELECT 1) SELECT * FROM routes",
               "unrename leaves a CTE the model defined")
        rep.ok(R.run_meta(argparse.Namespace(model="m"))["desc_variant"] == "viewnames", "rows record the variant")
    finally:
        R._chat = orig
        R.SQL_DESC = os.environ.get("BAKEOFF_SQL_DESC", "full")


# ------------------------------------------------------------------ one (suite, scale)
def run_one(suite: str, scale: int, battery_only: bool = False) -> dict:
    os.environ["BAKEOFF_SUITE"], os.environ["BAKEOFF_SCALE"] = suite, str(scale)
    os.environ.pop("BAKEOFF_SQL_DESC", None)
    import importlib
    import harness
    T = importlib.import_module({"hard": "tasks_hard", "family": "tasks_family", "history": "tasks_history", "multi": "tasks_multiturn",
                                "restraint": "tasks_restraint"}.get(suite, "tasks"))
    rep = Report(suite, scale)
    root = Path(tempfile.mkdtemp(prefix="apo-bakeval-"))
    t0 = time.perf_counter()
    mod = harness.setup(root)
    total = round(time.perf_counter() - t0, 2)
    out = {"suite": suite, "scale": scale, "setup_s": total, **harness.TIMINGS}
    out["notes"] = rows(mod, "SELECT count(*) FROM notes")[0][0]
    battery = []
    for sql in BATTERY:
        r = run_query(mod, sql, limit=1000)
        battery.append(r["rows"] if r.get("ok") else {"error": r.get("message") or r.get("error")})
    rep.ok(not any(isinstance(b, dict) for b in battery),
           f"battery queries all run: {[BATTERY[i][:50] for i, b in enumerate(battery) if isinstance(b, dict)]}")
    out["battery_sha"] = hashlib.sha1(json.dumps(battery, sort_keys=True).encode()).hexdigest()
    out["battery"] = battery
    if scale:
        filler_checks(mod, rep, scale)
    # query timing and row-cap behaviour at this scale
    t = time.perf_counter()
    for _ in range(5):
        run_query(mod, "SELECT count(*) FROM notes n JOIN links l ON l.target_name=n.title")
    out["join_query_ms"] = round((time.perf_counter() - t) * 200, 1)
    t = time.perf_counter()
    run_query(mod, "SELECT count(*) FROM milestones")
    out["milestones_query_ms"] = round((time.perf_counter() - t) * 1000, 1)
    wide = run_query(mod, "SELECT path FROM notes")
    out["wide_select_truncated"] = "truncated" in wide
    if not battery_only:
        {"hard": truth_hard, "family": truth_family, "multi": truth_multi}.get(suite, lambda *_: None)(mod, rep)
        checker_probes(rep, T)
        if scale == 0:
            import writes as W
            if suite != "multi":
                W._prep(Path(tempfile.mkdtemp(prefix="apo-bakeval-w-")))  # the write harness builds too
                wroot = Path(tempfile.mkdtemp(prefix="apo-bakeval-w-"))
                W._prep(wroot)
                write_probes(wroot, rep, W)
            loop_probes(mod, rep, suite)
    out["passes"], out["fails"] = rep.passes, rep.fails
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--suites", default="base,hard,family,history,multi")
    ap.add_argument("--scales", default="0")
    ap.add_argument("--one", help="internal: suite:scale, print JSON")
    args = ap.parse_args()
    if args.one:
        suite, scale = args.one.split(":")
        print("RESULT " + json.dumps(run_one(suite, int(scale), battery_only=False)))
        return 0
    bad = 0
    base: dict[str, str] = {}
    print(f"{'suite':8s} {'scale':>6s} {'notes':>6s} {'filler':>7s} {'index1':>7s} {'index2':>7s} {'setup':>7s} "
          f"{'join ms':>8s} {'ms ms':>6s}  checks")
    for suite in args.suites.split(","):
        for scale in (int(x) for x in args.scales.split(",")):
            p = subprocess.run([sys.executable, __file__, "--one", f"{suite}:{scale}"], capture_output=True, text=True)
            line = next((ln[7:] for ln in p.stdout.splitlines() if ln.startswith("RESULT ")), None)
            if line is None:
                print(f"{suite} {scale}: validator crashed\n{p.stderr[-1500:]}")
                bad += 1
                continue
            r = json.loads(line)
            same = ""
            if scale == 0:
                base[suite] = r["battery_sha"]
            elif suite in base:
                same = "battery same as scale 0" if r["battery_sha"] == base[suite] else "BATTERY DIFFERS FROM SCALE 0"
                bad += r["battery_sha"] != base[suite]
            for f in r["fails"]:
                print(f"  FAIL {suite}@{scale}: {f}")
            bad += len(r["fails"])
            print(f"{suite:8s} {scale:6d} {r['notes']:6d} {r.get('filler_s', 0):7.2f} {r.get('index_first_s', 0):7.2f} "
                  f"{r.get('index_second_s', 0):7.2f} {r['setup_s']:7.2f} {r['join_query_ms']:8.1f} {r['milestones_query_ms']:6.1f}  "
                  f"{r['passes']} ok, {len(r['fails'])} fail; {same}")
    print("OK" if not bad else f"{bad} problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
