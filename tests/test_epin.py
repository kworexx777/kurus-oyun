"""E-pin modülü testleri: başlık çözümleme, gruplama/TL, eski fiyat, demo, build gizliliği, HTML kaynağı."""
from __future__ import annotations

import json
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from epin.catalog import classify, detect_region, load_products, parse_amount, signature
from epin.autoconf import discover_pages, region_from_url
from epin.discover import find_product_links
from epin.engine import build_document, demo_offers, run
from epin.parse import extract
from epin.sources import EpinOffer, HtmlSource, ManualSource
from core.webhttp import WebError
from tests.helpers import TempDirTestCase

P = load_products()


ART_NO_INFO = {"clash_royale", "black_desert", "minecraft", "steam_cuzdan", "ea_fc", "honor_of_kings"}      # bugün hiçbir mağazada teklifi olmayan ürünler

class FakeFX:
    usd_try = 40.0

    def to_try(self, amount, currency):
        return round(amount * {"USD": 40.0, "EUR": 44.0}[currency], 2), 1.0


class FakeSettings:
    fx_ttl_hours, fx_rate_field, usd_try_fallback = 6.0, "ForexSelling", 40.0

    def __init__(self, root: Path):
        self.root = root

    def path(self, name):
        return self.root / "fx.json"


class TestClassify(unittest.TestCase):
    def check(self, title, slug, amount, hint=None):
        hit = classify(title, P, hint)
        self.assertIsNotNone(hit, title)
        self.assertEqual((hit[0].slug, hit[1]), (slug, amount), title)

    def test_titles(self):
        self.check("Valorant 1000 VP TR", "valorant", 1000)
        self.check("VALORANT Points 11.000 VP Global", "valorant", 11000)
        self.check("Roblox 800 Robux Gift Card", "roblox", 800)
        self.check("PUBG Mobile 300+25 UC", "pubg_mobile", 325)
        self.check("PUBG Mobile 1.800 UC (Türkiye)", "pubg_mobile", 1800)
        self.check("League of Legends 1380 RP", "lol", 1380)
        self.check("LoL 575 Riot Points TR", "lol", 575)
        self.check("Free Fire 520 Diamonds", "free_fire", 520)
        self.check("Mobile Legends 86 Diamonds", "mobile_legends", 86)
        self.check("Fortnite 1000 V-Bucks", "fortnite", 1000)

    def test_hint_makes_game_word_optional(self):
        self.check("1000 VP Kodu", "valorant", 1000, hint="valorant")
        self.check("Robux 400", "roblox", 400, hint="roblox")

    def test_non_epin_rejected(self):
        self.assertIsNone(classify("Valorant Gift Box Skin Bundle", P))
        self.assertIsNone(classify("Elden Ring Steam Key", P))
        self.assertIsNone(classify("Roblox Premium Üyelik", P))

    def test_game_names_do_not_cross(self):
        # Riot Points (LoL) başlığı Valorant sayılmaz; "points" sözcüğü tek başına ürün seçtirmez
        hit = classify("League of Legends 1380 Riot Points", P)
        self.assertEqual(hit[0].slug, "lol")

    def test_helpers(self):
        self.assertEqual(parse_amount("1.380"), 1380)
        self.assertEqual(parse_amount("1,380"), 1380)
        self.assertIsNone(parse_amount("5.5"))
        self.assertEqual(detect_region("Valorant 1000 VP TR"), "TR")
        self.assertEqual(detect_region("Roblox 800 Robux Global"), "Global")
        self.assertEqual(detect_region("Roblox 800 Robux", "EU"), "EU")


class TestDocument(unittest.TestCase):
    now = datetime(2026, 12, 15, tzinfo=timezone.utc)

    def offer(self, shop, price, amount=1000, cur="TRY", region="TR", updated="2026-12-14", prod="valorant"):
        return EpinOffer(prod, amount, shop.lower(), shop, price, cur, "https://x.test/" + shop, region, None, updated)

    def doc(self, offers, **kw):
        return build_document(offers, P, FakeFX(), now=self.now, **kw)

    def test_groups_sorted_cheapest_first(self):
        d = self.doc([self.offer("A", 400), self.offer("B", 350), self.offer("C", 380), self.offer("A", 100, amount=475)])
        v = d["products"][0]
        self.assertEqual([x["amount"] for x in v["denoms"]], [475, 1000])
        self.assertEqual([o["shop"] for o in v["denoms"][1]["offers"]], ["B", "C", "A"])

    def test_currency_conversion_and_garbage(self):
        d = self.doc([self.offer("A", 10, cur="USD"), self.offer("B", 0.0001), self.offer("C", 999999)])
        offs = d["products"][0]["denoms"][0]["offers"]
        self.assertEqual([(o["shop"], o["price_try"]) for o in offs], [("A", 400.0)])
        self.assertEqual(d["rejected"]["saçma_fiyat"], 2)

    def test_stale_dropped(self):
        old = (self.now - timedelta(days=30)).strftime("%Y-%m-%d")
        d = self.doc([self.offer("A", 400, updated=old), self.offer("B", 410)])
        self.assertEqual(d["offer_count"], 1)
        self.assertEqual(d["rejected"]["eski"], 1)

    def test_same_shop_same_region_keeps_cheapest_but_regions_kept_apart(self):
        d = self.doc([self.offer("A", 400), self.offer("A", 380), self.offer("A", 500, region="EU")])
        offs = d["products"][0]["denoms"][0]["offers"]
        self.assertEqual(sorted((o["region"], o["price_try"]) for o in offs), [("EU", 500.0), ("TR", 380.0)])

    def test_regular_never_below_price(self):
        o = self.offer("A", 400)
        o.regular = 300.0
        self.assertEqual(self.doc([o])["products"][0]["denoms"][0]["offers"][0]["regular_try"], 400.0)

    def test_demo_flag_and_content(self):
        d = build_document(demo_offers(), P, None, demo=True)
        self.assertTrue(d["demo"])
        self.assertGreaterEqual(len(d["products"]), 5)


