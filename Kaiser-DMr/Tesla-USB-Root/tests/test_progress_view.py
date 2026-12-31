import json
import subprocess
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import progress_view


class ProgressViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), progress_view.ProgressHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def test_progress_payload_uses_repository_and_imported_records(self):
        payload = progress_view.build_progress()
        self.assertEqual(payload["project"], "Tesla USB Root")
        self.assertIn("branch", payload["repository"])
        self.assertIn("commit", payload["repository"])
        self.assertGreaterEqual(len(payload["features"]), 1)
        self.assertGreaterEqual(len(payload["records"]), 4)
        self.assertEqual(payload["access"], "read-only")

    def test_page_and_progress_json_are_available(self):
        with urlopen(self.base_url + "/") as response:
            self.assertEqual(response.status, 200)
            self.assertIn(b"Tesla USB Root", response.read())
        with urlopen(self.base_url + "/api/progress") as response:
            payload = json.load(response)
        self.assertEqual(payload["access"], "read-only")

    def test_only_declared_get_routes_are_exposed(self):
        for path in ("/README.md", "/docs/progress/tesla-usb-root-review.md", "/missing"):
            with self.subTest(path=path), self.assertRaises(HTTPError) as raised:
                urlopen(self.base_url + path)
            self.assertEqual(raised.exception.code, 404)
            raised.exception.close()

    def test_post_is_rejected(self):
        request = Request(self.base_url + "/api/progress", data=b"{}", method="POST")
        with self.assertRaises(HTTPError) as raised:
            urlopen(request)
        self.assertEqual(raised.exception.code, 405)
        raised.exception.close()

    def test_wildcard_bind_is_rejected(self):
        result = subprocess.run(
            [sys.executable, str(progress_view.PROJECT_ROOT / "progress_view.py"), "--host", "0.0.0.0"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("wildcard binding is disabled", result.stderr)

    def test_public_bind_is_rejected(self):
        result = subprocess.run(
            [sys.executable, str(progress_view.PROJECT_ROOT / "progress_view.py"), "--host", "8.8.8.8"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("only loopback or private LAN addresses are allowed", result.stderr)


if __name__ == "__main__":
    unittest.main()
