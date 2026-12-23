from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

from goalanchor._hosts import MCP_TARGETS, register_mcp
from goalanchor._hosts.mcp_json import register_mcp_json
from goalanchor._hosts.stepcode import merge_mcp_server, merge_skills, register_stepcode

SERVER_ENTRY = {"command": "python", "args": ["-m", "goalanchor.mcp_server"]}


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_workbuddy_and_minimax_merge_keep_the_users_other_servers(tmp_path: Path) -> None:
    for folder in (".workbuddy", ".minimax"):
        path = tmp_path / folder / "mcp.json"
        path.parent.mkdir(parents=True)
        path.write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "magpie": {"type": "http", "url": "http://127.0.0.1:3425/mcp"},
                    }
                }
            ),
            encoding="utf-8",
        )

        result = register_mcp_json(path)

        servers = _read_json(path)["mcpServers"]
        assert servers["magpie"] == {"type": "http", "url": "http://127.0.0.1:3425/mcp"}
        # The low-level writer is called without a host here, so it writes no
        # environment at all; `register_mcp` is the entry point that names the
        # host (see the test below).
        assert servers["goalanchor"] == {
            "type": "stdio",
            "command": "python",
            "args": ["-m", "goalanchor.mcp_server"],
            "env": {},
        }
        assert result["changed"] is True
        assert result["preserved_servers"] == ["magpie"]


def test_the_mcp_entry_names_the_host_it_serves(tmp_path: Path) -> None:
    """The MCP server writes its grants into one host's store.

    Without the host in the environment it falls back to Antigravity, so a
    grant issued from another host lands in a store that host's gate never
    reads.
    """

    for target, config_name in (
        ("workbuddy", ".workbuddy/mcp.json"),
        ("minimax", ".minimax/mcp.json"),
    ):
        home = tmp_path / target

        register_mcp(target, home=home)

        servers = _read_json(home / config_name)["mcpServers"]
        assert servers["goalanchor"]["env"]["GOALANCHOR_HOST"] == target


def test_the_stepcode_entry_names_the_host_it_serves(tmp_path: Path) -> None:
    """The same for the TOML host."""

    home = tmp_path / "home"

    register_mcp("stepcode", home=home)

    config = home / ".stepcode" / "config.toml"
    parsed = tomllib.loads(config.read_text(encoding="utf-8"))
    assert parsed["mcp_servers"]["goalanchor"]["env"]["GOALANCHOR_HOST"] == "stepcode"


def test_json_registration_is_idempotent_and_atomic(tmp_path: Path) -> None:
    path = tmp_path / ".workbuddy" / "mcp.json"
    path.parent.mkdir(parents=True)
    original = json.dumps({"mcpServers": {"magpie": {"type": "http"}}}, indent=2) + "\n"
    path.write_text(original, encoding="utf-8")

    first = register_mcp_json(path)
    assert first["changed"] is True
    backup = path.with_name(path.name + ".bak")
    assert backup.read_text(encoding="utf-8") == original
    assert not path.with_name(path.name + ".tmp").exists()

    written = path.read_text(encoding="utf-8")
    second = register_mcp_json(path)
    assert second["changed"] is False
    assert path.read_text(encoding="utf-8") == written
    assert sorted(_read_json(path)["mcpServers"]) == ["goalanchor", "magpie"]


def test_json_registration_creates_a_missing_config(tmp_path: Path) -> None:
    path = tmp_path / ".minimax" / "mcp.json"

    result = register_mcp_json(path)

    assert result["changed"] is True
    assert _read_json(path)["mcpServers"]["goalanchor"]["command"] == "python"


def test_stepcode_merge_keeps_other_keys_tables_and_comments() -> None:
    text = (
        "#:schema ./config.schema.json\n"
        "# StepCode configuration\n"
        'defaultProvider = "magpie"\n'
        "\n"
        "[mcp_servers.other]\n"
        'command = "other-mcp"\n'
    )

    merged = merge_mcp_server(text, "goalanchor", SERVER_ENTRY)

    assert "#:schema ./config.schema.json" in merged
    assert 'defaultProvider = "magpie"' in merged
    assert "[mcp_servers.other]" in merged
    assert 'command = "other-mcp"' in merged
    assert "[mcp_servers.goalanchor]" in merged
    assert 'command = "python"' in merged
    assert 'args = ["-m", "goalanchor.mcp_server"]' in merged
    # The merged document must still parse as TOML.
    parsed = tomllib.loads(merged)
    assert parsed["mcp_servers"]["other"]["command"] == "other-mcp"
    assert parsed["mcp_servers"]["goalanchor"]["args"] == ["-m", "goalanchor.mcp_server"]


def test_stepcode_merge_replaces_only_its_own_table() -> None:
    text = (
        "[mcp_servers.goalanchor]\n"
        'command = "stale"\n'
        "\n"
        "[mcp_servers.other]\n"
        'command = "other-mcp"\n'
    )

    merged = merge_mcp_server(text, "goalanchor", SERVER_ENTRY)

    parsed = tomllib.loads(merged)
    assert parsed["mcp_servers"]["goalanchor"]["command"] == "python"
    assert parsed["mcp_servers"]["other"]["command"] == "other-mcp"
    assert "stale" not in merged
    assert merged.count("[mcp_servers.goalanchor]") == 1


def test_stepcode_merge_is_idempotent() -> None:
    text = 'defaultModel = "auto/minimax-m3.1-flash"\n'

    once = merge_mcp_server(text, "goalanchor", SERVER_ENTRY)
    twice = merge_mcp_server(once, "goalanchor", SERVER_ENTRY)

    assert once == twice
    assert once.count("[mcp_servers.goalanchor]") == 1


