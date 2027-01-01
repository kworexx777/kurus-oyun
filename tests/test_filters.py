import unittest

from core.filters import GameFilter
from core.models import Game


def g(title, type_="game", gid="x"):
    return Game(id=gid, title=title, type=type_)


class FilterTests(unittest.TestCase):
    def setUp(self):
        self.f = GameFilter()

    def test_real_games_pass(self):
        for title in ["Elden Ring", "The Witcher 3: Wild Hunt", "Cyberpunk 2077", "Art of Rally",
                      "Alpha Protocol", "Demon's Souls", "Lost Ark", "Hades II", "Stardew Valley",
                      "Half-Life: Alyx", "Beat Saber", "Portal 2", "Backpack Hero", "Pac-Man World", "Expeditions: Rome", "Resident Evil 4", "Ghost of Tsushima DIRECTOR'S CUT"]:
            self.assertIsNone(self.f.check(g(title)), title)

    def test_type_filter(self):
        self.assertEqual(self.f.check(g("Some Expansion", "dlc")), "type:dlc")
        self.assertEqual(self.f.check(g("Something", None)), "type:none")
        self.assertEqual(self.f.check(g("Pack", "package")), "type:package")

    def test_dev_tools(self):
        for title in ["The Witcher 3: REDkit", "The Witcher 3 RED Kit", "Skyrim Creation Kit",
                      "Half-Life 2 SDK", "Valheim Dedicated Server", "Source Filmmaker",
                      "Some Game Modding Tools", "Foo Level Editor"]:
            self.assertTrue(str(self.f.check(g(title))).startswith("baslik:gelistirici"), title)

    def test_audio_and_art(self):
        self.assertEqual(self.f.check(g("Hades - Official Soundtrack")), "baslik:soundtrack")
        self.assertEqual(self.f.check(g("Game Original Score")), "baslik:soundtrack")
        self.assertEqual(self.f.check(g("Game OST")), "baslik:soundtrack")
        self.assertEqual(self.f.check(g("Game Voice Pack")), "baslik:ses_paketi")
        self.assertEqual(self.f.check(g("Game Digital Artbook")), "baslik:artbook")

    def test_dlc_like(self):
        self.assertEqual(self.f.check(g("Game Season Pass")), "baslik:season_pass")
        self.assertEqual(self.f.check(g("Game - Skin Pack")), "baslik:ek_paket")
        self.assertEqual(self.f.check(g("Game Deluxe Upgrade")), "baslik:upgrade")
        self.assertEqual(self.f.check(g("Game Demo")), "baslik:demo_test")
        self.assertEqual(self.f.check(g("Game Open Beta")), "baslik:demo_test")

    def test_packs_bundles_expansions(self):
        for t in ["The Crew Motorfest - German Car Pack", "Game Triple Pack", "Cool Bundle", "Game: Dawn Expansion",
                  "Fortnite 1000 V-Bucks", "Steam Gift Card 20", "Battle Pass Season 3", "Game Bonus Content"]:
            self.assertIsNotNone(self.f.check(g(t)), t)

    def test_ingame_currency(self):
        for t in ["PUBG Mobile 10 UC (Unknown Cash) Key GLOBAL", "Genshin Impact 6480 Genesis Crystals", "Valorant 1000 VP",
                  "Free Fire 100 Diamonds", "Brawl Stars Gems 170", "Mobile Legends Diamonds"]:
            self.assertIsNotNone(self.f.check(g(t)), t)
        for t in ["Gold Rush", "Mobile Suit Gundam Battle Operation 2", "10 Second Ninja", "Crystal Project", "Coin Crypt"]:
            self.assertIsNone(self.f.check(g(t)), t)

    def test_overrides(self):
        f = GameFilter(include_ids=["keep"], exclude_ids=["drop"], extra_regex=[r"\bfoo\b"])
        self.assertIsNone(f.check(Game(id="keep", title="Weird SDK Title", type="dlc")))
        self.assertEqual(f.check(Game(id="drop", title="Fine Game", type="game")), "elle_haric")
        self.assertEqual(f.check(g("The foo Game")), "baslik:ekstra1")
        self.assertIsNone(f.check(g("Foobar Game")))

    def test_allowed_types_configurable(self):
        f = GameFilter(allowed_types=["game", "none"])
        self.assertIsNone(f.check(g("Something", None)))


