"""Tests for GitHub Releases update checker, URL validation, and restart helper."""

import unittest

from abedy_autotyper.updater import (
    ReleaseInfo,
    is_newer_version,
    is_trusted_download_url,
    parse_release_payload,
    parse_version,
)


class UpdaterTests(unittest.TestCase):
    def test_version_parsing_and_comparison(self) -> None:
        self.assertEqual(parse_version("v1.0.0"), (1, 0, 0))
        self.assertEqual(parse_version("2.1.0"), (2, 1, 0))
        self.assertTrue(is_newer_version("v2.1.0", "1.0.0"))
        self.assertTrue(is_newer_version("1.0.1", "1.0.0"))
        self.assertFalse(is_newer_version("v1.0.0", "1.0.0"))
        self.assertFalse(is_newer_version("0.9.9", "1.0.0"))

    def test_trusted_download_url_validation(self) -> None:
        self.assertTrue(
            is_trusted_download_url(
                "https://github.com/researchplughub/Abedy-Autotyper/releases/download/v2.1.0/AbedyAutoTyper.exe"
            )
        )
        self.assertTrue(
            is_trusted_download_url("https://objects.githubusercontent.com/github-production-release-asset/123")
        )
        self.assertFalse(is_trusted_download_url("http://github.com/file.exe"))
        self.assertFalse(is_trusted_download_url("https://evil.example.com/AbedyAutoTyper.exe"))

    def test_parse_release_payload_extracts_exe_asset(self) -> None:
        payload = {
            "tag_name": "v2.1.0",
            "html_url": "https://github.com/researchplughub/Abedy-Autotyper/releases/tag/v2.1.0",
            "body": "- Improved layout\n- Added restart to update",
            "assets": [
                {
                    "name": "AbedyAutoTyper.exe",
                    "size": 12500000,
                    "browser_download_url": "https://github.com/researchplughub/Abedy-Autotyper/releases/download/v2.1.0/AbedyAutoTyper.exe",
                }
            ],
        }
        info = parse_release_payload(payload)
        self.assertIsInstance(info, ReleaseInfo)
        self.assertEqual(info.version, "2.1.0")
        self.assertEqual(info.exe_size, 12500000)
        self.assertIn("AbedyAutoTyper.exe", info.exe_url or "")


if __name__ == "__main__":
    unittest.main()
