from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

# A local URL is enough for importing the router; these unit tests do not open
# a database connection.
os.environ.setdefault("DATABASE_URL", "sqlite:///./media_response_test.sqlite3")
os.environ.setdefault("DB_TARGET", "host")

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.endpoints.media import build_media_response


class TestMediaContentResponse(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.temp_dir.name) / "sample.mp4"
        self.path.write_bytes(b"0123456789")
        self.asset = SimpleNamespace(
            original_filename="sample.mp4",
            content_type="video/mp4",
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_content_is_inline_for_browser_preview(self):
        response = build_media_response(self.asset, self.path)
        self.assertTrue(response.headers["content-disposition"].startswith("inline;"))
        self.assertEqual(response.headers["content-type"], "video/mp4")
        self.assertEqual(response.headers["accept-ranges"], "bytes")
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")

    def test_download_is_explicit_attachment(self):
        response = build_media_response(self.asset, self.path, download=True)
        self.assertTrue(response.headers["content-disposition"].startswith("attachment;"))

    def test_image_content_is_inline_for_browser_preview(self):
        image_path = Path(self.temp_dir.name) / "evidence.jpg"
        image_path.write_bytes(b"fake-jpeg-bytes")
        image_asset = SimpleNamespace(
            original_filename="evidence.jpg",
            content_type="image/jpeg",
        )
        response = build_media_response(image_asset, image_path)
        self.assertTrue(response.headers["content-disposition"].startswith("inline;"))
        self.assertEqual(response.headers["content-type"], "image/jpeg")

    def test_content_type_is_inferred_when_missing_or_generic(self):
        self.asset.content_type = "application/octet-stream"
        response = build_media_response(self.asset, self.path)
        self.assertEqual(response.headers["content-type"], "video/mp4")

    def test_browser_video_range_request_supports_seeking(self):
        test_app = FastAPI()

        @test_app.get("/preview")
        def preview():
            return build_media_response(self.asset, self.path)

        client = TestClient(test_app)
        response = client.get("/preview", headers={"Range": "bytes=2-5"})
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.content, b"2345")
        self.assertEqual(response.headers.get("content-range"), "bytes 2-5/10")


if __name__ == "__main__":
    unittest.main()
