"""Türkiye'de geçerlilik: metinler mağazaların 2026-12-29'daki gerçek sayfalarından."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from core import bolge
from core.storage import Storage


class SayfaOkumaTest(unittest.TestCase):
    def test_gamebillet(self):
        self.assertEqual(bolge.gamebillet("Squirrel with a Gun Add to cart $5.00 $19.99 -75% × Doesn’t activate in Türkiye"), (False, True, 5.0, 19.99))
        self.assertEqual(bolge.gamebillet("ISLANDERS Add to cart $1.09 $4.99 -78% ✓ Activates in Türkiye"), (True, True, 1.09, 4.99))
        self.assertIsNone(bolge.gamebillet("Add to cart $1.09").tr)

    def test_wingamestore(self):
        f = bolge.wingamestore
        self.assertEqual(f("Yes No SCP -25 % $ 9.99 $ 7.49 Sale Add to Cart Region restrictions Will not activate within Turkey"), (False, True, 7.49, 9.99))
        self.assertEqual(f("Yes No Kingdom of Cards $ 11.99 Not Available Region restrictions Activates within Turkey"), (True, False, 11.99, 11.99))
        self.assertEqual(f("Yes No A Way Out $ 29.99 Back Order Region restrictions Activates within Turkey")[:2], (True, False))
        self.assertEqual(f("Overcooked! 2 -22 % $ 24.99 $ 19.49 Sold Out for Now Region restrictions Activates within Turkey")[:3], (True, False, 19.49))
        self.assertTrue(f("Monstafish $ 3.99 Add to Cart Provided as Direct Download Release Date").tr)

    def test_gamersgate(self):
        self.assertEqual(bolge.gamersgate("No Man's Sky ₺3252.98 ₺1301.41 Add to cart Platform PC Activates in Turkey Show regions"), (True, True, 1301.41, 3252.98))
        self.assertEqual(bolge.gamersgate("GamersGate - Buy and download games now! You need to")[:2], (False, False))

    def test_allyouplay(self):
        f = bolge.allyouplay
        self.assertEqual(f("54% tasarruf et ₺4.389,06 ₺2.019,22 Şu anda tükendi :( Türkiye ülkesinde etkinleştirilir Ülke"), (True, False, 2019.22, 4389.06))
        self.assertEqual(f("tasarruf et ₺2.329,76 ₺465,41 Anında teslimat mevcut! Türkiye ülkesinde etkinleştirilir Ülke"), (True, True, 465.41, 2329.76))
        self.assertIsNone(f("₺465,41 Anında teslimat mevcut!").tr)


class ListeTest(unittest.TestCase):
    def test_allyouplay_kendi_kutusunun_fiyatini_okur(self):
        from providers.allyouplay import AllyouplayProvider
        def k(ad, now, old="", btn=True):
            return (f'<h3><a href="/tr/pc/{ad}" class="line-clamp-2">{ad}</a></h3><span class="line-through">{old}</span><span class="text-lg font-extrabold tabular-nums">{now}</span>'
                    + (f'<button aria-label="Sepete ekle: {ad}">' if btn else "Stokta yok"))
        cards = AllyouplayProvider().parse_page(k("a", "₺465,41", "₺2.329,76") + k("b", "₺1.000,00") + k("c", "₺5,00", btn=False))
        self.assertEqual([(c["title"], c["price"], c["regular"], c["skip"]) for c in cards], [("a", 465.41, 2329.76, False), ("b", 1000.0, 1000.0, False), ("c", 5.0, 5.0, True)])

    def test_playstore_urun_kaydini_okur(self):
        from providers.playstore import read_product
        def s(stok, eski='<del class="discounted-price x"> 849,99<span class="t">TL</span> </del> <div class="current-price b"> 340,00<'):
            return eski + '<script type="application/ld+json">' + json.dumps({"@graph": [{"name": "Bannerlord", "@type": ["Product", "VideoGame"], "image": "g",
                "offers": {"price": "340.00", "priceCurrency": "TRY", "availability": "https://schema.org/" + stok}}]}) + "</script>"
        self.assertEqual(read_product(s("InStock")), ("Bannerlord", 340.0, 849.99, True, "g"))
        self.assertEqual(read_product(s("OutOfStock", ""))[1:4], (340.0, 340.0, False))
        self.assertIsNone(read_product("<html></html>"))

    def test_eneba_trde_etkinlesmeyen_atlanir(self):
        from providers.eneba import EnebaProvider
        def urun(slug, inc, stok=True):
            return {f"Product::{slug}": {"name": slug, "slug": slug, "countryInclusive": inc, "cheapestAuction": {"__ref": "Auction::" + slug}},
                    "Auction::" + slug: {"isInStock": stok, "isAddableToCart": True, 'price({"currency":"TRY"})': {"amount": 8215}}}
        page = '<script id="__APOLLO_STATE__" type="application/json">' + json.dumps({**urun("a", True), **urun("b", False), **urun("c", True, False)}) + "</script>"
        pr = EnebaProvider()
        cards = {c["title"]: c for c in pr.parse_page(page)}
        self.assertEqual([cards[k]["skip"] for k in "abc"], [False, True, True])
        self.assertEqual(cards["a"]["price"], 82.15)
        n, offers = pr._offers(list(cards.values()), set())
        self.assertEqual((n, len(offers)), (3, 1))

    def test_gamersgate_ve_gamebillet_kendi_kutusunun_fiyatini_okur(self):
        """Eski genel okuyucu bazen komşu ürünün fiyatını alıyordu (Frostpunk 2: The Surge 716 TL yerine 335 TL)."""
        from providers.gamebillet import GameBilletProvider
        from providers.gamersgate import GamersGateProvider
        def gg(n, sku, p, full=""):
            return (f'<div class="column catalog-item product--item" data-id="1" data-name="{n}" data-sku="{sku}" data-price="{p}" data-currency="TRY" '
                    f'data-url="/product/{n}/"><span>&#8378; {p}</span>{full}<button class="cart--add-button">Add to cart</button></div>')
        page = gg("a", "X", "925.88") + gg("b", "Y", "310.06", '<div class="catalog-item--full-price">&#8378; 1033.03</div>') + gg("c", "DLC-Z", "5.00")
        self.assertEqual([(c["price"], c["regular"], c["skip"]) for c in GamersGateProvider().parse_page(page)],
                         [(925.88, 925.88, False), (310.06, 1033.03, False), (5.0, 5.0, True)])
        def gb(n, now, old="", cart="addproducttocart"):
            return (f'<div class="grid-item grid-item--card clearfix"><a href="/{n}" title="Show details for {n}"></a><span class="current-price">{now}</span>'
                    f'{old}<a onclick="{cart}">x</a></div>')
        page = gb("hack-gu", "$4.33", '<del class="previous-price">$49.99</del>') + gb("yok", "$1,299.00", cart="")
        self.assertEqual([(c["price"], c["regular"], c["currency"], c["skip"]) for c in GameBilletProvider().parse_page(page)],
                         [(4.33, 49.99, "USD", False), (1299.0, 1299.0, "USD", True)])

    def test_voidu_stokta_olmayan_atlanir(self):
        from providers.voidu import VoiduProvider
        def kart(i, st, tr=True, sp=None):
            d = {"name": f"Oyun {i}", "price": "₺200.00", "price_raw": 200.0, "special_raw": sp, "stock_status_key": st,
                 "available_country": tr, "available_country_code": "TR", "href": f"https://www.voidu.com/en/product/x/{i}", "thumb": None}
            return "<div data-product='" + json.dumps(d) + "'>"
        cards = VoiduProvider().parse_page(kart(1, "in_stock", sp=20.0) + kart(2, "out_of_stock") + kart(3, "in_stock", False))
        self.assertEqual([(c["price"], c["regular"], c["skip"]) for c in cards], [(20.0, 200.0, False), (200.0, 200.0, True), (200.0, 200.0, True)])


class SteamUcretsizTest(unittest.TestCase):
    def test_ucretsiz_oyunda_ek_paket_fiyati_alinmaz(self):
        from providers.steam import parse_search_rows
        row = '<a href="x" data-ds-appid="730"><span class="title">Counter-Strike 2</span><div data-price-final="1499"><div class="discount_final_price{}">{}</div></div></a>'
        self.assertEqual(parse_search_rows(row.format(" free", "Free")), [(730, "Counter-Strike 2", 0, 0)])
        self.assertEqual(parse_search_rows(row.format("", "$14.99"))[0][2], 1499)


class DenetimTest(unittest.TestCase):
    def test_yalniz_trde_gecerli_teklif_siteye_cikar_ve_fiyat_duzelir(self):
        class Http:
            def get_text(self, url):
                return {"u1": "Add to cart $5.00 Doesn't activate in Türkiye", "u2": "Add to cart $3.00 $6.00 Activates in Türkiye"}[url]
        eski, Storage.REGION_CHECK = Storage.REGION_CHECK, True
        try:
            with tempfile.TemporaryDirectory() as d, Storage(Path(d) / "a.db") as st:
                for g, url in (("d-a", "u1"), ("d-b", "u2")):
                    st.conn.execute("INSERT INTO games (id, slug, title) VALUES (?,?,?)", (g, g[2:], g))
                    for shop, price, u in ((61, 100, "s"), (20, 50, url)):
                        st.conn.execute("INSERT INTO offers (game_id, shop_id, store_slug, shop_title, price_try, regular_try, cut, url, orig_price, currency, fx_rate, updated_at)"
                                        " VALUES (?,?,?,?,?,?,0,?,?,'USD',10,'2026-12-29T00:00:00+00:00')", (g, shop, "x", str(shop), price, price, u, price / 10))
                out = Path(d) / "data" / "prices.json"
                read = lambda: {x[0]: (x[2], x[6]) for x in json.loads((out.parent / "arama.json").read_text(encoding="utf-8"))["games"]}
                st.export_json(out, country="TR", usd_try=10)
                self.assertEqual(read(), {"d-a": (100, 1), "d-b": (100, 1)})                 # doğrulanmamış anahtar görünmez
                s = bolge.check(st.conn, 1, http_factory=lambda gap: Http())["gamebillet"]
                self.assertEqual((s["uygun"], s["calismaz"], s["fiyat_duzeltildi"]), (1, 1, 1))
                st.export_json(out, country="TR", usd_try=10)
                self.assertEqual(read(), {"d-a": (100, 1), "d-b": (30, 2)})
                self.assertEqual(bolge.pending(st.conn, 20), [])                              # ikinci turda yeniden okunmaz
        finally:
            Storage.REGION_CHECK = eski


class SahipsizTeklifTest(unittest.TestCase):
    def test_oyun_kaydi_olmayan_teklif_birlestirmeyi_cokertmez(self):
        with tempfile.TemporaryDirectory() as d, Storage(Path(d) / "a.db") as st:
            st.conn.execute("INSERT INTO games (id, slug, title) VALUES ('d-witcher-3-wild-hunt', 'w', 'The Witcher 3: Wild Hunt')")
            for g, shop in (("d-witcher-3-wild-hunt", 61), ("d-witcher-3", 20)):
                st.conn.execute("INSERT INTO offers (game_id, shop_id, store_slug, price_try, regular_try, updated_at) VALUES (?,?,'x',10,10,'2026-12-29')", (g, shop))
            st.regroup((61,))
            self.assertEqual([r[0] for r in st.conn.execute("SELECT game_id FROM offers")], ["d-witcher-3-wild-hunt"] * 2)

    def test_kart_adi_resmi_magazadan_gelir(self):
        with tempfile.TemporaryDirectory() as d, Storage(Path(d) / "a.db") as st:
            st.conn.execute("INSERT INTO games (id, slug, title) VALUES ('d-hogwarts-legacy', 'h', 'Hogwarts Legacy Deluxe Edition')")
            for shop, label in ((20, "Hogwarts Legacy Deluxe Edition"), (61, "Hogwarts Legacy")):
                st.conn.execute("INSERT INTO offers (game_id, shop_id, store_slug, label, price_try, regular_try, updated_at) "
                                "VALUES ('d-hogwarts-legacy',?,'x',?,10,10,'2026-12-29')", (shop, label))
            st.regroup((61,))
            self.assertEqual(dict(st.conn.execute("SELECT id, title FROM games")), {"d-hogwarts-legacy": "Hogwarts Legacy",
                                                                                    "d-hogwarts-legacy-deluxe": "Hogwarts Legacy Deluxe Edition"})
            self.assertEqual(dict(st.conn.execute("SELECT shop_id, game_id FROM offers")), {61: "d-hogwarts-legacy", 20: "d-hogwarts-legacy-deluxe"})
            self.assertEqual(st.regroup((61,)), 0)                            # ikinci çalıştırma yeniden birleştirmez

    def test_temel_oyun_complete_kartindan_ayrilir(self):
        """2026-12-29: "BioShock Infinite" anahtarı (108 TL), Complete Edition kartının en ucuz fiyatı görünüyordu."""
        with tempfile.TemporaryDirectory() as d, Storage(Path(d) / "a.db") as st:
            st.conn.execute("INSERT INTO games (id, slug, title) VALUES ('d-bioshock-infinite', 'b', 'BioShock Infinite Complete Edition')")
            for shop, label, price in ((35, "BioShock Infinite Complete Edition", 883), (1204, "BioShock Infinite Steam Key GLOBAL", 108)):
                st.conn.execute("INSERT INTO offers (game_id, shop_id, store_slug, label, price_try, regular_try, updated_at) "
                                "VALUES ('d-bioshock-infinite',?,'x',?,?,?,'2026-12-29')", (shop, label, price, price))
            st.regroup((61, 35))
            self.assertEqual(dict(st.conn.execute("SELECT game_id, price_try FROM offers")), {"d-bioshock-infinite-complete": 883, "d-bioshock-infinite": 108})

    def test_kisa_ad_baska_surume_baglanmaz(self):
        with tempfile.TemporaryDirectory() as d, Storage(Path(d) / "a.db") as st:
            for gid, title, shop in (("d-home-design-3d-vr", "Home Design 3D VR", 61), ("d-home-design-3d", "Home Design 3D", 24)):
                st.conn.execute("INSERT INTO games (id, slug, title) VALUES (?,?,?)", (gid, gid, title))
                st.conn.execute("INSERT INTO offers (game_id, shop_id, store_slug, label, price_try, regular_try, updated_at) "
                                "VALUES (?,?,'x',?,10,10,'2026-12-29')", (gid, shop, title))
            self.assertEqual(st.regroup((61,)), 0)
