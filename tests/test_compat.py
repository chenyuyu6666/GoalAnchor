from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from goalanchor.compat import (
    HOSTS,
    SKILL_ID,
    check_install,
    find_skill_source,
    install_skill,
    main,
    resolve_destination,
    uninstall_skill,
    validate_skill_directory,
)

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "skills" / "goalanchor"


def test_supported_hosts_have_explicit_project_and_user_mapping() -> None:
    assert {
        "codex",
        "agents",
        "antigravity",
        "claude",
        "dsh",
        "cursor",
        "gemini",
        "opencode",
        "pi",
        "zcode",
        "custom",
        "workbuddy",
        "minimax",
        "stepcode",
    } <= set(HOSTS)
    for spec in HOSTS.values():
        assert spec.name
        assert spec.notes


def test_user_destinations_use_host_environment_overrides(tmp_path: Path) -> None:
    home = tmp_path / "home"
    codex = resolve_destination(
        "codex",
        scope="user",
        home=home,
        environ={"CODEX_HOME": str(tmp_path / "codex-home")},
    )
    claude = resolve_destination("claude", scope="user", home=home, environ={})
    dsh = resolve_destination(
        "dsh",
        scope="user",
        home=home,
        environ={"DSH_HOME": str(tmp_path / "dsh-home")},
    )
    cursor = resolve_destination("cursor", scope="user", home=home, environ={})
    gemini = resolve_destination("gemini", scope="user", home=home, environ={})
    antigravity = resolve_destination("antigravity", scope="user", home=home, environ={})
    opencode = resolve_destination("opencode", scope="user", home=home, environ={})
    pi = resolve_destination("pi", scope="user", home=home, environ={})

    assert codex == tmp_path / "codex-home" / "skills" / SKILL_ID
    assert claude == home / ".claude" / "skills" / SKILL_ID
    assert dsh == tmp_path / "dsh-home" / "skills" / SKILL_ID
    assert cursor == home / ".cursor" / "skills" / SKILL_ID
    assert gemini == home / ".gemini" / "skills" / SKILL_ID
    assert antigravity == home / ".gemini" / "config" / "skills" / SKILL_ID
    assert opencode == home / ".config" / "opencode" / "skills" / SKILL_ID
    assert pi == home / ".pi" / "agent" / "skills" / SKILL_ID


def test_windows_userprofile_wins_over_shell_home_override(tmp_path: Path) -> None:
    userprofile = tmp_path / "windows-user"
    shell_home = tmp_path / "cadence-profile"
    destination = resolve_destination(
        "claude",
        scope="user",
        environ={"HOME": str(shell_home), "USERPROFILE": str(userprofile)},
    )

    # The production host is Windows; USERPROFILE is the OS user root while
    # HOME may be supplied by an embedded shell or another application.
    if __import__("os").name == "nt":
        assert destination == userprofile / ".claude" / "skills" / SKILL_ID
    else:
        assert destination == shell_home / ".claude" / "skills" / SKILL_ID


def test_project_destinations_are_host_specific(tmp_path: Path) -> None:
    project = tmp_path / "repo"

    assert resolve_destination("codex", scope="project", project_root=project) == (
        project / ".agents" / "skills" / SKILL_ID
    )
    assert resolve_destination("claude", scope="project", project_root=project) == (
        project / ".claude" / "skills" / SKILL_ID
    )
    assert resolve_destination("dsh", scope="project", project_root=project) == (
        project / ".dsh" / "skills" / SKILL_ID
    )
    assert resolve_destination("cursor", scope="project", project_root=project) == (
        project / ".cursor" / "skills" / SKILL_ID
    )
    assert resolve_destination("gemini", scope="project", project_root=project) == (
        project / ".gemini" / "skills" / SKILL_ID
    )
    assert resolve_destination("antigravity", scope="project", project_root=project) == (
        project / ".agents" / "skills" / SKILL_ID
    )
    assert resolve_destination("opencode", scope="project", project_root=project) == (
        project / ".opencode" / "skills" / SKILL_ID
    )
    assert resolve_destination("pi", scope="project", project_root=project) == (
        project / ".pi" / "skills" / SKILL_ID
    )


@pytest.mark.parametrize(
    ("target", "user_dir", "project_dir"),
    [
        ("workbuddy", ".workbuddy", (".workbuddy", "skills")),
        ("minimax", ".minimax", (".minimax", "skills")),
        ("stepcode", ".stepcode", (".stepcode", "skills")),
    ],
)
def test_new_host_targets_project_their_own_skill_root(
    tmp_path: Path, target: str, user_dir: str, project_dir: tuple[str, ...]
) -> None:
    home = tmp_path / "home"
    project = tmp_path / "repo"

    assert resolve_destination(target, scope="user", home=home, environ={}) == (
        home / user_dir / "skills" / SKILL_ID
    )
    assert resolve_destination(target, scope="project", project_root=project) == (
        project.joinpath(*project_dir) / SKILL_ID
    )


