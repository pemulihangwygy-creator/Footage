#!/usr/bin/env python3
"""Tes sinkronisasi dengan server Graph API palsu (tanpa kredensial nyata)."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import instagram_sync as sync  # noqa: E402

TOKEN = "TEST_TOKEN_DO_NOT_LOG_123"
PHOTO = b"\xff\xd8jpeg-bytes-for-test\xff\xd9"
VIDEO = b"\x00\x00\x00\x18ftypmp42-video-bytes"


def make_items(host: str) -> list[dict]:
    return [
        {
            "id": "17900000000000001",
            "caption": "Foto uji coba",
            "media_type": "IMAGE",
            "media_url": f"http://{host}/media/photo.jpg",
            "thumbnail_url": f"http://{host}/media/photo.jpg",
            "permalink": "https://www.instagram.com/p/AAA/",
            "timestamp": "2026-12-01T10:00:00+0000",
        },
        {
            "id": "17900000000000002",
            "caption": "Video uji coba",
            "media_type": "VIDEO",
            "media_url": f"http://{host}/media/clip.mp4",
            "thumbnail_url": f"http://{host}/media/photo.jpg",
            "permalink": "https://www.instagram.com/reel/BBB/",
            "timestamp": "2026-12-02T11:30:00+0000",
        },
    ]


class FakeGraphHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, body: bytes, ctype: str):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        if parsed.path == "/me/media":
            items = make_items(self.headers["Host"])
            if query.get("after"):
                payload = {"data": [items[1]], "paging": {}}
            else:
                nxt = (
                    f"http://{self.headers['Host']}/me/media?after=page2"
                    f"&access_token={TOKEN}"
                )
                payload = {"data": [items[0]], "paging": {"next": nxt}}
            self._send(json.dumps(payload).encode(), "application/json")
        elif parsed.path == "/media/photo.jpg":
            self._send(PHOTO, "image/jpeg")
        elif parsed.path == "/media/clip.mp4":
            self._send(VIDEO, "video/mp4")
        else:
            self.send_error(404)


class SyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGraphHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def env(self):
        return {"IG_ACCESS_TOKEN": TOKEN, "IG_API_BASE": self.base}

    def test_redact_removes_token(self):
        text = f"https://graph.instagram.com/me/media?access_token={TOKEN}&x=1 {TOKEN}"
        cleaned = sync.redact(text, TOKEN)
        self.assertNotIn(TOKEN, cleaned)
        self.assertIn("access_token=***", cleaned)

    def test_media_endpoint_per_login_type(self):
        with mock.patch.dict(os.environ, {"IG_USER_ID": ""}, clear=False):
            self.assertTrue(
                sync.media_endpoint("https://graph.instagram.com").endswith("/me/media")
            )
            with self.assertRaises(sync.SyncError):
                sync.media_endpoint("https://graph.facebook.com")
        with mock.patch.dict(os.environ, {"IG_USER_ID": "17841400000000000"}, clear=False):
            self.assertTrue(
                sync.media_endpoint("https://graph.facebook.com").endswith(
                    "/17841400000000000/media"
                )
            )

    def test_list_media_follows_pagination(self):
        items = sync.list_media(self.base, TOKEN, limit=10, max_pages=5)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[1]["media_type"], "VIDEO")

    def test_download_hashes_and_enforces_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            url = f"{self.base}/media/photo.jpg"
            path, size, sha = sync.download(url, dest, "sample_01", "IMAGE", 10**6, TOKEN)
            self.assertEqual(path.read_bytes(), PHOTO)
            self.assertEqual(size, len(PHOTO))
            self.assertEqual(sha, hashlib.sha256(PHOTO).hexdigest())
            with self.assertRaises(sync.SyncError):
                sync.download(url, dest, "too_big_01", "IMAGE", 5, TOKEN)
            self.assertEqual(list(dest.glob("*.part")), [])

    def test_end_to_end_writes_catalog_and_skips_on_second_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            previous_cwd = os.getcwd()
            os.chdir(tmp)
            try:
                with mock.patch.dict(os.environ, self.env(), clear=False):
                    with contextlib.redirect_stdout(io.StringIO()):
                        code = sync.run(["--limit", "10", "--max-total-mb", "5"])
                    self.assertEqual(code, 0)

                    catalog = Path("catalog/instagram.json")
                    self.assertTrue(catalog.exists())
                    data = json.loads(catalog.read_text(encoding="utf-8"))
                    self.assertEqual(data["item_count"], 2)
                    self.assertNotIn(TOKEN, catalog.read_text(encoding="utf-8"))
                    for entry in data["items"]:
                        for file_entry in entry["files"]:
                            self.assertTrue(Path(file_entry["path"]).exists())
                            self.assertEqual(
                                hashlib.sha256(
                                    Path(file_entry["path"]).read_bytes()
                                ).hexdigest(),
                                file_entry["sha256"],
                            )

                    with contextlib.redirect_stdout(io.StringIO()) as output:
                        code = sync.run(["--limit", "10"])
                    self.assertEqual(code, 0)
                    self.assertIn("0 file baru", output.getvalue())
            finally:
                os.chdir(previous_cwd)

    def test_missing_token_fails_cleanly(self):
        with mock.patch.dict(os.environ, {"IG_ACCESS_TOKEN": ""}, clear=False):
            with contextlib.redirect_stderr(io.StringIO()) as err:
                code = sync.run(["--dry-run"])
        self.assertEqual(code, 2)
        self.assertIn("IG_ACCESS_TOKEN", err.getvalue())

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            previous_cwd = os.getcwd()
            os.chdir(tmp)
            try:
                with mock.patch.dict(os.environ, self.env(), clear=False):
                    with contextlib.redirect_stdout(io.StringIO()) as output:
                        code = sync.run(["--dry-run", "--limit", "2"])
                self.assertEqual(code, 0)
                self.assertIn("Ditemukan 2 postingan", output.getvalue())
                self.assertFalse(Path("catalog").exists())
                self.assertFalse(Path("footage").exists())
            finally:
                os.chdir(previous_cwd)


if __name__ == "__main__":
    unittest.main(verbosity=2)
