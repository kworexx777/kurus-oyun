"""Doğrudan çekme testleri. Mağaza yanıtları, mağazaların bilinen biçimine göre ELLE yazılmış örneklerdir
(canlı site yanıtı değildir): ayrıştırma mantığını doğrular, canlı biçimi doğrulamaz."""
import tempfile
import unittest
from pathlib import Path

from core.config import Settings
from core.currency import CurrencyConverter
from core.direct import DirectEngine
from core.filters import GameFilter
from core.storage import Storage
from core.titles import game_id_for, normalize_title
import providers.cheapshark as _cs
from providers.cheapshark import CheapSharkProvider

assert {"humblestore", "gamesplanet", "indiegala", "fanatical", "greenmangaming"} <= _cs.TR_STORES   # varsayılan: doğrudan okunamayanlar
_cs.TR_STORES = {"gamersgate", "greenmangaming", "fanatical", "humblestore", "gamesplanet", "dreamgame"}   # testlerde geniş küme
from providers.epic import EpicProvider
from providers.gog import GogProvider
from providers.steam import SteamProvider


class StubHttp:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def _find(self, url, params):
        self.calls.append((url, params))
        for key, val in self.routes.items():
            if key in url:
                return val(params) if callable(val) else val
        raise AssertionError(f"beklenmeyen istek {url}")

    def get_json(self, url, params=None, headers=None):
        return self._find(url, params)

    def post_json(self, url, body, params=None, headers=None):
        return self._find(url, body["variables"])


STEAM_HTML = ('<a href="https://store.steampowered.com/app/1245620/ELDEN_RING/" data-ds-appid="1245620" class="search_result_row">'
              '<span class="title">ELDEN RING</span></a>'
              '<a href="x" data-ds-appid="1145360" class="search_result_row"><span class="title">Hades &amp; Co</span></a>'
              '<a href="x" data-ds-appid="999" class="search_result_row"><span class="title">Ucretsiz Oyun</span></a>')


def steam_details(params):
    out = {}
    for a in params["appids"].split(","):
        if a == "1245620":
            out[a] = {"success": True, "data": {"price_overview": {"currency": "TRY", "initial": 129900, "final": 99900}}}
        elif a == "1145360":
            out[a] = {"success": True, "data": {"price_overview": {"currency": "TRY", "initial": 40000, "final": 40000}}}
        else:
            out[a] = {"success": True, "data": []}
    return out


class Titles(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize_title("The Witcher® 3: Wild Hunt"), "witcher 3 wild hunt")
        self.assertEqual(game_id_for("ELDEN RING™"), game_id_for("Elden Ring (PC)"))
        self.assertEqual(game_id_for("Elden Ring"), game_id_for("Elden Ring Standard Edition"))
        # İçeriği farklı sürümün fiyatı temel oyunla karşılaştırılmaz (2026-12-29: BioShock Infinite 108 TL, "Complete Edition" kartında en ucuz görünüyordu)
        self.assertNotEqual(game_id_for("Elden Ring"), game_id_for("Elden Ring Deluxe Edition"))
        self.assertNotEqual(game_id_for("BioShock Infinite"), game_id_for("BioShock Infinite Complete Edition"))
        self.assertEqual(game_id_for("Shadow of Mordor GOTY"), game_id_for("Shadow of Mordor™ Game of the Year Edition"))
        self.assertNotEqual(game_id_for("Grand Theft Auto V Enhanced (PC) Rockstar Games Launcher Key GLOBAL"),
                         game_id_for("Grand Theft Auto V: Premium Online Edition Rockstar Games Launcher Key GLOBAL"))
        self.assertNotEqual(game_id_for("Grand Theft Auto V"), game_id_for("Grand Theft Auto IV"))
        self.assertNotEqual(game_id_for("Grand Theft Timeline"), game_id_for("Grand Theft Auto V"))