def test_custom_destination_is_explicit_and_no_shell_is_required(tmp_path: Path) -> None:
    destination = resolve_destination(
        "custom", scope="user", destination=tmp_path / "custom-skills"
    )
    assert destination == tmp_path / "custom-skills" / SKILL_ID

    with pytest.raises(ValueError, match="custom host"):
        resolve_destination("custom", scope="user", home=tmp_path)

    zcode = resolve_destination(
        "zcode", scope="user", destination=tmp_path / "zcode-skills"
    )
    assert zcode == tmp_path / "zcode-skills" / SKILL_ID
    with pytest.raises(ValueError, match="zcode host"):
        resolve_destination("zcode", scope="user", home=tmp_path)


def test_antigravity_mcp_example_uses_the_documented_stdio_shape() -> None:
    example = ROOT / "examples" / "mcp" / "antigravity.mcp.json"
    payload = json.loads(example.read_text(encoding="utf-8"))
    server = payload["mcpServers"]["goalanchor"]
    assert server["command"] == "python"
    assert server["args"] == ["-m", "goalanchor.mcp_server"]
    assert server["env"] == {}
    # Antigravity selects stdio through ``command``; a ``type`` field is not
    # part of its documented local-server schema.
    assert "type" not in server


def test_source_skill_has_portable_minimum_metadata() -> None:
    source = find_skill_source(SOURCE)
    report = validate_skill_directory(source)

    assert report["skill_id"] == SKILL_ID
    assert int(report["bytes"]) > 0
    assert len(str(report["sha256"])) == 64


def test_core_skill_body_does_not_bind_to_one_host() -> None:
    content = (SOURCE / "SKILL.md").read_text(encoding="utf-8").lower()
    for host_specific_fragment in (
        "powershell",
        "bash",
        "d:\\",
        "c:\\",
        ".claude/",
        ".dsh/",
        ".codex/",
        "ctx.tools",
        "mcp",
    ):
        assert host_specific_fragment not in content


def test_install_and_check_are_repeatable(tmp_path: Path) -> None:
    project = tmp_path / "project"
    dry_run = install_skill(
        "claude",
        scope="project",
        project_root=project,
        source=SOURCE,
        dry_run=True,
    )
    assert dry_run["dry_run"] is True
    assert not Path(str(dry_run["destination"])).exists()

    installed = install_skill(
        "claude",
        scope="project",
        project_root=project,
        source=SOURCE,
    )
    assert installed["installed"]["skill_id"] == SKILL_ID

    checked = check_install(
        "claude",
        scope="project",
        project_root=project,
        source=SOURCE,
    )
    assert checked["match"] is True
    assert checked["source"]["sha256"] == checked["destination"]["sha256"]


def test_every_known_host_can_install_a_project_skill(tmp_path: Path) -> None:
    for target in sorted(name for name in HOSTS if name not in {"custom", "zcode"}):
        project = tmp_path / target
        installed = install_skill(
            target,
            scope="project",
            project_root=project,
            source=SOURCE,
        )
        assert installed["installed"]["skill_id"] == SKILL_ID
        checked = check_install(
            target,
            scope="project",
            project_root=project,
            source=SOURCE,
        )
        assert checked["match"] is True


def test_install_does_not_overwrite_without_explicit_force(tmp_path: Path) -> None:
    project = tmp_path / "project"
    kwargs = {
        "target": "dsh",
        "scope": "project",
        "project_root": project,
        "source": SOURCE,
    }
    install_skill(**kwargs)
    with pytest.raises(FileExistsError, match="already exists"):
        install_skill(**kwargs)

    replaced = install_skill(**kwargs, force=True)
    assert replaced["replaced"] is True


def test_cli_dry_run_uses_machine_readable_exit_code(tmp_path: Path, capsys) -> None:
    exit_code = main(
        [
            "install",
            "--target",
            "agents",
            "--scope",
            "project",
            "--project-root",
            str(tmp_path / "repo"),
            "--source",
            str(SOURCE),
            "--dry-run",
            "--json",
        ]
    )
    assert exit_code == 0
    assert '"dry_run": true' in capsys.readouterr().out


def test_cli_mcp_registration_reports_the_host_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))

    exit_code = main(["mcp", "--target", "workbuddy", "--dry-run", "--json"])

    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["target"] == "workbuddy"
    assert payload["dry_run"] is True
    assert payload["config_path"] == str(tmp_path / ".workbuddy" / "mcp.json")
    # A dry run never touches the host configuration.
    assert not (tmp_path / ".workbuddy").exists()