class TestSources(TempDirTestCase):
    def test_manual_validation(self):
        f = self.tmp_path / "m.json"
        f.write_text(json.dumps({"offers": [
            {"product": "valorant", "amount": 1000, "shop": "Dükkan", "price": 399.9, "url": "https://x.test/"},
            {"product": "yok", "amount": 1, "shop": "X", "price": 1},
            {"product": "roblox", "amount": 800, "shop": "X", "price": -5},
            {"product": "roblox", "amount": "abc", "shop": "X", "price": 5}]}), encoding="utf-8")
        ms = ManualSource(f, P)
        self.assertEqual(len(ms.load()), 1)
        self.assertEqual(ms.skipped, 3)

    def test_run_manual_only_writes_file_and_skips_disabled_stores(self):
        (self.tmp_path / "epin_manuel.json").write_text(json.dumps([
            {"product": "pubg_mobile", "amount": 660, "shop": "Dükkan", "price": 350, "region": "TR",
             "updated": datetime.now(timezone.utc).strftime("%Y-%m-%d")}]), encoding="utf-8")
        (self.tmp_path / "epin_magazalar.json").write_text(json.dumps({"stores": [
            {"slug": "kapali", "enabled": False, "pages": [{"product": "valorant", "url": "https://yok.invalid/"}]}]}), encoding="utf-8")
        rep = run(FakeSettings(self.tmp_path), data_dir=self.tmp_path)
        self.assertEqual((rep["saved"], rep["products"], rep["stores"]), (1, 1, {}))
        doc = json.loads((self.tmp_path / "epin.json").read_text(encoding="utf-8"))
        self.assertFalse(doc["demo"])

    def test_html_source_parses_listing_with_hint(self):
        page = "".join(
            f'<div class="c"><a href="https://shop.test/urun/vp-{n}">Valorant {n} VP</a><span>₺{n * 0.4:.2f}</span></div>'
            for n in (475, 1000, 2050, 3650, 5350))

        class FakeHttp:
            def get_text(self, url, headers=None):
                return page

        src = HtmlSource({"slug": "shop", "name": "Shop", "region": "TR",
                          "pages": [{"product": "valorant", "url": "https://shop.test/vp", "max_pages": 1}]}, P, http=FakeHttp())
        got = sorted((o.amount, o.price) for o in src.fetch())
        self.assertEqual([a for a, _ in got], [475, 1000, 2050, 3650, 5350])
        self.assertEqual(got[1], (1000, 400.0))

    def test_failing_store_does_not_break_run(self):
        (self.tmp_path / "epin_magazalar.json").write_text(json.dumps({"stores": [
            {"slug": "bozuk", "enabled": True, "pages": [{"product": "roblox", "url": "https://bozuk.test/"}]}]}), encoding="utf-8")

        class Boom:
            def get_text(self, *a, **k):
                raise OSError("bağlantı yok")

        rep = run(FakeSettings(self.tmp_path), data_dir=self.tmp_path, http=Boom())
        self.assertIn("bağlantı yok", rep["stores"]["bozuk"]["error"])
        self.assertTrue((self.tmp_path / "epin.json").exists())


FIX = Path(__file__).parent / "fixtures"


class TestParse(unittest.TestCase):
    def read(self, name):
        return (FIX / name).read_text(encoding="utf-8")

    def test_text_block_mode_vatangame_like(self):
        r = {o["amount"]: o for o in extract(self.read("epin_vatangame_like.html"), "https://x.test/vp", P, "valorant")}
        self.assertEqual({a: (o["price"], o["regular"]) for a, o in r.items()},
                         {115: (40.5, 54.0), 375: (115.2, 120.0), 825: (240.0, 250.0), 1700: (480.0, 500.0),
                          2925: (816.0, 850.0), 4325: (1180.8, 1230.0), 7250: (1996.8, 1996.8), 8900: (2352.0, 2450.0)})
        self.assertNotIn(1000, r)                    # "1000 VP" yalnızca açıklama metninde geçiyor
        self.assertTrue(all(o["url"] == "https://x.test/vp" for o in r.values()))

    def test_yabanci_kartin_fiyati_turkiye_kartina_karismaz(self):
        kart = lambda ad, fiyat: f"<div><h3>Google Play Hediye Kartı {ad}</h3><div>Stokta Var</div><div>₺ {fiyat}</div></div>"      # noqa: E731
        m = kart("Türkiye 50 TL", "50,50") + kart("Türkiye 100 TL", "101,00") + "<div>Brezilya</div>" + kart("Brezilya 10 BRL", "98,17")
        for tr_only in (False, True):
            r = {o["amount"]: o["price"] for o in extract(m, "https://x.test/google-play", P, "google_play", tr_only=tr_only)}
            self.assertEqual(r, {50: 50.5, 100: 101.0})

    def test_dugmeden_sonraki_urun_eski_fiyat_sayilmaz(self):
        m = "".join(f"<div>{ad}</div><div>{fiyat} ₺</div><div>Satın Al</div>" for ad, fiyat in (("30 Delta Coins", "20,25"), ("Echo Supplies", "23,82"), ("60 Delta Coins", "40,67"), ("Echo Supplies - Advanced", "71,47")))
        r = {o["amount"]: (o["price"], o["regular"]) for o in extract(m, "https://x.test/delta", P, "delta_force")}
        self.assertEqual(r, {30: (20.25, 20.25), 60: (40.67, 40.67)})

    def test_link_card_mode_oyunfor_like(self):
        r = extract(self.read("epin_oyunfor_like.html"), "https://www.oyunfor.com/riot-games/valorant-point-vp", P, "valorant")
        got = {o["amount"]: (o["price"], o["regular"], o["url"]) for o in r}
        self.assertEqual(got[825], (237.5, 250.0, "https://www.oyunfor.com/riot-games/valorant-point-vp/riot-cash-250-try-valorant-point"))
        self.assertEqual(sorted(got), [825, 1700])   # Wild Rift ve mouse kartları alınmaz

    def test_script_text_ignored_and_no_hint_needs_game_name(self):
        self.assertEqual(extract("<script>x='999 VP 1.00 ₺'</script><p>nothing</p>", "https://x.test", P, "valorant"), [])
        self.assertEqual(extract("<div>1000 VP</div><div>400 ₺</div>", "https://x.test", P, None), [])
        self.assertEqual(len(extract("<div>1000 VP</div><div>400 ₺</div>", "https://x.test", P, "valorant")), 1)

    def test_aciklama_cumlesi_paket_sanilmaz(self):
        """29.12.2026: VatanGame'in yazısından 45 ve 800 Robux, Foxepin'in sorusundan 1350 RP "paket" olarak siteye çıkmıştı."""
        kart = "<div>Roblox 50 Robux</div><div>50 Robux olarak yüklenir.</div><div>Stokta Var</div><div>44.49 ₺</div><button>Sepete Ekle</button>"
        yazi = ("<p>* Örneğin 800 Robux için 1.000 Robux paketi almak 480,40 ₺ tutarken,</p><p>hem 45 Robux fazla hem 54,40 ₺ ucuz.</p>"
                "<table><tr><td>15.000 Robux</td><td>7.200,00 ₺</td></tr></table>")
        r = extract(kart + yazi, "https://x.test/robux", P, "roblox")
        self.assertEqual([(o["amount"], o["price"]) for o in r], [(50, 44.49)])
        soru = "<div>1350 RP değerindeki bir içerik için 460 RP yeterli mi?</div><div>120 ₺</div>"
        self.assertEqual(extract(soru, "https://x.test/rp", P, "lol"), [])
        self.assertIsNone(classify("56 Elmas Kupon", P, "mobile_legends"))

    def test_ekranda_gorunen_kart_gecerlidir(self):
        self.assertEqual(classify("60 PUBG Mobil UC Unknown Cash", P, "pubg_mobile")[1], 60)
        kart = ('<a href="/cp-80">Cod Mobile 80 Cp + 8 Bonus <b>55,00 TL</b></a><a href="javascript:;">Stokta Yok</a>'
                '<a href="/cp-400">Cod Mobile 400 Cp + 60 Bonus <b>275,00 TL</b></a><a href="javascript:;">Sepete Ekle</a>')
        self.assertEqual({o["amount"]: o["stock"] for o in extract(kart, "https://x.test/cod-mobile", P, "cod_mobile")}, {80: False, 400: True})
        ld = [{"@type": "Product", "name": f"{n} TL Razer Gold", "offers": {"@type": "Offer", "price": f, "priceCurrency": "TRY", "availability": "InStock"}}
              for n, f in ((10, 9.96), (25, 24.9), (50, 49.79))]
        ekran = "".join(f"<div>{n} TL Razer Gold</div><div>{n},00 TL</div>" for n in (10, 25)) + "<div>50 TL Razer Gold</div><div>₺49,<span> 79</span></div>"
        self.assertEqual(extract("<div>Valorant 825 VP</div><div>237 <span>,50</span> ₺</div><div>250,00 ₺</div>", "https://x.test/vp", P, "valorant")[0]["price"], 237.5)
        ekran += "<div>PASS</div><div>49,00 TL</div>"             # üyelere özel fiyat alınmaz
        r = extract('<script type="application/ld+json">' + json.dumps(ld) + "</script>" + ekran, "https://x.test/razer-gold", P, "razer_gold")
        self.assertEqual({o["amount"]: o["price"] for o in r}, {10: 10.0, 25: 25.0, 50: 49.79})

    def test_indirim_orani_fiyata_yapismaz(self):
        """Klasgame: indirimli fiyat yerine üstü çizili fiyat alınıyordu; "Haber ver" yazısı da stok yok sanılıyordu."""
        ld, ekran = [], ""
        for n, eski, yeni in ((375, "138,00", 115.0), (825, "319,20", 240.0), (1700, "580,80", 480.0)):
            ld.append({"@type": "Product", "name": f"Valorant {n} VP", "offers": {"@type": "Offer", "price": yeni, "priceCurrency": "TRY", "availability": "InStock"}})
            ekran += (f"<h3>Valorant {n} VP</h3><p>{n} Valorant Points</p><p>Haber ver</p><p>Platform PC</p><p>Bölge</p><p>Stok</p>"
                      f"<div>{eski} ₺ % 25</div><div>{int(yeni)},00 ₺</div><a>Hemen Al</a>")
        r = extract('<script type="application/ld+json">' + json.dumps(ld) + "</script>" + ekran, "https://x.test/valorant", P, "valorant")
        self.assertEqual({o["amount"]: (o["price"], o["stock"]) for o in r}, {375: (115.0, True), 825: (240.0, True), 1700: (480.0, True)})

    def test_magaza_bakiyesi_etiketlenir_tek_tarafta_kalan_alinmaz(self):
        def kart(ad, fiyat):
            return {"@type": "Product", "name": ad, "offers": {"@type": "Offer", "price": fiyat, "priceCurrency": "TRY", "availability": "InStock"}}
        ld = [kart("Brawl Stars 30 Elmas - Google Play", 45.4)] + [kart(f"Brawl Stars {n} Elmas - {m}", f) for n, f in ((80, 110), (170, 221), (360, 445))
                                                                  for m in ("Google Play", "Apple Store")]
        r = extract('<script type="application/ld+json">' + json.dumps(ld) + "</script>", "https://x.test/brawl-stars", P, "brawl_stars")
        self.assertEqual(sorted((o["amount"], o["note"]) for o in r), [(80, "Google Play"), (170, "Google Play"), (360, "Google Play")])

    def test_sanity_drops_absurd_unit_price(self):
        rows = "".join(f"<div>{a} VP</div><div>{a * 0.4:.2f} ₺</div>" for a in (500, 1000, 2000, 4000))
        rows += "<div>1000 VP</div><div>9999.00 ₺</div>"           # aynı miktar, tutarsız fiyat: tekrar sayısı eşit -> ilk (doğru) kazanır
        r = {o["amount"]: o["price"] for o in extract(rows, "https://x.test", P, "valorant")}
        self.assertEqual(r[1000], 400.0)

    def test_discovery_finds_product_links(self):
        home = ('<a href="/riot-games/valorant-point-vp">Valorant VP</a><a href="/mobil-oyunlar/pubg-mobile-uc">PUBG Mobile UC</a>'
                '<a href="https://other.test/valorant">Valorant</a><a href="/blog/x">Blog</a>'
                '<a href="/web-tabanli-oyunlar/roblox-robux-gift-card">Roblox</a>')
        got = find_product_links(home, "https://www.oyunfor.com/", P)
        self.assertEqual(got["valorant"], ["https://www.oyunfor.com/riot-games/valorant-point-vp"])
        self.assertIn("https://www.oyunfor.com/mobil-oyunlar/pubg-mobile-uc", got["pubg_mobile"])
        self.assertIn("roblox", got)
        self.assertNotIn("lol", got)


