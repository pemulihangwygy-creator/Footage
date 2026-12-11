#!/usr/bin/env python3
"""Tes pengolah ekspor data Instagram dengan ZIP sintetis."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import ingest_export  # noqa: E402

PHOTO = b"\xff\xd8fake-photo\xff\xd9"
VIDEO = b"\x00\x00\x00\x18ftypmp42fake-video"


def make_zip(path: Path) -> None:
    posts = [
        {
            "media": [
                {
                    "uri": "your_instagram_activity/media/posts_1/photo.jpg",
                    "creation_timestamp": 1733000000,
                    "title": "Caption dari ekspor",
                }
            ]
        }
    ]
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("your_instagram_activity/media/posts_1/photo.jpg", PHOTO)
        archive.writestr("your_instagram_activity/media/reels/clip.mp4", VIDEO)
        archive.writestr(
            "your_instagram_activity/media/posts_1.json", json.dumps(posts)
        )
        archive.writestr("readme.txt", "bukan media")
        archive.writestr("__MACOSX/junk.jpg", b"junk")


class IngestTests(unittest.TestCase):
    def test_ingest_extracts_media_and_captions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "instagram-export.zip"
            make_zip(archive)
            previous_cwd = os.getcwd()
            os.chdir(tmp)
            try:
                result = ingest_export.ingest(archive)
                payload = result["payload"]
                self.assertEqual(payload["item_count"], 2)
                by_path = {item["source_path"]: item for item in payload["items"]}
                photo = by_path["your_instagram_activity/media/posts_1/photo.jpg"]
                self.assertEqual(photo["caption"], "Caption dari ekspor")
                self.assertEqual(photo["media_type"], "IMAGE")
                self.assertEqual(photo["files"][0]["bytes"], len(PHOTO))
                self.assertEqual(
                    photo["files"][0]["sha256"], hashlib.sha256(PHOTO).hexdigest()
                )
                self.assertTrue(Path(photo["files"][0]["path"]).exists())
                self.assertEqual(
                    by_path["your_instagram_activity/media/reels/clip.mp4"][
                        "media_type"
                    ],
                    "VIDEO",
                )
                catalog = root / "catalog/instagram-export.json"
                self.assertTrue(catalog.exists())

                # Run kedua tidak mengunduh ulang / tidak mengganti id.
                second = ingest_export.ingest(archive)["payload"]
                self.assertEqual(
                    {i["id"] for i in second["items"]},
                    {i["id"] for i in payload["items"]},
                )
            finally:
                os.chdir(previous_cwd)

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "export.zip"
            make_zip(archive)
            previous_cwd = os.getcwd()
            os.chdir(root)
            try:
                payload = ingest_export.ingest(archive, dry_run=True)["payload"]
                self.assertEqual(payload["item_count"], 2)
                self.assertFalse((root / "footage").exists())
                self.assertFalse((root / "catalog").exists())
            finally:
                os.chdir(previous_cwd)

    def test_bad_zip_reports_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "broken.zip"
            broken.write_bytes(b"bukan zip")
            with self.assertRaises(zipfile.BadZipFile):
                ingest_export.ingest(broken)


if __name__ == "__main__":
    unittest.main(verbosity=2)
