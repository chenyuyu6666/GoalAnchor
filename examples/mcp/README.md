# GoalAnchor MCP server

GoalAnchor exposes its deterministic gates over the **Model Context Protocol**, so
a host can call them without installing a plugin. MCP is a published protocol;
a plugin binds to a host's private extension API, which PI-Desktop 0.22.0 already
broke three times (per-turn runtime rebuild, composer slash routing, palette
`RUNTIME_NOT_FOUND`).

## What the server offers

| Tool | Purpose |
|---|---|
| `goalanchor_gate` | Validate one record with one gate (`plan`, `verify`, `execute`, `plan-change`, `evidence`, `conclusion`, `experiment`, `design`, `artifact`, `artifact-file`, `provenance`, `closure`, `review`, `review-cycle`, `graphify`) |
| `goalanchor_preflight` | Validate a complete preflight record and, if it passes, issue one-time grants for its exact `{tool, input}` operations |
| `goalanchor_capabilities` | Report version, protocol versions, gate list and the honest boundary |

`goalanchor_gate` and `goalanchor_capabilities` are read-only.
`goalanchor_preflight` writes only a host-consumable grant; it does not execute
the operation. **No MCP tool intercepts host tools or performs model review.**
A gate PASS means the record satisfies that gate's rules and nothing more.

## Transport

Newline-delimited JSON-RPC 2.0 over stdio. Zero third-party dependencies — the
server only uses the Python standard library, because it has to run inside
whatever interpreter the host already ships.

Protocol versions accepted: `2025-06-18` (default), `2025-11-25`, `2025-03-26`,
`2024-11-05`. An unknown offer falls back to the default instead of failing the
handshake.

## Register with a host

### ZCode (project scope)

ZCode reads project config from `<workspace>/.zcode/config.json` (or
`zcode.json`), discovered upward to the git root. Copy
[zcode-project-config.json](zcode-project-config.json) and merge its `mcp` block
into that file:

```json
{
  "mcp": {
    "servers": {
      "goalanchor": {
        "type": "stdio",
        "command": "python",
        "args": ["-m", "goalanchor.mcp_server"],
        "env": {}
      }
    }
  }
}
```

ZCode also honours `<workspace>/.agents/mcp.json` when the project config declares
no MCP servers, using the `mcpServers` shape below.

### Antigravity (global or plugin)

Antigravity 2.39 reads MCP servers from `~/.gemini/config/mcp_config.json`
(global) or from a plugin's `mcp_config.json`
(`.agents/plugins/<name>/` or `~/.gemini/config/plugins/<name>/`). There is no
documented project-root `.agents/mcp_config.json`.

For a native install, use the repository installer instead of copying JSON by
hand:

```text
python -m goalanchor antigravity install --scope project --with-graphify --hooks enforce
python -m goalanchor antigravity verify --live
```

If the IDE opens an outer workspace while the Git/Python repository lives in a
nested directory, add `--workspace-root` so the plugin and Skill are mirrored
into the IDE workspace as well:

```text
python -m goalanchor antigravity install --scope project --workspace-root <workspace> --with-graphify --hooks enforce
python -m goalanchor antigravity verify --workspace-root <workspace> --live
```

Replace `<workspace>` with the outer IDE directory. To keep the generated graph
outside the repository, add `--graphify-out <dir>` to `install` (and `verify`);
the installer points the Graphify MCP server at `<dir>/graph.json` and writes
`GRAPHIFY_OUT` into the Graphify hook, so `graphify update .` does not create a
repository-local `graphify-out/`. The installer writes the plugin `mcp_config.json`, hooks, rules and the
GoalAnchor/Graphify servers, and validates the plugin with
`agy plugin validate --strict`. The workspace mirror is updated in place so a
running MCP server's locked plugin directory does not block the install.
`agy mcp list` only shows the global config; workspace-plugin servers appear in
an `agy` session and in the host's MCP schema cache.

If you only want a global manual registration, copy
[antigravity.mcp.json](antigravity.mcp.json) into
`~/.gemini/config/mcp_config.json`, or merge its `mcpServers` block:

```json
{
  "mcpServers": {
    "goalanchor": {
      "command": "python",
      "args": ["-m", "goalanchor.mcp_server"],
      "env": {}
    }
  }
}
```

Antigravity's local-server schema uses `command`, `args`, `env`; `command`
selects stdio, so this example intentionally omits a `type` field. Use an
absolute interpreter path when Antigravity does not inherit your PATH. The
native installer prefers the plugin path and uses the venv interpreter.

### WorkBuddy, MiniMax Code, StepCode

These three hosts read their MCP servers from their own configuration, and the
GoalAnchor CLI merges one read-only server into it without touching anything
else the user configured:

```text
python -m goalanchor mcp --target workbuddy --dry-run --json
python -m goalanchor mcp --target minimax --dry-run --json
python -m goalanchor mcp --target stepcode --dry-run --json
```

| Host | Configuration file | Shape |
|---|---|---|
| WorkBuddy | `~/.workbuddy/mcp.json` | `mcpServers` object (`magpie` and other entries are preserved) |
| MiniMax Code | `~/.minimax/mcp.json` | `mcpServers` object (`node_repl` and other entries are preserved) |
| StepCode | `~/.stepcode/config.toml` | `[mcp_servers.goalanchor]` table, merged textually so unrelated keys, tables and comments survive |

StepCode discovers Skills through the top-level `skills` array of the same
`config.toml` (an array item is a directory that holds `<name>/SKILL.md`
folders, the same convention its plugin manifests use). The same command
registers that Skill root, so a Skill installed with
`python -m goalanchor install --target stepcode` is actually discovered.

Writes are atomic (temporary file plus `os.replace`), the previous file is kept
as `.bak`, and repeating the command reports `changed: false`. If StepCode
declares `mcp_servers` as an inline table instead of a `[mcp_servers]` table,
the registration fails with an explicit error and the file is left unchanged.

None of these three hosts has a hook or plugin enforcement layer, so the MCP
server is the only machine-readable surface GoalAnchor provides there.

### Any MCP host (generic)

Copy [goalanchor.mcp.json](goalanchor.mcp.json), whose shape is the common one:

```json
{
  "mcpServers": {
    "goalanchor": {
      "type": "stdio",
      "command": "python",
      "args": ["-m", "goalanchor.mcp_server"],
      "env": {}
    }
  }
}
```

Use an absolute interpreter path when the host does not inherit your PATH.

## Verify by hand

```sh
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{}}}' \
  '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
  | python -m goalanchor.mcp_server
```

A working server answers `id:1` with `serverInfo.name = "goalanchor"` and `id:2`
with the two tool specs.

## Boundaries

- **No tool interception.** MCP lets a host call *this* server; it does not let
  this server veto the host's own tool calls. Blocking an unapproved write still
  needs a host-side gate (PI-Desktop plugin) or a host that routes its approval
  decision through MCP.
- **No model review.** `goalanchor_review`/`review-cycle` need a model transport
  the MCP surface does not carry; use the CLI (`python -m goalanchor
  review-cycle`) or the host's own completion API.
- **No persistence.** Every call is stateless; the server writes only a temporary
  file to hand a record to the gate and removes it.
