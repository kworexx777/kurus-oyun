"""HTML/JSON mağaza okuyucu testleri. Örnek sayfalar ELLE yazılmıştır (canlı site değildir)."""
import unittest

from providers._html import extract_cards, find_prices, jsonld_products, parse_number
from providers.gamersgate import GamersGateProvider
from providers.ubisoft import UbisoftProvider

CARD_WRAPPED = """<div class="grid">
<a href="/DD-ELDENRING/elden-ring" title="Elden Ring"><img alt="Elden Ring cover"><span class="old">$59.99</span><span>$39.99</span></a>
<a href="/DD-HADES/hades"><h3 class="title">Hades</h3><span>$24.99</span></a>
<a href="/DD-CELESTE/celeste"><img alt="Celeste"><div>19,99 €</div></a>
<a href="/DD-BEDAVA/bedava"><h3>Bedava Oyun</h3><span>$0.00</span></a>
<a href="/hesabim">Hesabım</a></div>"""

SPLIT_LAYOUT = """<li class="item"><a href="https://store.ubisoft.com/tr/far-cry-6/5fd9f4a0b3d6aaaa.html"><img src="x"></a>
<h2><a href="https://store.ubisoft.com/tr/far-cry-6/5fd9f4a0b3d6aaaa.html">Far Cry 6</a></h2><s>₺1.299,00</s> <b>₺649,50</b></li>
<li class="item"><a href="https://store.ubisoft.com/tr/assassins-creed-mirage/5fd9f4a0b3d7aaaa.html"><img></a>
<h2><a href="https://store.ubisoft.com/tr/assassins-creed-mirage/5fd9f4a0b3d7aaaa.html">Assassin's Creed Mirage</a></h2><b>₺1.499,00</b></li>"""


class Numbers(unittest.TestCase):
    def test_parse_number(self):
        for s, v in [("1.299,00", 1299.0), ("1,299.00", 1299.0), ("19,99", 19.99), ("19.99", 19.99),
                     ("1.299", 1299.0), ("649,50", 649.5), ("1 299,90", 1299.9)]:
            self.assertEqual(parse_number(s), v, s)

    def test_find_prices(self):
        self.assertEqual(find_prices("₺1.299,00 ₺649,50"), [(1299.0, "TRY"), (649.5, "TRY")])
        self.assertEqual(find_prices("$39.99"), [(39.99, "USD")])
        self.assertEqual(find_prices("19,99 €"), [(19.99, "EUR")])
        self.assertEqual(find_prices("649,50 TL"), [(649.5, "TRY")])
        self.assertEqual(find_prices("ASSASSIN 2 players"), [])


class Cards(unittest.TestCase):
    def test_wrapped_cards(self):
        cards = extract_cards(CARD_WRAPPED, "https://www.gamersgate.com", r"gamersgate\.com/DD-[^/?#]+")
        by = {c["title"]: c for c in cards}
        self.assertEqual(set(by), {"Elden Ring", "Hades", "Celeste"})        # bedava + alakasız link yok
        self.assertEqual((by["Elden Ring"]["price"], by["Elden Ring"]["regular"]), (39.99, 59.99))
        self.assertEqual(by["Celeste"]["currency"], "EUR")

    def test_split_layout_try(self):
        cards = extract_cards(SPLIT_LAYOUT, "https://store.ubisoft.com", r"store\.ubisoft\.com/tr/[^/?#]+/[0-9a-f]{16,}\.html")
        by = {c["title"]: c for c in cards}
        self.assertEqual((by["Far Cry 6"]["price"], by["Far Cry 6"]["regular"], by["Far Cry 6"]["currency"]),
                         (649.5, 1299.0, "TRY"))
        self.assertEqual(by["Assassin's Creed Mirage"]["price"], 1499.0)

    def test_jsonld(self):
        page = '<script type="application/ld+json">{"@graph":[{"@type":"Product","name":"Hades","url":"/hades","offers":{"price":"24.99","priceCurrency":"USD"}}]}</script>'
        self.assertEqual(jsonld_products(page, "https://x.com"), [
            {"title": "Hades", "price": 24.99, "currency": "USD", "url": "https://x.com/hades"}])


