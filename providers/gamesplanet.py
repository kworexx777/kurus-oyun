"""Gamesplanet - resmi ürün akışı (tek XML dosyası, tüm katalog). Fiyatlar USD, motor TL'ye çevirir."""
import re

from providers._feed import FeedProvider, countries, number, text
from providers.base import RawOffer


class GamesplanetProvider(FeedProvider):
    slug, name, shop_id = "gamesplanet", "Gamesplanet", 29
    feed_url = "https://us.gamesplanet.com/api/v1/products/feed.xml"
    item_tag = "product"

    def parse(self, node):
        title, url = text(node, "name"), text(node, "link")
        price, regular = number(text(node, "price")), number(text(node, "price_base"))
        if not title or not url or not price or price <= 0 or text(node, "platforms/pc") == "false":
            return None
        allowed, blocked = countries(node.find("country_whitelist")), countries(node.find("country_blacklist"))
        if self.country in blocked or (allowed and self.country not in allowed):
            return None                                   # Türkiye'ye satılmıyor
        app = re.match(r"app/(\d+)", text(node, "steam_id"))
        drm = text(node, "delivery_type")
        return RawOffer(title=title, store_slug=self.slug, shop_id=self.shop_id, shop_title=self.name,
                        price=price, regular=max(regular or price, price), currency="USD", url=url,
                        steam_app_id=int(app.group(1)) if app else None, drm=[drm] if drm else [],
                        image=text(node, "teaser620") or None)
