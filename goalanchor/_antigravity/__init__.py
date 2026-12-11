"""Antigravity host integration assets and runtime helpers.

This package is intentionally optional: GoalAnchor's portable Skill and MCP
server remain the stable surface. Antigravity's plugin/hook layer is a
host-specific enhancement that can be installed per workspace.
"""

from __future__ import annotations

__all__ = ["PLUGIN_NAME"]

PLUGIN_NAME = "goalanchor"