def test_stepcode_skills_array_is_merged_not_replaced() -> None:
    text = 'skills = ["C:/skills/other"]\n'

    merged, values = merge_skills(text, ["C:/skills/goalanchor"])

    assert values == ["C:/skills/other", "C:/skills/goalanchor"]
    assert tomllib.loads(merged)["skills"] == ["C:/skills/other", "C:/skills/goalanchor"]


def test_stepcode_skills_object_form_is_normalised_to_the_array_form() -> None:
    text = '[skills]\ncustomDirectories = ["C:/skills/other"]\n'

    merged, values = merge_skills(text, ["C:/skills/goalanchor"])

    assert values == ["C:/skills/other", "C:/skills/goalanchor"]
    assert tomllib.loads(merged)["skills"] == ["C:/skills/other", "C:/skills/goalanchor"]


def test_stepcode_registration_keeps_the_document_and_writes_a_backup(tmp_path: Path) -> None:
    path = tmp_path / ".stepcode" / "config.toml"
    path.parent.mkdir(parents=True)
    original = '#:schema ./config.schema.json\ndefaultProvider = "magpie"\n'
    path.write_text(original, encoding="utf-8")

    result = register_stepcode(path, skill_root=str(tmp_path / ".stepcode" / "skills"))

    assert result["changed"] is True
    assert path.with_name(path.name + ".bak").read_text(encoding="utf-8") == original
    assert not path.with_name(path.name + ".tmp").exists()
    parsed = tomllib.loads(path.read_text(encoding="utf-8"))
    assert parsed["defaultProvider"] == "magpie"
    assert parsed["mcp_servers"]["goalanchor"]["command"] == "python"
    assert parsed["skills"] == [str(tmp_path / ".stepcode" / "skills")]

    again = register_stepcode(path, skill_root=str(tmp_path / ".stepcode" / "skills"))
    assert again["changed"] is False


def test_stepcode_registration_refuses_an_invalid_document(tmp_path: Path) -> None:
    path = tmp_path / ".stepcode" / "config.toml"
    path.parent.mkdir(parents=True)
    path.write_text("this is not = = toml\n", encoding="utf-8")

    with pytest.raises(ValueError, match="not valid TOML"):
        register_stepcode(path)

    assert path.read_text(encoding="utf-8") == "this is not = = toml\n"


def test_stepcode_registration_refuses_an_inline_mcp_servers_table(tmp_path: Path) -> None:
    path = tmp_path / ".stepcode" / "config.toml"
    path.parent.mkdir(parents=True)
    original = 'mcp_servers = { other = { command = "other-mcp" } }\n'
    path.write_text(original, encoding="utf-8")

    with pytest.raises(ValueError, match="inline"):
        register_stepcode(path)

    assert path.read_text(encoding="utf-8") == original


@pytest.mark.parametrize(
    ("target", "config_name"),
    [("workbuddy", ".workbuddy/mcp.json"), ("minimax", ".minimax/mcp.json")],
)
def test_register_mcp_writes_the_host_config(tmp_path: Path, target: str, config_name: str) -> None:
    home = tmp_path / "home"

    result = register_mcp(target, home=home)

    config = home / config_name
    assert result["config_path"] == str(config)
    assert result["changed"] is True
    servers = _read_json(config)["mcpServers"]
    assert servers["goalanchor"]["args"] == ["-m", "goalanchor.mcp_server"]


def test_register_mcp_leaves_the_stepcode_skill_root_unlisted_by_default(tmp_path: Path) -> None:
    home = tmp_path / "home"

    result = register_mcp("stepcode", home=home)

    config = home / ".stepcode" / "config.toml"
    parsed = tomllib.loads(config.read_text(encoding="utf-8"))
    assert parsed["mcp_servers"]["goalanchor"]["command"] == "python"
    # StepCode discovers its own skills root, so listing it again would
    # register the same skill twice.
    assert "skills" not in parsed
    assert result["skill_root"] is None
    assert result["registered_skills"] == []


def test_register_mcp_can_list_the_stepcode_skill_root_on_request(tmp_path: Path) -> None:
    home = tmp_path / "home"

    result = register_mcp("stepcode", home=home, register_skills=True)

    parsed = tomllib.loads(
        (home / ".stepcode" / "config.toml").read_text(encoding="utf-8")
    )
    assert parsed["skills"] == [str(home / ".stepcode" / "skills")]
    assert result["skill_root"] == str(home / ".stepcode" / "skills")


def test_register_mcp_project_scope_writes_the_project_config_only(tmp_path: Path) -> None:
    home = tmp_path / "home"
    project = tmp_path / "repo"

    register_mcp("stepcode", scope="project", project_root=project, home=home)

    # The project scope owns its own config.toml; the global one is untouched.
    assert not (home / ".stepcode").exists()
    parsed = tomllib.loads(
        (project / ".stepcode" / "config.toml").read_text(encoding="utf-8")
    )
    assert parsed["mcp_servers"]["goalanchor"]["command"] == "python"


def test_register_mcp_dry_run_writes_nothing(tmp_path: Path) -> None:
    home = tmp_path / "home"

    for target in MCP_TARGETS:
        result = register_mcp(target, home=home, dry_run=True)
        assert result["changed"] is True
        assert result["dry_run"] is True

    assert not (home / ".workbuddy").exists()
    assert not (home / ".minimax").exists()
    assert not (home / ".stepcode").exists()


def test_register_mcp_rejects_an_unknown_target(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown MCP target"):
        register_mcp("cursor", home=tmp_path)
