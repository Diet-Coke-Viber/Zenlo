from zenlo.app.context import initialize_project
from zenlo.app.memory_services import memory_add, memory_link
from zenlo.app.services import _identifier_words, brief_context, scan_project

SOURCE = (
    "def authenticate_user(password):\n"
    '    """Check a credential against the store."""\n'
    "    return bool(password)\n"
    "\n"
    "def remove_file(path):\n"
    "    return path\n"
    "\n"
    "def load_settings():\n"
    "    return {}\n"
    "\n"
    "def helper():\n"
    "    return 1\n"
)


def _context(tmp_path):
    (tmp_path / "auth.py").write_text(SOURCE, encoding="utf-8")
    context = initialize_project(tmp_path, name="t")
    scan_project(context, full=True)
    return context


def _entry(result, needle):
    for entry in result["symbols"]:
        if needle in str(entry["id"]):
            return entry
    return None


def test_identifier_words_split_camel_and_snake():
    assert _identifier_words("authenticate_user") == ["authenticate", "user"]
    assert _identifier_words("getUserById") == ["get", "user", "by", "id"]
    assert _identifier_words("HTTPServer") == ["http", "server"]


def test_sign_in_finds_authenticate_user(tmp_path):
    context = _context(tmp_path)
    try:
        result = brief_context(context, "sign-in is broken")
        entry = _entry(result, "authenticate_user")
        assert entry is not None, result["symbols"]
        assert entry["weak_match"] is False
        assert any(item.startswith("name:") for item in entry["matched_on"])
    finally:
        context.close()


def test_synonyms_cover_delete_and_config(tmp_path):
    context = _context(tmp_path)
    try:
        assert _entry(brief_context(context, "delete cache"), "remove_file") is not None
        assert _entry(brief_context(context, "config loader"), "load_settings") is not None
    finally:
        context.close()


def test_note_words_match_but_are_marked_weak(tmp_path):
    context = _context(tmp_path)
    try:
        note = memory_add(context, "decision", "cache eviction", "the sweeper")
        memory_link(context, note["public_id"], "sym:auth.py#helper", "memory_references_code")
        result = brief_context(context, "sweeper", max_symbols=30)
        entry = _entry(result, "helper")
        assert entry is not None, result["symbols"]
        assert entry["weak_match"] is True
        assert any(item.startswith("note:") for item in entry["matched_on"])
    finally:
        context.close()
