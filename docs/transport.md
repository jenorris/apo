# Transport and Docker

The default is the stdio transport, which is local-only. This page covers the optional shared-server modes.

## HTTP transport

Default is stdio — one subprocess per client (Claude Code, Cursor, each Hermes
gateway), the way `mcp_servers.apo` config launches `apo-mcp` today.
`just mcp-http` (or `APO_MCP_TRANSPORT=http`) runs a shared, long-lived server over
HTTP instead — many clients can point at one warm process (adapted from
[tobi/qmd](https://github.com/tobi/qmd)'s `qmd mcp --http`), avoiding N cold-loaded
copies of the same embed model / bindings cache / metrics state. DNS-rebinding
protection is on (`host_origin_protection="auto"`, FastMCP's own guard, off by
default upstream — verify this stays true after any FastMCP upgrade via
`engine/tests/test_mcp_http_transport.py`); loopback is always trusted,
`APO_MCP_ALLOWED_HOSTS` / `APO_MCP_ALLOWED_ORIGINS` (comma-separated) only ever add a
non-loopback client on top.

## Docker

`Dockerfile` (repo root) packages the HTTP-transport server — vault data is
bind-mounted, not baked in. `docker build -t apo-engine .` then see the
Dockerfile's header comment for a full `docker run` example (vault mount,
persistent `~/.apo` state volume, optional `APO_MCP_AUTH=google`).

## Remote calls

`apo-engine call <tool> [--args '<json>']` and `apo-engine tools` talk MCP over
HTTP to whichever server `--server-url` or `$APO_MCP_URL` names, with no local
vault access, so they work against a container too. See [cli.md](cli.md).
