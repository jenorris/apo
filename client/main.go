// Command apo-remote is a thin MCP client for a running apo-engine server
// (streamable-HTTP transport, engine/mcp/server.py APO_MCP_TRANSPORT=http).
//
// It has no local vault access and no engine dependencies
// (sqlite-vec, watchdog, ...) — every command is a single MCP tool call over
// the wire. For the same commands run in-process against a local vault with
// no server required, see the apo-local console script (apo_engine.cli_ops,
// Python, part of the apo-engine package) — or the unified `apo` entry
// point's bare note verbs, which call the same backend.
//
// Named apo-remote, not apo: naming-consolidation pass (0.29) gave the
// Python-side unified CLI the `apo` console script name (apo_engine.cli_apo,
// dispatching in-process to the apo-engine/apo-local backends). This binary
// had reserved `apo` for itself since 0.27.0 but has essentially no
// adoption yet, so it gives the name up rather than the other way around.
//
// Any tool the server exposes can be reached via `apo-remote call <tool>
// --args '<json>'` — the generic path is the source of truth, so this
// binary never goes stale when the server adds or changes a tool's schema.
// `read` and `search` exist as convenience wrappers around the two most
// common, stable-shaped calls.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"strconv"
	"strings"
)

const defaultServerURL = "http://127.0.0.1:8878/mcp"

func main() {
	if err := run(os.Args[1:]); err != nil {
		fmt.Fprintln(os.Stderr, "apo-remote: "+err.Error())
		os.Exit(1)
	}
}

func run(args []string) error {
	if len(args) == 0 {
		usage()
		return nil
	}

	cmd, rest := args[0], args[1:]
	if cmd == "-h" || cmd == "--help" || cmd == "help" {
		usage()
		return nil
	}
	if cmd == "-V" || cmd == "--version" || cmd == "version" {
		fmt.Println("apo-remote " + version)
		return nil
	}

	switch cmd {
	case "tools":
		return cmdTools(rest)
	case "call":
		return cmdCall(rest)
	case "search":
		return cmdSearch(rest)
	case "read":
		return cmdRead(rest)
	case "append":
		return cmdAppend(rest)
	default:
		return fmt.Errorf("unknown command %q — run `apo-remote help`", cmd)
	}
}

func usage() {
	fmt.Print(`apo-remote — thin MCP client for a running apo-engine server

Usage:
  apo-remote tools                                  list tools the server exposes
  apo-remote call <tool> [--args '<json>']          call any tool by name (reads stdin if --args omitted)
  apo-remote search <query> [--folder F] [--vault V] [--limit N]
  apo-remote read <path> [--heading H]
  cmd | apo-remote append <path> [--heading H] [--vault V] [--position start|end] [--create]
                                              pipe stdout straight into a note (edit_note append; errors if the
                                              note doesn't exist unless --create is given)

Global flags (any subcommand):
  --server-url URL     apo-engine MCP endpoint (default $APO_MCP_URL or ` + defaultServerURL + `)
  --bearer-token TOK   bearer token (default $APO_MCP_TOKEN)

The pre-1.0 names --server / APO_SERVER_URL and --token / APO_TOKEN are
refused with the new name.

Every MCP tool the server exposes is reachable via 'call', regardless of
whether this binary has a dedicated subcommand for it — e.g.:
  apo-remote call write_note --args '{"path":"areas/threads/x.md","content":"..."}'
`)
}

// serverFlags are accepted by every subcommand, ahead of or after its own
// flags — parsed manually so subcommands can still take positional args
// freely (stdlib flag.FlagSet requires flags before positionals).
type serverFlags struct {
	serverURL string
	token     string
}