NEXT = ('<html><body><div id="__next"></div><script id="__NEXT_DATA__" type="application/json">'
        + json.dumps({"props": {"pageProps": {"products": [
            {"name": "Valorant 475 VP", "salePrice": 190.5, "oldPrice": 200, "slug": "/urun/vp-475"},
            {"name": "Valorant 1000 VP", "price": "399,90", "slug": "/urun/vp-1000"},
            {"name": "Valorant 2050 VP", "price": 800, "slug": "/urun/vp-2050"},
            {"name": "Valorant Skin Bundle", "price": 1500},
            {"name": "Elden Ring", "price": 900}]}}})
        + '</script></body></html>')
LD = ('<script type="application/ld+json">' + json.dumps({"@type": "Product", "name": "Roblox 800 Robux",
      "offers": {"@type": "Offer", "price": "299.00", "priceCurrency": "TRY"}}) + '</script>')


class TestJsonAndAuto(TempDirTestCase):
    def test_next_data_and_json_ld(self):
        r = {o["amount"]: o for o in extract(NEXT, "https://spa.test/valorant", P, "valorant")}
        self.assertEqual(sorted(r), [475, 1000, 2050])
        self.assertEqual((r[475]["price"], r[475]["regular"], r[1000]["price"]), (190.5, 200.0, 399.9))
        self.assertEqual(r[475]["url"], "https://spa.test/urun/vp-475")
        self.assertEqual(extract(LD, "https://x.test/r", P, "roblox")[0]["price"], 299.0)

    def test_region_from_url(self):
        self.assertEqual(region_from_url("https://a.test/oyunlar/valorant-vp-eu"), "EU")
        self.assertEqual(region_from_url("https://a.test/pubg-mobile-uc-global"), "Global")
        self.assertEqual(region_from_url("https://a.test/valorant-vp-na-north-america"), "NA")
        self.assertEqual(region_from_url("https://a.test/valorant-vp"), "")

    def _http(self):
        V = (FIX / "epin_vatangame_like.html").read_text(encoding="utf-8")
        home = ('<a href="/oyunlar/valorant-vp">Valorant VP (TR)</a><a href="/oyunlar/valorant-vp-eu">Valorant VP (EU)</a>'
                '<a href="/oyunlar/roblox">Roblox</a><a href="/blog">Blog</a><a href="/oyunlar/lol-rp">League of Legends RP</a>')
        import re
        EU = re.sub(r"(\d+)([.,])(\d\d) ₺", lambda m: f"{int(m.group(1)) + 7}{m.group(2)}{m.group(3)} ₺", V)   # EU: farklı fiyatlar
        pages = {"https://m.test/": home, "https://m.test/oyunlar/valorant-vp": V, "https://m.test/oyunlar/valorant-vp-eu": EU,
                 "https://m.test/oyunlar/roblox": "<p>Roblox yakında</p>", "https://m.test/oyunlar/lol-rp": "<p>boş</p>"}
        calls = []

        class H:
            def get_text(self, url, headers=None):
                calls.append(url)
                return pages[url]

        return H(), calls

    def test_discover_validates_candidates(self):
        http, _ = self._http()
        pages = discover_pages({"slug": "m", "ana_sayfa": "https://m.test/"}, P, http)
        self.assertEqual([(x["product"], x.get("region")) for x in pages], [("valorant", None), ("valorant", "EU")])  # roblox/lol okunamadı -> yazılmadı

    def test_default_only_tr_regions(self):
        """Varsayılan: yalnızca TR/Global; adresi EU olan sayfa hiç indirilmez."""
        (self.tmp_path / "epin_magazalar.json").write_text(json.dumps({"stores": [
            {"slug": "m", "name": "M", "enabled": True, "otomatik": True, "ana_sayfa": "https://m.test/", "pages": []}]}), encoding="utf-8")
        http, calls = self._http()
        rep = run(FakeSettings(self.tmp_path), data_dir=self.tmp_path, http=http)
        self.assertEqual(rep["stores"]["m"]["discovered"], 1)
        self.assertNotIn("https://m.test/oyunlar/valorant-vp-eu", calls)

    def test_run_autoconfigures_and_persists(self):
        (self.tmp_path / "epin_magazalar.json").write_text(json.dumps({"bolgeler": ["TR", "EU", "NA", "Global"], "stores": [
            {"slug": "m", "name": "M", "enabled": True, "otomatik": True, "ana_sayfa": "https://m.test/", "pages": []}]}), encoding="utf-8")
        http, calls = self._http()
        rep = run(FakeSettings(self.tmp_path), data_dir=self.tmp_path, http=http)
        self.assertEqual(rep["stores"]["m"]["discovered"], 2)
        self.assertGreater(rep["saved"], 5)
        cfg = json.loads((self.tmp_path / "epin_magazalar.json").read_text(encoding="utf-8"))["stores"][0]
        self.assertEqual(len(cfg["pages"]), 2)
        self.assertTrue(cfg["kesfet"])
        n = len(calls)
        calls.clear()
        run(FakeSettings(self.tmp_path), data_dir=self.tmp_path, http=http)       # ikinci çalıştırma keşif yapmaz
        self.assertNotIn("https://m.test/", calls)
        self.assertEqual(len(calls), 2)
        self.assertGreater(n, 2)

    def test_two_stores_run_in_parallel_and_one_failure_isolated(self):
        (self.tmp_path / "epin_magazalar.json").write_text(json.dumps({"stores": [
            {"slug": "a", "name": "A", "enabled": True, "pages": [{"product": "valorant", "url": "https://a.test/v"}]},
            {"slug": "b", "name": "B", "enabled": True, "pages": [{"product": "valorant", "url": "https://b.test/v"}]}]}), encoding="utf-8")
        V = (FIX / "epin_vatangame_like.html").read_text(encoding="utf-8")

        class H:
            def get_text(self, url, headers=None):
                if "b.test" in url:
                    raise OSError("b çöktü")
                return V

        rep = run(FakeSettings(self.tmp_path), data_dir=self.tmp_path, http=H())
        self.assertGreater(rep["stores"]["a"]["offers"], 5)
        self.assertEqual(rep["stores"]["b"]["offers"], 0)
        self.assertIn("b çöktü", rep["stores"]["b"]["error"])


