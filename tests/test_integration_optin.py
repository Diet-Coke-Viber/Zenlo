import pytest

from zenlo.app.integration import IntegrationError, install_skill, skill_content
from zenlo.cli.main import _build_parser, main

ALL_TARGETS = {
    "opencode",
    "cursor",
    "opencode-commands",
    "claude-commands",
    "claude",
    "agents",
    "gemini",
    "copilot",
}

RELATIVE = {
    "opencode": ".opencode/skills/zenlo/SKILL.md",
    "cursor": ".cursor/rules/zenlo.mdc",
    "opencode-commands": ".opencode/commands/zencontrols.md",
    "claude-commands": ".claude/commands/zencontrols.md",
    "claude": "CLAUDE.md",
    "agents": "AGENTS.md",
    "gemini": "GEMINI.md",
    "copilot": ".github/copilot-instructions.md",
}


def test_only_installs_selected_targets(tmp_path):
    result = install_skill(tmp_path, engine="zenlo", only={"agents"})
    assert set(result["targets"]) == ALL_TARGETS
    assert result["targets"]["agents"] == "created"
    for name, state in result["targets"].items():
        if name != "agents":
            assert state == "skipped"
        assert (tmp_path / RELATIVE[name]).is_file() == (name == "agents")
    # path / managed keys must not fail when opencode is skipped
    assert result["path"]
    assert result["managed"] is False
    assert result["changed"] is True


def test_only_empty_set_skips_everything(tmp_path):
    result = install_skill(tmp_path, engine="zenlo", only=set())
    assert set(result["targets"].values()) == {"skipped"}
    assert result["changed"] is False
    assert not (tmp_path / "AGENTS.md").exists()
    assert not (tmp_path / ".opencode").exists()


def test_unknown_target_is_rejected_before_writing(tmp_path):
    with pytest.raises(IntegrationError):
        install_skill(tmp_path, engine="zenlo", only={"agents", "bogus"})
    assert not (tmp_path / "AGENTS.md").exists()


def test_no_only_installs_everything(tmp_path):
    result = install_skill(tmp_path, engine="zenlo")
    assert set(result["targets"].values()) == {"created"}
    for relative in RELATIVE.values():
        assert (tmp_path / relative).is_file()


def test_cli_only_is_repeatable(tmp_path):
    args = _build_parser().parse_args(
        [
            "integrate",
            "install",
            "--project",
            str(tmp_path),
            "--only",
            "agents",
            "--only",
            "claude",
        ]
    )
    assert args.only == ["agents", "claude"]


def test_cli_install_with_only(tmp_path, capsys):
    assert (
        main(
            [
                "integrate",
                "install",
                "--project",
                str(tmp_path),
                "--only",
                "agents",
                "--json",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert '"agents": "created"' in out
    assert '"opencode": "skipped"' in out
    assert (tmp_path / "AGENTS.md").is_file()
    assert not (tmp_path / ".opencode").exists()


def test_body_uses_short_paths_when_zenlo_on_path(tmp_path, monkeypatch):
    monkeypatch.setattr("zenlo.app.integration.shutil.which", lambda name: "/usr/bin/zenlo")
    body = skill_content(tmp_path, engine=None)
    assert "- Database: `.zenlo/zenlo.db`" in body
    assert "- Query command: `zenlo`" in body


def test_body_uses_absolute_paths_when_zenlo_not_on_path(tmp_path, monkeypatch):
    monkeypatch.setattr("zenlo.app.integration.shutil.which", lambda name: None)
    body = skill_content(tmp_path, engine=None)
    assert f"- Database: `{tmp_path / '.zenlo' / 'zenlo.db'}`" in body