// splitFlags pulls endpoint/auth flags out of args (in any position) and
// returns them plus the remaining args for the subcommand's own parsing.
func splitFlags(args []string) (serverFlags, []string, error) {
	serverURL, err := envRenamed("APO_MCP_URL", "APO_SERVER_URL", defaultServerURL)
	if err != nil {
		return serverFlags{}, nil, err
	}
	token, err := envRenamed("APO_MCP_TOKEN", "APO_TOKEN", "")
	if err != nil {
		return serverFlags{}, nil, err
	}
	sf := serverFlags{serverURL: serverURL, token: token}
	var rest []string
	for i := 0; i < len(args); i++ {
		head, val, hasEq := splitEq(args[i])
		switch head {
		case "--server", "--token":
			renamed := map[string]string{"--server": "--server-url", "--token": "--bearer-token"}[head]
			return serverFlags{}, nil, fmt.Errorf("%s was renamed %s in Apo 1.0", head, renamed)
		case "--server-url":
			value, next, valueErr := flagValue(args, i, head, val, hasEq)
			if valueErr != nil {
				return serverFlags{}, nil, valueErr
			}
			i = next
			sf.serverURL = value
		case "--bearer-token":
			value, next, valueErr := flagValue(args, i, head, val, hasEq)
			if valueErr != nil {
				return serverFlags{}, nil, valueErr
			}
			i = next
			sf.token = value
		default:
			rest = append(rest, args[i])
		}
	}
	return sf, rest, nil
}

func flagValue(args []string, index int, name, equalValue string, hasEq bool) (string, int, error) {
	if hasEq {
		if equalValue == "" {
			return "", index, fmt.Errorf("%s requires a non-empty value", name)
		}
		return equalValue, index, nil
	}
	if index+1 >= len(args) || strings.HasPrefix(args[index+1], "--") {
		return "", index, fmt.Errorf("%s requires a value", name)
	}
	return args[index+1], index + 1, nil
}

// splitEq splits a "--name=value" token into ("--name", "value", true); any
// other token (including a bare "--name" with no "=") comes back unchanged
// as (tok, "", false). Lets every flag accept either "--name value" or
// "--name=value" — the latter is the form an agent unfamiliar with this
// binary's specific parsing is more likely to reach for by default.
func splitEq(tok string) (head, value string, hasEq bool) {
	if i := strings.Index(tok, "="); i >= 0 && strings.HasPrefix(tok, "--") {
		return tok[:i], tok[i+1:], true
	}
	return tok, "", false
}

// envRenamed reads canonical. The pre-1.0 name is no longer read: if it is
// still set the client stops with the rename, as the engine does (D9b).
func envRenamed(canonical, old, fallback string) (string, error) {
	if strings.TrimSpace(os.Getenv(old)) != "" {
		return "", fmt.Errorf("%s was renamed %s in Apo 1.0; rename it in your environment", old, canonical)
	}
	if v := strings.TrimSpace(os.Getenv(canonical)); v != "" {
		return v, nil
	}
	return fallback, nil
}

func cmdTools(args []string) error {
	sf, rest, err := splitFlags(args)
	if err != nil {
		return err
	}
	positionals, _, err := partition(rest, map[string]bool{})
	if err != nil {
		return err
	}
	if len(positionals) != 0 {
		return fmt.Errorf("unexpected argument %q for tools", positionals[0])
	}
	ctx := context.Background()
	sess, err := connect(ctx, sf.serverURL, sf.token)
	if err != nil {
		return err
	}
	defer sess.close()

	tools, err := sess.listTools(ctx)
	if err != nil {
		return err
	}
	for _, t := range tools {
		desc := strings.SplitN(t.Description, "\n", 2)[0]
		fmt.Printf("%-18s %s\n", t.Name, desc)
	}
	return nil
}

