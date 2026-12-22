"""WorkBuddy host integration: native PreToolUse gate, plugin package, installer.

WorkBuddy (Tencent CodeBuddy-derived desktop agent) is the only host in this
family that ships a *command* hook channel: ``settings.json`` carries a
``hooks`` object whose ``PreToolUse`` entries name a command that the runtime
runs before the tool.  That channel is what this package binds GoalAnchor's
one-time grant ledger to.

The package is intentionally optional.  GoalAnchor's portable Skill and the
read-only MCP server remain the stable surface; the native gate is a
host-specific enhancement that can be installed per scope.

Layout::

    goalanchor/_workbuddy/paths.py    filesystem roots WorkBuddy reads
    goalanchor/_workbuddy/hook.py     the PreToolUse gate runner
    goalanchor/_workbuddy/plugin.py   the .codebuddy-plugin package renderer
    goalanchor/_workbuddy/install.py  install / verify / uninstall
    goalanchor/_workbuddy/cli.py      ``goalanchor workbuddy <command>``

Nothing in this package starts a host application, and nothing is written
outside the directories the caller names.

Wiring
------
``goalanchor.compat`` owns the command line, so this package only exposes an
entry point; the repository owner adds the subcommand::

    if arguments and arguments[0] == "workbuddy":
        from ._workbuddy.cli import main as workbuddy_main

        return workbuddy_main(arguments[1:])

``cli.main`` takes an argument vector, prints one JSON object and returns a
process exit code.  ``cli.run`` returns the same object without printing it.
"""

from __future__ import annotations

__all__ = ["HOST_NAME", "PLUGIN_NAME"]

#: The host key used by the shared grant store and the MCP preflight tool.
HOST_NAME = "workbuddy"

#: The plugin package name WorkBuddy shows in its plugin list.
PLUGIN_NAME = "goalanchor"
