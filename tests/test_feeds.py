"""Ürün akışı ve Microsoft Store çekicileri (örnek veriler elle yazılmıştır)."""
import unittest

from providers.gamesplanet import GamesplanetProvider
from providers.indiegala import IndieGalaProvider
from providers.microsoft import parse_product


class Http:
    def __init__(self, body):
        self.body = body

    def get_text(self, url, params=None, headers=None):
        return self.body


def gp(name, extra=""):
    return (f"<product><name>{name}</name><link>https://x/{name}</link><price>5</price><price_base>10</price_base>"
            f"<steam_id>app/42</steam_id>{extra}</product>")


class Feeds(unittest.TestCase):
    def test_gamesplanet_skips_products_not_sold_in_turkey(self):
        body = ("<products>" + gp("A") + gp("B", "<country_blacklist>TR,CN</country_blacklist>")
                + gp("C", "<country_whitelist>US DE</country_whitelist>") + "</products>")
        offers = list(GamesplanetProvider(Http(body)).fetch(0))
        self.assertEqual([(o.title, o.price, o.regular, o.steam_app_id) for o in offers], [("A", 5.0, 10.0, 42)])

    def test_indiegala_uses_discount_price(self):
        body = ("<rss><channel><item><title>Hades</title><link>https://x/h</link><priceUSD>20</priceUSD>"
                "<discountPriceUSD>8</discountPriceUSD><state>available</state></item></channel></rss>")
        offer = list(IndieGalaProvider(Http(body)).fetch(0))[0]
        self.assertEqual((offer.price, offer.regular, offer.currency), (8.0, 20.0, "USD"))

    def test_block_page_is_an_error(self):
        from core.webhttp import WebError
        with self.assertRaises(WebError):
            list(IndieGalaProvider(Http("<html><body>Just a moment<br></body></html>")).fetch(0))

    def test_microsoft_takes_paid_windows_price(self):
        av = {"Actions": ["Purchase", "Fulfill"], "Conditions": {"ClientConditions": {"AllowedPlatforms": [
            {"PlatformName": "Windows.Desktop"}]}}, "OrderManagementData": {"Price": {"ListPrice": 80, "MSRP": 100,
                                                                                    "CurrencyCode": "TRY"}}}
        product = {"ProductKind": "Game", "ProductId": "9X", "LocalizedProperties": [{"ProductTitle": "Oyun"}],
                   "DisplaySkuAvailabilities": [{"Availabilities": [av]}]}
        offer = parse_product(product)
        self.assertEqual((offer.price, offer.regular, offer.currency), (80, 100, "TRY"))
        self.assertIsNone(parse_product({**product, "ProductKind": "Durable"}))


if __name__ == "__main__":
    unittest.main()