CF = "GET https://x.test/: HTTP 403 (site botu engellemiş olabilir) | yanıt: Just a moment... *{box-sizing:border-box}"


class TestProtectionAndFailures(TempDirTestCase):
    def cfg(self, stores):
        (self.tmp_path / "epin_magazalar.json").write_text(json.dumps({"stores": stores}), encoding="utf-8")

    def test_cloudflare_challenge_stops_store_and_disables_it(self):
        self.cfg([{"slug": "cf", "name": "CF", "enabled": True,
                   "pages": [{"product": "valorant", "url": "https://cf.test/a"}, {"product": "roblox", "url": "https://cf.test/b"}]}])
        calls = []

        class H:
            def get_text(self, url, headers=None):
                calls.append(url)
                raise WebError(CF, 403)

        rep = run(FakeSettings(self.tmp_path), data_dir=self.tmp_path, http=H())
        self.assertEqual(calls, ["https://cf.test/a"])                       # ikinci sayfaya hiç istek atılmadı
        self.assertIn("Cloudflare", rep["stores"]["cf"]["blocked"])
        saved = json.loads((self.tmp_path / "epin_magazalar.json").read_text(encoding="utf-8"))["stores"][0]
        self.assertFalse(saved["enabled"])
        self.assertIn("Cloudflare", saved["engelli"])
        calls.clear()
        run(FakeSettings(self.tmp_path), data_dir=self.tmp_path, http=H())    # kapalı mağazaya bir daha istek yok
        self.assertEqual(calls, [])

    def test_cloudflare_on_homepage_during_autoconf(self):
        self.cfg([{"slug": "cf", "name": "CF", "enabled": True, "otomatik": True, "ana_sayfa": "https://cf.test/", "pages": []}])

        class H:
            n = 0

            def get_text(self, url, headers=None):
                H.n += 1
                raise WebError(CF, 403)

        rep = run(FakeSettings(self.tmp_path), data_dir=self.tmp_path, http=H())
        self.assertEqual(H.n, 1)
        self.assertTrue(rep["stores"]["cf"]["blocked"])

    def test_two_consecutive_503_abort_store(self):
        self.cfg([{"slug": "s", "name": "S", "enabled": True, "pages": [
            {"product": "valorant", "url": "https://s.test/1"}, {"product": "valorant", "url": "https://s.test/2"},
            {"product": "roblox", "url": "https://s.test/3"}, {"product": "lol", "url": "https://s.test/4"}]}])
        calls = []

        class H:
            def get_text(self, url, headers=None):
                calls.append(url)
                raise WebError("GET s.test: HTTP 503", 503)

        rep = run(FakeSettings(self.tmp_path), data_dir=self.tmp_path, http=H())
        self.assertEqual(len(calls), 2)
        self.assertEqual(rep["stores"]["s"]["empty_pages"], [])              # ağ hatası "adres yanlış" sayılmaz
        self.assertIn("503", rep["stores"]["s"]["error"])
        self.assertFalse(rep["stores"]["s"]["blocked"])
        saved = json.loads((self.tmp_path / "epin_magazalar.json").read_text(encoding="utf-8"))["stores"][0]
        self.assertTrue(saved["enabled"])                                    # geçici hata: mağaza kapatılmaz

    def test_zero_offers_keeps_previous_epin_json(self):
        old = {"updated": "2026-12-15T00:00:00+00:00", "demo": False, "offer_count": 1, "products": [{"slug": "valorant"}]}
        (self.tmp_path / "epin.json").write_text(json.dumps(old), encoding="utf-8")
        self.cfg([{"slug": "s", "name": "S", "enabled": True, "pages": [{"product": "valorant", "url": "https://s.test/1"}]}])

        class H:
            def get_text(self, url, headers=None):
                raise WebError("GET s.test: HTTP 503", 503)

        rep = run(FakeSettings(self.tmp_path), data_dir=self.tmp_path, http=H())
        self.assertTrue(rep["kept_old"])
        self.assertEqual(json.loads((self.tmp_path / "epin.json").read_text(encoding="utf-8")), old)

    def test_keyboard_interrupt_does_not_hang(self):
        import threading
        import time as _t
        from unittest import mock
        self.cfg([{"slug": "slow", "name": "Slow", "enabled": True, "pages": [{"product": "valorant", "url": "https://slow.test/1"}]}])
        started = threading.Event()

        class H:
            def get_text(self, url, headers=None):
                started.set()
                _t.sleep(30)                                                 # takılan site
                return ""

        real_sleep = _t.sleep

        def interrupting_sleep(sec):
            if started.is_set() and threading.current_thread() is threading.main_thread():
                raise KeyboardInterrupt
            real_sleep(sec)

        t0 = _t.time()
        with mock.patch("epin.engine.time.sleep", interrupting_sleep):
            with self.assertRaises(KeyboardInterrupt):
                run(FakeSettings(self.tmp_path), data_dir=self.tmp_path, http=H())
        self.assertLess(_t.time() - t0, 5)                                   # 30 sn'lik istek beklenmedi


