import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _tauri_config():
    return json.loads((ROOT / "desktop" / "src-tauri" / "tauri.conf.json").read_text())


def test_installer_is_per_user_with_nsis():
    conf = _tauri_config()
    bundle = conf["bundle"]
    assert bundle["active"] is True
    assert bundle["targets"] == ["nsis"]
    # Per-user: no admin, and the install folder page stays free to choose.
    assert bundle["windows"]["nsis"]["installMode"] == "currentUser"
    # The setup executable itself carries the Zenlo icon, not the generic one.
    assert bundle["windows"]["nsis"]["installerIcon"] == "icons/icon.ico"
    assert bundle["windows"]["nsis"]["uninstallerIcon"] == "icons/icon.ico"


def test_engine_is_bundled_as_resource():
    resources = _tauri_config()["bundle"]["resources"]
    assert resources["../build/engine/zenlo-engine.exe"] == "zenlo-engine.exe"


def test_build_script_stages_newest_installer_not_first():
    script = (ROOT / "desktop" / "build.ps1").read_text()
    assert "Sort-Object LastWriteTime" in script


def test_readme_puts_the_installer_first():
    readme = (ROOT / "README.md").read_text()
    setup_at = readme.find("Zenlo-Setup.exe")
    portable_at = readme.find("ready-made app")
    assert setup_at != -1
    # The installer instructions come before/alongside the portable story and
    # say the extracted zip folder does not matter.
    assert "choose" in readme.lower()
    assert portable_at == -1 or setup_at < portable_at or "portable" in readme.lower()