class Providers(unittest.TestCase):
    def test_steam(self):
        http = StubHttp({"search/results": lambda p: {"results_html": STEAM_HTML if p["start"] == 0 else "", "total_count": 3},
                         "appdetails": steam_details})
        offers = list(SteamProvider(http).fetch(0))
        self.assertEqual([o.title for o in offers], ["ELDEN RING", "Hades & Co"])   # ücretsiz atlandı
        self.assertEqual((offers[0].price, offers[0].regular, offers[0].currency), (999.0, 1299.0, "TRY"))
        self.assertEqual(http.calls[0][1]["cc"], "tr")

    def test_gog_money_and_text_fallback(self):
        data = {"pages": 1, "products": [
            {"title": "Witcher 3", "slug": "w3", "storeLink": "https://gog/w3",
             "price": {"finalMoney": {"amount": "99.50", "currency": "TRY"}, "baseMoney": {"amount": "199.00", "currency": "TRY"}}},
            {"title": "Eski Oyun", "slug": "eo", "price": {"final": "₺1.234,56", "base": "₺2.000,00"}},
            {"title": "Fiyatsiz", "slug": "f", "price": {}}]}
        offers = list(GogProvider(StubHttp({"catalog.gog.com": data})).fetch(0))
        self.assertEqual([(o.title, o.price, o.regular) for o in offers],
                         [("Witcher 3", 99.5, 199.0), ("Eski Oyun", 1234.56, 2000.0)])

    def test_epic(self):
        def el(title, orig, disc, kind="BASE_GAME", slug="s"):
            return {"title": title, "offerType": kind, "productSlug": slug,
                    "price": {"totalPrice": {"originalPrice": orig, "discountPrice": disc, "currencyCode": "TRY",
                                             "currencyInfo": {"decimals": 2}}},
                    "catalogNs": {"mappings": [{"pageSlug": slug + "-home"}]}}
        data = {"data": {"Catalog": {"searchStore": {"paging": {"total": 4}, "elements": [
            el("Alan Wake 2", 129900, 89900, slug="aw2"), el("Eklenti", 100, 100, kind="ADD_ON"),
            el("Bedava", 0, 0)]}}}}
        offers = list(EpicProvider(StubHttp({"graphql": lambda v: data if v["start"] == 0 else {}})).fetch(0))
        self.assertEqual(len(offers), 1)
        self.assertEqual((offers[0].price, offers[0].regular), (899.0, 1299.0))
        self.assertTrue(offers[0].url.endswith("/aw2-home"))

    def test_cheapshark_only_turkey_stores(self):
        stores = [{"storeID": "1", "storeName": "Steam"}, {"storeID": "2", "storeName": "GamersGate"},
                  {"storeID": "3", "storeName": "Bilinmeyen Magaza"}]
        deal = {"title": "Elden Ring", "salePrice": "40.00", "normalPrice": "60.00", "dealID": "abc", "steamAppID": "1245620"}
        http = StubHttp({"/stores": stores, "/deals": lambda p: [deal] if p["pageNumber"] == 0 else []})
        offers = list(CheapSharkProvider(http).fetch(0))
        self.assertEqual([(o.shop_title, o.currency, o.steam_app_id) for o in offers], [("GamersGate", "USD", 1245620)])
        self.assertEqual(http.calls[1][1]["storeID"], "2")


class Resilience(unittest.TestCase):
    def test_cheapshark_page_cap_and_store_error_do_not_kill_other_stores(self):
        from core.webhttp import WebError
        stores = [{"storeID": "2", "storeName": "GamersGate"}, {"storeID": "3", "storeName": "GreenManGaming"},
                  {"storeID": "4", "storeName": "Fanatical"}]

        def deals(p):
            if p["storeID"] == "4":
                raise WebError("HTTP 500", 500)
            if p["pageNumber"] > 1:
                raise WebError("HTTP 400", 400)                 # sayfa sınırı
            return [{"title": f"G{p['storeID']}-{p['pageNumber']}-{i}", "salePrice": "1", "normalPrice": "2",
                     "dealID": f"{p['storeID']}-{p['sortBy']}-{p['desc']}-{p['pageNumber']}-{i}"}
                    for i in range(CheapSharkProvider.page_size)]
        prov = CheapSharkProvider(StubHttp({"/stores": stores, "/deals": deals}))
        offers = list(prov.fetch(0))
        self.assertEqual({o.shop_title for o in offers}, {"GamersGate", "GreenManGaming"})  # 3. hata verdi, diğerleri tamam
        self.assertGreater(len([o for o in offers if o.shop_title == "GamersGate"]), 120)    # birden fazla sıralama

    def test_gog_falls_back_to_next_variant(self):
        good = {"pages": 1, "products": [{"title": "X", "price": {"finalMoney": {"amount": "5", "currency": "USD"}}}]}
        http = StubHttp({"catalog.gog.com": lambda p: good if "currencyCode" not in p else {"products": [{"title": "Y", "price": {}}]}})
        offers = list(GogProvider(http).fetch(0))
        self.assertEqual([(o.title, o.currency) for o in offers], [("X", "USD")])


from tests.helpers import TempDirTestCase