class TestCatalogV2(unittest.TestCase):
    def test_many_games_and_gift_cards(self):
        cases = {"Metin2 1000 Ejder Parası": ("metin2", 1000), "Brawl Stars 170 Gems": ("brawl_stars", 170),
                 "League of Legends Wild Rift 3500 Wild Cores": ("wild_rift", 3500), "PUBG PC 1000 G-Coin": ("pubg_pc", 1000),
                 "PUBG Mobile 660 UC": ("pubg_mobile", 660), "Rise Online 3000 World Cash": ("rise_online", 3000),
                 "EA SPORTS FC 26 1050 FC Points": ("ea_fc", 1050), "Minecraft 1720 Minecoins": ("minecraft", 1720),
                 "Steam Cüzdan Kodu 100 TL": ("steam_cuzdan", 100), "Google Play 50 TL Hediye Kodu": ("google_play", 50),
                 "Razer Gold 100 TL": ("razer_gold", 100), "App Store & iTunes 250 TL": ("app_store", 250)}
        for title, want in cases.items():
            hit = classify(title, P)
            self.assertIsNotNone(hit, title)
            self.assertEqual((hit[0].slug, hit[1]), want, title)

    def test_gift_card_false_positives_rejected(self):
        for t in ("PlayStation 5 Spider-Man 1.299 TL", "Elden Ring Steam 1.199 TL", "Steam oyunu 100 TL", "Xbox Series X 25.000 TL"):
            self.assertIsNone(classify(t, P), t)

    def test_gift_card_link_card_keeps_nominal(self):
        html = ('<a href="/steam-100-tl">Steam Cüzdan Kodu 100 TL <del>110,00 ₺</del> <b>97,50 ₺</b></a>'
                '<a href="/steam-250-tl">Steam Cüzdan Kodu 250 TL 262,00 ₺ 243,00 ₺</a>')
        r = {o["amount"]: o["price"] for o in extract(html, "https://x.test/", P, "steam_cuzdan")}
        self.assertEqual(r, {100: 97.5, 250: 243.0})

    def test_document_has_category_kind_and_store_summary(self):
        now = datetime(2026, 12, 15, tzinfo=timezone.utc)
        offs = [EpinOffer("steam_cuzdan", 100, "a", "A", 95.0, "TRY", "https://a.test/", "TR", None, "2026-12-14"),
                EpinOffer("valorant", 1000, "a", "A", 400.0, "TRY", "https://a.test/", "TR", None, "2026-12-14"),
                EpinOffer("valorant", 1000, "b", "B", 390.0, "TRY", "https://b.test/", "TR", None, "2026-12-14")]
        d = build_document(offs, P, None, now=now)
        by = {p["slug"]: p for p in d["products"]}
        self.assertEqual((by["steam_cuzdan"]["cat"], by["steam_cuzdan"]["kind"]), ("kart", "kart"))
        self.assertEqual((by["valorant"]["cat"], by["valorant"]["kind"]), ("pc", "bakiye"))
        self.assertEqual({s["shop"]: s["offers"] for s in d["stores"]}, {"A": 2, "B": 1})

    def test_catalog_growth_triggers_rediscovery_once(self):
        from epin.engine import _needs_autoconf
        cfg = {"enabled": True, "ana_sayfa": "https://m.test/", "pages": [{"product": "valorant", "url": "https://m.test/v"}]}
        sig = signature(P)
        self.assertTrue(_needs_autoconf(cfg, False, sig))                      # imza yok -> yeniden keşfet
        self.assertFalse(_needs_autoconf({**cfg, "urun_imza": sig}, False, sig))
        self.assertFalse(_needs_autoconf({**cfg, "sabit": True}, True, sig))   # elle sabitlenen mağaza dokunulmaz
        self.assertFalse(_needs_autoconf({**cfg, "otomatik": False}, True, sig))


class TestRediscoveryMergesPages(TempDirTestCase):
    def test_existing_pages_kept_and_new_game_added_and_signature_saved(self):
        V = (FIX / "epin_vatangame_like.html").read_text(encoding="utf-8")
        home = '<a href="/oyunlar/valorant-vp">Valorant VP</a><a href="/oyunlar/steam">Steam Cüzdan Kodu</a>'
        STEAM = "".join(f"<div>Steam Cüzdan Kodu {a} TL</div><div>{a * 1.05:.2f} ₺</div><div>{a * 0.97:.2f} ₺</div>" for a in (50, 100, 250))
        pages = {"https://m.test/": home, "https://m.test/oyunlar/valorant-vp": V, "https://m.test/oyunlar/steam": STEAM,
                 "https://m.test/eski": V}

        class H:
            def get_text(self, url, headers=None):
                return pages[url]

        (self.tmp_path / "epin_magazalar.json").write_text(json.dumps({"stores": [
            {"slug": "m", "name": "M", "enabled": True, "ana_sayfa": "https://m.test/",
             "pages": [{"product": "valorant", "url": "https://m.test/eski"}]}]}), encoding="utf-8")
        run(FakeSettings(self.tmp_path), data_dir=self.tmp_path, http=H())
        cfg = json.loads((self.tmp_path / "epin_magazalar.json").read_text(encoding="utf-8"))["stores"][0]
        urls = [p["url"] for p in cfg["pages"]]
        self.assertIn("https://m.test/eski", urls)                             # eski sayfa silinmedi
        self.assertIn("https://m.test/oyunlar/steam", urls)                    # yeni oyun eklendi
        self.assertEqual(cfg["urun_imza"], signature(load_products()))
        doc = json.loads((self.tmp_path / "epin.json").read_text(encoding="utf-8"))
        self.assertIn("steam_cuzdan", [p["slug"] for p in doc["products"]])


if __name__ == "__main__":
    unittest.main()