class FakeHttp:
    def __init__(self, pages):
        self.pages = pages

    def get_text(self, url, params=None, headers=None):
        from core.webhttp import WebError
        if url not in self.pages:
            raise WebError("HTTP 404", 404)
        return self.pages[url]

    def get_json(self, url, params=None, headers=None):
        return self.pages(params)


class Providers(unittest.TestCase):
    def test_gamersgate_tries_candidates_and_paginates(self):
        page1 = CARD_WRAPPED
        page2 = CARD_WRAPPED.replace("DD-ELDENRING", "DD-X1").replace("DD-HADES", "DD-X2").replace("DD-CELESTE", "DD-X3")
        http = FakeHttp({"https://www.gamersgate.com/games/?page=1": page1, "https://www.gamersgate.com/games/?page=2": page2,
                         "https://www.gamersgate.com/games/?page=3": "<html></html>"})
        offers = list(GamersGateProvider(http).fetch(0))              # ilk aday 404 verir, ikincisi çalışır
        self.assertEqual(len(offers), 6)
        self.assertEqual(offers[0].shop_id, 24)

    def test_ubisoft_fiyati_urun_sayfasindan_okur(self):
        def sayfa(ad, surum, stok, fiyat, eski):
            return ('"currency":"TRY" {"simpleProductName":"%s","editionName":"%s","releaseDate":"20/03/2025","platform":"pcdl","productFormat":"digital",'
                    '"productTypeDetail":"games","availability":"%s","salePrice":1,"unitSalePrice":%s,"originalUnitSalePrice":%s}' % (ad, surum, stok, fiyat, eski))
        b, k = "https://store.ubisoft.com/tr/", "/660e5a03fbff4e29404%05d.html"
        http = FakeHttp({b + "home": "".join(f'<a href="{b}{s}{k % i}">' for i, s in enumerate(("shadows", "mirage", "yok", "x-credits-pack"))),
                         b + "games": "", b + "category-best-sellers": "", b + "sitemap_0.xml": "",
                         b + "shadows" + k % 0: sayfa("Assassin&#39;s Creed Shadows", "Standard Edition", "available", 699.6, 1749),
                         b + "mirage" + k % 1: sayfa("Mirage", "Deluxe Edition", "available", 500, 500),
                         b + "yok" + k % 2: sayfa("Yok", "Standard Edition", "unavailable", 5, 5)})
        self.assertEqual([(o.title, o.price, o.regular, o.currency) for o in UbisoftProvider(http).fetch(0)],
                         [("Assassin's Creed Shadows", 699.6, 1749.0, "TRY"), ("Mirage Deluxe Edition", 500.0, 500.0, "TRY")])

    def test_ubisoft_yeni_oyun_sayfasi(self):
        """Yönlenen ürünün sayfası bütün sürümleri verir; adres hatırlanır, sonraki tarama mağaza sayfasını istemez."""
        import tempfile
        from pathlib import Path
        u = "%08d-0000-0000-0000-000000000000"

        def sayfa(ulke="TR"):
            ed = lambda i, ad, tur="GAME": ('["' + u % i + '",{"subscriptionOfferIds":null,"gameTitle":"Far Cry 5","buyablePlatforms":[{"id":"pcdl"}],'      # noqa: E731
                                            '"availability":{"isAvailable":true,"isComingSoon":false},"productType":"' + tur + '","editionTitle":"' + ad + '"}]')
            fiyat = lambda i, a, b: '["' + u % i + '",{"basePrice":%s,"x":"TRY 1","salePrice":%s,"currency":"TRY","discount":0}]' % (a, b)                # noqa: E731
            t = ('"url":"https://www.ubisoft.com/en-gb/games/far-cry-5" "country":"' + ulke + '" ' + ed(1, "Standard Edition") + ed(2, "Gold Edition") + ed(3, "Ek", "DLC")
                 + fiyat(1, 1499, 224.85) + fiyat(2, 2249, "null") + fiyat(3, 5, 1))
            return t.replace('"', '\\"')
        b, w, urun = "https://store.ubisoft.com/tr/", "https://www.ubisoft.com/en-gb/games/far-cry-5", "far-cry-5/591567f6ca1a6460388b4568.html"
        listeler = {b + "home": f'<a href="{b}{urun}">', b + "games": "", b + "category-best-sellers": "", b + "sitemap_0.xml": ""}
        beklenen = [("Far Cry 5", 224.85, 1499.0, w), ("Far Cry 5 Gold Edition", 2249.0, 2249.0, w)]
        with tempfile.TemporaryDirectory() as tmp:
            for sayfalar in ({b + urun: sayfa()}, {w: sayfa()}):      # 1. tarama mağazadan öğrenir, 2. tarama yalnızca oyun sayfasını okur
                pr = UbisoftProvider(FakeHttp({**listeler, **sayfalar}))
                pr.state_path = Path(tmp) / "ubisoft_durum.json"
                self.assertEqual([(o.title, o.price, o.regular, o.url) for o in pr.fetch(0)], beklenen)
                self.assertFalse(pr.incomplete)
            pr = UbisoftProvider(FakeHttp({**listeler, w: sayfa("US")}))
            pr.state_path = Path(tmp) / "ubisoft_durum.json"
            self.assertEqual(list(pr.fetch(0)), [])                   # başka ülkenin fiyatı alınmaz, eski fiyat silinmez
            self.assertTrue(pr.incomplete)

    def test_failure_message_points_to_probe(self):
        from core.webhttp import WebError
        with self.assertRaises(WebError) as cm:
            list(GamersGateProvider(FakeHttp({})).fetch(0))
        self.assertIn("probe gamersgate", str(cm.exception))


