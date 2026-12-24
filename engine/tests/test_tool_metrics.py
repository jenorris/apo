"""Unit tests for tool-use analytics SQLite + rollups."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sqlite3

from apo_engine.ext.telemetry import tool_metrics


class ToolMetricsTest(unittest.TestCase):
    def test_record_and_rollup(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "metrics.sqlite"
            tool_metrics.record_call(
                collection="test",
                tool="search_notes",
                ok=True,
                duration_ms=12.5,
                req_bytes=40,
                resp_bytes=800,
                flags={"folder_set": True, "used_alias": True},
                path=db_path,
            )
            tool_metrics.record_call(
                collection="test",
                tool="filter_notes",
                ok=False,
                error="bad_query",
                duration_ms=3.0,
                req_bytes=20,
                resp_bytes=50,
                flags={"fields_set": True},
                path=db_path,
            )
            tool_metrics.record_call(
                collection="test",
                tool="search_notes",
                ok=True,
                duration_ms=8.0,
                req_bytes=30,
                resp_bytes=400,
                flags={"expected_mtime_set": True},
                path=db_path,
            )
            tool_metrics.record_call(
                collection="test",
                tool="patch_note",
                ok=False,
                error="validation_error",
                duration_ms=2.0,
                req_bytes=10,
                resp_bytes=20,
                flags={"error_shape": ["union_tag_not_found:ops.0", "missing:op"]},
                path=db_path,
            )
            events = tool_metrics.read_events("test", path=db_path)
            self.assertEqual(len(events), 4)
            row = events[0]
            self.assertEqual(row["tool"], "search_notes")
            self.assertTrue(row["ok"])
            self.assertEqual(row["apo_version"], tool_metrics.engine_version())
            self.assertNotIn("path", row)
            self.assertNotIn("content", row)

            stats = tool_metrics.tool_stats("test", days=None, path=db_path)
            self.assertEqual(stats["calls"], 4)
            self.assertEqual(stats["engine_version"], tool_metrics.engine_version())
            self.assertIn(tool_metrics.engine_version(), stats["by_version"])
            self.assertEqual(
                stats["by_version"][tool_metrics.engine_version()]["calls"], 4
            )
            self.assertEqual(stats["ok_count"], 2)
            self.assertEqual(stats["error_count"], 2)
            self.assertEqual(stats["by_error"]["bad_query"], 1)
            self.assertEqual(stats["by_error"]["validation_error"], 1)
            self.assertEqual(stats["by_error_shape"]["union_tag_not_found:ops.0"], 1)
            self.assertEqual(stats["by_error_shape"]["missing:op"], 1)
            by_tool = {t["tool"]: t for t in stats["by_tool"]}
            self.assertEqual(by_tool["search_notes"]["calls"], 2)
            self.assertEqual(by_tool["filter_notes"]["error"], 1)
            self.assertEqual(
                by_tool["patch_note"]["by_error_shape"]["union_tag_not_found:ops.0"],
                1,
            )

    def test_schema_ddl_runs_once_and_all_events_land_after_flush(self):
        n = 120  # spans more than one drain batch
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "metrics.sqlite"
            with mock.patch.object(
                tool_metrics, "_ensure_schema", wraps=tool_metrics._ensure_schema
            ) as ensure:
                for i in range(n):
                    tool_metrics.record_call(
                        collection="bulk",
                        tool="search_notes",
                        ok=True,
                        duration_ms=float(i),
                        path=db_path,
                    )
                tool_metrics.flush()
                self.assertEqual(ensure.call_count, 1)
                events = tool_metrics.read_events("bulk", path=db_path)
                self.assertEqual(ensure.call_count, 1)
            self.assertEqual(len(events), n)

    def test_extract_arg_flags(self):
        flags = tool_metrics.extract_arg_flags(
            {
                "top_k": 5,
                "folder": "areas/threads",
                "fields": ["status"],
                "expected_modified": 1.0,
                "ops": [{"op": "set_field", "field": "status", "value": "a"}],
                "path": "secret.md",
                "text": "should not appear",
            }
        )
        self.assertTrue(flags["used_alias"])
        self.assertTrue(flags["folder_set"])
        self.assertTrue(flags["fields_set"])
        self.assertTrue(flags["expected_mtime_set"])
        self.assertEqual(flags["ops_count"], 1)
        self.assertNotIn("path", flags)
        self.assertNotIn("text", flags)

    def test_extract_arg_flags_body_aliases(self):
        write_flags = tool_metrics.extract_arg_flags(
            {"path": "a.md", "text": "body"},
            tool="write_note",
        )
        self.assertTrue(write_flags["used_alias"])
        canonical = tool_metrics.extract_arg_flags(
            {"path": "a.md", "content": "body"},
            tool="write_note",
        )
        self.assertNotIn("used_alias", canonical)

    def test_extract_arg_flags_counts_if_match_as_the_precondition(self):
        flags = tool_metrics.extract_arg_flags({"path": "a.md", "if_match": "1.5", "append": "x"}, tool="edit_note")
        self.assertTrue(flags["expected_mtime_set"])

    def test_days_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "metrics.sqlite"
            conn = sqlite3.connect(str(db_path))
            tool_metrics._ensure_schema(conn)
            conn.execute(
                """
                INSERT INTO tool_calls (
                    ts, collection, tool, ok, duration_ms, req_bytes, resp_bytes
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    "2020-01-01T00:00:00Z",
                    "t",
                    "search_notes",
                    True,
                    1.0,
                    1,
                    1,
                ],
            )
            conn.commit()
            conn.close()
            tool_metrics.record_call(
                collection="t",
                tool="append_note",
                ok=True,
                path=db_path,
            )
            stats = tool_metrics.tool_stats("t", days=7, path=db_path)
            self.assertEqual(stats["calls"], 1)
            self.assertEqual(stats["by_tool"][0]["tool"], "append_note")

    def test_store_is_sqlite_wal(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "metrics.sqlite"
            tool_metrics.record_call(
                collection="t", tool="read_note", ok=True, path=db_path
            )
            tool_metrics.read_events("t", path=db_path)  # flush + migrate
            conn = sqlite3.connect(str(db_path))
            try:
                mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            finally:
                conn.close()
            self.assertEqual(mode, "wal")
            self.assertEqual(
                tool_metrics.metrics_db_path(None).name, "metrics.sqlite"
            )

    def test_event_shape_round_trips(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "metrics.sqlite"
            tool_metrics.record_call(
                collection="t",
                tool="patch_note",
                ok=False,
                error="boom",
                duration_ms=12.5,
                req_bytes=7,
                resp_bytes=9,
                flags={
                    "folder_set": True,
                    "ops_count": 3,
                    "error_shape": ["ValueError:ops[0]"],
                },
                vault_id="work",
                path=db_path,
            )
            (event,) = tool_metrics.read_events("t", path=db_path)
            self.assertEqual(event["tool"], "patch_note")
            self.assertIs(event["ok"], False)
            self.assertEqual(event["error"], "boom")
            self.assertEqual(event["duration_ms"], 12.5)
            self.assertEqual((event["req_bytes"], event["resp_bytes"]), (7, 9))
            self.assertIs(event["folder_set"], True)
            self.assertEqual(event["ops_count"], 3)
            self.assertEqual(event["error_shape"], ["ValueError:ops[0]"])
            self.assertEqual(event["vault_id"], "work")

    def test_no_duckdb_and_no_second_exporter(self):
        import importlib.util
        import sys

        self.assertNotIn("duckdb", sys.modules)
        self.assertIsNone(importlib.util.find_spec("apo_engine.otel_forwarder"))


if __name__ == "__main__":
    unittest.main()