class EuroAmountRegression(unittest.TestCase):
    """VatanGame: 'Valorant Point 5 €' başlığındaki 5, VP miktarı sanılıyordu; gerçek miktar açıklamadaki 475 VP."""

    HTML = """<div class="urun"><h3>Valorant Point 5 €</h3>
      <p>475 VP olarak teslim edilir. Yalnızca Avrupa için geçerlidir. Epin Kodu - Anında Teslimat.</p>
      <span>280.00 ₺</span></div>
      <div class="urun"><h3>Valorant 475 VP TR</h3><p>Türkiye için geçerlidir</p><span>90.00 ₺</span></div>"""

    def test_euro_number_is_not_vp_amount(self):
        from epin.catalog import classify, load_products
        prods = load_products(None)
        self.assertIsNone(classify("Valorant Point 5 €", prods, "valorant"))
        self.assertIsNone(classify("Valorant Point 5 $", prods, "valorant"))
        self.assertEqual(classify("475 VP olarak teslim edilir", prods, "valorant")[1], 475)

    def test_no_five_vp_offer(self):
        from epin.catalog import load_products
        from epin.parse import extract
        offers = extract(self.HTML, "https://x.test/valorant", load_products(None), "valorant", "TRY")
        self.assertNotIn(5, [o["amount"] for o in offers])
        self.assertIn(475, [o["amount"] for o in offers])

    def test_region_detect(self):
        from epin.catalog import detect_region
        self.assertEqual(detect_region("475 VP olarak teslim edilir. Yalnızca Avrupa için geçerlidir.", "TR"), "EU")


    def test_robux_codes_are_unsure_unless_store_confirms_turkey(self):
        """2026-12-29: mağazalar Robux kodunun tam miktarı yalnızca dolar hesabına verdiğini yazıyor; Türkiye hesabı için kesin değildir."""
        from epin.parse import robux_for_tr
        from epin.sources import doubt
        tr = robux_for_tr("<p>255~ Robux değerinde bakiye kodu teslim edilir. Robux miktarı Türkiye bölgesi için belirtilmiştir.</p>"
                          "<p>500~ Robux değerinde bakiye kodu teslim edilir. Robux miktarı Türkiye bölgesi için belirtilmiştir.</p><p>500 Robux değerinde kod teslim edilir.</p>")
        self.assertEqual(tr, {255})
        self.assertEqual(doubt("roblox", 1000, "1000 Robux Global", "https://h.test/robux", {"product": "roblox"}, tr), "dolar")
        self.assertEqual(doubt("roblox", 255, "255 Robux", "https://h.test/robux", {}, tr), "")
        self.assertEqual(doubt("roblox", 1000, "1000 Robux", "https://h.test/top-up", {"kesin": True}, set()), "")
        self.assertEqual([doubt("roblox", a, "Robux", "https://h.test/r", {"kesin": [50, 100]}, set()) for a in (50, 200)], ["", "dolar"])
        self.assertEqual(doubt("delta_force", 60, "60 Delta Coins", "https://h.test/d", {"product": "delta_force", "supheli": "surum"}, set()), "surum")
        self.assertEqual(doubt("delta_force_mobile", 60, "60 Delta Coins Epin", "https://h.test/d", {"product": "delta_force", "supheli": "surum"}, set()), "")

    def test_unsure_cheaper_code_does_not_replace_sure_offer(self):
        from epin.engine import build_document
        from epin.sources import EpinOffer
        now = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
        ts = "2026-12-29T11:00:00+00:00"
        doc = build_document([EpinOffer("roblox", 1000, "k", "K", 462.33, "TRY", "https://k/list", "TR", None, ts, True),
                              EpinOffer("roblox", 2000, "k", "K", 925.0, "TRY", "https://k/list", "TR", None, ts, True),
                              EpinOffer("roblox", 1000, "k", "K", 400.0, "TRY", "https://k/kod", "TR", None, ts, True, "", "dolar")], P, None, now=now)
        d = next(p for p in doc["products"] if p["slug"] == "roblox")["denoms"]
        self.assertEqual([(x["amount"], [o["price_try"] for o in x["offers"]]) for x in d], [(1000, [462.33]), (2000, [925.0])])
        self.assertEqual(d[0]["offers"][0]["liste"], 1)                                   # iki paket aynı adreste: mağazada liste açılır
        self.assertEqual([u["sus"] for u in doc["uncertain"]], ["dolar"])

    def test_wrong_game_editions_and_foreign_pages(self):
        from epin.catalog import classify, detect_region, url_region
        self.assertIsNone(classify("Metin2006 25 EP", P))                                 # özel sunucu, resmî Metin2 değil
        self.assertEqual(classify("Metin2 300 Ejder Parası (EP)", P)[1], 300)
        self.assertEqual(url_region("https://k.test/mobile-legends/elmas-yukleme-servisi-phl"), "Diğer")
        self.assertEqual(detect_region("Valorant 1000 VP SAR"), "Diğer")
        self.assertEqual(classify("Delta Force 60 Delta Coins Epin", P)[0].slug, "delta_force_mobile")
        self.assertEqual(classify("Delta Force Garena 60 Coins", P)[0].slug, "delta_force_mobile")
        self.assertEqual(classify("Delta Force 60 Delta Coins", P)[0].slug, "delta_force")

    def test_pack_link_replaces_list_page(self):
        from epin.parse import _pack_links
        page = "https://h.test/urunler/robux"
        html = ('<a href="/urun/1000-robux-global">x</a><a href="/urun/1000-robux-global">y</a><a href="/urun/500-robux">a</a><a href="/urun/500-robux-global">b</a>'
                '<a href="https://baska.test/urun/800-robux">z</a><a href="/urun/600-60-robux">q</a>')
        self.assertEqual(_pack_links(html, page, P, "roblox"), {("roblox", 1000): "https://h.test/urun/1000-robux-global"})

    def test_offer_region_from_title_beats_page_label(self):
        """2026-12-29: sayfaya verilen "TR" etiketi, başlıktaki Avrupa/Rusya/Endonezya bilgisini eziyordu."""
        from epin.catalog import classify, offer_region, region_unsure
        def reg(p, title, url="https://m.test/tr/urunler/x", kind="bakiye"):
            return offer_region(p, kind, title, url, "TR")
        ml = "mobile_legends"
        self.assertEqual(reg(ml, "Mobile Legends EU 86 Elmas Stokta Var Avrupa ID Yükleme"), "EU")
        self.assertEqual(reg(ml, "Mobile Legends 240 Elmas Stokta Var Endonezya ID Yükleme"), "Diğer")
        self.assertEqual(reg(ml, "Mobile Legends Bang Bang 55 Elmas Kuponu (Global)"), "Global")
        self.assertEqual(reg(ml, "55 Elmas", "https://playsultan.com/tr/category/mobile-legends-ru"), "Diğer")
        self.assertEqual(reg("free_fire", "100+10 Elmas", "https://a.test/tr/urun/1 https://kabasakalonline.com/tr/free-fire/top-up-cis"), "Diğer")
        self.assertEqual(reg("free_fire", "TR/EU Free Fire 263 Elmas Stokta Var TR/EU"), "TR")
        self.assertEqual(reg(ml, "Mobile Legends 627 Elmas TR"), "TR")
        self.assertEqual(reg(ml, "Mobile Legends 24 Elmas"), "TR")
        self.assertEqual(reg("roblox", "Roblox 100 Robux Global"), "TR")                 # Roblox kodu her ülkede geçerli
        self.assertEqual(reg("xbox", "Xbox 100 TL Global", kind="kart"), "Global")
        self.assertTrue(region_unsure("free_fire", 100, "Free Fire 100 Elmas", "https://epinsultan.com/tr/category/free-fire-elmas"))
        self.assertFalse(region_unsure("free_fire", 100, "Free Fire 100 Elmas", "https://www.foxepin.com/urunler/free-fire/free-fire-elmas-tr-id-yuklet"))
        self.assertFalse(region_unsure("free_fire", 1350, "Free Fire 1350 Elmas", "https://h.test/free-fire"))
        self.assertIsNone(classify("Mobile Legends 100 Elmas (50+50)", P))               # hesap başına bir kez
        self.assertIsNone(classify("Mobile Legends 500 Elmas İLK İD YÜKLEME", P))
        self.assertIsNotNone(classify("PUBG Mobile 600+60 UC", P))