if __name__ == "__main__":
    unittest.main()


class PurgeSmallCatalogTest(unittest.TestCase):
    """Steam/Epic/GOG katalogu küçükken (hızlı deneme) bile temel oyunu bilinen DLC'ler elenmeli."""

    def test_dlc_with_known_base_is_dropped_even_with_small_catalog(self):
        import tempfile
        from pathlib import Path
        from core.models import Game, Offer
        from core.storage import Storage
        from core.titles import game_id_for

        def add(db, title, shop, slug):
            gid = game_id_for(title)
            db.upsert_games([Game(id=gid, title=title)])
            db.replace_offers(gid, [Offer(game_id=gid, shop_id=shop, shop_title=slug, store_slug=slug, price_try=10, regular_try=20,
                                          cut=50, orig_price=1, orig_regular=2, currency="TRY", fx_rate=1, label=title)], None)

        with tempfile.TemporaryDirectory() as d, Storage(Path(d) / "t.db") as db:
            add(db, "Sniper Ghost Warrior 3", 61, "steam")
            add(db, "PC Building Simulator", 61, "steam")
            add(db, "Sniper Ghost Warrior 3 - Compound Bow", 1101, "voidu")
            add(db, "PC Building Simulator - AORUS Workshop", 1101, "voidu")
            add(db, "Some Unrelated Indie Game", 1101, "voidu")      # küçük katalogda dokunulmaz
            db.purge_untrusted((61, 16, 35))
            left = {r[0] for r in db.conn.execute("SELECT title FROM games")}
            self.assertIn("Sniper Ghost Warrior 3", left)
            self.assertIn("PC Building Simulator", left)
            self.assertIn("Some Unrelated Indie Game", left)
            self.assertNotIn("PC Building Simulator - AORUS Workshop", left)


class TitleAliasTest(unittest.TestCase):
    def test_aliases_share_one_id(self):
        from core.titles import game_id_for
        gta5 = game_id_for("Grand Theft Auto V")
        for t in ("GTA 5", "GTA V", "gta5", "Grand Theft Auto 5"):
            self.assertEqual(game_id_for(t), gta5, t)
        self.assertEqual(game_id_for("GTA V Premium Edition"), game_id_for("Grand Theft Auto V: Premium Online Edition"))
        self.assertNotEqual(game_id_for("GTA V Premium Edition"), gta5)          # içeriği farklı sürüm ayrı kart
        self.assertEqual(game_id_for("RDR2"), game_id_for("Red Dead Redemption 2"))
        self.assertEqual(game_id_for("CoD Black Ops 6"), game_id_for("Call of Duty: Black Ops 6"))
        self.assertEqual(game_id_for("GTA SA"), game_id_for("Grand Theft Auto San Andreas"))
        self.assertNotEqual(game_id_for("GTA 5"), game_id_for("GTA IV"))
        self.assertNotEqual(game_id_for("Grand Theft Timeline"), gta5)

    def test_regroup_merges_old_split_cards(self):
        import tempfile
        from pathlib import Path
        from core.models import Game, Offer
        from core.storage import Storage

        def offer(gid, shop, price):
            return Offer(game_id=gid, shop_id=shop, shop_title=str(shop), store_slug=str(shop), price_try=price, regular_try=price * 2,
                         cut=50, orig_price=1, orig_regular=2, currency="TRY", fx_rate=1)
        with tempfile.TemporaryDirectory() as d, Storage(Path(d) / "t.db") as db:
            db.upsert_games([Game(id="d-gta-5", title="GTA 5"), Game(id="d-grand-theft-auto-5", title="Grand Theft Auto V")])
            db.replace_offers("d-gta-5", [offer("d-gta-5", 1204, 300), offer("d-gta-5", 61, 900)], None)
            db.replace_offers("d-grand-theft-auto-5", [offer("d-grand-theft-auto-5", 61, 800)], None)
            self.assertEqual(db.regroup(), 1)
            self.assertEqual([r[0] for r in db.conn.execute("SELECT id FROM games")], ["d-grand-theft-auto-5"])
            prices = {r["shop_id"]: r["price_try"] for r in db.conn.execute("SELECT * FROM offers")}
            self.assertEqual(prices, {1204: 300, 61: 800})


