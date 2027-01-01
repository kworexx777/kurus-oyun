"""ALLYOUPLAY - yetkili dijital oyun satıcısı, Türkiye'ye TL fiyat gösterir.

Liste sayfası yalnızca fiyatı ve stoğu söyler. "Türkiye ülkesinde etkinleştirilir" bilgisi ürün sayfasındadır; core/bolge.py
onu okuyup onaylamadan teklif siteye çıkmaz (`python main.py bolge --stores allyouplay`).
"""
import html
import re

from providers._html import HtmlStoreProvider


class AllyouplayProvider(HtmlStoreProvider):
    slug, name, shop_id = "allyouplay", "Allyouplay", 1102
    base_url = "https://www.allyouplay.com"
    list_urls = ("https://www.allyouplay.com/tr/pc?page={page}",)
    product_re = r"allyouplay\.com/tr/pc/[a-z0-9-]+/?$"
    default_currency = "TRY"
    first_page = 1
    max_sort_variants = max_category_listings = 0        # ana liste bütün PC oyunlarını gösteriyor
    workers = 2

    def parse_page(self, markup):
        cards = []
        for m in re.finditer(r'<a href="(/tr/pc/[^"?#]+)" class="line-clamp[^>]*>([^<]+)</a>(.*?)(?=<a href="/tr/pc/[^"?#]+" class="line-clamp|$)', markup, re.S):
            path, title, rest = m.groups()
            box = rest[:6000]
            now = re.search(r'font-extrabold tabular-nums[^>]*>\s*₺([\d.]+,\d\d)<', box)
            if not now:
                continue
            old = re.search(r'line-through">\s*₺([\d.]+,\d\d)<', box[:now.start()])
            num = lambda s: float(s.replace(".", "").replace(",", "."))              # noqa: E731
            price = num(now.group(1))
            title = html.unescape(title).strip()
            cards.append({"title": title, "price": price, "regular": max(price, num(old.group(1)) if old else price), "currency": "TRY",
                          "url": self.base_url + path, "image": None,
                          "skip": price <= 0 or "Sepete ekle: " not in box})
        return cards