class TestQualityAndHistory(TempDirTestCase):
    """Şüpheli teklif işaretleme + fiyat geçmişi."""

    def _offers(self, extra=()):
        from epin.sources import EpinOffer
        now = "2026-12-19T10:00:00+00:00"
        out = []
        for amount, unit in ((475, 0.40), (1000, 0.38), (2050, 0.36), (3650, 0.35)):
            for i, shop in enumerate(("a", "b", "c")):
                out.append(EpinOffer("valorant", amount, shop, shop.upper(), round(amount * unit * (1 + 0.03 * i), 2), "TRY", "https://x/", "TR", None, now))
        return out + list(extra)

    def test_cheap_and_expensive_outliers_flagged_and_sorted_last(self):
        from datetime import datetime, timezone
        from epin.sources import EpinOffer
        now = "2026-12-19T10:00:00+00:00"
        bad = [EpinOffer("valorant", 1000, "z", "Z", 5.0, "TRY", "https://x/", "TR", None, now),          # 1000 VP 5 TL: tuzak/hata
               EpinOffer("valorant", 1000, "y", "Y", 4000.0, "TRY", "https://x/", "TR", None, now)]      # çok pahalı
        doc = build_document(self._offers(bad), P, None, now=datetime(2026, 12, 19, 11, tzinfo=timezone.utc))
        d = [x for x in doc["products"] if x["slug"] == "valorant"][0]["denoms"]
        offs = [x for x in d if x["amount"] == 1000][0]["offers"]
        self.assertEqual({o["shop"] for o in offs}, {"A", "B", "C"})                       # karşılaştırmaya girmezler
        self.assertEqual({(u["shop"], u["sus"]) for u in doc["uncertain"]}, {("Z", "ucuz"), ("Y", "pahali")})   # ama ayrı listelenirler

    def test_foreign_region_pack_is_uncertain(self):
        """Avrupa paketi (475 VP, ~2 kat birim fiyat) TR paketleriyle karışmamalı."""
        from datetime import datetime, timezone
        from epin.sources import EpinOffer
        now = "2026-12-19T10:00:00+00:00"
        tr = [EpinOffer("valorant", a, s, s, p, "TRY", "https://x/", "TR", None, now, True)
              for s in ("a", "b") for a, p in ((375, 115), (825, 240), (1700, 480), (2925, 816))]
        eu = EpinOffer("valorant", 475, "a", "a", 264.6, "TRY", "https://x/", "TR", None, now, True)
        doc = build_document(tr + [eu], P, None, now=datetime(2026, 12, 19, 11, tzinfo=timezone.utc))
        self.assertEqual([d["amount"] for d in doc["products"][0]["denoms"]], [375, 825, 1700, 2925])
        self.assertEqual([u["amount"] for u in doc["uncertain"]], [475])

    def test_other_region_in_address_is_not_tr(self):
        from epin.catalog import url_region
        self.assertEqual(url_region("https://www.durmaplay.com/valorant-2050-vp-tayland"), "Diğer")
        self.assertEqual(url_region("https://playsultan.com/tr/category/valorant-kanada-vp"), "Diğer")
        self.assertEqual(url_region("https://www.klasgame.com/valorant/point-all-regions/vp-poland"), "Diğer")
        for ok in ("https://www.durmaplay.com/valorant-points-375-vp-tr", "https://dijipin.com/tr-TR/roblox-robux", "https://m.test/en/pubg-mobile-uc"):
            self.assertEqual(url_region(ok), "")

    def test_every_product_has_official_https_art(self):
        import json
        from pathlib import Path
        art = json.loads((Path(__file__).resolve().parent.parent / "data" / "epin_gorseller.json").read_text(encoding="utf-8"))
        for slug in load_products():
            for u in (art[slug]["img"], art[slug]["hero"]):
                self.assertTrue(u.startswith("https://") or (Path(__file__).resolve().parent.parent / "web" / u).is_file(), slug)
                self.assertNotIn("apple.com/", u.replace("mzstatic", ""))         # Apple'ın kendi sunucusu çerez bırakıyor

    def test_every_product_has_info_and_safe_photos(self):
        from pathlib import Path
        from epin.engine import load_art
        art = load_art(Path(__file__).resolve().parent.parent / "data" / "epin_gorseller.json")
        for slug in load_products():
            info = art[slug].get("bilgi") or {}
            if slug in ART_NO_INFO:
                continue
            for k in ("hakkinda", "kullanim", "yayinci", "tur", "platform"):
                self.assertTrue(info.get(k), (slug, k))
            for pair in art[slug].get("foto", []):
                for u in pair:
                    self.assertTrue(u.startswith("https://"), slug)
                    self.assertNotIn("ytimg", u)                                      # YouTube görseli kullanılmaz (üçüncü taraf izleme)

    def test_out_of_stock_and_stale_never_first(self):
        from datetime import datetime, timezone
        from epin.sources import EpinOffer
        new, old = "2026-12-19T10:00:00+00:00", "2026-12-17T10:00:00+00:00"
        rows = [("tukendi", 90, new, False), ("eski", 95, old, True), ("stokta", 110, new, True), ("bilinmiyor", 105, new, None)]
        doc = build_document([EpinOffer("valorant", 375, s, s, p, "TRY", "https://x/", "TR", None, t, st) for s, p, t, st in rows], P, None,
                             now=datetime(2026, 12, 19, 11, tzinfo=timezone.utc))
        self.assertEqual([o["shop"] for o in doc["products"][0]["denoms"][0]["offers"]], ["stokta", "bilinmiyor", "eski", "tukendi"])

    def test_failed_store_keeps_last_known_prices_with_old_time(self):
        import json
        from datetime import datetime, timezone
        from epin.engine import previous_offers
        from epin.sources import EpinOffer
        t = "2026-12-19T10:00:00+00:00"
        now = datetime(2026, 12, 20, 11, tzinfo=timezone.utc)
        doc = build_document([EpinOffer("valorant", 375, s, s, 115, "TRY", "https://x/", "TR", None, t, True) for s in ("a", "b")], P, None, now=now)
        f = self.tmp_path / "epin.json"
        f.write_text(json.dumps(doc), encoding="utf-8")
        got = previous_offers(f, {"a"}, now)
        self.assertEqual([(o.shop_slug, o.updated) for o in got], [("a", t)])
        self.assertEqual(previous_offers(f, {"a"}, datetime(2026, 12, 25, tzinfo=timezone.utc)), [])

    def test_json_ld_stock_and_link_win_but_visible_price_is_used(self):
        from epin.parse import extract
        page = """<title>Google Play Kodu</title><script type="application/ld+json">{"@type":"Product","name":"Google Play","offers":{"@type":"AggregateOffer",
          "lowPrice":"25.95","offers":[{"@type":"Offer","name":"Google Play 25 TL","price":"25.95","priceCurrency":"TRY","availability":"https://schema.org/InStock","url":"/p/25"},
          {"@type":"Offer","name":"Google Play 50 TL","price":"50.93","priceCurrency":"TRY","availability":"https://schema.org/OutOfStock","url":"/p/50"},
          {"@type":"Offer","name":"Google Play 100 TL","price":"99.91","priceCurrency":"TRY","url":"/p/100"}]}}</script><div>Google Play 25 TL</div><div>25,00 TL</div>"""
        got = {o["amount"]: (o["price"], o["stock"], o["url"]) for o in extract(page, "https://m.test/google-play", P, "google_play")}
        self.assertEqual(got, {25: (25.0, True, "https://m.test/p/25"), 50: (50.93, False, "https://m.test/p/50"), 100: (99.91, None, "https://m.test/p/100")})

    def test_card_nominal_and_foreign_currency_are_not_prices(self):
        from epin.parse import extract
        page = "<title>PlayStation</title>" + "".join(f"<div>PlayStation Hediye Kartı Türkiye {a} TL</div><div>Stokta Var</div><div>₺ {p}</div>" for a, p in (("750", "757,50"), ("1.000", "1.009,75")))
        self.assertEqual({o["amount"]: o["price"] for o in extract(page, "https://m.test/playstation", P, "playstation")}, {750: 757.5, 1000: 1009.75})
        self.assertEqual(extract("<title>Valorant</title><div>475 VP</div><div>5 EUR</div>", "https://m.test/valorant", P, "valorant"), [])

    def test_normal_bulk_discount_is_not_flagged(self):
        from datetime import datetime, timezone
        doc = build_document(self._offers(), P, None, now=datetime(2026, 12, 19, 11, tzinfo=timezone.utc))
        self.assertEqual(sum(doc["suspicious"].values()), 0)

    def test_gift_card_nominal_rule(self):
        from datetime import datetime, timezone
        from epin.sources import EpinOffer
        now = "2026-12-19T10:00:00+00:00"
        offs = [EpinOffer("steam_cuzdan", 100, "a", "A", 96.0, "TRY", "https://x/", "TR", None, now),
                EpinOffer("steam_cuzdan", 100, "b", "B", 40.0, "TRY", "https://x/", "TR", None, now)]       # %60 indirim: hatalı
        doc = build_document(offs, P, None, now=datetime(2026, 12, 19, 11, tzinfo=timezone.utc))
        o = doc["products"][0]["denoms"][0]["offers"]
        self.assertEqual([x["shop"] for x in o], ["A"])
        self.assertEqual([(u["shop"], u["sus"]) for u in doc["uncertain"]], [("B", "kart")])

    def test_history_stats_and_update(self):
        from epin import history as H
        hist = H.empty()
        k = H.key_of("valorant", 1000, "TR")
        hist["series"][k] = [[f"2026-12-{d:02d}", 400.0 + d] for d in range(10, 19)]       # 9 gün: 410..418
        st = H.stats(hist, k, 405.0, "2026-12-19")
        self.assertEqual((st["n"], st["low"], st["hi"]), (9, 410.0, 418.0))
        self.assertTrue(st["is_low"])
        self.assertAlmostEqual(st["chg"], 405 / 418 - 1, places=3)
        self.assertFalse(H.stats(hist, k, 430.0, "2026-12-19")["is_low"])
        self.assertIsNone(H.stats(hist, "yok|1|TR", 1.0, "2026-12-19"))
        doc = {"products": [{"slug": "valorant", "denoms": [{"amount": 1000, "offers": [
            {"price_try": 50.0, "region": "TR", "sus": "ucuz"}, {"price_try": 405.0, "region": "TR"}]}]}]}
        self.assertEqual(H.best_prices(doc), {k: 405.0})                                   # şüpheli fiyat geçmişe girmez
        H.update(hist, doc, "2026-12-19")
        H.update(hist, doc, "2026-12-19")                                                  # aynı gün: tek nokta
        self.assertEqual(hist["series"][k][-1], ["2026-12-19", 405.0])
        self.assertEqual(len(hist["series"][k]), 10)

    def test_history_prunes_old_points(self):
        from epin import history as H
        hist = {"v": 1, "series": {"a|1|TR": [["2026-01-01", 1.0]], "b|1|TR": [["2026-12-01", 2.0]]}}
        H.update(hist, {"products": []}, "2026-12-19")
        self.assertNotIn("a|1|TR", hist["series"])
        self.assertIn("b|1|TR", hist["series"])

    def test_run_writes_history_and_is_not_demo_polluted(self):
        (self.tmp_path / "epin_manuel.json").write_text(json.dumps([
            {"product": "roblox", "amount": 800, "shop": "X", "price": 300, "region": "Global", "updated": time.strftime("%Y-%m-%d")}]), encoding="utf-8")
        run(FakeSettings(self.tmp_path), data_dir=self.tmp_path)
        h = json.loads((self.tmp_path / "epin_gecmis.json").read_text(encoding="utf-8"))
        self.assertEqual(list(h["series"]), ["roblox|800|Global"])
        run(FakeSettings(self.tmp_path), data_dir=self.tmp_path, demo=True)
        self.assertTrue((self.tmp_path / "epin_gecmis_demo.json").is_file())
        h2 = json.loads((self.tmp_path / "epin_gecmis.json").read_text(encoding="utf-8"))
        self.assertEqual(list(h2["series"]), ["roblox|800|Global"])                         # demo gerçek geçmişe karışmadı