class Engine(TempDirTestCase):
    def setUp(self):
        super().setUp()
        d = self.tmp_path
        self.s = Settings(db_path=str(d / "t.db"), json_export_path=str(d / "p.json"), fx_cache_path=str(d / "fx.json"), details_enabled=False,
                          max_games=0)
        self.fx = CurrencyConverter(d / "fx.json", sources=[("test", lambda: {"USD": 40.0, "TRY": 1.0})])
        self.db = self.get_storage()

    def test_merge_across_stores_and_failure_keeps_old(self):
        steam = SteamProvider(StubHttp({"search/results": lambda p: {"results_html": STEAM_HTML if p["start"] == 0 else "", "total_count": 3},
                                        "appdetails": steam_details}))
        stores = [{"storeID": "2", "storeName": "GamersGate"}]
        deal = {"title": "Elden Ring Standard Edition", "salePrice": "20.00", "normalPrice": "60.00", "dealID": "x", "steamAppID": "1245620"}
        cs = CheapSharkProvider(StubHttp({"/stores": stores, "/deals": lambda p: [deal] if p["pageNumber"] == 0 else []}))
        eng = DirectEngine(self.s, self.fx, self.db, [steam, cs], GameFilter(["game"]))
        rep = eng.run()
        self.assertEqual(rep.games, 2)                                       # Elden Ring tek oyun, iki mağaza
        rows = self.db.conn.execute("SELECT shop_id, price_try, currency FROM offers WHERE game_id=?",
                                    (game_id_for("ELDEN RING"),)).fetchall()
        self.assertEqual({(r["shop_id"], r["price_try"]) for r in rows}, {(61, 999.0), (1002, 800.0)})  # 20 USD * 40

        # ikinci çalışma: CheapShark çöker -> eski GamersGate fiyatı silinmemeli
        steam2 = SteamProvider(StubHttp({"search/results": lambda p: {"results_html": STEAM_HTML if p["start"] == 0 else "", "total_count": 3},
                                         "appdetails": steam_details}))
        def boom(_p):
            raise RuntimeError("engellendi")
        cs2 = CheapSharkProvider(StubHttp({"/stores": boom}))
        rep2 = DirectEngine(self.s, self.fx, self.db, [steam2, cs2], GameFilter(["game"])).run()
        self.assertIn("engellendi", rep2.providers["cheapshark"]["hata"])
        n = self.db.conn.execute("SELECT COUNT(*) FROM offers WHERE shop_id=1002").fetchone()[0]
        self.assertEqual(n, 1)



class RateLimit(unittest.TestCase):
    def test_webhttp_waits_on_429_then_succeeds(self):
        import json, threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from core.webhttp import WebHttp

        class H(BaseHTTPRequestHandler):
            hits = 0

            def do_GET(self):
                H.hits += 1
                code = 429 if H.hits < 3 else 200
                self.send_response(code)
                if code == 200:
                    body = json.dumps({"ok": 1}).encode()
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.end_headers()

            def log_message(self, *a): pass
        srv = HTTPServer(("127.0.0.1", 0), H)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        waits = []
        http = WebHttp(min_interval=0, max_retries=4, rate_limit_wait=30, sleep=waits.append)
        self.assertEqual(http.get_json(f"http://127.0.0.1:{srv.server_port}/x"), {"ok": 1})
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=2)
        self.assertEqual([w for w in waits if w >= 30], [30.0, 60.0])   # 30 sn, 60 sn bekledi

    def test_cheapshark_stops_gracefully_on_429_keeping_results(self):
        from core.webhttp import WebError
        stores = [{"storeID": "3", "storeName": "GreenManGaming"}, {"storeID": "2", "storeName": "GamersGate"}]

        def deals(p):
            if p["storeID"] == "2":
                raise WebError("HTTP 429", 429)
            return [{"title": "A", "salePrice": "1", "normalPrice": "2", "dealID": "a"}]
        cs = CheapSharkProvider(StubHttp({"/stores": stores, "/deals": deals}))
        waits = []
        cs._sleep = waits.append
        offers = list(cs.fetch(0))
        self.assertEqual([o.shop_title for o in offers], ["GreenManGaming"])
        self.assertEqual(waits, [cs.cooldown])               # soğuma bekledi, vazgeçmedi


class Bands(unittest.TestCase):
    def test_cheapshark_covers_price_bands_beyond_single_query_cap(self):
        stores = [{"storeID": "2", "storeName": "GamersGate"}]
        seen_bands = set()

        def deals(p):
            seen_bands.add((p["lowerPrice"], p["upperPrice"]))
            if p["pageNumber"] > 50:
                from core.webhttp import WebError
                raise WebError("HTTP 400", 400)
            return [{"title": f"G{p['lowerPrice']}-{p['sortBy']}-{p['desc']}-{p['pageNumber']}-{i}", "salePrice": "1",
                     "normalPrice": "1", "dealID": f"{p['lowerPrice']}-{p['sortBy']}-{p['desc']}-{p['pageNumber']}-{i}"}
                    for i in range(60)] if p["pageNumber"] <= 5 else []
        offers = list(CheapSharkProvider(StubHttp({"/stores": stores, "/deals": deals})).fetch(0))
        self.assertGreaterEqual(len(seen_bands), 15)             # tüm fiyat aralıkları tarandı
        self.assertGreater(len(offers), 3060)                    # tek sorgu sınırı aşıldı
        self.assertEqual(len({o.url for o in offers}), len(offers))

    def test_provider_limits_from_settings(self):
        s = Settings()
        self.assertEqual(s.provider_limits["steam"], 120000)
        self.assertEqual(s.provider_limits["cheapshark"], 40000)


