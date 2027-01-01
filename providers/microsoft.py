"""Microsoft Store (Windows) - gerçek TL fiyatı.

Ürün listesi Xbox'ın herkese açık "PC Game Pass - tüm bilgisayar oyunları" listesinden, fiyatlar Microsoft'un
katalog servisinden (market=TR) gelir. Yani yalnızca Game Pass kataloğundaki oyunlar kapsanır (~500).
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Iterator, Optional

from core.webhttp import WebError
from providers.base import BaseProvider, RawOffer

log = logging.getLogger("oyunfiyat.microsoft")
LIST_URL = "https://catalog.gamepass.com/sigls/v2"
LIST_ID = "fdd9e2a7-0fee-49f6-ad69-4354098401ff"            # PC Game Pass: tüm bilgisayar oyunları
CATALOG = "https://displaycatalog.mp.microsoft.com/v7.0/products"


def parse_product(product: Dict[str, Any]) -> Optional[RawOffer]:
    """Satın alınabilir, ücretli Windows oyunu değilse None."""
    if product.get("ProductKind") != "Game":
        return None
    texts = (product.get("LocalizedProperties") or [{}])[0]
    title, pid = texts.get("ProductTitle"), product.get("ProductId")
    if not title or not pid:
        return None
    best = None
    for sku in product.get("DisplaySkuAvailabilities") or []:
        for av in sku.get("Availabilities") or []:
            if not {"Purchase", "Fulfill"} <= set(av.get("Actions") or []):
                continue
            platforms = {p.get("PlatformName") for p in
                         ((av.get("Conditions") or {}).get("ClientConditions") or {}).get("AllowedPlatforms") or []}
            price = (av.get("OrderManagementData") or {}).get("Price") or {}
            value = price.get("ListPrice") or 0
            if "Windows.Desktop" in platforms and value > 0 and (best is None or value < best["ListPrice"]):
                best = price
    if best is None:
        return None
    images = {i.get("ImagePurpose"): i.get("Uri") for i in texts.get("Images") or []}
    image = next((images[k] for k in ("SuperHeroArt", "TitledHeroArt", "BoxArt") if images.get(k)), None)
    return RawOffer(title=title, store_slug="microsoft", shop_id=48, shop_title="Microsoft Store",
                    price=best["ListPrice"], regular=max(best.get("MSRP") or 0, best["ListPrice"]),
                    currency=best.get("CurrencyCode") or "TRY", url=f"https://apps.microsoft.com/detail/{pid}?gl=TR&hl=tr-TR",
                    drm=["Microsoft Store"], platforms=["Windows"],
                    image=("https:" + image if image and image.startswith("//") else image))


class MicrosoftProvider(BaseProvider):
    slug, name, shop_id = "microsoft", "Microsoft Store", 48
    min_interval = 0.5
    batch = 20

    def fetch(self, limit: int) -> Iterator[RawOffer]:
        listing = self.http.get_json(LIST_URL, {"id": LIST_ID, "language": "tr-tr", "market": "TR"}) or []
        ids = [x["id"] for x in listing if isinstance(x, dict) and x.get("id")]
        if not ids:
            raise WebError("microsoft: oyun listesi boş geldi")
        got = 0
        for start in range(0, len(ids), self.batch):
            try:
                data = self.http.get_json(CATALOG, {"bigIds": ",".join(ids[start:start + self.batch]),
                                                    "market": "TR", "languages": "tr-TR", "MS-CV": "a.1"})
            except WebError as exc:
                self.incomplete = True                       # eski fiyatlar silinmesin
                log.warning("microsoft: ürün grubu atlandı: %s", exc)
                continue
            for product in (data or {}).get("Products") or []:
                offer = parse_product(product)
                if offer:
                    yield offer
                    got += 1
                    if limit and got >= limit:
                        return
        log.info("microsoft: %d fiyat (%d oyunluk listeden)", got, len(ids))