class WideAliasAndFuzzyTest(unittest.TestCase):
    def test_alias_matches_real_store_titles(self):
        from core.titles import game_id_for
        pairs = [("Skyrim Special Edition", "The Elder Scrolls V: Skyrim Special Edition"), ("BG3", "Baldur's Gate 3"),
                 ("CP2077", "Cyberpunk 2077"), ("MGSV", "METAL GEAR SOLID V: THE PHANTOM PAIN"),
                 ("TLOU Part I", "The Last of Us Part I"), ("Civ 6", "Sid Meier's Civilization VI"),
                 ("FNV", "Fallout: New Vegas"), ("KCD2", "Kingdom Come: Deliverance II"), ("DS3", "DARK SOULS III"),
                 ("EU4", "Europa Universalis IV"), ("CS2", "Counter-Strike 2"), ("CoD BO6", "Call of Duty: Black Ops 6")]
        for a, b in pairs:
            self.assertEqual(game_id_for(a), game_id_for(b), (a, b))

    def _db(self, d):
        from pathlib import Path
        from core.storage import Storage
        return Storage(Path(d) / "t.db")

    def _add(self, db, title, shop, price=500):
        from core.models import Game, Offer
        from core.titles import game_id_for
        gid = game_id_for(title)
        db.upsert_games([Game(id=gid, title=title)])
        db.replace_offers(gid, [Offer(game_id=gid, shop_id=shop, shop_title=str(shop), store_slug=str(shop), price_try=price,
                                      regular_try=price * 2, cut=50, orig_price=1, orig_regular=2, currency="TRY", fx_rate=1)], None)

    def test_short_name_joins_unique_catalog_game(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d, self._db(d) as db:
            self._add(db, "The Witcher 3: Wild Hunt", 61)
            self._add(db, "Witcher 3", 1204, 450)                # kısa ad -> katalogdaki oyun
            self._add(db, "Hades II", 61)
            self._add(db, "Hades", 1204)                          # devam oyunu: birleşmez
            self._add(db, "Far Cry Primal", 61)
            self._add(db, "Far Cry", 1204)                        # sonraki kelime ek oyun adı ama "primal" bloklu
            n = db.regroup((61, 16, 35))
            titles = {r[0] for r in db.conn.execute("SELECT title FROM games")}
            self.assertIn("The Witcher 3: Wild Hunt", titles)
            self.assertNotIn("Witcher 3", titles)
            self.assertIn("Hades", titles)
            self.assertIn("Far Cry", titles)
            self.assertEqual(n, 1)
            self.assertEqual(db.conn.execute("SELECT COUNT(*) FROM offers WHERE game_id='d-witcher-3-wild-hunt'").fetchone()[0], 2)

    def test_never_merge_and_price_guard(self):
        import tempfile
        from core.titles import NEVER_MERGE
        with tempfile.TemporaryDirectory() as d, self._db(d) as db:
            self._add(db, "Mega Racing Championship", 61, 500)
            self._add(db, "Mega Racing", 1204, 10)               # fiyat 50 kat farklı -> farklı ürün
            self.assertEqual(db.regroup((61, 16, 35)), 0)
            self._add(db, "Super Space Adventure Crystal Saga", 61, 500)
            self._add(db, "Super Space Adventure", 1204, 480)
            NEVER_MERGE.add("super-space-adventure")
            try:
                self.assertEqual(db.regroup((61, 16, 35)), 0)
            finally:
                NEVER_MERGE.discard("super-space-adventure")
            self.assertEqual(db.regroup((61, 16, 35)), 1)


class AutoRefreshAndBuildTest(unittest.TestCase):
    def test_scheduler_modes_and_loop_survives_crash(self):
        import json, tempfile
        from pathlib import Path
        from core.scheduler import AutoRefresher
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            now = [1_000_000.0]
            calls = []

            def run(quick):
                calls.append(quick)
                if len(calls) == 1:
                    raise RuntimeError("bozuk")
                return {"providers": {}}
            r = AutoRefresher(run, d, every_hours=2, full_every_hours=24, clock=lambda: now[0])
            self.assertFalse(r.choose_mode())                 # veri yok -> tam tarama
            self.assertEqual(r.first_wait(), 3.0)
            (d / "prices.json").write_text("{}")
            r._save(last_full=now[0] - 3600, last_run=now[0] - 3600)
            self.assertTrue(r.choose_mode())                  # 1 saat önce tam yapıldı -> hızlı
            self.assertAlmostEqual(r.first_wait(), 3600.0)    # 2 saatlik döngünün kalanı
            r._save(last_full=now[0] - 25 * 3600)
            self.assertFalse(r.choose_mode())                 # 25 saat -> tam
            self.assertFalse(r.run_once())                    # çökme yutulur
            self.assertTrue(r.run_once())
            self.assertEqual(calls, [False, False])

    def test_status_warns_on_broken_provider(self):
        import tempfile
        from pathlib import Path
        from core.status import write_status
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "status.json"
            mk = lambda n, err="": {"providers": {"eneba": {"alinan": n, "fiyat": n, "tamamlandi": True, "hata": err}}, "mode": "hizli"}
            self.assertEqual(write_status(p, mk(500))["uyarilar"], [])
            self.assertEqual(len(write_status(p, mk(0))["uyarilar"]), 1)
            write_status(p, mk(500))
            self.assertIn("düştü", write_status(p, mk(100))["uyarilar"][0])

    def test_gzip_and_interval_scale(self):
        import gzip, http.server, threading
        from core import webhttp
        body = gzip.compress(b'{"ok": 1}')

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            self.assertEqual(webhttp.WebHttp(min_interval=0).get_json(f"http://127.0.0.1:{srv.server_port}/"), {"ok": 1})
        finally:
            srv.shutdown()
            srv.server_close()
            thread.join(timeout=2)
        waits = []
        webhttp.set_interval_scale(0.5)
        try:
            h = webhttp.WebHttp(min_interval=2.0, sleep=waits.append, clock=lambda: 100.0)
            h._last = 100.0
            h._throttle()
            self.assertAlmostEqual(waits[0], 1.0)
        finally:
            webhttp.set_interval_scale(1.0)

    def test_export_hides_stale_offers_and_build_makes_sitemap(self):
        import json, tempfile
        from pathlib import Path
        from core.build import build_site
        from core.config import Settings
        from core.models import Game, Offer
        from core.storage import Storage
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "web").mkdir()
            (root / "web" / "hakkinda.html").write_text("<p>[[ILETISIM]]</p>")
            (root / "web" / "index.html").write_text("x")
            with Storage(root / "data" / "t.db") as db:
                for t in ("Fresh Game", "Old Game"):
                    gid = "d-" + t.lower().replace(" ", "-")
                    db.upsert_games([Game(id=gid, title=t)])
                    db.replace_offers(gid, [Offer(game_id=gid, shop_id=61, shop_title="Steam", store_slug="steam", price_try=10, regular_try=20,
                                                  cut=50, orig_price=1, orig_regular=2, currency="TRY", fx_rate=1)], None)
                db.conn.execute("UPDATE offers SET updated_at='2020-01-01T00:00:00+00:00' WHERE game_id='d-old-game'")
                db.conn.commit()
                n = db.export_json(root / "data" / "prices.json", country="TR", usd_try=30.0, stale_hours=72)
                self.assertEqual(n, 1)
                self.assertTrue((root / "data" / "meta.json").exists())
                s = Settings()
                s.contact_email = "a@b.com"
                build_site(s, root / "dist", site_url="https://kurus.test", root=root)
                sm = (root / "dist" / "sitemap.xml").read_text()
                self.assertIn("https://kurus.test/web/game.html?id=d-fresh-game", sm)
                self.assertNotIn("old-game", sm)
                self.assertIn("a@b.com", (root / "dist" / "web" / "hakkinda.html").read_text())
                self.assertIn("Sitemap: https://kurus.test/sitemap.xml", (root / "dist" / "robots.txt").read_text())
                self.assertFalse((root / "dist" / "data" / "scheduler.json").exists())


