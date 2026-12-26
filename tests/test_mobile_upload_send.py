from __future__ import annotations

import base64
import tempfile
import unittest
from pathlib import Path

from pokesleep_box.render import render_site
from pokesleep_box.server import save_uploaded_files, upload_and_sync


class MobileUploadAndSendTests(unittest.TestCase):
    def test_save_uploaded_files_sanitizes_and_deduplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp) / "inbox"
            png_a = base64.b64encode(b"\x89PNG\r\n\x1a\nAAA").decode()
            png_b = base64.b64encode(b"\x89PNG\r\n\x1a\nBBB").decode()

            saved = save_uploaded_files(inbox, [
                {"name": "../IMG 001.png", "data": f"data:image/png;base64,{png_a}"},
                {"name": "IMG 001.png", "data": png_a},
                {"name": "IMG 001.png", "data": png_b},
            ])
            self.assertEqual(len(saved), 3)
            self.assertEqual(saved[0], "IMG_001.png")
            self.assertEqual(saved[1], "IMG_001.png")
            self.assertNotEqual(saved[2], "IMG_001.png")
            self.assertTrue((inbox / saved[0]).exists())
            self.assertTrue((inbox / saved[2]).exists())

    def test_save_uploaded_files_rejects_bad_extension(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp) / "inbox"
            data = base64.b64encode(b"hello").decode()
            with self.assertRaises(ValueError):
                save_uploaded_files(inbox, [{"name": "evil.sh", "data": data}])

    def test_upload_and_sync_calls_sync_fn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inbox = root / "inbox"
            called = {}

            def fake_sync(source, paths):
                called["source"] = source
                called["db"] = paths.db
                return {
                    "new_sources": 1,
                    "new_individuals": 1,
                    "updated_individuals": 0,
                    "sp_match": 1,
                    "sp_mismatch": 0,
                    "needs_review": 0,
                    "messages": [],
                }

            paths = {
                "settings": root / "settings.json",
                "benchmarks": root / "benchmarks.json",
                "encounters": root / "encounters.json",
                "teams": root / "teams.json",
                "training": root / "training.json",
                "capture": root / "capture.json",
                "tier_compare": root / "tier.json",
                "seed_plans": root / "seed.json",
                "main_seed_plans": root / "main_seed.json",
                "inbox": inbox,
            }
            payload = {
                "files": [{"name": "cap.png", "data": base64.b64encode(b"pngbytes").decode()}],
                "sync": True,
            }
            result = upload_and_sync(root / "box.sqlite", root / "site", payload, "engine",
                                     paths=paths, sync_fn=fake_sync)
            self.assertTrue(result["synced"])
            self.assertEqual(result["saved"], ["cap.png"])
            self.assertEqual(result["summary"]["new_individuals"], 1)
            self.assertEqual(called["source"], inbox)

    def test_rendered_page_includes_upload_and_bulk_send_ui(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "site"
            render_site([], out)
            html = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn("uploadCaptures", html)
            self.assertIn("/api/upload-sync", html)
            self.assertIn("bulk-bar", html)
            self.assertIn("archiveSelected", html)
            self.assertIn("まとめて博士に送った", html)
            self.assertIn("consistency-check", html)
            self.assertIn("filterBoxBySpecies", html)
            self.assertIn("SP高い順", html)


if __name__ == "__main__":
    unittest.main()
