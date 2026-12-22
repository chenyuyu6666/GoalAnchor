"""The StepCode plugin manifest.

StepCode reads ``step.plugin.json`` at the package root and installs the
package under ``~/.stepcode/plugins/<id>``.  The manifest declares the Skill
directories it ships.  The MCP server is deliberately NOT declared here:
StepCode namespaces plugin servers as ``<pluginId>__<server>``, which would
duplicate the ``goalanchor`` server that the host configuration already
declares.
"""

from __future__ import annotations

from typing import Any

from .paths import PLUGIN_ID

PLUGIN_FILE = "step.plugin.json"
SKILLS_DIR = "skills"


def render_manifest(*, version: str, description: str) -> dict[str, Any]:
    """Return the StepCode plugin manifest for GoalAnchor."""

    return {
        "id": PLUGIN_ID,
        "name": "GoalAnchor",
        "description": description,
        "version": version,
        "skills": [SKILLS_DIR],
    }
