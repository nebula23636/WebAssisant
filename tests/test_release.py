"""Release checks that do not open a browser, fetch a release or need an API key."""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import updater


class ReleaseTests(unittest.TestCase):
    def test_build_version_and_tag_agree(self):
        self.assertRegex(updater.APP_VERSION, r"^\d+\.\d+\.\d+$")
        ref = os.getenv("GITHUB_REF", "")
        if ref.startswith("refs/tags/v"):
            self.assertEqual(ref, f"refs/tags/v{updater.APP_VERSION}")
        metadata = (ROOT / "version_info.txt").read_text(encoding="utf-8")
        self.assertIn(f"'ProductVersion', '{updater.APP_VERSION}.0'", metadata)
        self.assertIn(f"'OriginalFilename', '{updater.ASSET_PREFIX}.exe'", metadata)

    def test_update_asset_is_recognized(self):
        version = updater.APP_VERSION
        name = f"WebAssistant-{version}.zip"
        url = f"https://github.com/{updater.REPO}/releases/download/v{version}/{name}"
        release = {"assets": [{"name": name, "url": url}]}
        self.assertEqual(updater.asset_url(updater.pick_asset(release), f"v{version}", "github"), url)
        self.assertGreater(updater.ver_tuple(version), updater.ver_tuple("1.3.2"))
