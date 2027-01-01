"""429'da pes etmeme (Eneba) ve Steam'de minimum yorum filtresi."""
import unittest

from core.webhttp import WebError
from providers.eneba import EnebaProvider
from providers.steam import SteamProvider, parse_review_counts


def _page(n):
    return "".join(f'<a href="https://www.eneba.com/game-{i}-key">{i}</a>' for i in range(n))


class Eneba429(unittest.TestCase):
    def _prov(self):
        p = EnebaProvider()
        self.sleeps = []
        p.http._sleep = self.sleeps.append
        return p

    def test_cooldown_then_page_is_retried_and_walk_continues(self):
        p = self._prov()
        calls = {"n": 0}

        def get(url):
            calls["n"] += 1
            if calls["n"] <= 2:                       # ilk sayfa iki kez 429
                raise WebError("HTTP 429", 429)
            return "<html></html>"
        p._get = get
        p.cooldown_waits = (5.0, 7.0, 9.0)
        p._cards_orig = p._cards
        self.assertEqual(p._get_patient("https://x.test/1"), "<html></html>")
        self.assertEqual(self.sleeps, [5.0, 7.0])      # soğuma süreleri sırayla beklendi
        self.assertGreater(p.http.min_interval, p.min_interval)      # 429 sonrası istek aralığı açıldı
        self.assertLessEqual(p.http.min_interval, p.min_interval * p.max_slowdown)

    def test_single_bad_page_is_skipped_not_fatal(self):
        p = self._prov()
        seq = {1: "ok", 2: "bad", 3: "ok", 4: "empty"}

        def cards(url):
            page = int(url.rsplit("=", 1)[1])
            kind = seq[page]
            if kind == "bad":
                raise WebError("HTTP 429", 429)
            if kind == "empty":
                return []
            return [{"title": f"Game {page}", "price": 10.0, "regular": 10.0, "currency": "TRY", "url": f"u{page}"}]
        p._cards = cards
        got = list(p._walk_template("https://x.test/?page={page}", set()))
        self.assertEqual([o.title for o in got], ["Game 1", "Game 3"])     # 2. sayfa atlandı, 3. sayfayla devam edildi
        self.assertTrue(p.incomplete)                                      # eski fiyatlar yine de silinmez

    def test_gives_up_after_consecutive_failures(self):
        p = self._prov()
        p._cards = lambda url: (_ for _ in ()).throw(WebError("HTTP 429", 429))
        self.assertEqual(list(p._walk_template("https://x.test/?page={page}", set())), [])
        self.assertTrue(p.incomplete)

    def test_403_is_not_retried(self):
        p = self._prov()
        p._get = lambda url: (_ for _ in ()).throw(WebError("HTTP 403", 403))
        with self.assertRaises(WebError):
            p._get_patient("https://x.test/1")
        self.assertEqual(self.sleeps, [])

    def test_extra_listings_include_pc_game_keys(self):
        p = self._prov()
        p._get = lambda url: "<html></html>"
        tpls = p._category_templates("https://www.eneba.com/store/all?page={page}")
        self.assertEqual(p.list_urls, ("https://www.eneba.com/store/pc-game-keys?page={page}",))      # ana liste
        self.assertIn("https://www.eneba.com/store/steam-games?page={page}", tpls)
        self.assertGreater(p.max_sort_variants, 0)


