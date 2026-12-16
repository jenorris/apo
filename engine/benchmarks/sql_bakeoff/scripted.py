"""Scripted best-case comparison: the fewest calls a well-informed agent needs per task,
run through the in-process MCP client. Client-side joins are done here in Python and
count as zero calls (an agent would spend reasoning tokens on them instead).

    cd engine && PYTHONPATH=src .venv/bin/python benchmarks/sql_bakeoff/scripted.py --reps 20 --out r.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

CH = "okf_type='Character'"
ST = "json_extract(fm,'$.status')"
SQL = {
    "path_level": "SELECT json_extract(fm,'$.level') FROM notes WHERE title='Aria'",
    "heading_rel": "SELECT text FROM chunks WHERE path='characters/Brother Aldo.md' AND heading LIKE '%Relationships%'",
    "fm_dead": f"SELECT title FROM notes WHERE {CH} AND {ST}='dead'",
    "fm_top_level": f"SELECT title FROM notes WHERE {CH} AND {ST}='alive' ORDER BY json_extract(fm,'$.level') DESC LIMIT 1",
    "fm_count_faction": f"SELECT count(*) FROM notes WHERE {CH} AND json_extract(fm,'$.faction')='[[Red Hand]]'",
    "fm_tag": f"SELECT title FROM notes, json_each(fm,'$.tags') t WHERE {CH} AND t.value='spy'",
    "fm_avg": f"SELECT avg(json_extract(fm,'$.level')) FROM notes WHERE json_extract(fm,'$.faction')='[[Silver Wake]]'",
    "backlinks_gull": "SELECT DISTINCT source FROM links WHERE target='places/The Gull.md'",
    "neighbors_lantern": "SELECT kind, source, target FROM links WHERE (source='places/The Drowned Lantern.md' AND kind='part_of') OR (target='places/The Drowned Lantern.md' AND kind='located_at')",
    "dangling": "SELECT source, target FROM links WHERE status='dangling'",
    "recent_session": "SELECT title FROM notes WHERE okf_type='Session' ORDER BY json_extract(fm,'$.date') DESC LIMIT 1",
    "recent_modified": "SELECT path FROM notes WHERE vault='rules' AND path LIKE 'rules/%' ORDER BY modified DESC LIMIT 1",
    "mv_counts": "SELECT vault, okf_type, count(*) FROM notes WHERE okf_type IN ('Rule','Character') GROUP BY 1,2",
    "mv_travel": "SELECT n.path, json_extract(n.fm,'$.hours'), json_extract(n.fm,'$.status'), (SELECT text FROM chunks WHERE path='rules/Travel.md' AND vault='rules' LIMIT 1) FROM notes n WHERE n.title='Harrow to Greyspire'",
    "join_red_hand_harrow": f"SELECT DISTINCT n.title FROM notes n JOIN links l ON l.source=n.path AND l.vault=n.vault WHERE {CH} AND {ST}='alive' AND json_extract(n.fm,'$.faction')='[[Red Hand]]' AND l.target='places/Harrow.md'",
    "join_inside_harrow": "SELECT c.source FROM links c JOIN links p ON p.source=c.target WHERE c.kind='located_at' AND p.kind='part_of' AND p.target='places/Harrow.md'",
    "join_dead_in_session": f"SELECT DISTINCT json_extract(n.fm,'$.faction') FROM notes n JOIN links l ON l.target=n.path WHERE {CH} AND {ST}='dead' AND l.source LIKE 'sessions/%'",
    "fts_living_debt": f"SELECT n.title FROM fts f JOIN notes n ON n.path=f.path AND n.vault=f.vault WHERE f.q='debt' AND {ST}='alive'",
    "fts_oil": "SELECT path FROM fts WHERE q='\"cursed lantern oil\"'",
    "spatial_open_from_harrow": "SELECT r.source, t.target FROM links r JOIN links t ON t.source=r.source AND t.kind='route_to' JOIN notes n ON n.path=r.source WHERE r.kind='route_from' AND r.target='places/Harrow.md' AND json_extract(n.fm,'$.status')='open'",
    "spatial_reach": "SELECT json_extract(r.fm,'$.hours') FROM notes a, notes r WHERE a.title='Brother Aldo' AND r.okf_type='Route' AND json_extract(r.fm,'$.status')='open' AND json_extract(r.fm,'$.from')='[[Harrow]]' AND json_extract(r.fm,'$.to')=json_extract(a.fm,'$.location')",
    "spatial_in_harrow": "WITH RECURSIVE inside(p) AS (SELECT 'places/Harrow.md' UNION SELECT l.source FROM links l JOIN inside ON l.target=inside.p WHERE l.kind='part_of') SELECT l.source FROM links l JOIN inside ON l.target=inside.p WHERE l.kind='located_at'",
    "ms_died": "SELECT path, summary FROM milestones WHERE summary LIKE 'status:%→ dead'",
    "ms_garrick_before": "SELECT summary FROM milestones WHERE path='characters/Garrick.md'",
    "ms_count": "SELECT count(*) FROM milestones",
    "stale_mira": None,  # SQL reads the index (stale); the right plan is read_note on the disk
}


def _j(text):
    try:
        return json.loads(text)
    except Exception:  # noqa: BLE001
        return {}


async def tools_plan(call, tid):
    """Fewest current-tool calls; returns the text the agent would answer from."""
    F = lambda where, **kw: call("filter_notes", {"where": where, **kw})  # noqa: E731
    G = lambda path, **kw: call("graph_neighbors", {"path": path, **kw})  # noqa: E731
    R = lambda path, **kw: call("read_note", {"path": path, **kw})  # noqa: E731
    if tid == "path_level":
        return await R("characters/Aria.md")
    if tid == "heading_rel":
        return await R("characters/Brother Aldo.md", heading="Relationships")
    if tid == "fm_dead":
        return await F({"okf_type": "Character", "status": "dead"})
    if tid == "fm_top_level":
        return await F({"okf_type": "Character", "status": "alive"}, sort="level", order="desc", limit=1)
    if tid == "fm_count_faction":
        return await F({"okf_type": "Character", "faction": "[[Red Hand]]"})
    if tid == "fm_tag":
        return await F({"okf_type": "Character", "tags": "spy"})
    if tid == "fm_avg":
        return await F({"faction": "[[Silver Wake]]"}, fields=["level"])
    if tid == "backlinks_gull":
        return await G("places/The Gull.md", direction="in")
    if tid == "neighbors_lantern":
        return await G("places/The Drowned Lantern.md")
    if tid == "dangling":
        return await call("vault", {"request": {"action": "export", "include_unresolved": True}})
    if tid == "recent_session":
        return await F({"okf_type": "Session"}, sort="date", order="desc", limit=1)
    if tid == "recent_modified":
        return await F({}, vault="rules", folder="rules", limit=1)
    if tid == "mv_counts":
        return (await F({"okf_type": "Rule"}, vault="rules", limit=1)) + (await F({"okf_type": "Character"}, limit=1))
    if tid == "mv_travel":
        return (await R("rules/Travel.md", vault="rules")) + (await R("routes/Harrow to Greyspire.md"))
    if tid == "join_red_hand_harrow":
        a = await F({"okf_type": "Character", "status": "alive", "faction": "[[Red Hand]]"})
        b = await G("places/Harrow.md", direction="in")
        return a + b
    if tid == "join_inside_harrow":
        return await G("places/Harrow.md", direction="in", depth=2)
    if tid == "join_dead_in_session":
        dead = await F({"okf_type": "Character", "status": "dead"}, fields=["faction"])
        out = dead
        for p in ("characters/Brother Aldo.md", "characters/Tobin.md", "characters/Vex.md"):
            out += await G(p, direction="in")
        return out
    if tid == "fts_living_debt":
        return (await call("search_notes", {"query": "debt"})) + (await F({"okf_type": "Character", "status": "alive"}))
    if tid == "fts_oil":
        return await call("search_notes", {"query": "cursed lantern oil"})
    if tid == "spatial_open_from_harrow":
        return await F({"okf_type": "Route", "status": "open"}, fields=["from", "to", "hours"])
    if tid == "spatial_reach":
        return (await R("characters/Brother Aldo.md")) + (await F({"okf_type": "Route", "status": "open"}, fields=["from", "to", "hours"]))
    if tid == "spatial_in_harrow":
        return await G("places/Harrow.md", direction="in", depth=2)
    if tid == "ms_died":
        lst = _j(await F({"okf_type": "Character"}, limit=50))
        out = ""
        for m in lst.get("results") or lst.get("notes") or lst.get("matches") or []:
            out += await call("history", {"path": m.get("path") if isinstance(m, dict) else m})
        return out
    if tid == "ms_garrick_before":
        return await call("history", {"path": "characters/Garrick.md"})
    if tid == "ms_count":
        lst = _j(await F({}, limit=100))
        out = ""
        for m in lst.get("results") or lst.get("notes") or lst.get("matches") or []:
            out += await call("history", {"path": m.get("path") if isinstance(m, dict) else m})
        return out
    if tid == "stale_mira":
        return await R("characters/Mira.md")
    raise KeyError(tid)


async def run(mod, reps: int):
    from fastmcp import Client
    import tasks as T
    rows = []
    async with Client(mod.mcp) as client:
        for arm in ("tools", "sql"):
            for t in T.TASKS:
                lat, calls, chars, ok, sample = [], 0, 0, None, ""
                for _ in range(reps):
                    stats = {"calls": 0, "chars": 0, "ms": []}

                    async def call(name, args):
                        t0 = time.perf_counter()
                        r = await client.call_tool(name, args, raise_on_error=False)
                        stats["ms"].append((time.perf_counter() - t0) * 1000)
                        text = "\n".join(getattr(c, "text", "") for c in r.content)
                        stats["calls"] += 1
                        stats["chars"] += len(text)
                        return text
                    t0 = time.perf_counter()
                    if arm == "sql" and SQL[t.id]:
                        text = await call("vault", {"request": {"action": "query", "sql": SQL[t.id]}})
                    else:
                        text = await tools_plan(call, t.id)
                    lat.append((time.perf_counter() - t0) * 1000)
                    calls, chars, sample = stats["calls"], stats["chars"], text
                data = sample.lower()
                miss = [e for e in t.expect if e.lower() not in data]
                rows.append({"task": t.id, "family": t.family, "arm": arm, "calls": calls, "reply_chars": chars,
                             "reply_tokens_est": chars // 4, "p50_ms": round(statistics.median(lat), 1),
                             "p95_ms": round(sorted(lat)[max(0, int(len(lat) * 0.95) - 1)], 1),
                             "answer_in_reply": not miss, "missing": miss,
                             "sql_error": ('"ok": false' in sample or '"ok":false' in sample)})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=20)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    import harness
    mod = harness.setup(Path(tempfile.mkdtemp(prefix="apo-sqlbake-")))
    rows = asyncio.run(run(mod, a.reps))
    for r in rows:
        print(f"{r['task']:26s} {r['arm']:5s} calls={r['calls']:2d} tok~{r['reply_tokens_est']:6d} "
              f"p50={r['p50_ms']:7.1f} p95={r['p95_ms']:7.1f} ok={r['answer_in_reply']} {r['missing'] or ''}")
    if a.out:
        Path(a.out).write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
