"""Pure helpers of the Windows build script (the build itself only runs on Windows)."""
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("build_windows", ROOT / "packaging" / "build_windows.py")
bw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bw)


def test_pth_is_patched_for_our_layout_and_site_enabled():
    original = "python312.zip\n.\n\n# Uncomment to run site.main() automatically\n#import site\n"
    out = bw.patch_pth(original).splitlines()
    assert out[:2] == ["python312.zip", "."]
    assert "Lib\\site-packages" in out and "..\\backend" in out
    assert out[-1] == "import site" and out.count("import site") == 1 and out.count(".") == 1
    assert bw.patch_pth(bw.patch_pth(original)) == bw.patch_pth(original)  # idempotent


def test_ffmpeg_asset_choice():
    assets = [{"name": "ffmpeg-master-latest-win64-gpl.zip"}, {"name": "ffmpeg-n7.1-latest-win64-gpl-7.1.zip"},
              {"name": "ffmpeg-n7.1-latest-win64-lgpl-7.1.zip"}, {"name": "ffmpeg-n7.1-latest-win64-gpl-shared-7.1.zip"}, {"name": "ffmpeg-n6.1-latest-win64-gpl-6.1.zip"}]
    assert bw.pick_ffmpeg_asset(assets)["name"] == "ffmpeg-n7.1-latest-win64-gpl-7.1.zip"
    with pytest.raises(SystemExit):
        bw.pick_ffmpeg_asset([{"name": "something-else.zip"}])


def test_update_feed_entry(tmp_path):
    exe = tmp_path / "ClipFactory-Update-1.2.0.exe"
    exe.write_bytes(b"abc" * 100)
    j = bw.latest_json("1.2.0", exe, "https://example.com/dl/")
    assert j["url"] == "https://example.com/dl/ClipFactory-Update-1.2.0.exe"
    assert j["sha256"] == hashlib.sha256(exe.read_bytes()).hexdigest() and j["size"] == 300 and j["requiresFullInstall"] is False


def test_notices_name_the_bundled_model_and_its_licence(tmp_path):
    m = json.loads((ROOT / "models" / "manifest.json").read_text())
    f = tmp_path / "n.txt"
    bw.write_notices(f, m, extra_cuda=True)
    t = f.read_text()
    assert m["llm"]["default"] in t and "FFmpeg" in t and "NVIDIA" in t and "MIT" in t


def test_inno_script_has_the_promised_features():
    s = (ROOT / "packaging" / "inno" / "clipfactory.iss").read_text()
    for needle in ("DiskSpanning=yes", "DiskSliceSize=2100000000", "{autodesktop}", "{group}", "UninstallDisplayIcon", "AppId={{", "PURGEDATA", "taskkill"):
        assert needle in s, needle
    assert 2100000000 < 2 * 1024 ** 3  # every part fits GitHub's 2 GiB release-asset limit


def test_versions_agree_between_backend_and_desktop_shell():
    from app.config import get_settings
    pkg = json.loads((ROOT / "desktop" / "package.json").read_text())
    assert pkg["version"] == get_settings().app_version