func cmdCall(args []string) error {
	sf, rest, err := splitFlags(args)
	if err != nil {
		return err
	}
	positionals, flags, err := partition(rest, map[string]bool{"args": true})
	if err != nil {
		return err
	}
	if len(positionals) < 1 {
		return fmt.Errorf("usage: apo-remote call <tool> [--args '<json>']")
	}
	if len(positionals) > 1 {
		return fmt.Errorf("unexpected argument %q for call", positionals[1])
	}
	tool := positionals[0]

	raw := flags["args"]
	if raw == "" {
		raw = "{}"
		if stat, _ := os.Stdin.Stat(); stat != nil && (stat.Mode()&os.ModeCharDevice) == 0 {
			b, err := io.ReadAll(os.Stdin)
			if err != nil {
				return fmt.Errorf("read stdin: %w", err)
			}
			if s := strings.TrimSpace(string(b)); s != "" {
				raw = s
			}
		}
	}
	var toolArgs map[string]any
	if err := json.Unmarshal([]byte(raw), &toolArgs); err != nil {
		return fmt.Errorf("--args is not a JSON object: %w", err)
	}
	if toolArgs == nil {
		return fmt.Errorf("--args is not a JSON object")
	}

	return callAndPrint(sf, tool, toolArgs)
}

func cmdSearch(args []string) error {
	sf, rest, err := splitFlags(args)
	if err != nil {
		return err
	}
	positionals, flags, err := partition(rest, map[string]bool{"folder": true, "vault": true, "limit": true})
	if err != nil {
		return err
	}
	if len(positionals) < 1 {
		return fmt.Errorf("usage: apo-remote search <query> [--folder F] [--vault V] [--limit N]")
	}
	query := strings.Join(positionals, " ")

	toolArgs := map[string]any{"query": query}
	if v := flags["folder"]; v != "" {
		toolArgs["folder"] = v
	}
	if v := flags["vault"]; v != "" {
		toolArgs["vault"] = v
	}
	if v := flags["limit"]; v != "" {
		n, err := strconv.Atoi(v)
		if err != nil {
			return fmt.Errorf("--limit must be an integer: %w", err)
		}
		toolArgs["limit"] = n
	}
	return callAndPrint(sf, "search_notes", toolArgs)
}

func cmdRead(args []string) error {
	sf, rest, err := splitFlags(args)
	if err != nil {
		return err
	}
	positionals, flags, err := partition(rest, map[string]bool{"heading": true})
	if err != nil {
		return err
	}
	if len(positionals) < 1 {
		return fmt.Errorf("usage: apo-remote read <path> [--heading H]")
	}
	if len(positionals) > 1 {
		return fmt.Errorf("unexpected argument %q for read", positionals[1])
	}
	toolArgs := map[string]any{"path": positionals[0]}
	if v := flags["heading"]; v != "" {
		toolArgs["heading"] = v
	}
	return callAndPrint(sf, "read_note", toolArgs)
}

