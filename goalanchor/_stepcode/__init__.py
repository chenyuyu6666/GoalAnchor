"""StepCode native support: guard extension, subagent profiles and plugin.

StepCode loads user extensions from ``~/.stepcode/agent/extensions``.  An
extension may register a ``tool_call`` handler; when that handler returns
``{block: true}`` the host refuses to execute the tool.  That is the surface
GoalAnchor uses to gate a mutating tool call behind an exact one-time grant,
so the gate is enforced by the host instead of relying on the model to obey
the Skill.
"""

from __future__ import annotations

from .paths import PLUGIN_ID

__all__ = ["PLUGIN_ID"]