class Resume(unittest.TestCase):
    def test_cheapshark_priority_and_skips_fresh_stores(self):
        import json as _j, time as _t
        stores = [{"storeID": "35", "storeName": "DreamGame"}, {"storeID": "2", "storeName": "GamersGate"},
                  {"storeID": "11", "storeName": "Humble Store"}]
        deal = lambda p: [{"title": f"T{p['storeID']}", "salePrice": "1", "normalPrice": "2", "dealID": f"d{p['storeID']}"}]
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / "s.json"
            state.write_text(_j.dumps({"2": {"done_at": _t.time(), "count": 5}}))     # GamersGate az önce bitti
            prov = CheapSharkProvider(StubHttp({"/stores": stores, "/deals": deal}))
            prov.state_path = state
            offers = list(prov.fetch(0))
            self.assertEqual([o.shop_title for o in offers], ["Humble Store", "DreamGame"])   # öncelik sırası, taze olan atlandı
            self.assertIn("11", _j.loads(state.read_text()))                                  # tamamlanan kaydedildi
            prov.force = True
            self.assertEqual(len(list(prov.fetch(0))), 3)


class Adult(TempDirTestCase):
    def test_text_heuristic(self):
        from core.adult import is_adult_text
        for t in ("Hentai Girls", "Some NSFW Game", "Sex with Cats", "Erotic Quest 18+"):
            self.assertTrue(is_adult_text(t), t)
        for t in ("The Sexy Brutale", "Middlesex Manor", "Elden Ring", "Essex County"):
            self.assertFalse(is_adult_text(t), t)
        self.assertTrue(is_adult_text("Cool Game", "https://x.com/adult-only/cool-game"))

    def test_blocked_games_never_enter_from_any_store(self):
        """Engel listesindeki oyun ne Steam'den ne de aynı adla başka mağazadan veritabanına girer."""
        import json
        from core.adult import FILE_NAME, AdultList

        def search(p):
            return {"results_html": STEAM_HTML if p["start"] == 0 else "", "total_count": 3}
        d = self.tmp_path
        s = Settings(db_path=str(d / "t.db"), json_export_path=str(d / "p.json"), fx_cache_path=str(d / "fx.json"), details_enabled=False, max_games=0, hide_adult=False)
        fx = CurrencyConverter(d / "fx.json", sources=[("test", lambda: {"USD": 40.0, "TRY": 1.0})])
        db = self.get_storage(s.path("db_path"))
        block = AdultList(d / FILE_NAME)
        block.add({1145360: "Hades & Co"}, {})
        block.save()
        steam = SteamProvider(StubHttp({"search/results": search, "appdetails": steam_details}))
        steam.blocked_ids = frozenset(block.sure)
        self.assertNotIn(1145360, [o.steam_app_id for o in steam.fetch(0)])
        steam.blocked_ids = frozenset()                                    # mağaza süzmese bile motor almaz
        DirectEngine(s, fx, db, [steam], GameFilter(["game"])).run()
        titles = {g["title"] for g in json.loads((d / "prices_0.json").read_text(encoding="utf-8"))["games"]}
        self.assertNotIn("Hades & Co", titles)
        self.assertIn("ELDEN RING", titles)