class EnebaSpeed(unittest.TestCase):
    def _prov(self):
        p = EnebaProvider()
        p.http._sleep = lambda s: None
        return p

    def test_only_game_categories_are_walked(self):
        p = self._prov()
        p._get = lambda url: "".join(f'<a href="https://www.eneba.com/store/{n}">x</a>' for n in ("dlcs", "esim", "e-gift-cards"))
        joined = " ".join(p._category_templates("https://www.eneba.com/store/all?page={page}"))
        for bad in ("dlcs", "esim", "gift", "software", "points", "refund"):
            self.assertNotIn(bad, joined)
        self.assertIn("pc-game-keys", p.list_urls[0])
        self.assertIn("steam-games", joined)

    def test_dlc_titles_rejected(self):
        p = self._prov()
        self.assertFalse(p.accept("Cyberpunk 2077: Phantom Liberty DLC Steam Key GLOBAL"))
        self.assertFalse(p.accept("Elden Ring Original Soundtrack"))
        self.assertTrue(p.accept("Elden Ring Steam Key GLOBAL"))

    def test_barren_pages_stop_the_list(self):
        p = self._prov()
        calls = []

        def cards(url):
            calls.append(url)
            n = int(url.rsplit("=", 1)[1])
            return [{"title": f"Steam Gift Card {n}", "price": 5.0, "regular": 5.0, "currency": "TRY", "url": f"u{n}"}]
        p._cards = cards
        self.assertEqual(list(p._walk_template("https://x.test/?page={page}", set())), [])
        self.assertEqual(len(calls), p.max_barren_pages)           # 360 sayfa değil, 6 sayfa

    def test_time_budget_stops_walk_and_keeps_old_prices(self):
        p = self._prov()
        p.time_budget = 1.0
        p._deadline = 1.0                                          # çoktan geçmiş
        p._cards = lambda url: [{"title": "G", "price": 1.0, "regular": 1.0, "currency": "TRY", "url": url}]
        self.assertEqual(list(p._walk_template("https://x.test/?page={page}", set())), [])
        self.assertTrue(p.incomplete)

    def test_sort_variants_cover_pc_game_keys(self):
        p = self._prov()
        t = p._sort_templates("https://www.eneba.com/store/all?page={page}")
        self.assertTrue(any("pc-game-keys" in x for x in t))
        self.assertTrue(any("store/all" in x for x in t))


def _row(appid, title, reviews=None, price=1000):
    tip = (f'data-tooltip-html="Very Positive&lt;br&gt;95% of the {reviews:,} user reviews for this game are positive."'
           if reviews is not None else "")
    return (f'<a href="x" data-ds-appid="{appid}" class="search_result_row"><span class="title">{title}</span>'
            f'<span class="search_review_summary positive" {tip}></span>'
            f'<div data-price-final="{price}" data-discount="0"></div></a>')


class StubHttp:
    def __init__(self, pages):
        self.pages, self.calls = pages, []
        self._sleep = lambda s: None

    def get_json(self, url, params=None, headers=None):
        if "search/results" in url:
            self.calls.append(params["start"])
            i = params["start"] // 100
            return {"results_html": self.pages[i] if i < len(self.pages) else "", "total_count": 100000}
        out = {}                                     # appdetails: her oyun 10 TL
        for a in params["appids"].split(","):
            out[a] = {"success": True, "data": {"price_overview": {"currency": "TRY", "initial": 1000, "final": 1000}}}
        return out


class SteamMinReviews(unittest.TestCase):
    def test_parse_counts(self):
        html = _row(1, "A", 12345) + _row(2, "B") + _row(3, "C", 9)
        self.assertEqual(parse_review_counts(html), {1: 12345, 3: 9})

    def _run(self, pages, **attrs):
        http = StubHttp(pages)
        p = SteamProvider(http)
        p.adult_cache_path = None
        p._adult_ids = lambda: set()
        p.collect_turkish = False
        for k, v in attrs.items():
            setattr(p, k, v)
        return [o.title for o in p.fetch(0)], http

    def test_skips_games_under_10_reviews(self):
        pages = [_row(1, "Big", 5000) + _row(2, "Edge", 10) + _row(3, "Tiny", 9) + _row(4, "NoReviews")]
        titles, _ = self._run(pages)
        self.assertEqual(titles, ["Big", "Edge"])

    def test_stops_after_low_review_pages(self):
        good = _row(1, "Big", 5000)
        low = lambda k: "".join(_row(1000 + k * 10 + i, f"Low{k}{i}", 3) for i in range(5))
        titles, http = self._run([good, low(1), low(2), low(3), low(4), low(5), low(6)])
        self.assertEqual(titles, ["Big"])
        self.assertLess(len(http.calls), 7)          # tüm sayfalar gezilmedi, 3 boş sayfadan sonra durdu

    def test_filter_disabled_when_reviews_unreadable(self):
        pages = [_row(1, "A") + _row(2, "B")]        # hiç yorum özeti yok -> biçim değişmiş sayılır, filtre uygulanmaz
        titles, _ = self._run(pages)
        self.assertEqual(titles, ["A", "B"])

    def test_min_reviews_zero_means_off(self):
        pages = [_row(1, "Big", 5000) + _row(2, "Tiny", 3)]
        titles, _ = self._run(pages, min_reviews=0)
        self.assertEqual(titles, ["Big", "Tiny"])


if __name__ == "__main__":
    unittest.main()
