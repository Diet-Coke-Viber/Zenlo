import pytest

from zenlo.app.integration import install_skill, remove_skill

FILES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md", ".github/copilot-instructions.md")


@pytest.mark.parametrize("name", FILES)
@pytest.mark.parametrize("encoding", ["cp1252", "utf-16"])
def test_unreadable_file_is_never_rewritten(tmp_path, name, encoding):
    path = tmp_path / name
    path.parent.mkdir(exist_ok=True)
    original = "# Rules\nDon’t delete data.\n".encode(encoding)
    path.write_bytes(original)
    install_skill(tmp_path, engine="zenlo")
    assert path.read_bytes() == original
    remove_skill(tmp_path)
    assert path.read_bytes() == original


@pytest.mark.parametrize("original", [b"\xef\xbb\xbf# Rules\r\nKeep.\r\n", b"# Rules\nKeep.\n"])
def test_bytes_and_line_endings_survive(tmp_path, original):
    path = tmp_path / "AGENTS.md"
    path.write_bytes(original)
    assert install_skill(tmp_path, engine="zenlo")["targets"]["agents"] == "updated"
    after = path.read_bytes()
    assert after.startswith(original)
    if b"\r\n" in original:
        assert after.count(b"\n") == after.count(b"\r\n")
    assert install_skill(tmp_path, engine="zenlo")["targets"]["agents"] == "unchanged"
    remove_skill(tmp_path)
    assert path.read_bytes() == original
