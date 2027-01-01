"""GamersGate - doğrudan site okuma.
Türkiye'den bakıldığında fiyat TL gelir; her ürün kutusunun `data-*` alanlarından okunur (2026-12-29'da canlı sayfayla karşılaştırıldı).
"""
import html
import re

from providers._html import HtmlStoreProvider


class GamersGateProvider(HtmlStoreProvider):
    slug, name, shop_id = "gamersgate", "GamersGate", 24
    workers = 3                  # yanıt beklenirken sıradaki sayfa istenir; istek aralığı aynı kalır
    base_url = "https://www.gamersgate.com"
    # {page} yerine sayfa numarası gelir; ilk işe yarayan adres kullanılır
    list_urls = (
        "https://www.gamersgate.com/games?pg={page}",
        "https://www.gamersgate.com/games/?page={page}",
        "https://www.gamersgate.com/games/pc?pg={page}",
    )
    product_re = r"gamersgate\.com/DD-[^/?#]+"           # ürün sayfası bağlantısını tanıyan desen
    default_currency = "USD"
    first_page = 1

    def parse_page(self, markup):
        boxes = re.split(r'(?=<div class="[^"]*product--item)', markup)[1:]
        if not boxes:                                 # sayfa düzeni değişmiş: genel okuyucu (fiyat, ürün sayfası denetiminde yine doğrulanır)
            return super().parse_page(markup)
        cards = []
        for box in boxes:
            a = dict(re.findall(r'data-(name|sku|price|currency|url)="([^"]*)"', box[:2500]))
            try:
                price = float(a["price"])
            except (KeyError, ValueError):
                continue
            if not a.get("name") or not a.get("url"):
                continue
            full = re.search(r"catalog-item--full-price[^>]*>[^\d<]*([\d.]+)", html.unescape(box))
            img = re.search(r'<img src="(https://[^"]+)"', box)
            cards.append({"title": html.unescape(a["name"]), "price": price, "regular": max(price, float(full.group(1)) if full else price),
                          "currency": a.get("currency") or "TRY", "url": self.base_url + a["url"], "image": img.group(1) if img else None,
                          "skip": a.get("sku", "").startswith("DLC-") or "cart--add-button" not in box})
        return cards
