"""StepCode-native subagent profiles for the GoalAnchor review roles.

StepCode loads subagent profiles from ``~/.stepcode/agent/agents/<name>.md``
(user scope) and ``<project>/.stepcode/agents/<name>.md`` (project scope).  A
profile needs ``name`` and ``description`` frontmatter; its body becomes the
agent's system prompt.  The bodies reuse the role prompts that every other
GoalAnchor host already uses, so the three roles answer with the same JSON
contract everywhere.
"""

from __future__ import annotations

from ..agent_runtime import AgentRole
from ..platforms.platform_prompt import (
    _ARBITER_SHAPE,
    _META_SHAPE,
    _PROMPT_TEXTS,
    _REVIEWER_SHAPE,
    field_rules,
)

ROLES: dict[str, dict[str, str]] = {
    "reviewer": {
        "file": "goalanchor-reviewer.md",
        "name": "goalanchor-reviewer",
        "description": (
            "GoalAnchor reviewer: judges one review round from the given context "
            "and answers with the reviewer JSON contract."
        ),
        "intro_key": "reviewer_intro",
        "shape": _REVIEWER_SHAPE,
    },
    "arbiter": {
        "file": "goalanchor-arbiter.md",
        "name": "goalanchor-arbiter",
        "description": (
            "GoalAnchor arbiter: summarizes the reviewer results of one round and "
            "answers with the arbiter JSON contract."
        ),
        "intro_key": "arbiter_intro",
        "shape": _ARBITER_SHAPE,
    },
    "meta_reviewer": {
        "file": "goalanchor-meta-reviewer.md",
        "name": "goalanchor-meta-reviewer",
        "description": (
            "GoalAnchor meta reviewer: audits the arbiter conclusion against the "
            "same context and answers with the meta reviewer JSON contract."
        ),
        "intro_key": "meta_intro",
        "shape": _META_SHAPE,
    },
}


def render_profile(role: str, *, language: str = "en") -> str:
    """Render one StepCode subagent profile."""

    if role not in ROLES:
        allowed = ", ".join(sorted(ROLES))
        raise ValueError(f"unknown review role {role!r}; choose one of: {allowed}")
    spec = ROLES[role]
    texts = _PROMPT_TEXTS[language]
    body = "\n".join(
        [
            "---",
            f"name: {spec['name']}",
            f"description: {spec['description']}",
            "---",
            "",
            f"# GoalAnchor {role} review",
            "",
            texts[spec["intro_key"]],
            "",
            texts["exact_values"],
            "",
            texts["shape_line"],
            "",
            spec["shape"],
            "",
            *field_rules(AgentRole(role), language=language),
            "",
        ]
    )
    return body


def render_profiles(*, language: str = "en") -> dict[str, str]:
    """Render every review role profile keyed by file name."""

    return {spec["file"]: render_profile(role, language=language) for role, spec in ROLES.items()}
