"""Dürüst kimlik, veri durumu raporu ve değişmeyen parçaların yeniden yazılmaması."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from core.storage import Storage
from core.tools import data_report
from core.webhttp import WebHttp


class FinalTest(unittest.TestCase):
    def test_user_agent_does_not_imitate_a_browser(self):
        ua = WebHttp().headers["User-Agent"]
        self.assertIn("KurusOyun", ua)
        self.assertNotIn("Mozilla", ua)

    def test_data_report_flags_demo_and_missing(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "epin.json").write_text(json.dumps({"demo": True, "updated": "2026-12-17T10:00:00+00:00"}), encoding="utf-8")
            report = data_report(Path(d))
        self.assertIn("YOK", report[0])
        self.assertIn("ÖRNEK", report[1])

    def test_unchanged_shards_are_not_rewritten(self):
        with tempfile.TemporaryDirectory() as d:
            games = [{"id": "d-a", "title": "A", "offers": []}]
            Storage._write_shards(Path(d), games)
            files = list(Path(d).glob("*.json"))
            for f in files:
                os.utime(f, (1, 1))
            Storage._write_shards(Path(d), games)
            self.assertTrue(files)
            self.assertEqual({f.stat().st_mtime for f in files}, {1.0})


if __name__ == "__main__":
    unittest.main()