// cmdAppend pipes a command's output into a note. Unlike cmdCall (JSON args
// from stdin), stdin here is the note text itself, so
// `some-command | apo-remote append path.md` works with zero ceremony.
// It reads the note for its etag, then calls edit_note(if_match, append).
// --create writes a missing note with write_note; without it a typo'd path
// errors instead of conjuring a new note.
func cmdAppend(args []string) error {
	sf, rest, err := splitFlags(args)
	if err != nil {
		return err
	}
	create, rest := hasBoolFlag(rest, "create")
	positionals, flags, err := partition(rest, map[string]bool{"heading": true, "vault": true, "position": true})
	if err != nil {
		return err
	}
	if len(positionals) < 1 {
		return fmt.Errorf("usage: cmd | apo-remote append <path> [--heading H] [--vault V] [--position start|end] [--create]")
	}
	if len(positionals) > 1 {
		return fmt.Errorf("unexpected argument %q for append", positionals[1])
	}
	path := positionals[0]

	stat, _ := os.Stdin.Stat()
	if stat == nil || (stat.Mode()&os.ModeCharDevice) != 0 {
		return fmt.Errorf("apo-remote append reads note text from stdin — pipe something in, e.g. `echo hi | apo-remote append %s`", path)
	}
	b, err := io.ReadAll(os.Stdin)
	if err != nil {
		return fmt.Errorf("read stdin: %w", err)
	}
	text := string(b)
	if strings.TrimSpace(text) == "" {
		return fmt.Errorf("stdin was empty — nothing to append")
	}

	ctx := context.Background()
	sess, err := connect(ctx, sf.serverURL, sf.token)
	if err != nil {
		return err
	}
	defer sess.close()

	base := map[string]any{"path": path}
	if v := flags["vault"]; v != "" {
		base["vault"] = v
	}
	read, err := sess.call(ctx, "read_note", base)
	if err != nil {
		return err
	}
	etag := ""
	if m, ok := read.raw.(map[string]any); ok {
		if e, ok := m["etag"].(string); ok {
			etag = e
		}
	}
	tool := "edit_note"
	toolArgs := map[string]any{}
	for k, v := range base {
		toolArgs[k] = v
	}
	switch {
	case etag != "":
		toolArgs["if_match"] = etag
		toolArgs["append"] = text
		if v := flags["heading"]; v != "" {
			toolArgs["heading"] = v
		}
		if v := flags["position"]; v != "" {
			toolArgs["position"] = v
		}
	case create && flags["heading"] == "":
		tool = "write_note"
		toolArgs["content"] = text
	default:
		return printResult(read)
	}
	result, err := sess.call(ctx, tool, toolArgs)
	if err != nil {
		return err
	}
	return printResult(result)
}

// hasBoolFlag reports whether a bare "--name" flag (no value) is present
// anywhere in args, returning the args with every occurrence removed. For
// flags like --create that are either present or not — never "--name value".
func hasBoolFlag(args []string, name string) (bool, []string) {
	target := "--" + name
	found := false
	rest := make([]string, 0, len(args))
	for _, a := range args {
		if a == target {
			found = true
			continue
		}
		rest = append(rest, a)
	}
	return found, rest
}

// partition splits args into positionals and flag values, tolerating any
// interleaving of the two (unlike stdlib flag.FlagSet, which stops parsing
// flags at the first positional) and both "--name value" and "--name=value"
// forms (see splitEq). valueFlags names which "--name" flags consume a
// value. Unknown "--"-prefixed tokens are rejected instead of becoming
// positional text.
func partition(args []string, valueFlags map[string]bool) (positionals []string, flags map[string]string, err error) {
	flags = map[string]string{}
	for i := 0; i < len(args); i++ {
		a := args[i]
		head, val, hasEq := splitEq(a)
		if name, isFlag := strings.CutPrefix(head, "--"); isFlag {
			if !valueFlags[name] {
				return nil, nil, fmt.Errorf("unknown flag %q", head)
			}
			if hasEq {
				if val == "" {
					return nil, nil, fmt.Errorf("--%s requires a non-empty value", name)
				}
				flags[name] = val
				continue
			}
			if i+1 < len(args) && !strings.HasPrefix(args[i+1], "--") {
				flags[name] = args[i+1]
				i++
				continue
			}
			return nil, nil, fmt.Errorf("--%s requires a value", name)
		}
		positionals = append(positionals, a)
	}
	return positionals, flags, nil
}

func callAndPrint(sf serverFlags, tool string, toolArgs map[string]any) error {
	ctx := context.Background()
	sess, err := connect(ctx, sf.serverURL, sf.token)
	if err != nil {
		return err
	}
	defer sess.close()

	result, err := sess.call(ctx, tool, toolArgs)
	if err != nil {
		return err
	}
	return printResult(result)
}

func printResult(result *callResult) error {
	enc := json.NewEncoder(os.Stdout)
	enc.SetIndent("", "  ")
	if err := enc.Encode(result.raw); err != nil {
		return fmt.Errorf("encode result: %w", err)
	}
	if result.isError {
		os.Exit(1)
	}
	return nil
}
