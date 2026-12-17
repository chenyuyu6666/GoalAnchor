# GoalAnchor and Graphify in Antigravity

Antigravity 2.39 exposes MCP tools as **lazy tools**. They are listed in the
`<mcp_servers>` section of the system prompt, not as direct function names.
Call them through the host's `call_mcp_tool` tool with this exact shape:

```json
{"ServerName": "<server>", "ToolName": "<tool>", "Arguments": {}}
```

The two workspace servers are:

- `goalanchor_goalanchor` — `goalanchor_gate`, `goalanchor_preflight`,
  `goalanchor_capabilities`.
- `goalanchor_graphify` — `graph_stats`, `query_graph`, `get_node`,
  `get_neighbors`, `affected`, `shortest_path`, and related tools.

If a direct tool named `graph_stats` is absent, that does **not** mean the MCP
server is missing. Check `<mcp_servers>` and use `call_mcp_tool`. The first MCP
call may open a host permission prompt; that is expected.

## GoalAnchor

- Before running a command or modifying a file, establish the exact operation
  through GoalAnchor. Call `call_mcp_tool` with
  `ServerName: "goalanchor_goalanchor"`, `ToolName: "goalanchor_preflight"`,
  and a complete PLAN/VERIFY/EXECUTE record whose `operations` list contains
  the exact `{tool, input}` pair you intend to run. A passing preflight issues
  a one-time grant for that exact operation and TTL; pass `conversation_id`/
  `model` when you know them for a tighter binding.
- Call `goalanchor_gate` and `goalanchor_capabilities` the same way when you
  need one deterministic gate or the capability list.
- The `PreToolUse` hook consumes the grant once. A different command, a changed
  argument, a different conversation, or a different model will be denied in
  `enforce` mode. Do not try to reuse a grant across operations.
- Read-only tools are allowed without a grant. If a mutating call is denied,
  do not retry it unchanged; call `goalanchor_preflight` with the corrected
  operation first.
- The hook is a best-effort host guard, not a security sandbox: Antigravity
  user/workspace hooks fail open on hook execution errors. The MCP server
  itself only evaluates records and issues grants; it never executes host
  tools.

## Graphify

- For a codebase or architecture question, call `call_mcp_tool` with
  `ServerName: "goalanchor_graphify"`, `ToolName: "graph_stats"`,
  `Arguments: {}` first. Then use `query_graph`/`get_node`/`get_neighbors`
  through the same `call_mcp_tool` path before broad file reads. Use
  `GRAPH_REPORT.md` in the configured Graphify output directory only when the
  graph tools do not surface enough context.
- The project graph lives in the configured Graphify output directory (shown in
  the installed rules and `GRAPHIFY_OUT`). The plugin MCP server is configured
  with its exact `graph.json` path. If it is missing or stale, run
  `graphify update .` (AST-only) with the same `GRAPHIFY_OUT` and, when
  configured, the semantic document layer.
- Graphify rules are advisory. The plugin's `SessionStart` hook refreshes the
  AST graph when it exists, and its `PreInvocation` hook injects a one-time
  reminder; neither blocks ordinary reads.