class NoScaleProvidersTest(unittest.TestCase):
    def test_no_scale_providers_keep_full_interval(self):
        from providers.eneba import EnebaProvider
        from providers.steam import SteamProvider
        self.assertFalse(EnebaProvider().http.scalable)
        self.assertFalse(SteamProvider().http.scalable)
        self.assertGreaterEqual(EnebaProvider.min_interval, 2.0)


class IncompleteProviderTest(unittest.TestCase):
    def test_429_marks_provider_incomplete_and_keeps_old_prices(self):
        import queue, threading
        from core.direct import DirectEngine
        from core.webhttp import WebError
        from providers.eneba import EnebaProvider
        p = EnebaProvider()
        p.http._sleep = lambda s: None
        p._cards = lambda url: (_ for _ in ()).throw(WebError("429", 429))
        self.assertEqual(list(p._walk_template("https://x.test/?page={page}", set())), [])
        self.assertTrue(p.incomplete)
        p.incomplete = False
        p.fetch = lambda limit: p._walk_template("https://x.test/?page={page}", set())      # ağ yok: sadece hata yolu
        q = queue.Queue()
        DirectEngine._worker(p, 10, q, threading.Event())
        res = None
        while not q.empty():
            kind, _, payload = q.get_nowait()
            if kind == "done":
                res = payload
        self.assertIsNotNone(res)
        self.assertFalse(res.complete)          # tamamlanmamış -> delete_stale kapsamına girmez

    def test_status_warns_on_partial(self):
        import tempfile
        from pathlib import Path
        from core.status import write_status
        with tempfile.TemporaryDirectory() as d:
            rep = {"providers": {"eneba": {"alinan": 68, "fiyat": 62, "tamamlandi": False, "hata": ""}}, "mode": "hizli"}
            self.assertIn("yarım", write_status(Path(d) / "s.json", rep)["uyarilar"][0])


