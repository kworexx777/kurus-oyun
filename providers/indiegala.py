"""IndieGala Store - resmi RSS ürün akışı (mağazanın yayımladığı son ürünler). Fiyatlar USD."""
from providers._feed import FeedProvider, countries, number, text
from providers.base import RawOffer


class IndieGalaProvider(FeedProvider):
    slug, name, shop_id = "indiegala", "IndieGala Store", 42
    default_on = False            # listedeki dolar fiyatı Türkiye fiyatıyla tutmuyor (bkz. core/bolge.py > WRONG_PRICE_SHOPS)
    feed_url = "https://www.indiegala.com/store_games_rss"
    item_tag = "item"

    def parse(self, node):
        title, url = text(node, "title"), text(node, "link")
        regular = number(text(node, "priceUSD"))
        price = number(text(node, "discountPriceUSD")) or regular
        if not title or not url or url.rstrip("/").endswith("_adult") or not price or price <= 0 or text(node, "state") not in ("", "available"):
            return None
        if self.country in countries(node.find("notAvailable")):
            return None
        return RawOffer(title=title, store_slug=self.slug, shop_id=self.shop_id, shop_title=self.name,
                        price=price, regular=max(regular or price, price), currency="USD", url=url)
