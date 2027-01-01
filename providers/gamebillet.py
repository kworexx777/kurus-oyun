"""GameBillet - doğrudan site okuma.
Türkiye'den bakıldığında fiyat dolar gelir; her ürün kutusunun kendi fiyat alanından okunur (2026-12-29'da canlı sayfayla karşılaştırıldı).
"""
import html
import re

from providers._html import HtmlStoreProvider


class GameBilletProvider(HtmlStoreProvider):
    slug, name, shop_id = "gamebillet", "GameBillet", 20
    base_url = "https://www.gamebillet.com"
    # {page} yerine sayfa numarası gelir; ilk işe yarayan adres kullanılır
    list_urls = (
        "https://www.gamebillet.com/allproducts?pagenumber={page}",
        "https://www.gamebillet.com/games?page={page}",
        "https://www.gamebillet.com/?page={page}",
    )
    product_re = r"gamebillet\.com/[a-z0-9][a-z0-9-]{6,}/?$"           # ürün sayfası bağlantısını tanıyan desen
    default_currency = "EUR"
    first_page = 1
    workers = 3                  # sunucu yavaş yanıt veriyor (~3 sn/sayfa); hız sınırı aynı kalır

    def parse_page(self, markup):
        boxes = re.split(r'(?=<div class="grid-item grid-item--card)', markup)[1:]
        if not boxes:                                 # sayfa düzeni değişmiş: genel okuyucu (fiyat, ürün sayfası denetiminde yine doğrulanır)
            return super().parse_page(markup)
        cards = []
        for box in boxes:
            link = re.search(r'<a href="(/[^"]+)" title="Show details for ([^"]+)"', box)
            now = re.search(r'class="current-price">\s*([$\u20ac])\s*([\d.,]+)', html.unescape(box))
            if not link or not now:
                continue
            old = re.search(r'class="previous-price">\s*[$\u20ac]\s*([\d.,]+)', html.unescape(box))
            price = float(now.group(2).replace(",", ""))
            img = re.search(r'src="(https://[^"]+)"', box)
            cards.append({"title": html.unescape(link.group(2)), "price": price,
                          "regular": max(price, float(old.group(1).replace(",", "")) if old else price),
                          "currency": "EUR" if now.group(1) == "\u20ac" else "USD", "url": self.base_url + html.unescape(link.group(1)),
                          "image": img.group(1) if img else None, "skip": "addproducttocart" not in box})
        return cards