if __name__ == "__main__":
    unittest.main()


class AutoDiscovery(unittest.TestCase):
    def test_apostrophe_and_prefix_titles(self):
        page = ("<div><a href='https://store.ubisoft.com/tr/ac-odyssey/5afda5f788a7e34d25b5012f.html' title=\"Go to product: Assassin's Creed Odyssey\">x</a>"
                "<span>₺1.499,00</span></div>")
        c = extract_cards(page, "https://store.ubisoft.com", r"/tr/[^/]+/[0-9a-f]{16,}\.html")
        self.assertEqual(c[0]["title"], "Assassin's Creed Odyssey")

    def test_auto_pattern_when_product_re_is_wrong(self):
        from providers._html import auto_cards, parse_listing
        rows = "".join(f'<li><a href="/game/oyun-{i}-x" title="Oyun {i}"><img></a><b>${10 + i}.99</b></li>' for i in range(8))
        page = rows + '<a href="/new-releases">New releases</a><a href="/about">About</a>'
        cards, shape = auto_cards(page, "https://shop.example.com", "USD")
        self.assertEqual((len(cards), shape), (8, "game/*"))
        self.assertEqual(len(parse_listing(page, "https://shop.example.com", r"yanlis-desen", "USD")), 8)

    def test_ssl_fallback_flag(self):
        from core.webhttp import WebHttp
        self.assertTrue(WebHttp(ssl_fallback=True).ssl_fallback)
        self.assertTrue(GamersGateProvider().http.ssl_fallback)


class Gmg(unittest.TestCase):
    def test_template_placeholder_titles_use_slug(self):
        from providers._html import parse_listing, digest
        page = "".join(f'<div><a href="/games/oyun-{i}-pc/">{{{{ product.name }}}}</a><s>$18.49</s><b>$14.79</b></div>' for i in range(4))
        self.assertEqual(parse_listing(page, "https://www.greenmangaming.com", r"greenmangaming\.com/games/[^/?#]+/?$", "USD"), [])
        cards = parse_listing(page, "https://www.greenmangaming.com", r"greenmangaming\.com/games/[^/?#]+/?$", "USD", True)
        self.assertEqual([c["title"] for c in cards][:2], ["Oyun 0", "Oyun 1"])
        self.assertEqual((cards[0]["price"], cards[0]["regular"]), (14.79, 18.49))
        self.assertIn("ÖZET", digest("<title>X</title><a href='/a'>a</a>", "https://x.com"))

    def test_pagination_check_prefers_working_template(self):
        def page(prefix):
            return "".join(f'<a href="/DD-{prefix}{i}/oyun-{prefix}{i}" title="Oyun {prefix}{i}"></a><b>$5.00</b>' for i in range(4))
        same = page("A")
        http = FakeHttp({"https://www.gamersgate.com/games?pg=1": same, "https://www.gamersgate.com/games?pg=2": same,   # sayfalama bozuk
                         "https://www.gamersgate.com/games/?page=1": page("A"), "https://www.gamersgate.com/games/?page=2": page("B"),
                         "https://www.gamersgate.com/games/?page=3": "<html></html>"})
        offers = list(GamersGateProvider(http).fetch(0))
        self.assertEqual(len(offers), 8)