class AdultScopeTest(unittest.TestCase):
    def test_violence_is_not_adult_and_sexual_content_tag_off_by_default(self):
        from core.adult import is_adult_text
        for t in ("Mortal Kombat 11", "Doom Eternal", "Manhunt", "Hatred", "The Witcher 3: Wild Hunt", "Resident Evil 4", "Dead Space"):
            self.assertFalse(is_adult_text(t), t)
        for t in ("Some Hentai Game", "Nude Girls Puzzle", "Eroge Academy", "XXX Party"):
            self.assertTrue(is_adult_text(t), t)


class ReportAggregationTest(unittest.TestCase):
    def test_cheapshark_stats_are_summed_under_provider(self):
        import tempfile
        from pathlib import Path
        from core.config import Settings
        from core.currency import CurrencyConverter
        from core.direct import DirectEngine
        from core.filters import GameFilter
        from core.storage import Storage
        from providers.base import BaseProvider, RawOffer

        class Fake(BaseProvider):
            slug, name, shop_id = "cheapshark", "CheapShark", 0

            def __init__(self):
                super().__init__()
                self.shop_ids = {1010}

            def fetch(self, limit):
                for i in range(3):
                    yield RawOffer(title=f"Game {i}", store_slug="fanatical", shop_id=1010, shop_title="Fanatical", price=5.0, regular=10.0,
                                   currency="TRY", url="https://x.test/")
        class FX:
            source = "t"
            def refresh(self): pass
            def rate(self, c): return 1.0
            def to_try(self, a, c): return a, 1.0
        with tempfile.TemporaryDirectory() as d:
            s = Settings()
            s.strict_games = False
            with Storage(Path(d) / "t.db") as db:
                eng = DirectEngine(s, FX(), db, [Fake()], GameFilter())
                eng.s.json_export_path = str(Path(d) / "prices.json")
                rep = eng.run()
                self.assertEqual(rep.providers["cheapshark"]["fiyat"], 3)


