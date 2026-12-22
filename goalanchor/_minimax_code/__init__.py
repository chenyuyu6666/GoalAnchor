"""MiniMax Code native support: plugin package, PreToolUse gate and Skill.

MiniMax Code is an Electron desktop app whose agent loop is "Mavis"
(``@mavis/local-runtime-v2``).  The runtime reads three kinds of hook file:

* ``%USERPROFILE%\\.minimax\\hooks.json`` -- user scope, needs ``"enabled": true``;
* ``<project>\\.minimax\\hooks.json`` -- project scope;
* ``%USERPROFILE%\\.minimax\\plugins\\<plugin>\\hooks\\hooks.json`` -- plugin
  scope, declared by the plugin manifest.

The two scopes are *not* interchangeable for the same event: the runtime runs
the user-scope handlers and the plugin-scope handlers of one event together
(``@mavis/harness`` merges ``[...configHooks, ...capabilities.hooks]``) and
merges their decisions, where a deny beats an allow.  Registering the
PreToolUse gate in both places would therefore gate one tool call twice: the
first handler would consume the one-time grant and the second one would find
nothing left and deny.  So this package registers the gate exactly once, in the
user hook file, and gives the plugin package a different event
(``SessionStart``) that cannot overlap with it.

The plugin package still carries the native Skill, the MCP server declaration
and the icons, so MiniMax Code discovers GoalAnchor as a real local plugin
instead of a loose skill folder.
"""

from __future__ import annotations

PLUGIN_NAME = "goalanchor"
PLUGIN_ID = "goalanchor"

__all__ = ["PLUGIN_ID", "PLUGIN_NAME"]
