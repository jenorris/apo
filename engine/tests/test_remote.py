"""apo_engine.remote: `apo-engine call|tools` over stdlib HTTP (D22)."""

from __future__ import annotations

import io
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from apo_engine import remote


class _FakeMcp(BaseHTTPRequestHandler):
    """Minimal streamable-HTTP MCP server: JSON or SSE replies, one session id."""

    sse = False
    seen: list[dict] = []

    def log_message(self, *a):  # silence test output
        pass

    def do_POST(self):  # noqa: N802 - http.server API
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).seen.append({"body": body, "auth": self.headers.get("Authorization"),
                                "session": self.headers.get("Mcp-Session-Id")})
        method = body.get("method")
        if "id" not in body:  # notification
            self.send_response(202)
            self.end_headers()
            return
        if method == "initialize":
            result = {"protocolVersion": "2025-03-26", "capabilities": {}, "serverInfo": {"name": "fake"}}
        elif method == "tools/list":
            if not body.get("params", {}).get("cursor"):
                result = {"tools": [{"name": "read_note", "description": "Read a note.\nMore."}],
                          "nextCursor": "p2"}
            else:
                result = {"tools": [{"name": "query", "description": "SQL."}]}
        elif method == "tools/call":
            name = body["params"]["name"]
            args = body["params"]["arguments"]
            if name == "fail":
                result = {"content": [{"type": "text", "text": json.dumps({"ok": False, "error": "nope"})}],
                          "isError": True}
            elif name == "structured":
                result = {"content": [], "structuredContent": {"ok": True, "args": args}}
            elif name == "plain":
                result = {"content": [{"type": "text", "text": "not json"}]}
            else:
                result = {"content": [{"type": "text", "text": json.dumps({"ok": True, "args": args})}]}
        else:
            reply = {"jsonrpc": "2.0", "id": body["id"], "error": {"code": -32601, "message": "no such method"}}
            return self._send(reply)
        self._send({"jsonrpc": "2.0", "id": body["id"], "result": result})

    def _send(self, reply: dict) -> None:
        data = json.dumps(reply)
        self.send_response(200)
        self.send_header("Mcp-Session-Id", "sess-1")
        if type(self).sse:
            payload = f"event: message\ndata: {data}\n\n".encode()
            self.send_header("Content-Type", "text/event-stream")
        else:
            payload = data.encode()
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class SsePayloadTest(unittest.TestCase):
    def test_json_line_separators_do_not_end_a_line(self):
        data = json.dumps({"t": "a\u2028b\u2029c\u0085d"}, ensure_ascii=False)
        for nl in ("\n", "\r\n", "\r"):
            body = f"event: message{nl}data: {data}{nl}{nl}"
            self.assertEqual(json.loads(remote.sse_payload(body)), json.loads(data))

    def test_last_event_wins_and_data_lines_join(self):
        self.assertEqual(remote.sse_payload('data: {"a":1}\n\ndata: {"b":\ndata: 2}\n\n: ping\n\n'), '{"b":\n2}')
        self.assertEqual(remote.sse_payload(": ping\n\n"), "")


class RemoteTest(unittest.TestCase):
    def setUp(self):
        _FakeMcp.seen = []
        _FakeMcp.sse = False
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeMcp)
        self.url = f"http://127.0.0.1:{self.server.server_port}/mcp"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self._env = mock.patch.dict(os.environ, {"APO_MCP_URL": self.url}, clear=False)
        self._env.start()
        for k in ("APO_MCP_TOKEN", "APO_SERVER_URL", "APO_TOKEN"):
            os.environ.pop(k, None)

    def tearDown(self):
        self._env.stop()
        self.server.shutdown()
        self.server.server_close()

    def _call(self, argv, stdin=""):
        out = io.StringIO()
        rc = remote.cmd_call(argv, out=out, stdin=io.StringIO(stdin))
        return rc, out.getvalue()

    def test_call_prints_parsed_text_result(self):
        rc, out = self._call(["read_note", "--args", '{"path": "x.md"}'])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out), {"ok": True, "args": {"path": "x.md"}})

    def test_call_reuses_the_session_id(self):
        self._call(["read_note"])
        sessions = [s["session"] for s in _FakeMcp.seen]
        self.assertIsNone(sessions[0])
        self.assertTrue(all(s == "sess-1" for s in sessions[1:]))

    def test_call_over_sse(self):
        _FakeMcp.sse = True
        rc, out = self._call(["read_note", "--args=" + '{"path": "y.md"}'])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["args"], {"path": "y.md"})

    def test_call_prefers_structured_content(self):
        rc, out = self._call(["structured", "--args", '{"a": 1}'])
        self.assertEqual(json.loads(out), {"ok": True, "args": {"a": 1}})

    def test_call_non_json_text_prints_as_a_string(self):
        rc, out = self._call(["plain"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out), "not json")

    def test_is_error_exits_1_after_printing(self):
        rc, out = self._call(["fail"])
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["error"], "nope")

    def test_args_from_stdin(self):
        rc, out = self._call(["read_note"], stdin='{"path": "z.md"}\n')
        self.assertEqual(json.loads(out)["args"], {"path": "z.md"})

    def test_no_args_means_empty_object(self):
        rc, out = self._call(["read_note"])
        self.assertEqual(json.loads(out)["args"], {})

    def test_bad_args_refused(self):
        for bad in ("[1]", "{nope"):
            with self.assertRaises(remote.RemoteError):
                self._call(["read_note", "--args", bad])

    def test_bearer_token_from_flag_and_env(self):
        self._call(["read_note", "--bearer-token", "t1"])
        self.assertEqual(_FakeMcp.seen[-1]["auth"], "Bearer t1")
        with mock.patch.dict(os.environ, {"APO_MCP_TOKEN": "t2"}):
            self._call(["read_note"])
        self.assertEqual(_FakeMcp.seen[-1]["auth"], "Bearer t2")

    def test_server_url_flag_overrides_env(self):
        os.environ["APO_MCP_URL"] = "http://127.0.0.1:1/mcp"
        rc, _ = self._call(["--server-url", self.url, "read_note"])
        self.assertEqual(rc, 0)

    def test_pre_1_0_names_refused(self):
        with self.assertRaisesRegex(remote.RemoteError, "--server-url"):
            self._call(["read_note", "--server", self.url])
        with self.assertRaisesRegex(remote.RemoteError, "--bearer-token"):
            self._call(["read_note", "--token", "x"])
        with mock.patch.dict(os.environ, {"APO_TOKEN": "x"}):
            with self.assertRaisesRegex(remote.RemoteError, "APO_MCP_TOKEN"):
                self._call(["read_note"])

    def test_tools_lists_every_page_first_line_only(self):
        out = io.StringIO()
        self.assertEqual(remote.cmd_tools([], out=out), 0)
        lines = out.getvalue().splitlines()
        self.assertEqual([ln.split()[0] for ln in lines], ["read_note", "query"])
        self.assertTrue(lines[0].endswith("Read a note."))

    def test_unreachable_server_is_a_clean_error(self):
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"APO_MCP_URL": "http://127.0.0.1:1/mcp"}), \
                mock.patch("sys.stderr", err):
            rc = remote.main(["tools"])
        self.assertEqual(rc, 1)
        self.assertIn("apo-engine: cannot reach the Apo engine", err.getvalue())

    def test_usage_error(self):
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            self.assertEqual(remote.main(["call"]), 1)
        self.assertIn("usage: apo-engine call", err.getvalue())


if __name__ == "__main__":
    unittest.main()