def test_cli_reports_invalid_install_without_traceback(tmp_path: Path, capsys) -> None:
    exit_code = main(
        [
            "install",
            "--target",
            "claude",
            "--scope",
            "project",
            "--project-root",
            str(tmp_path / "repo"),
            "--source",
            str(tmp_path / "missing"),
        ]
    )
    assert exit_code == 2
    assert "could not find SKILL.md" in capsys.readouterr().err


def _linked_destination(tmp_path: Path) -> tuple[Path, Path]:
    """Create a shared library directory plus a symlink that points at it."""

    shared = tmp_path / "shared" / SKILL_ID
    shutil.copytree(SOURCE, shared)
    (shared / "shared-marker.txt").write_text("shared", encoding="utf-8")
    link = tmp_path / "skills" / SKILL_ID
    link.parent.mkdir(parents=True)
    link.symlink_to(shared, target_is_directory=True)
    return link, shared


def test_install_refuses_to_write_through_a_symlinked_destination(tmp_path: Path) -> None:
    link, shared = _linked_destination(tmp_path)

    with pytest.raises(FileExistsError, match="symlink"):
        install_skill("custom", source=SOURCE, destination=link.parent, home=tmp_path)

    # Neither the link nor the directory it points at may be touched.
    assert link.is_symlink()
    assert (shared / "shared-marker.txt").is_file()


def test_replace_link_swaps_the_link_for_a_goalanchor_owned_copy(tmp_path: Path) -> None:
    link, shared = _linked_destination(tmp_path)

    result = install_skill(
        "custom",
        source=SOURCE,
        destination=link.parent,
        home=tmp_path,
        replace_link=True,
    )

    assert not link.is_symlink()
    assert link.is_dir()
    assert (link / "SKILL.md").is_file()
    assert Path(str(result["replaced_symlink"]).replace("\\\\?\\", "")) == shared
    # The shared library keeps its own content.
    assert (shared / "shared-marker.txt").is_file()
    assert validate_skill_directory(link)["skill_id"] == SKILL_ID


def test_install_dry_run_reports_the_link_without_touching_it(tmp_path: Path) -> None:
    link, shared = _linked_destination(tmp_path)

    result = install_skill(
        "custom",
        source=SOURCE,
        destination=link.parent,
        home=tmp_path,
        replace_link=True,
        dry_run=True,
    )

    assert result["dry_run"] is True
    assert Path(str(result["replaced_symlink"]).replace("\\\\?\\", "")) == shared
    assert link.is_symlink()
    assert (shared / "shared-marker.txt").is_file()


def test_check_reports_whether_the_install_is_owned(tmp_path: Path) -> None:
    link, _ = _linked_destination(tmp_path)

    linked_report = check_install("custom", source=SOURCE, destination=link.parent, home=tmp_path)
    assert linked_report["owned"] is False
    assert linked_report["link_target"] is not None

    install_skill("custom", source=SOURCE, destination=link.parent, home=tmp_path, replace_link=True)
    owned_report = check_install("custom", source=SOURCE, destination=link.parent, home=tmp_path)
    assert owned_report["owned"] is True
    assert owned_report["link_target"] is None


def test_uninstall_removes_an_owned_install_and_refuses_a_link(tmp_path: Path) -> None:
    link, shared = _linked_destination(tmp_path)

    with pytest.raises(ValueError, match="symlink"):
        uninstall_skill("custom", destination=link.parent, home=tmp_path)

    install_skill("custom", source=SOURCE, destination=link.parent, home=tmp_path, replace_link=True)
    result = uninstall_skill("custom", destination=link.parent, home=tmp_path)

    assert result["removed"] is True
    assert not link.exists()
    assert (shared / "shared-marker.txt").is_file()


def test_uninstall_reports_a_missing_install_instead_of_failing(tmp_path: Path) -> None:
    result = uninstall_skill("custom", destination=tmp_path / "skills", home=tmp_path)

    assert result["removed"] is False
    assert result["reason"] == "not installed"


def test_uninstall_dry_run_keeps_the_install(tmp_path: Path) -> None:
    install_skill("custom", source=SOURCE, destination=tmp_path / "skills", home=tmp_path)

    result = uninstall_skill("custom", destination=tmp_path / "skills", home=tmp_path, dry_run=True)

    assert result["removed"] is False
    assert (tmp_path / "skills" / SKILL_ID / "SKILL.md").is_file()


def test_cli_exposes_uninstall_and_replace_link(tmp_path: Path, capsys) -> None:
    exit_code = main(
        [
            "uninstall",
            "--target",
            "custom",
            "--destination",
            str(tmp_path / "skills"),
            "--json",
        ]
    )

    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["removed"] is False
    assert payload["reason"] == "not installed"