class TestStoreHealth(TempDirTestCase):
    def test_assess_rules(self):
        from epin import health as Hh
        hist = {"stores": {"a": [["t", 100], ["t", 110], ["t", 95], ["t", 105]], "b": [["t", 100]]}}
        self.assertEqual(Hh.assess(hist, "a", 100)["status"], "ok")
        self.assertEqual(Hh.assess(hist, "a", 30)["status"], "dustu")        # 100 -> 30: ayrıştırıcı bozulmuş olabilir
        self.assertEqual(Hh.assess(hist, "a", 0)["status"], "bos")
        self.assertEqual(Hh.assess(hist, "b", 100)["status"], "yeni")        # geçmiş yetersiz
        self.assertEqual(Hh.assess(hist, "zz", 5)["status"], "yeni")

    def test_run_reports_health_and_disabled_stores(self):
        (self.tmp_path / "epin_magazalar.json").write_text(json.dumps({"stores": [
            {"slug": "a", "name": "A", "enabled": True, "pages": [{"product": "valorant", "url": "https://a.test/v"}]},
            {"slug": "kapali", "name": "Kapalı", "enabled": False, "engelli": "Cloudflare/bot doğrulaması"}]}), encoding="utf-8")
        V = (FIX / "epin_vatangame_like.html").read_text(encoding="utf-8")

        class H:
            def get_text(self, url, headers=None):
                return V

        run(FakeSettings(self.tmp_path), data_dir=self.tmp_path, http=H())
        doc = json.loads((self.tmp_path / "epin.json").read_text(encoding="utf-8"))
        rows = {r["slug"]: r for r in doc["store_health"]}
        self.assertEqual(rows["a"]["status"], "yeni")
        self.assertGreater(rows["a"]["offers"], 0)
        self.assertEqual(rows["kapali"]["status"], "engelli")
        self.assertIn("Cloudflare", rows["kapali"]["note"])
        saved = json.loads((self.tmp_path / "epin_saglik.json").read_text(encoding="utf-8"))
        self.assertEqual(len(saved["stores"]["a"]), 1)
