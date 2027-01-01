"""Voidu - doğrudan site okuma.
Türkiye'ye TL fiyat veriyor (probe'da görüldü). (ITAD TR listesinde yok; Türkiye desteği ayrıca doğrulanmalı.)
CANLI SİTEDE DOĞRULANMADI: önce `python main.py probe voidu` çalıştırın; çıktı/`logs/probe` klasörü
sorunu gösterir. Adres veya ürün-bağlantı deseni değiştiyse aşağıdaki 3 ayar düzeltilir.
"""
import html
import json
import re

from providers._html import HtmlStoreProvider


class VoiduProvider(HtmlStoreProvider):
    slug, name, shop_id = "voidu", "Voidu", 1101
    base_url = "https://www.voidu.com"
    # {page} yerine sayfa numarası gelir; ilk işe yarayan adres kullanılır
    list_urls = (
        "https://www.voidu.com/en/games?page={page}",
        "https://www.voidu.com/en/games?p={page}",
        "https://www.voidu.com/en/games/page/{page}",
        "https://www.voidu.com/en/games?pg={page}",
        "https://www.voidu.com/en/games?pageNumber={page}",
        "https://www.voidu.com/en/catalog?page={page}",
    )
    product_re = r"voidu\.com/en/[a-z0-9][a-z0-9-]{6,}/?$"           # ürün sayfası bağlantısını tanıyan desen
    default_currency = "TRY"
    first_page = 1
    workers = 3                  # sunucu yavaş yanıt veriyor (~3 sn/sayfa); hız sınırı aynı kalır

    def parse_page(self, markup):
        """Her kartta ürünün JSON'u var: fiyat, stok ve "Türkiye'de satılıyor mu" bilgisi oradan okunur."""
        cards = []
        for raw in re.findall(r"data-product='(\{.*?\})'", markup, re.S):
            try:
                p = json.loads(html.unescape(raw))
                regular, price = float(p["price_raw"]), float(p.get("special_raw") or p["price_raw"])
            except (ValueError, KeyError, TypeError):
                continue
            url, stock = str(p.get("href") or ""), p.get("stock_status_key") == "in_stock"
            if not url or price <= 0 or "₺" not in str(p.get("price")) or p.get("available_country_code") != "TR":
                continue
            ok = bool(p.get("available_country"))
            self.verdicts[url] = (ok, stock)
            cards.append({"title": str(p["name"]), "price": price, "regular": max(regular, price), "currency": "TRY", "url": url,
                          "image": p.get("thumb"), "skip": not (ok and stock)})
        return cards
