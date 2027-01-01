"""Playstore.com - Türk Telekom'un oyun mağazası. Türkiye'ye TL ile satar.

robots.txt sayfa numaralı listeleri (?sayfa=) yasaklıyor. Bu yüzden ana sayfa ile tür sayfalarının ilk sayfasından başlanır, ürün
sayfalarındaki bağlantılarla ilerlenir. Fiyat ve stok listeden değil, her ürünün kendi sayfasındaki ürün kaydından okunur.
"""
import html
import json
import logging
import re
import time

from core.webhttp import WebError
from providers._html import HTML_HEADERS
from providers.base import BaseProvider, RawOffer

log = logging.getLogger("oyunfiyat.playstore")
BASE = "https://www.playstore.com"
LINK = re.compile(r'href="(?:https?://www\.playstore\.com)?(/urun/[a-z0-9-]+|/urunler/(?:kategori/)?[a-z0-9-]+)(?=["?])')


def read_product(markup: str):
    """(ad, fiyat, eski fiyat, stokta, görsel) ya da None."""
    for raw in re.findall(r'<script[^>]*ld\+json[^>]*>(.*?)</script>', markup, re.S):
        try:
            doc = json.loads(raw)
        except ValueError:
            continue
        for p in doc.get("@graph", [doc]) if isinstance(doc, dict) else []:
            offer = p.get("offers") if isinstance(p, dict) else None
            if not isinstance(offer, dict) or offer.get("priceCurrency") != "TRY" or "VideoGame" not in str(p.get("@type")):
                continue
            try:
                price = float(offer["price"])
            except (KeyError, TypeError, ValueError):
                continue
            shown = f"{price:,.2f}".translate(str.maketrans(",.", ".,"))
            old = re.search(r'discounted-price[^>]*>\s*([\d.]+,\d\d)<span[^>]*>TL</span>\s*</del>\s*<div class="current-price[^>]*>\s*([\d.]+,\d\d)<', markup)
            regular = float(old.group(1).replace(".", "").replace(",", ".")) if old and old.group(2).replace(".", "") == shown.replace(".", "") else price
            return html.unescape(str(p.get("name") or "")).strip(), price, max(price, regular), str(offer.get("availability")).endswith("InStock"), p.get("image")
    return None


class PlaystoreProvider(BaseProvider):
    slug, name, shop_id = "playstore", "Playstore.com", 1103
    min_interval = 1.0
    no_scale = True
    max_products = 700

    def __init__(self, http=None) -> None:
        super().__init__(http)
        self.verdicts = {}                     # adres -> (Türkiye'de satılıyor, stokta)

    def fetch(self, limit):
        todo, seen, got, failed, read = [BASE + "/", BASE + "/urunler", BASE + "/urunler/indirimdekiler"], set(), 0, 0, 0
        seen.update(todo)
        start = time.monotonic()
        while todo and read < self.max_products and failed < 6:
            if self.time_budget and time.monotonic() - start > self.time_budget:
                self.incomplete = True
                break
            url = todo.pop(0)
            try:
                page = self.http.get_text(url, headers=HTML_HEADERS)
                failed = 0
            except WebError as exc:
                failed += exc.status not in (404, 410)
                log.info("playstore: %s okunamadı: %s", url, exc)
                continue
            lists, goods = [], []
            for path in dict.fromkeys(LINK.findall(page)):
                if BASE + path not in seen:
                    seen.add(BASE + path)
                    (goods if path.startswith("/urun/") else lists).append(BASE + path)
            todo = lists + todo + goods                       # önce listeler: popülerler başta okunur
            if "/urun/" not in url:
                continue
            read += 1
            item = read_product(page)
            if not item or not item[0] or item[1] <= 0:
                continue
            title, price, regular, stock, image = item
            self.verdicts[url] = (True, stock)
            if not stock:
                continue
            yield RawOffer(title=title, store_slug=self.slug, shop_id=self.shop_id, shop_title=self.name, price=price, regular=regular,
                           currency="TRY", url=url, image=image if isinstance(image, str) else None)
            got += 1
            if limit and got >= limit:
                return
        self.incomplete = self.incomplete or failed >= 6
        log.info("playstore: %d ürün sayfası okundu, %d teklif", read, got)