class Incremental(unittest.TestCase):
    def _env(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        s = Settings(db_path=str(d / "t.db"), json_export_path=str(d / "p.json"), fx_cache_path=str(d / "fx.json"), details_enabled=False, max_games=0)
        fx = CurrencyConverter(d / "fx.json", sources=[("test", lambda: {"USD": 40.0, "TRY": 1.0})])
        db = Storage(s.path("db_path"))
        self.addCleanup(db.close)
        return s, fx, db

    def test_crash_keeps_partial_data_and_old_prices(self):
        from providers.base import BaseProvider, RawOffer

        class Flaky(BaseProvider):
            slug, name, shop_id = "flaky", "Flaky", 777

            def fetch(self, limit):
                yield RawOffer("Alpha Game", "flaky", 777, "Flaky", 10, 10, "USD", "u1")
                yield RawOffer("Beta Game", "flaky", 777, "Flaky", 20, 20, "USD", "u2")
                raise RuntimeError("koptu")
        s, fx, db = self._env()
        db.upsert_games([])
        rep = DirectEngine(s, fx, db, [Flaky()], GameFilter(["game"])).run()
        self.assertEqual(rep.games, 2)                         # çökmeden önce alınanlar kaydedildi
        self.assertIn("koptu", rep.providers["flaky"]["hata"])
        self.assertEqual(db.conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0], 2)

    def test_stale_prices_deleted_only_for_complete_provider(self):
        from providers.base import BaseProvider, RawOffer

        class Shop(BaseProvider):
            slug, name, shop_id = "shop", "Shop", 778
            items = ["Alpha Game", "Beta Game"]

            def fetch(self, limit):
                for t in self.items:
                    yield RawOffer(t, "shop", 778, "Shop", 10, 10, "USD", "u-" + t)
        s, fx, db = self._env()
        DirectEngine(s, fx, db, [Shop()], GameFilter(["game"])).run()
        Shop.items = ["Alpha Game"]
        import time
        time.sleep(1.2)                                        # updated_at saniye çözünürlüklü
        DirectEngine(s, fx, db, [Shop()], GameFilter(["game"])).run()
        self.assertEqual(db.conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()


class SteamFast(unittest.TestCase):
    @staticmethod
    def _row(i, cents, disc=0):
        return (f'<a href="x" data-ds-appid="{i}" class="r"><span class="title">Game {i}</span>'
                f'<div class="discount_block" data-price-final="{cents}" data-discount="{disc}"></div></a>')

    class Http:
        def __init__(self, pages, details_ok=True):
            self.pages, self.details_ok, self.detail_calls, self.fail_once = pages, details_ok, 0, {1}
            self._sleep = lambda s: None

        def get_json(self, url, params=None, headers=None):
            from core.webhttp import WebError
            if "appdetails" in url:
                self.detail_calls += 1
                out = {}
                for a in params["appids"].split(","):
                    c = 1000 + int(a) * (1 if self.details_ok else 2)
                    out[a] = {"success": True, "data": {"price_overview": {"final": c, "initial": c, "currency": "USD"}}}
                return out
            page = params["start"] // 100
            if page in self.fail_once:
                self.fail_once.discard(page)
                raise WebError("bağlantı koptu")
            if params.get("tags"):
                return {"results_html": "", "total_count": 0}
            return {"results_html": self.pages.get(page, ""), "total_count": 300}

    def _pages(self):
        return {0: "".join(self._row(i, 1000 + i, 50 if i % 2 else 0) for i in range(1, 31)),
                1: "".join(self._row(i, 1000 + i) for i in range(31, 61)),
                2: "".join(self._row(i, 1000 + i) for i in range(61, 91))}

    def test_fast_mode_skips_appdetails_and_survives_a_bad_page(self):
        http = self.Http(self._pages())
        steam = SteamProvider(http)
        steam.SORTS = ("Reviews_DESC",)
        offers = list(steam.fetch(0))
        self.assertEqual(len(offers), 90)                      # sayfa 1 bir kez koptu, yeniden denenip alındı
        self.assertEqual(http.detail_calls, 1)                 # sadece kalibrasyon çağrısı
        self.assertEqual(offers[0].currency, "USD")
        o = next(x for x in offers if x.steam_app_id == 1)     # %50 indirimli: normal = 2 x güncel
        self.assertAlmostEqual(o.regular, o.price * 2)

    def test_mismatch_falls_back_to_appdetails(self):
        http = self.Http(self._pages(), details_ok=False)
        steam = SteamProvider(http)
        steam.SORTS = ("Reviews_DESC",)
        offers = list(steam.fetch(0))
        self.assertEqual(len(offers), 90)
        self.assertGreater(http.detail_calls, 1)               # hızlı mod açılmadı
        self.assertEqual(next(x for x in offers if x.steam_app_id == 1).price, (1000 + 2) / 100.0)


class Tools(unittest.TestCase):
    def test_serve_rejects_encoded_traversal_and_marks_public_host(self):
        """%2e%2e ile proje kodu, veritabanı ya da klasör listesi alınamaz; dış adresten gelen istek noindex olur."""
        import http.client
        import threading
        from core.tools import _Handler, _Server
        srv = _Server(("127.0.0.1", 0), _Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def ask(path, method="GET", host="localhost"):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
            c.putrequest(method, path, skip_host=True)
            c.putheader("Host", host)
            c.endheaders()
            r = c.getresponse()
            r.read()
            c.close()
            return r
        try:
            for bad in ("/web/%2e%2e/main.py", "/web/%2E%2E/core/tools.py", "/web/..%2fmain.py", "/web/..%5cmain.py", "/web%2f..%2fmain.py",
                        "/data/%2e%2e/main.py", "/web/%2e%2e/%2e%2e/", "/web/%2e%2e/data/oyunfiyat.db", "/web/", "/main.py", "/web/%00", "/C:/Windows/win.ini"):
                for method in ("GET", "HEAD"):
                    self.assertEqual(ask(bad, method).status, 404, f"{method} {bad}")
            self.assertEqual(ask("/web/index.html", "HEAD").status, 200)
            self.assertIsNone(ask("/web/index.html").getheader("X-Robots-Tag"))
            r = ask("/web/index.html", host="ornek.trycloudflare.com")
            self.assertEqual((r.status, r.getheader("X-Robots-Tag")), (200, "noindex, nofollow"))
            self.assertEqual(ask("/api/resolve?deal=" + "a" * 20, host="ornek.trycloudflare.com").status, 404)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_serve_only_exposes_web_and_data(self):
        import threading
        import urllib.error
        import urllib.request
        from core.tools import _Handler, _Server
        srv = _Server(("127.0.0.1", 0), _Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            def code(path):
                try:
                    return urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5).status
                except urllib.error.HTTPError as e:
                    return e.code
            self.assertEqual(code("/web/index.html"), 200)
            for bad in ("/config.json", "/main.py", "/data/oyunlar.db", "/logs/oyunfiyat.log", "/web/../config.json", "/core/tools.py"):
                self.assertEqual(code(bad), 404, bad)
        finally:
            srv.shutdown()
            srv.server_close()


class Editions(TempDirTestCase):
    def test_editions_get_their_own_card(self):
        import json
        from providers.base import BaseProvider, RawOffer

        class Shops(BaseProvider):
            slug, name, shop_id = "mix", "Mix", 901

            def fetch(self, limit):
                yield RawOffer("Grand Theft Auto V Rockstar Games Launcher Key GLOBAL", "eneba", 1204, "Eneba", 500, 1500, "TRY", "u1")
                yield RawOffer("Grand Theft Auto V: Premium Online Edition Rockstar Games Launcher Key GLOBAL", "eneba", 1204, "Eneba", 480, 1500, "TRY", "u2")
                yield RawOffer("Grand Theft Auto V Enhanced", "voidu", 24, "Voidu", 1523, 1523, "TRY", "u3")
                yield RawOffer("Grand Theft Auto V", "steam", 1, "Steam", 900, 900, "TRY", "u4", steam_app_id=271590)
        d = self.tmp_path
        s = Settings(db_path=str(d / "t.db"), json_export_path=str(d / "p.json"), fx_cache_path=str(d / "fx.json"), details_enabled=False, max_games=0)
        fx = CurrencyConverter(d / "fx.json", sources=[("test", lambda: {"USD": 40.0, "TRY": 1.0})])
        db = self.get_storage(s.path("db_path"))
        DirectEngine(s, fx, db, [Shops()], GameFilter(["game"])).run()
        data = json.loads((d / "prices_0.json").read_text(encoding="utf-8"))
        cards = {g["id"]: g for g in data["games"]}
        self.assertEqual(set(cards), {"d-grand-theft-auto-5", "d-grand-theft-auto-5-premium", "d-grand-theft-auto-5-enhanced"})
        g = cards["d-grand-theft-auto-5"]
        self.assertEqual(g["title"], "Grand Theft Auto V")
        self.assertEqual(g["steam_app_id"], 271590)
        by = {o["shop"]: o for o in g["offers"]}
        self.assertEqual({k: o["price_try"] for k, o in by.items()}, {"Eneba": 500, "Steam": 900})
        self.assertEqual(cards["d-grand-theft-auto-5-premium"]["best_price_try"], 480)


class SameName(TempDirTestCase):
    """2026-12-29: aynı adlı iki ayrı oyun tek kartta toplanıyor, ucuz olanın fiyatı gösteriliyordu."""

    def test_titles_keep_words_that_belong_to_the_name(self):
        for a, b in (("Master Key", "The Master"), ("Worldwide Rush", "RUSH"), ("The Citadel", "CITADEL"), ("The Void", "Void")):
            self.assertNotEqual(game_id_for(a), game_id_for(b), (a, b))
        for a, b in (("The Forest Steam Key GLOBAL", "The Forest"), ("Portal 2 (PC) Steam Key EUROPE", "Portal 2"), ("Hades (PC)", "Hades"),
                     ("Metro Exodus Standard Edition", "Metro Exodus"), ("Dark Envoy (PC) Steam Key GLOBAL", "Dark Envoy"),
                     ("Underground Garage Steam Key (PC) GLOBAL", "Underground Garage")):
            self.assertEqual(game_id_for(a), game_id_for(b), (a, b))

    def test_second_steam_game_and_other_store_game_get_their_own_card(self):
        from providers.base import BaseProvider, RawOffer

        class Shops(BaseProvider):
            slug, name, shop_id = "mix", "Mix", 901

            def fetch(self, limit):
                yield RawOffer("Judas", "steam", 61, "Steam", 2000, 2000, "TRY", "https://store.steampowered.com/app/10/", steam_app_id=10)
                yield RawOffer("JUDAS", "steam", 61, "Steam", 100, 100, "TRY", "https://store.steampowered.com/app/20/", steam_app_id=20)
                yield RawOffer("Calico", "steam", 61, "Steam", 46, 46, "TRY", "https://store.steampowered.com/app/30/", steam_app_id=30)
                yield RawOffer("Calico", "gog", 35, "GOG", 165, 550, "TRY", "g1")
        d = self.tmp_path
        s = Settings(db_path=str(d / "t.db"), json_export_path=str(d / "p.json"), fx_cache_path=str(d / "fx.json"), details_enabled=False, max_games=0)
        fx = CurrencyConverter(d / "fx.json", sources=[("test", lambda: {"USD": 40.0, "TRY": 1.0})])
        db = self.get_storage(s.path("db_path"))
        for _ in range(2):                                           # ikinci tarama da aynı sonucu verir
            DirectEngine(s, fx, db, [Shops()], GameFilter(["game"])).run()
            got = {(r[0], r[1]): r[2] for r in db.conn.execute("SELECT game_id, shop_id, price_try FROM offers")}
            self.assertEqual(got, {("d-judas", 61): 2000, ("d-judas-app20", 61): 100, ("d-calico", 61): 46, ("d-calico-baska", 35): 165})


class DealResolve(TempDirTestCase):
    def _server(self):
        import http.server
        import threading

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                if "A1" in self.path:                       # 302 ile
                    self.send_response(302)
                    self.send_header("Location", "https://store.indiegala.com/game/x?ref=cs")
                    self.end_headers()
                elif "B2" in self.path:                     # HTML + JS yönlendirme (ekran görüntüsündeki sayfa gibi)
                    body = b"<html><title>Redirecting</title><script>window.location = 'https://www.fanatical.com/en/game/y';</script></html>"
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif "C3" in self.path:                     # meta refresh
                    body = b'<meta http-equiv="refresh" content="0; url=https://www.gamesplanet.com/game/z">'
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)
        self.addCleanup(thread.join, timeout=2)
        return f"http://127.0.0.1:{srv.server_address[1]}/redirect?dealID="

    def test_resolve_variants(self):
        from core.tools import resolve_deal
        base = self._server()
        self.assertEqual(resolve_deal("A1", base), "https://store.indiegala.com/game/x?ref=cs")
        self.assertEqual(resolve_deal("B2", base), "https://www.fanatical.com/en/game/y")
        self.assertEqual(resolve_deal("C3", base), "https://www.gamesplanet.com/game/z")
        self.assertIsNone(resolve_deal("ZZ", base))

    def test_same_title_cards_do_not_mix(self):
        """Aynı adı taşıyan iki kartın teklifleri fiyat sırasında iç içe geçse de her kart bir kez ve tam yazılır."""
        import json
        db = self.get_storage()
        db.REGION_CHECK = False
        now = "2099-01-01T00:00:00+00:00"
        for gid in ("d-limbo", "d-limbo-app2"):
            db.conn.execute("INSERT INTO games (id, slug, title, type, mature, updated_at) VALUES (?,?,'LIMBO','game',0,?)", (gid, gid[2:], now))
        for gid, shop, price in (("d-limbo", 16, 20), ("d-limbo-app2", 61, 50), ("d-limbo", 48, 199)):
            db.conn.execute("INSERT INTO offers (game_id, shop_id, store_slug, shop_title, price_try, regular_try, cut, url, updated_at) VALUES (?,?,?,?,?,?,0,?,?)",
                            (gid, shop, str(shop), str(shop), price, price, f"https://x.test/{gid}/{shop}", now))
        db.export_json(self.tmp_path / "ayni" / "prices.json", country="TR", usd_try=40.0)
        pages = {}
        for f in (self.tmp_path / "ayni" / "games").glob("*.json"):
            pages.update(json.loads(f.read_text(encoding="utf-8")))
        self.assertEqual({k: [o["price_try"] for o in g["offers"]] for k, g in pages.items()}, {"d-limbo": [20, 199], "d-limbo-app2": [50]})

    def test_export_uses_cached_direct_url_and_shards(self):
        import json
        from core.storage import shard_of
        db = self.get_storage()
        from core.models import Game, Offer
        db.upsert_games([Game(id="d-x", title="X")])
        db.replace_offers("d-x", [Offer("d-x", 1005, "IndieGala", "indiegala", 10, 10, 0, 1, 1, "USD", 40.0,
                                        "https://www.cheapshark.com/redirect?dealID=AbC%3D")], None)
        db.set_deal_url("AbC%3D", "https://store.indiegala.com/x")
        db.export_json(self.tmp_path / "p.json", country="TR", usd_try=40.0)
        data = json.loads((self.tmp_path / "p.json").with_name("prices_0.json").read_text(encoding="utf-8"))
        o = data["games"][0]["offers"][0]
        self.assertEqual(o["url"], "https://store.indiegala.com/x")
        self.assertEqual(o["deal"], "AbC%3D")
        shard = json.loads((self.tmp_path / "games" / f"{shard_of('d-x')}.json").read_text(encoding="utf-8"))
        self.assertIn("d-x", shard)


class DlcPurge(TempDirTestCase):
    def test_purge_and_engine_skip(self):
        from core.models import Game, Offer
        from core.filters import GameFilter
        db = self.get_storage()
        db.upsert_games([Game(id="d-a", title="The Crew Motorfest"), Game(id="d-b", title="The Crew Motorfest - German Car Pack")])
        for gid in ("d-a", "d-b"):
            db.replace_offers(gid, [Offer(gid, 1, "S", "s", 10, 10, 0, 1, 1, "TRY", 1, "https://x")], None)
        self.assertEqual(db.purge_games(GameFilter()), 1)
        self.assertEqual([r[0] for r in db.conn.execute("SELECT id FROM games")], ["d-a"])
        self.assertEqual(db.conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0], 1)