class PruneScopeAndEarlyStopTest(unittest.TestCase):
    def test_cheapshark_skipped_or_failed_stores_stay_out_of_prune_scope(self):
        import json, tempfile, time
        from pathlib import Path
        from providers.cheapshark import SHOP_ID_BASE, CheapSharkProvider

        class FakeHttp:
            def get_json(self, url, params=None, headers=None):
                if url.endswith("/stores"):
                    return [{"storeID": "7", "storeName": "Fanatical", "isActive": 1}]
                return []                                   # mağaza boş ama başarılı
        with tempfile.TemporaryDirectory() as d:
            p = CheapSharkProvider(http=FakeHttp())
            p.state_path = Path(d) / "cs.json"
            p.state_path.write_text(json.dumps({"7": {"done_at": time.time(), "count": 5}}))
            self.assertEqual(list(p.fetch(100)), [])
            self.assertEqual(p.shop_ids, set())              # taze -> atlandı -> eski fiyatlar silinmez
            p.force = True
            list(p.fetch(100))
            self.assertEqual(p.shop_ids, {SHOP_ID_BASE + 7})  # gerçekten taranınca kapsama girer

    def test_gog_stops_resorting_when_catalog_is_complete(self):
        from providers.gog import GogProvider
        calls = []

        class Fake(GogProvider):
            stale_dups = 48

            def _page(self, variant, page):
                calls.append((self.order, page))
                items = [{"title": f"G{(page - 1) * 48 + i}", "slug": f"g{(page - 1) * 48 + i}", "storeLink": f"https://x/{(page - 1) * 48 + i}",
                          "price": {"finalMoney": {"amount": "10", "currency": "TRY"}, "baseMoney": {"amount": "20", "currency": "TRY"}}}
                         for i in range(48)]
                return {"products": items, "pages": 10}
        import providers.gog as g
        orig = g.parse_product
        g.parse_product = lambda p: (10.0, 20.0, "TRY")
        try:
            offers = list(Fake().fetch(0))
        finally:
            g.parse_product = orig
        self.assertEqual(len(offers), 480)
        self.assertLess(len(calls), 40)                       # 7 sıralama x 10 sayfa = 70 olurdu


class EmptyExportGuardTest(unittest.TestCase):
    def test_empty_db_does_not_overwrite_existing_prices_json(self):
        import tempfile
        from pathlib import Path
        from core.storage import Storage
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "prices.json"
            out.write_text('{"games":[{"id":"x"}]}')
            with Storage(Path(d) / "t.db") as db:
                self.assertEqual(db.export_json(out, country="TR", usd_try=30.0), 0)
                self.assertIn('"x"', out.read_text())              # eski dosya duruyor
                fresh = Path(d) / "new" / "prices.json"
                self.assertEqual(db.export_json(fresh, country="TR", usd_try=30.0), 0)
                self.assertTrue(fresh.with_name("prices_0.json").exists())                    # dosya hiç yoksa boş olarak yazılır (site açılsın)


