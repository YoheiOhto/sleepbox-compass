from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from pokesleep_box.core import archive_individuals, connect, import_individuals
from pokesleep_box.notion import NotionError, check_notion, read_notion_config, sync_to_notion


SAMPLE_DS_ID = "11111111-2222-3333-4444-555555555555"


class NotionSyncTests(unittest.TestCase):
    def _write_config(self, root: Path, ds_id: str = SAMPLE_DS_ID) -> Path:
        path = root / "notion.local.json"
        path.write_text(json.dumps({"data_source_id": ds_id}), encoding="utf-8")
        return path

    def test_read_notion_config_rejects_placeholder_uuid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._write_config(Path(tmp), "00000000-0000-0000-0000-000000000000")
            with self.assertRaises(NotionError):
                read_notion_config(cfg)

    def test_check_notion_reports_present_and_missing_columns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._write_config(Path(tmp))

            def fake_req(method, path, body=None):
                self.assertEqual((method, path), ("GET", f"/data_sources/{SAMPLE_DS_ID}"))
                return {
                    "properties": {
                        "名前": {"type": "title"},
                        "個体ID": {"type": "rich_text"},
                        "状態": {"type": "select"},
                        "Lv": {"type": "number"},
                    }
                }

            result = check_notion(cfg, request_fn=fake_req)
            self.assertEqual(result["data_source_id"], SAMPLE_DS_ID)
            self.assertIn("名前", result["present"])
            self.assertIn("SP", result["missing"])

    def test_sync_to_notion_creates_updates_and_marks_archived(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "box.sqlite"
            cfg = self._write_config(root)

            db = connect(db_path)
            try:
                import_individuals(db, [
                    {
                        "uid": "uid-active-1",
                        "species": "Pikachu",
                        "display_name": "ピカA",
                        "level": 25,
                        "nature": "Adamant",
                        "ingredients": [["Apple", 2]],
                        "subskills": [["Berry Finding S", 10]],
                        "main_skill": "Charge Strength S",
                        "skill_level": 2,
                        "sp": 1200,
                        "verified": 1,
                    },
                    {
                        "uid": "uid-sent-2",
                        "species": "Eevee",
                        "display_name": "イーブイB",
                        "level": 10,
                        "nature": "Brave",
                        "ingredients": [["Milk", 1]],
                        "subskills": [["Helping Speed S", 10]],
                        "main_skill": "Ingredient Magnet S",
                        "skill_level": 1,
                        "sp": 500,
                        "verified": 1,
                    },
                ])
                archive_individuals(db, ["uid-sent-2"])
            finally:
                db.close()

            calls = []

            def fake_req(method, path, body=None):
                calls.append((method, path, body))
                if method == "GET" and path == f"/data_sources/{SAMPLE_DS_ID}":
                    return {
                        "properties": {
                            "名前": {"type": "title"},
                            "個体ID": {"type": "rich_text"},
                            "状態": {"type": "select"},
                            "Lv": {"type": "number"},
                        }
                    }
                if method == "POST" and path == f"/data_sources/{SAMPLE_DS_ID}/query":
                    return {
                        "results": [
                            {
                                "id": "page-existing-2",
                                "properties": {
                                    "個体ID": {"type": "rich_text", "rich_text": [{"plain_text": "uid-sent-2"}]}
                                },
                            }
                        ],
                        "has_more": False,
                    }
                return {"id": "page-created-1"}

            result = sync_to_notion(db_path, config_path=cfg, request_fn=fake_req)
            self.assertEqual(result["created"], 1)
            self.assertEqual(result["updated"], 1)
            self.assertEqual(result["total"], 2)

            patch_calls = [c for c in calls if c[0] == "PATCH"]
            post_pages = [c for c in calls if c[0] == "POST" and c[1] == "/pages"]
            self.assertEqual(len(patch_calls), 1)
            self.assertEqual(patch_calls[0][1], "/pages/page-existing-2")
            self.assertEqual(patch_calls[0][2]["properties"]["状態"], {"select": {"name": "送った"}})
            self.assertEqual(len(post_pages), 1)
            self.assertEqual(post_pages[0][2]["properties"]["状態"], {"select": {"name": "手持ち"}})


if __name__ == "__main__":
    unittest.main()
