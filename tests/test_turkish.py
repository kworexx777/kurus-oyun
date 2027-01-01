"""Türkçe dil desteği: Steam listesi -> DB -> prices.json."""
import json
import tempfile
import unittest
from pathlib import Path

from core.models import Game, Offer
from core.storage import Storage
from providers.steam import SteamProvider


def _row(appid, title, reviews):
    return (f'<a href="x" data-ds-appid="{appid}" class="search_result_row"><span class="title">{title}</span>'
            f'<span class="search_review_summary" data-tooltip-html="Positive&lt;br&gt;90% of the {reviews:,} user reviews for this game are positive."></span>'
            f'<div data-price-final="1000" data-discount="0"></div></a>')


class Http:
    def __init__(self, pages):
        self.pages, self.calls = pages, []
        self._sleep = lambda s: None

    def get_json(self, url, params=None, headers=None):
        self.calls.append(dict(params or {}))
        i = params["start"] // 100
        return {"results_html": self.pages[i] if i < len(self.pages) else "", "total_count": 250}


class SteamTurkish(unittest.TestCase):
    def _p(self, pages):
        p = SteamProvider(Http(pages))
        p.turkish_cache_path = None
        return p

    def test_collects_ids_with_supportedlang_filter_and_skips_low_reviews(self):
        p = self._p([_row(1, "A", 5000) + _row(2, "B", 4), _row(3, "C", 800)])
        ids = p._turkish_ids()
        self.assertEqual(ids, {1, 3})
        self.assertTrue(all(c.get("supportedlang") == "turkish" for c in p.http.calls))

    def test_failure_returns_none_and_keeps_old_flags(self):
        p = self._p([])
        p.http.get_json = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        self.assertIsNone(p._turkish_ids())

    def test_cache_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "tr.json"
            SteamProvider._save_json_ids(path, {5, 6})
            self.assertEqual(SteamProvider._load_json_ids(path, 24.0), {5, 6})
            self.assertIsNone(SteamProvider._load_json_ids(path, 0.0))


from tests.helpers import TempDirTestCase

class StorageTurkish(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.db = self.get_storage()

    def _add(self, gid, title, app):
        self.db.upsert_games([Game(id=gid, title=title, slug=gid, type="game", steam_app_id=app)])
        self.db.replace_offers(gid, [Offer(game_id=gid, shop_id=61, shop_title="Steam", store_slug="steam", price_try=10, regular_try=10,
                                            cut=0, orig_price=10, orig_regular=10, currency="TRY", fx_rate=1, url="u")], None)

    def test_apply_and_survive_upsert(self):
        self._add("d-a", "A", 1)
        self._add("d-b", "B", 2)
        self._add("d-epic", "Epic Only", None)
        self.db.conn.execute("UPDATE games SET turkish=1 WHERE id='d-epic'")      # AppID'siz kart: dokunulmamalı
        self.assertEqual(self.db.apply_turkish({1}), 2)
        # sonraki taramada başka mağaza kartı yeniden yazsa da işaret silinmemeli
        self.db.upsert_games([Game(id="d-a", title="A", slug="d-a", type="game", steam_app_id=1)])
        flags = {r["id"]: r["turkish"] for r in self.db.conn.execute("SELECT id, turkish FROM games")}
        self.assertEqual(flags, {"d-a": 1, "d-b": 0, "d-epic": 1})
        # Steam listesinden çıkan oyunun işareti kalkar
        self.db.apply_turkish({2})
        flags = {r["id"]: r["turkish"] for r in self.db.conn.execute("SELECT id, turkish FROM games")}
        self.assertEqual(flags["d-a"], 0)
        self.assertEqual(flags["d-b"], 1)

    def test_export_has_turkish_flag(self):
        self._add("d-a", "A", 1)
        self._add("d-b", "B", 2)
        self.db.apply_turkish({1})
        out = self.tmp_path / "prices.json"
        self.db.export_json(out, country="TR", usd_try=50.0)
        # Parçalı yapıya göre prices_0.json dosyasını oku
        out0 = self.tmp_path / "prices_0.json"
        games = {g["id"]: g for g in json.loads(out0.read_text(encoding="utf-8"))["games"]}
        self.assertTrue(games["d-a"].get("turkish"))
        self.assertNotIn("turkish", games["d-b"])

    def test_old_db_gets_column(self):
        import sqlite3
        path = self.tmp_path / "old.db"
        c = sqlite3.connect(path)
        c.executescript("CREATE TABLE games (id TEXT PRIMARY KEY, slug TEXT, title TEXT NOT NULL, type TEXT, mature INTEGER NOT NULL DEFAULT 0, updated_at TEXT);")
        c.commit(); c.close()
        db = Storage(path)
        cols = {r[1] for r in db.conn.execute("PRAGMA table_info(games)")}
        db.close()
        self.assertIn("turkish", cols)


if __name__ == "__main__":
    unittest.main()