class SubsetScrapeTrustedTest(unittest.TestCase):
    def test_single_store_run_still_purges_against_stored_catalog(self):
        import tempfile
        from pathlib import Path
        from core.config import Settings
        from core.direct import DirectEngine
        from core.filters import GameFilter
        from core.models import Game, Offer
        from core.storage import Storage
        from providers.base import BaseProvider
        from providers.cheapshark import CheapSharkProvider

        class Quiet(BaseProvider):
            slug, name, shop_id = "cheapshark", "CheapShark", 0

            def fetch(self, limit):
                return iter(())

        class FX:
            source = "t"
            def refresh(self): pass
            def rate(self, c): return 1.0
            def to_try(self, a, c): return a, 1.0

        def add(db, title, shop):
            gid = "d-" + title.lower().replace(" ", "-")
            db.upsert_games([Game(id=gid, title=title)])
            db.replace_offers(gid, [Offer(game_id=gid, shop_id=shop, shop_title=str(shop), store_slug=str(shop), price_try=10, regular_try=20,
                                          cut=50, orig_price=1, orig_regular=2, currency="TRY", fx_rate=1)], None)
        with tempfile.TemporaryDirectory() as d, Storage(Path(d) / "t.db") as db:
            for i in range(1200):
                add(db, f"Real Game Number {i}", 61)            # Steam kataloğu zaten veritabanında
            add(db, "Totally Unknown Bundle Thing", 1101)         # sadece gürültülü mağazada
            s = Settings()
            s.strict_games = True
            s.json_export_path = str(Path(d) / "prices.json")
            DirectEngine(s, FX(), db, [Quiet()], GameFilter()).run()
            titles = {r[0] for r in db.conn.execute("SELECT title FROM games")}
            self.assertNotIn("Totally Unknown Bundle Thing", titles)
            self.assertEqual(len(titles), 1200)
        self.assertTrue(CheapSharkProvider.no_scale)
        self.assertFalse(CheapSharkProvider().http.scalable)


class AdaptiveThrottleTest(unittest.TestCase):
    def test_penalty_rises_on_429_and_relaxes_after_ok_streak(self):
        from core.webhttp import WebHttp
        h = WebHttp(min_interval=1.0)
        for _ in range(10):
            h._on_throttled()
        self.assertEqual(h.penalty, 3.0)                       # üst sınır 3x
        for _ in range(25):
            h._on_ok()
        self.assertAlmostEqual(h.penalty, 3.0 / 1.25)
        for _ in range(25 * 10):
            h._on_ok()
        self.assertEqual(h.penalty, 1.0)
        fixed = WebHttp(min_interval=1.0, scalable=False)       # hassas mağazalar sabit kalır
        fixed._on_throttled()
        self.assertEqual(fixed.penalty, 1.0)

    def test_throttle_uses_penalty(self):
        from core.webhttp import WebHttp
        waits = []
        h = WebHttp(min_interval=2.0, sleep=waits.append, clock=lambda: 100.0)
        h._last = 100.0
        h.penalty = 2.0
        h._throttle()
        self.assertAlmostEqual(waits[0], 4.0)

    def test_cheapshark_oldest_store_first(self):
        import json, tempfile, time
        from pathlib import Path
        from providers.cheapshark import CheapSharkProvider
        seen = []

        class FakeHttp:
            def get_json(self, url, params=None, headers=None):
                if url.endswith("/stores"):
                    return [{"storeID": "7", "storeName": "Fanatical", "isActive": 1}, {"storeID": "3", "storeName": "GreenManGaming", "isActive": 1}]
                seen.append((params or {}).get("storeID"))
                return []
        with tempfile.TemporaryDirectory() as d:
            p = CheapSharkProvider(http=FakeHttp())
            p.state_path = Path(d) / "cs.json"
            p.fresh_hours = 0.0001
            p.state_path.write_text(json.dumps({"3": {"done_at": time.time() - 9000, "count": 1}, "7": {"done_at": time.time() - 99999, "count": 1}}))
            list(p.fetch(10))
        self.assertEqual(seen[0], "7")                         # Fanatical daha eski taranmış -> önce o
