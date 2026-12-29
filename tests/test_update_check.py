# -*- coding: utf-8 -*-
"""update_check 版本比较单元测试（不访问网络）。"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import update_check as uc


class TestVersion(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(uc.parse_version("v1.2.3"), (1, 2, 3))
        self.assertEqual(uc.parse_version("1.4.0"), (1, 4, 0))
        self.assertEqual(uc.parse_version("v2"), (2,))

    def test_is_newer(self):
        self.assertTrue(uc.is_newer("v1.4.1", "1.4.0"))
        self.assertTrue(uc.is_newer("v1.10.0", "1.9.9"))
        self.assertTrue(uc.is_newer("v2.0.0", "1.99.99"))
        self.assertFalse(uc.is_newer("v1.4.0", "1.4.0"))
        self.assertFalse(uc.is_newer("v1.3.9", "1.4.0"))
        self.assertFalse(uc.is_newer("v1.4", "1.4.0"))

    def test_invalid(self):
        self.assertFalse(uc.is_newer("", "1.4.0"))
        self.assertFalse(uc.is_newer("abc", "1.4.0"))
        self.assertFalse(uc.is_newer("v1.0", ""))
        self.assertEqual(uc.parse_version(None), ())


class _FakeResp:
    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TestFetchLatest(unittest.TestCase):
    def test_ok(self):
        payload = b'{"tag_name":"v9.9.9","html_url":"https://example.com/r","body":"notes"}'
        with mock.patch("urllib.request.urlopen", return_value=_FakeResp(payload)):
            res = uc.fetch_latest()
        self.assertTrue(res["ok"])
        self.assertEqual(res["tag"], "v9.9.9")
        self.assertEqual(res["url"], "https://example.com/r")

    def test_not_found_is_unavailable(self):
        err = uc.urllib.error.HTTPError("u", 404, "Not Found", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=err):
            res = uc.fetch_latest()
        self.assertEqual(res, {"ok": False, "reason": "unavailable"})

    def test_network_error(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError("boom")):
            res = uc.fetch_latest()
        self.assertEqual(res, {"ok": False, "reason": "network"})

    def test_missing_tag(self):
        with mock.patch("urllib.request.urlopen", return_value=_FakeResp(b"{}")):
            res = uc.fetch_latest()
        self.assertFalse(res["ok"])

    def test_custom_api_url(self):
        payload = b'{"tag_name":"v9.9.9"}'
        with mock.patch("urllib.request.urlopen",
                        return_value=_FakeResp(payload)) as m:
            res = uc.fetch_latest(api_url="https://example.com/latest.json")
        self.assertTrue(res["ok"])
        self.assertEqual(res["url"], uc.RELEASES_URL)
        self.assertEqual(m.call_args[0][0].full_url,
                         "https://example.com/latest.json")


if __name__ == "__main__":
    unittest.main()