class DlcSubtitle(TempDirTestCase):
    def test_untrusted_purge(self):
        from core.models import Game, Offer
        from core.titles import game_id_for
        db = self.get_storage()
        trusted = [Game(id=game_id_for(f"Steam Game {i}"), title=f"Steam Game {i}") for i in range(1100)]
        trusted.append(Game(id=game_id_for("Sniper Ghost Warrior 3"), title="Sniper Ghost Warrior 3"))
        db.upsert_games(trusted)
        for g in trusted:
            db.replace_offers(g.id, [Offer(g.id, 61, "Steam", "steam", 10, 10, 0, 1, 1, "TRY", 1, "https://s")], None)

        def add(title, shop, slug):
            g = Game(id=game_id_for(title), title=title)
            db.upsert_games([g])
            db.replace_offers(g.id, [Offer(g.id, shop, slug, slug, 10, 10, 0, 1, 1, "TRY", 1, "https://x")], None)
        add("Steam Game 7 Key GLOBAL", 1204, "eneba")                      # güvenilir oyun: Eneba fiyatı kalır
        db.replace_offers(game_id_for("Steam Game 7"), [Offer(game_id_for("Steam Game 7"), 61, "Steam", "steam", 10, 10, 0, 1, 1, "TRY", 1, "https://s"),
                                                       Offer(game_id_for("Steam Game 7"), 1204, "Eneba", "eneba", 9, 9, 0, 1, 1, "TRY", 1, "https://e")], None)
        add("PUBG Mobile Zzz 10 Foo", 1204, "eneba")                       # güvenilir değil + gürültülü mağaza: silinir
        add("Sniper Ghost Warrior 3 Compound Bow", 24, "voidu")            # DLC önek kuralı
        add("Sniper Ghost Warrior 3 - Compound Bow", 24, "voidu")
        add("Sniper Ghost Warrior 4", 24, "voidu")                         # devam oyunu (sadece sayı): kalır
        add("Indie Thing Deluxe", 24, "voidu")                             # tanınmayan ama temiz oyun: kalır
        add("Some Indie - AORUS Workshop", 24, "voidu")                    # tire + güvenilir değil: ek içerik, silinir
        add("Some Indie - Complete Edition", 24, "voidu")                  # tire ama sürüm: kalır
        add("Steam Game 9 - All-Terrain Vehicle", 61, "steam")             # Steam listesine sızan DLC de elenir
        res = db.purge_untrusted([61])
        left = {r[0] for r in db.conn.execute("SELECT id FROM games")}
        self.assertGreaterEqual(res["dlc_oneki"], 1)
        for gone in ("PUBG Mobile Zzz 10 Foo", "Sniper Ghost Warrior 3 Compound Bow", "Sniper Ghost Warrior 3 - Compound Bow"):
            self.assertNotIn(game_id_for(gone), left)
        for gone2 in ("Some Indie - AORUS Workshop", "Steam Game 9 - All-Terrain Vehicle"):
            self.assertNotIn(game_id_for(gone2), left)
        self.assertIn(game_id_for("Some Indie - Complete Edition"), left)
        for kept in ("Sniper Ghost Warrior 4", "Indie Thing Deluxe", "Sniper Ghost Warrior 3", "Steam Game 7"):
            self.assertIn(game_id_for(kept), left)
        self.assertEqual(db.conn.execute("SELECT COUNT(*) FROM offers WHERE game_id=?", (game_id_for("Steam Game 7"),)).fetchone()[0], 2)