class Discovery(unittest.TestCase):
    PROD = "".join(f'<a href="/product/{i}/oyun-{i}" title="Oyun {i}"></a><b>$5.00</b>' for i in range(12))

    def test_pagination_template_found_from_links(self):
        from providers._html import pagination_templates
        page = self.PROD + '<a href="/browse?sort=new&pg=2">2</a><a href="/browse?sort=new&pg=3">3</a>'
        self.assertEqual(pagination_templates(page, "https://shop.example.com/browse"),
                         ["https://shop.example.com/browse?sort=new&pg={page}"])

    def test_crawls_listing_links_and_finds_pagination(self):
        from providers._html import HtmlStoreProvider

        class S(HtmlStoreProvider):
            slug, name, shop_id = "s", "S", 1
            base_url = "https://shop.example.com"
            list_urls = ("https://shop.example.com/yok?page={page}",)         # yanlış aday
            product_re = r"/product/\d+/"

        def prods(a, b):
            return "".join(f'<a href="/product/{i}/oyun-{i}" title="Oyun {i}"></a><b>$5.00</b>' for i in range(a, b))
        pages = {"https://shop.example.com/": '<a href="/all-games">Tüm oyunlar</a><a href="/login">Giriş</a>',
                 "https://shop.example.com/all-games": prods(0, 12) + '<a href="/all-games?page=2">2</a>',
                 "https://shop.example.com/all-games?page=1": prods(0, 12),
                 "https://shop.example.com/all-games?page=2": prods(12, 24),
                 "https://shop.example.com/all-games?page=3": "<html></html>"}
        offers = list(S(FakeHttp(pages)).fetch(0))
        self.assertEqual(len(offers), 24)

    def test_gmg_comment_titles(self):
        from providers._html import parse_listing
        page = "".join(f'<div><a href="/games/oyun-{i}-pc/"><!--ICON--></a><b>$9.99</b></div>' for i in range(4))
        cards = parse_listing(page, "https://www.greenmangaming.com", r"/games/[^/?#]+/?$", "USD", True)
        self.assertEqual(cards[0]["title"], "Oyun 0")


class Round3(unittest.TestCase):
    def test_template_junk_links_ignored(self):
        from providers._html import pagination_templates
        page = '<a href="/{{ item.product.dropshopOnly ? 1 : 0 }}?page=2">x</a><a href="/list?page=2">2</a>'
        self.assertEqual(pagination_templates(page, "https://x.com/list"), ["https://x.com/list?page={page}"])

    def test_invalid_url_becomes_weberror(self):
        from core.webhttp import WebError, WebHttp
        with self.assertRaises(WebError):
            WebHttp(min_interval=0, max_retries=0).get_text("http://127.0.0.1:1/a b\nc")

    def test_ubisoft_ayni_urunu_bir_kez_okur(self):
        """Aynı ürün birden çok sayfada bağlantı verse de bir kez istenir; okunamayan kaynak sayfa taramayı yarım sayar."""
        b, u = "https://store.ubisoft.com/tr/", "anno/660e5a03fbff4e2940488bcd.html"
        rec = ('"currency":"TRY" {"simpleProductName":"Anno","editionName":"Standard Edition","platform":"pcdl","productTypeDetail":"games",'
               '"availability":"available","unitSalePrice":10,"originalUnitSalePrice":20}')
        pr = UbisoftProvider(FakeHttp({b + "home": f'<a href="{b}{u}">', b + "games": f'<a href="/tr/{u}">', b + u: rec}))
        self.assertEqual([(o.title, o.price) for o in pr.fetch(0)], [("Anno", 10.0)])
        self.assertTrue(pr.incomplete)



