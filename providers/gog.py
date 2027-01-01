"""GOG - TL fiyatı doğrudan katalogdan (catalog.gog.com, countryCode=TR, currencyCode=TRY).
NOT: JSON alanları bilgiye dayanır; canlı sitede doğrulayın (`scrape --stores gog -v`).
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, Iterator, Optional, Tuple

from providers.base import BaseProvider, RawOffer

log = logging.getLogger("oyunfiyat.gog")
CATALOG = "https://catalog.gog.com/v1/catalog"


def _money(obj: Any) -> Optional[Tuple[float, str]]:
    if isinstance(obj, dict) and obj.get("amount") is not None:
        try:
            return float(str(obj["amount"]).replace(",", ".")), str(obj.get("currency") or "TRY").upper()
        except ValueError:
            return None
    return None


def _text_money(text: Any) -> Optional[float]:
    """'₺1.234,56' -> 1234.56 (finalMoney yoksa yedek)"""
    if not isinstance(text, str):
        return None
    m = re.search(r"(\d[\d.,]*)", text)
    if not m:
        return None
    s = m.group(1)
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def parse_product(p: Dict[str, Any]) -> Optional[Tuple[float, float, str]]:
    price = p.get("price") or {}
    fin, base = _money(price.get("finalMoney")), _money(price.get("baseMoney"))
    if fin:
        return fin[0], (base[0] if base else fin[0]), fin[1]
    f, b = _text_money(price.get("final")), _text_money(price.get("base"))
    if f is None:
        return None
    return f, (b if b is not None else f), "TRY"


class GogProvider(BaseProvider):
    slug, name, shop_id = "gog", "GOG", 35
    min_interval = 0.8
    page_size = 48

    # Denenecek parametre kümeleri: önce TR/TRY, olmazsa daha az iddialı varyantlar (USD gelirse motor TL'ye çevirir)
    VARIANTS = (
        {"countryCode": "TR", "currencyCode": "TRY"},          # canlıda çalışan varyant (log'da doğrulandı)
        {"countryCode": "TR", "locale": "tr-TR", "currencyCode": "TRY"},
        {"countryCode": "TR"},
        {},
    )

    ORDERS = ("desc:score", "asc:title", "desc:title", "desc:releaseDate", "desc:trending", "asc:price", "desc:price")
    order = "desc:score"
    stale_dups = 480             # ilk sıralamadan sonra: üst üste bu kadar (10 sayfa) TEKRAR ürün gelirse o sıralamayı bırak

    def _page(self, variant: Dict[str, str], page: int) -> Dict[str, Any]:
        params = {"limit": self.page_size, "page": page, "order": self.order, "productType": "in:game"}
        params.update(variant)
        return self.http.get_json(CATALOG, params) or {}

    def fetch(self, limit: int) -> Iterator[RawOffer]:
        for vi, variant in enumerate(self.VARIANTS):
            first = self._page(variant, 1)
            sample = (first.get("products") or [None])[0]
            if not any(parse_product(p) for p in (first.get("products") or [])):
                log.info("GOG: varyant %d fiyat vermedi (alanlar: %s; örnek ürün anahtarları: %s; fiyat: %s)",
                            vi + 1, sorted(first.keys()), sorted((sample or {}).keys()),
                            str((sample or {}).get("price"))[:200])
                continue
            log.info("GOG: varyant %d kullanılıyor: %s", vi + 1, variant or "(parametresiz)")
            seen: set = set()
            total = 0
            for order in self.ORDERS:                     # her sıralama farklı ürünler getirebilir; tekrarlar elenir
                self.order = order
                n0 = total
                try:
                    data = first if order == self.ORDERS[0] else self._page(variant, 1)
                    dups = 0
                    for offer in self._walk(variant, data, limit):
                        if offer.url in seen:
                            dups += 1
                            if order != self.ORDERS[0] and dups >= self.stale_dups:
                                break                      # katalog zaten tamam: kalan sayfalar boşuna gezilmesin
                            continue
                        dups = 0
                        seen.add(offer.url)
                        total += 1
                        yield offer
                        if limit and total >= limit:
                            return
                except Exception as exc:  # noqa: BLE001 - desteklenmeyen sıralama diğerlerini bozmasın
                    if total == 0:
                        raise
                    log.warning("GOG: sıralama %s atlandı: %s", order, exc)
                log.info("GOG: sıralama %s bitti, +%d yeni (toplam %d)", order, total - n0, total)
                if order != self.ORDERS[0] and total == n0 and total > 0:
                    log.info("GOG: bu sıralama yeni ürün vermedi, katalog tamam; kalan sıralamalar atlanıyor")
                    break
            return
        log.error("GOG: hiçbir varyantta fiyat okunamadı; -v ile çalıştırıp yukarıdaki uyarıları bana gönderin")

    def _walk(self, variant: Dict[str, str], first: Dict[str, Any], limit: int) -> Iterator[RawOffer]:
        page, got, data = 1, 0, first
        while True:
            products = data.get("products") or []
            if not products:
                return
            for p in products:
                parsed = parse_product(p)
                title = p.get("title")
                if not parsed or not title:
                    continue
                price, regular, cur = parsed
                if price <= 0:
                    continue
                yield RawOffer(
                    title=str(title), store_slug=self.slug, shop_id=self.shop_id, shop_title=self.name,
                    price=price, regular=max(regular, price), currency=cur,
                    url=str(p.get("storeLink") or f"https://www.gog.com/en/game/{p.get('slug', '')}"),
                    drm=["DRM-free"], platforms=[str(o) for o in (p.get("operatingSystems") or [])],
                    image=str(p.get("coverHorizontal") or "") or None)
                got += 1
                if limit and got >= limit:
                    return
            log.info("GOG: sayfa %d, %d oyun", page, got)
            if page >= int(data.get("pages") or 1):
                return
            page += 1
            data = self._page(variant, page)
