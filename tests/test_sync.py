import hashlib
import unittest
from unittest.mock import Mock, patch

import requests

from scripts import sync


class ReleaseLookupTests(unittest.TestCase):
    @patch.object(sync, "REPO", "owner/repo")
    @patch.object(sync, "GH_TOKEN", "token")
    @patch.object(sync.GH, "get")
    def test_missing_release_is_empty_but_api_errors_are_not(self, get):
        response = get.return_value
        response.status_code = 404
        self.assertEqual(sync.get_release_assets(), {})

        response.status_code = 403
        response.raise_for_status.side_effect = requests.HTTPError("forbidden")
        with self.assertRaises(requests.HTTPError):
            sync.get_release_assets()


class MissingAssetTests(unittest.TestCase):
    def setUp(self):
        self.app = {"id": "com.example", "name": "Example"}
        self.contents = b"apk contents"
        self.digest = hashlib.sha256(self.contents).hexdigest()
        self.state = {
            "apps": {
                self.app["id"]: {
                    "asset_name": "Example-1.0.apk",
                    "upstream_ref": "same-ref",
                    "sha256": self.digest,
                    "version_name": "1.0",
                    "version_code": 1,
                    "cert_sha256": ["cert"],
                    "security_scan": {"status": "verified"},
                    "mirrored_at": "old-time",
                }
            }
        }
        self.resolved = sync.ResolvedAsset(
            download_url="https://example.com/app.apk",
            asset_name="app.apk",
            ref="same-ref",
        )

    def download(self, url, destination, headers):
        destination.write_bytes(self.contents)

    def test_missing_unchanged_asset_is_scanned_and_uploaded(self):
        with (
            patch.object(sync, "resolve_asset", return_value=self.resolved),
            patch.object(sync, "download_file", side_effect=self.download),
            patch.object(
                sync, "parse_apk",
                return_value=sync.ApkInfo("com.example", "1.0", 1, ["cert"]),
            ),
            patch.object(sync, "scan_apk", return_value={"status": "verified"}) as scan,
            patch.object(sync, "upload_asset") as upload,
            patch.object(sync, "delete_old_assets"),
        ):
            result = sync.sync_app(self.app, {}, self.state, {}, dry_run=False)
        self.assertEqual(result, "updated")
        scan.assert_called_once()
        upload.assert_called_once()
        self.assertEqual(upload.call_args.args[1], "Example-1.0.apk")
        self.assertNotEqual(self.state["apps"]["com.example"]["mirrored_at"], "old-time")

    def test_existing_unchanged_asset_is_skipped(self):
        with (
            patch.object(sync, "resolve_asset", return_value=self.resolved),
            patch.object(sync, "download_file") as download,
        ):
            result = sync.sync_app(
                self.app, {}, self.state, {"Example-1.0.apk": 1}, dry_run=False
            )
        self.assertEqual(result, "skipped")
        download.assert_not_called()

    def test_missing_asset_with_changed_signer_is_not_uploaded(self):
        with (
            patch.object(sync, "resolve_asset", return_value=self.resolved),
            patch.object(sync, "download_file", side_effect=self.download),
            patch.object(
                sync, "parse_apk",
                return_value=sync.ApkInfo("com.example", "1.0", 1, ["different"]),
            ),
            patch.object(sync, "upload_asset") as upload,
        ):
            with self.assertRaisesRegex(RuntimeError, "Signing certificate changed"):
                sync.sync_app(self.app, {}, self.state, {}, dry_run=False)
        upload.assert_not_called()


if __name__ == "__main__":
    unittest.main()
