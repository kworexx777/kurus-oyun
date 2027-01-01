"""Steam oyun ayrıntıları: ayrıştırma, öncelik, önbellek, dışa aktarma."""
import json
import tempfile
import unittest
from pathlib import Path

from core.details import DetailsFetcher, clean_text, parse_details
from core.models import Game, Offer
from core.storage import Storage
from core.webhttp import WebError

RAW = {
    "short_description": "Kısa <b>özet</b>.",
    "about_the_game": "<h2>Hikaye</h2><p>Bir&nbsp;kahraman.</p><p>Yeni <i>dünya</i>.</p><img src='x.gif'>",
    "developers": ["FromSoftware"], "publishers": ["Bandai Namco"],
    "genres": [{"id": "1", "description": "Aksiyon"}, {"id": "3", "description": "RYO"}],
    "categories": [{"id": 2, "description": "Tek oyunculu"}],
    "screenshots": [{"path_thumbnail": "t1", "path_full": "https://cdn/f1.jpg"}, {"path_full": "https://cdn/f2.jpg"}],
    "header_image": "https://cdn/h.jpg", "release_date": {"coming_soon": False, "date": "25 Şub, 2022"},
    "metacritic": {"score": 94}, "supported_languages": "İngilizce, <strong>Türkçe</strong>, Fransızca<br><strong>*</strong>sesli dil",
}


class Parse(unittest.TestCase):
    def test_clean_text_keeps_paragraphs_and_strips_markup(self):
        self.assertEqual(clean_text("<p>A&nbsp;b</p><p>C</p>"), "A b\nC")
        self.assertEqual(clean_text(None), "")
        self.assertLessEqual(len(clean_text("Cümle bir. " * 500, 100)), 101)

    def test_parse_details(self):
        d = parse_details(RAW)
        self.assertEqual(d["developers"], ["FromSoftware"])
        self.assertEqual(d["genres"], ["Aksiyon", "RYO"])
        self.assertEqual(d["categories"], ["Tek oyunculu"])
        self.assertEqual(d["screenshots"], ["https://cdn/f1.jpg", "https://cdn/f2.jpg"])
        self.assertIn("Bir kahraman.", d["about"])
        self.assertNotIn("<", d["about"])
        self.assertEqual(d["short"], "Kısa özet.")
        self.assertEqual(d["metacritic"], 94)
        self.assertTrue(d["turkish"])
        self.assertEqual(d["released"], "25 Şub, 2022")

    def test_empty_fields_dropped(self):
        d = parse_details({"short_description": "x"})
        self.assertNotIn("screenshots", d)
        self.assertNotIn("developers", d)


class Http:
    def __init__(self, fn):
        self.fn, self.calls, self.min_interval = fn, [], 1.0

    def get_json(self, url, params=None, headers=None):
        self.calls.append(str(params["appids"]))
        return self.fn(str(params["appids"]))


from tests.helpers import TempDirTestCase

class Fetch(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.db = self.get_storage()

    def _add(self, gid, app, rank):
        self.db.upsert_games([Game(id=gid, title=gid, slug=gid, type="game", steam_app_id=app, rank=rank)])
        self.db.replace_offers(gid, [Offer(game_id=gid, shop_id=61, shop_title="Steam", store_slug="steam", price_try=10, regular_try=10, cut=0,
                                            orig_price=10, orig_regular=10, currency="TRY", fx_rate=1, url="u")], None)

    def test_popular_first_and_limit(self):
        self._add("d-c", 3, 300); self._add("d-a", 1, 1); self._add("d-b", 2, 20); self._add("d-x", None, None)
        self.assertEqual(self.db.details_candidates(2), [1, 2])
        self.assertEqual(self.db.details_candidates(10), [1, 2, 3])        # AppID'siz oyun yok

    def test_rank_survives_rewrite_without_rank(self):
        self._add("d-a", 1, 5)
        self.db.upsert_games([Game(id="d-a", title="d-a", slug="d-a", type="game", steam_app_id=1)])
        self.assertEqual(self.db.conn.execute("SELECT steam_rank FROM games WHERE id='d-a'").fetchone()[0], 5)

    def test_run_saves_skips_fresh_and_remembers_missing(self):
        self._add("d-a", 1, 1); self._add("d-b", 2, 2)
        http = Http(lambda a: {a: {"success": True, "data": RAW}} if a == "1" else {a: {"success": False}})
        f = DetailsFetcher(self.db, http)
        self.assertEqual(f.run(10), 2)
        self.assertEqual((f.fetched, f.missing), (1, 1))
        self.assertEqual(self.db.details_candidates(10), [])               # ikisi de taze (bulunamayan da hatırlandı)
        self.assertEqual(self.db.details_candidates(10, refresh_days=-1), [1, 2])   # süresi dolunca yeniden

    def test_429_stops_round_but_keeps_progress(self):
        self._add("d-a", 1, 1); self._add("d-b", 2, 2); self._add("d-c", 3, 3)

        def fn(a):
            if a == "2":
                raise WebError("HTTP 429", 429)
            return {a: {"success": True, "data": RAW}}
        f = DetailsFetcher(self.db, Http(fn))
        f.run(10)
        self.assertEqual(f.fetched, 1)
        self.assertEqual(self.db.details_candidates(10), [2, 3])           # kalanlar sonraki turda

    def test_export_puts_details_in_shard_and_genres_in_prices(self):
        self._add("d-a", 1, 1); self._add("d-b", 2, 2)
        DetailsFetcher(self.db, Http(lambda a: {a: {"success": True, "data": RAW}} if a == "1" else {a: {"success": False}})).run(10)
        out = self.tmp_path / "prices.json"
        self.db.export_json(out, country="TR", usd_try=50.0)
        out0 = self.tmp_path / "prices_0.json"
        games = {g["id"]: g for g in json.loads(out0.read_text(encoding="utf-8"))["games"]}
        self.assertEqual(games["d-a"]["genres"], ["Aksiyon", "RYO"])
        self.assertNotIn("details", games["d-a"])                          # prices.json şişmesin
        self.assertTrue(games["d-a"].get("turkish"))                        # dil bilgisi ayrıntıdan da gelir
        self.assertNotIn("genres", games["d-b"])
        from core.storage import shard_of
        shard = json.loads((self.tmp_path / "games" / f"{shard_of('d-a')}.json").read_text(encoding="utf-8"))
        self.assertEqual(shard["d-a"]["details"]["developers"], ["FromSoftware"])
        self.assertEqual(len(shard["d-a"]["details"]["screenshots"]), 2)


if __name__ == "__main__":
    unittest.main()
