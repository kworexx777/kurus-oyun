"""Hız ve nezaket: robots.txt, kaldığı yerden devam, değişmeyen kaydı yazmama, bölünmüş arama dizini."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import main
from core import robots, webhttp
from core.models import Offer
from core.site_data import write_site_files
from providers.steam import SteamProvider, parse_original_prices
from tests.helpers import TempDirTestCase
from tests.test_speed import RotHttp


class Robots(unittest.TestCase):
    def test_longest_match_wins_and_wildcards(self):
        r = robots.parse("User-agent: *\nDisallow: /api/\nAllow: /api/public\nDisallow: /*?*q=\nDisallow: /x$\nCrawl-delay: 10")
        self.assertFalse(r.allowed("/api/1.0/deals"))
        self.assertTrue(r.allowed("/api/public/list"))
        self.assertFalse(r.allowed("/store?page=1&q=a"))
        self.assertTrue(r.allowed("/store?page=1"))
        self.assertFalse(r.allowed("/x"))
        self.assertTrue(r.allowed("/xy"))
        self.assertEqual(r.delay, 10)

    def test_our_own_group_beats_star_and_empty_disallow_allows(self):
        r = robots.parse("User-agent: *\nDisallow: /\n\nUser-agent: KurusOyun\nDisallow:\n")
        self.assertTrue(r.allowed("/her/sey"))
        self.assertFalse(robots.parse("User-agent: a\nUser-agent: *\nDisallow: /").allowed("/"))

    def test_missing_file_allows_but_server_error_does_not(self):
        self.assertTrue(robots.RobotsCache(lambda u, a: (404, "")).rules("https://a.b/x", "ua").reachable)
        self.assertFalse(robots.RobotsCache(lambda u, a: (503, "")).rules("https://a.b/x", "ua").allowed("/x"))

    def test_file_is_fetched_once_per_host(self):
        calls = []
        c = robots.RobotsCache(lambda u, a: (calls.append(u), (200, "User-agent: *\nDisallow: /a"))[1])
        for _ in range(3):
            c.rules("https://a.b/x", "ua")
        self.assertEqual(calls, ["https://a.b/robots.txt"])

    def test_disallowed_url_is_never_requested(self):
        cache = robots.RobotsCache(lambda u, a: (200, "User-agent: *\nDisallow: /yasak"))
        with mock.patch.object(robots, "SHARED", cache), mock.patch("urllib.request.urlopen") as op:
            with self.assertRaises(webhttp.RobotsDisallowed):
                webhttp.WebHttp(min_interval=0).get_text("https://ornek.test/yasak/1")
            op.assert_not_called()

    def test_crawl_delay_raises_interval(self):
        waits = []
        h = webhttp.WebHttp(min_interval=1.0, sleep=waits.append, clock=lambda: 100.0)
        h.crawl_delay = 10.0
        h._throttle(); h._throttle()
        self.assertAlmostEqual(waits[0], 10.0)


class Resume(unittest.TestCase):
    def test_finished_stores_are_remembered_until_the_scan_ends(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "durum.json"
            s = main.ScanState(p, 6)
            s.mark("gog"); s.mark("epic")
            self.assertEqual(main.ScanState(p, 6).load(), {"gog", "epic"})
            self.assertEqual(main.ScanState(p, 0).load(), set())
            p.write_text(json.dumps({"basladi": time.time() - 7 * 3600, "biten": ["gog"]}))
            self.assertEqual(main.ScanState(p, 6).load(), set())          # bayat durum kullanılmaz
            s.finish()
            self.assertFalse(p.exists())

    def test_steam_hot_part_resumes_where_it_was_cut(self):
        with tempfile.TemporaryDirectory() as d:
            cur = Path(d) / "imlec.json"
            cur.write_text(json.dumps({"next": 50, "hot_next": 10, "at": time.time()}))
            h = RotHttp()
            s = SteamProvider(h)
            s.page_size, s.min_reviews, s.collect_turkish = RotHttp.PS, 0, False
            s.hot_limit, s.tail_chunk, s.cursor_path = 20, 10, cur
            list(s.fetch(0))
            self.assertEqual(h.starts, [10, 50])


class FreeGames(unittest.TestCase):
    def test_original_price_of_100_percent_discount(self):
        row = ('<a data-ds-appid="5"><span class="title">X</span><div class="discount_block" data-price-final="0" data-discount="100">'
               '<div class="discount_original_price">$14.99</div></div></a>')
        self.assertEqual(parse_original_prices(row), {5: 14.99})
        self.assertEqual(parse_original_prices(row.replace("$14.99", "1.299,00 TL")), {5: 1299.0})


class UnchangedRows(TempDirTestCase):
    def test_same_offer_only_refreshes_time_and_history_stays(self):
        db = self.get_storage()
        o = Offer(game_id="g", shop_id=1, shop_title="S", store_slug="s", price_try=10.0, regular_try=20.0, cut=50, url="u", voucher=None,
                  orig_price=10.0, currency="TRY", fx_rate=1.0, drm="[]", platforms="[]", expiry=None, label="g")
        with mock.patch("core.storage.utcnow", return_value="2026-01-01T00:00:00+00:00"):
            db.replace_offers("g", [o], None)
        with mock.patch("core.storage.utcnow", return_value="2026-01-02T00:00:00+00:00"):
            db.replace_offers("g", [o], None)
        self.assertEqual(db.conn.execute("SELECT updated_at FROM offers").fetchone()[0], "2026-01-02T00:00:00+00:00")
        self.assertEqual(db.conn.execute("SELECT COUNT(*) FROM price_history").fetchone()[0], 1)


class SearchParts(unittest.TestCase):
    def test_index_is_split_by_popularity_and_old_parts_removed(self):
        games = [{"id": f"g{i}", "title": f"Oyun {i}", "image": "", "best_price_try": 5,
                  "offers": [{"shop": "A", "price_try": 5, "regular_try": 5, "cut": 0}]} for i in range(10)]
        with tempfile.TemporaryDirectory() as d, mock.patch("core.site_data.SEARCH_FIRST", 3), mock.patch("core.site_data.SEARCH_CHUNK", 4):
            (Path(d) / "arama_9.json").write_text("{}")
            write_site_files(Path(d), games, {"g7": 1, "g2": 2}, generated_at="x", usd_try=1)
            read = lambda n: [r[0] for r in json.loads((Path(d) / n).read_text(encoding="utf-8"))["games"]]   # noqa: E731
            self.assertEqual(read("arama.json"), ["g7", "g2", "g0"])
            self.assertEqual(len(read("arama_1.json")) + len(read("arama_2.json")), 7)
            self.assertFalse((Path(d) / "arama_9.json").exists())

class SteamKapakTest(unittest.TestCase):
    H = "7f07d1dd7a97e00694481ee7747940989dc5820c"

    def test_yeni_bicim_kapak_adresi_listeden_okunur(self):
        from providers.steam import parse_images
        row = '<a href="x" data-ds-appid="%d"><div class="search_capsule"><img src="https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/%d/%scapsule_231x87.jpg?t=1"></div></a>'
        got = parse_images(row % (4019220, 4019220, self.H + "/") + row % (10, 10, ""))
        self.assertEqual(got, {4019220: f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/4019220/{self.H}/capsule_231x87.jpg"})

    def test_kapak_kisaltmasi(self):
        from core.site_data import _image
        base = "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/"
        self.assertEqual(_image({"image": f"{base}5/{self.H}/header.jpg"}), f"5/{self.H}/header")
        self.assertEqual(_image({"image": f"{base}5/header.jpg"}), 5)
        self.assertEqual(_image({"image": "https://x.test/a.jpg"}), "https://x.test/a.jpg")


if __name__ == "__main__":
    unittest.main()
