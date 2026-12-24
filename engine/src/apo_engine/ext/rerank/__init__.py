"""Rerank extension: optional cross-encoder reranking and the labeled search eval."""

from __future__ import annotations

import os
from typing import Any

from apo_engine import config
from apo_engine.extensions import Extension


class RerankExtension(Extension):
    name = "rerank"
    summary = "Cross-encoder reranker (APO_RERANK=1, fastembed extra) and `apo-engine search-eval|check-evals`."

    def reranks(self) -> bool:
        return bool(config.RERANK)

    def rerank(self, query: str, texts: list[str]) -> tuple[list[float] | None, dict[str, Any]] | None:
        from apo_engine.ext.rerank.rerank import rerank_scores

        return rerank_scores(query, texts)

    def cli_commands(self, subparsers: Any) -> None:
        pe = subparsers.add_parser(
            "search-eval",
            help="labeled search-quality eval (hit@k / MRR) — file format in docs/examples/",
        )
        pe.add_argument("--file", required=True, help="YAML eval file (lives outside the repo)")
        pe.add_argument("-k", type=int, default=0, help="cutoff (default: file `k` or 5)")
        pe.add_argument("--vault", default=os.environ.get("APO_VAULT", ""), help="usage-contract vault_id ($APO_VAULT)")
        pe.add_argument("--exclude", nargs="*", default=[], help="glob(s) applied to every query")
        pe.add_argument("--json", action="store_true")
        pe.add_argument("--verbose", action="store_true", help="also list per-query passes")
        pe.set_defaults(func=_cmd_search_eval)

        pce = subparsers.add_parser(
            "check-evals",
            help="run every discovered search-eval fixture (docs/examples/ + ~/.apo/); "
            "fail on stale expect paths or hit@k regression vs a stored baseline",
        )
        pce.add_argument(
            "--dir",
            action="append",
            default=None,
            help="fixture directory to scan (repeatable; default: docs/examples + ~/.apo)",
        )
        pce.add_argument(
            "--regress-threshold",
            type=float,
            default=15.0,
            help="max allowed hit@k point drop vs stored baseline before failing (default 15)",
        )
        pce.add_argument(
            "--write-baseline",
            action="store_true",
            help="snapshot current hit@k/MRR/composition as each fixture's new baseline "
            "(<fixture>.baseline.json) instead of checking against one; always exits 0",
        )
        pce.add_argument("--json", action="store_true")
        pce.set_defaults(func=_cmd_check_evals)


def _cmd_search_eval(args) -> int:
    import json

    from apo_engine.ext.rerank import search_eval

    report = search_eval.run_eval(
        args.file,
        k=args.k,
        vault=getattr(args, "vault", "") or "",
        exclude=args.exclude or None,
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(search_eval.format_report(report, verbose=args.verbose))
    # Distinct, non-zero exit when the fixture itself is stale (expect paths gone
    # missing) — separate signal from an ordinary ranking miss, which stays exit 0
    # here (the routine `check-evals` gate is what fails a build on those).
    return 2 if report.get("stale_expect_count") else 0


def _cmd_check_evals(args) -> int:
    import json
    import sys

    from apo_engine.ext.rerank import search_eval

    files = search_eval.discover_eval_files(args.dir)
    if not files:
        print("check-evals: no fixture files found (docs/examples/ + ~/.apo/)", file=sys.stderr)
        return 1
    results = [
        search_eval.check_eval_file(
            f,
            regress_threshold=args.regress_threshold,
            save_new_baseline=args.write_baseline,
        )
        for f in files
    ]
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        print(search_eval.format_check_evals_report(results))
    if args.write_baseline:
        return 0
    return search_eval.check_evals_exit_code(results)