class MultiListing(unittest.TestCase):
    def test_wingamestore_walks_all_listing_pages(self):
        from providers.wingamestore import WinGameStoreProvider
        prod = lambda a, b: "".join(f'<a href="/product/{i}/Oyun-{i}/" title="Oyun {i}"></a><b>$5.00</b>' for i in range(a, b))
        pages = {
            "https://www.wingamestore.com/": '<a href="/listing/New-Releases/">n</a><a href="/listing/Best-Sellers/">b</a>' + prod(0, 4),
            "https://www.wingamestore.com/listing/New-Releases/?page=1": prod(0, 6) + '<a href="/listing/New-Releases/?page=2">2</a>',
            "https://www.wingamestore.com/listing/New-Releases/?page=2": prod(6, 12),
            "https://www.wingamestore.com/listing/New-Releases/?page=3": "<html></html>",
            "https://www.wingamestore.com/listing/Best-Sellers/?page=1": prod(10, 18),
            "https://www.wingamestore.com/listing/Best-Sellers/?page=2": prod(18, 22),
            "https://www.wingamestore.com/listing/Best-Sellers/?page=3": "<html></html>"}
        offers = list(WinGameStoreProvider(FakeHttp(pages)).fetch(0))
        self.assertEqual(len({o.url for o in offers}), len(offers))            # tekrar yok
        self.assertEqual(len(offers), 22)                                      # iki listenin birleşimi


class CategoryCrawl(unittest.TestCase):
    def test_generic_category_pages_add_new_products(self):
        from providers._html import HtmlStoreProvider

        class S(HtmlStoreProvider):
            slug, name, shop_id = "catstore", "CatStore", 999
            base_url = "https://cat.example"
            list_urls = ("https://cat.example/games?page={page}",)
            product_re = r"cat\.example/product/\d+"
            default_currency = "USD"
        prod = lambda a, b: "".join(f'<a href="/product/{i}/oyun-{i}" title="Oyun {i}"></a><b>$5.00</b>' for i in range(a, b))
        pages = {
            "https://cat.example/": '<a href="/games/action">Action games</a><a href="/games/rpg">RPG games</a>' + prod(0, 3),
            "https://cat.example/games?page=1": prod(0, 5),
            "https://cat.example/games?page=2": prod(5, 8),
            "https://cat.example/games?page=3": "<html></html>",
            "https://cat.example/games/action?page=1": prod(6, 12),       # 6-7 zaten var, 8-11 yeni
            "https://cat.example/games/action?page=2": "<html></html>",
            "https://cat.example/games/rpg?page=1": prod(20, 26),
            "https://cat.example/games/rpg?page=2": "<html></html>"}
        offers = list(S(FakeHttp(pages)).fetch(0))
        self.assertEqual(len(offers), 8 + 4 + 6)
        self.assertEqual(len({o.url for o in offers}), len(offers))


class Images(unittest.TestCase):
    def test_card_and_jsonld_images(self):
        from providers._html import extract_cards, jsonld_products
        html = ('<a href="/product/1/hades"><img src="/img/placeholder.png"><img data-src="//cdn.x.com/h.jpg" alt="Hades">'
                '<span>Hades</span><b>$24.99</b></a>' * 3).replace("/hades", "/hades%d")
        html = "".join(f'<a href="/product/{i}/g{i}" title="Game {i}"><img src="/p.svg"><img data-src="//cdn.x.com/{i}.jpg">'
                       f'<b>$9.99</b></a>' for i in range(4))
        cards = extract_cards(html, "https://x.com/", r"x\.com/product/\d+", "USD")
        self.assertEqual(cards[0]["image"], "https://cdn.x.com/0.jpg")
        ld = ('<script type="application/ld+json">{"@type":"Product","name":"A","image":["https://i.x/a.jpg"],'
              '"offers":{"price":"5","priceCurrency":"USD"}}</script>')
        self.assertEqual(jsonld_products(ld, "https://x.com")[0]["image"], "https://i.x/a.jpg")
