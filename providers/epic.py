"""Epic Games Store - TL fiyatı GraphQL (store.epicgames.com/graphql, country=TR).
NOT: Epic bazen bot korumasıyla (HTTP 403) reddeder; o durumda sadece Epic atlanır.
Alanlar bilgiye dayanır; canlı sitede doğrulayın (`scrape --stores epic -v`).
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Iterator, Optional

from providers.base import BaseProvider, RawOffer

log = logging.getLogger("oyunfiyat.epic")
GRAPHQL = "https://store.epicgames.com/graphql"
QUERY = """query searchStoreQuery($allowCountries:String,$count:Int,$country:String!,$locale:String,
$sortBy:String,$sortDir:String,$start:Int,$category:String){Catalog{searchStore(
allowCountries:$allowCountries,category:$category,count:$count,country:$country,locale:$locale,
sortBy:$sortBy,sortDir:$sortDir,start:$start){elements{title id offerType productSlug urlSlug
price(country:$country){totalPrice{discountPrice originalPrice currencyCode currencyInfo{decimals}}}
keyImages{type url} catalogNs{mappings(pageType:"productHome"){pageSlug}} offerMappings{pageSlug pageType}}
paging{count total}}}}"""


_IMG_PREF = ("OfferImageWide", "DieselStoreFrontWide", "Thumbnail", "OfferImageTall", "DieselStoreFrontTall")


def best_image(el: Dict[str, Any]) -> Optional[str]:
    imgs = {i.get("type"): i.get("url") for i in (el.get("keyImages") or []) if i.get("url")}
    for t in _IMG_PREF:
        if imgs.get(t):
            return str(imgs[t])
    return next(iter(imgs.values()), None)


def page_slug(el: Dict[str, Any]) -> Optional[str]:
    maps = ((el.get("catalogNs") or {}).get("mappings")) or el.get("offerMappings") or []
    for m in maps:
        if m.get("pageSlug"):
            return str(m["pageSlug"])
    slug = el.get("productSlug") or el.get("urlSlug")
    return str(slug).split("/")[0] if slug and "no-slug" not in str(slug) else None


class EpicProvider(BaseProvider):
    slug, name, shop_id = "epic", "Epic Game Store", 16
    min_interval = 1.0
    page_size = 40
    barren_pages = 10            # ek geçişte üst üste bu kadar sayfada yeni fiyat çıkmazsa geçişi bırak

    # (kategori, sıralama, yön): her geçiş farklı sırayla/kapsamla tarar, tekrarlar id ile elenir
    PASSES = (("games/edition/base", "title", "ASC"),
              ("games/edition/base", "title", "DESC"),
              ("games/edition/base", "releaseDate", "DESC"),
              ("games/edition/base", "currentPrice", "ASC"),
              ("games/edition/base", "currentPrice", "DESC"),
              ("bundles/games", "title", "ASC"),
              ("games/edition", "title", "ASC"))

    def fetch(self, limit: int) -> Iterator[RawOffer]:
        seen: set = set()
        got = [0]
        for category, sort, direction in self.PASSES:
            before = got[0]
            try:
                yield from self._pass(category, sort, direction, limit, seen, got, first_pass=(before == 0 and not seen))
            except Exception as exc:  # noqa: BLE001 - bir geçiş bozulursa diğerleri sürsün
                if got[0] == 0:
                    raise
                log.warning("Epic geçişi atlandı (%s/%s %s): %s", category, sort, direction, exc)
            log.info("Epic: geçiş %s %s %s bitti, +%d yeni (toplam %d)", category, sort, direction, got[0] - before, got[0])
            if limit and got[0] >= limit:
                return

    def _pass(self, category: str, sort: str, direction: str, limit: int, seen: set, got: list, first_pass: bool = False) -> Iterator[RawOffer]:
        start = 0
        barren = 0
        while True:
            before = got[0]
            body = {"query": QUERY, "variables": {
                "allowCountries": "TR", "count": self.page_size, "country": "TR", "locale": "tr",
                "sortBy": sort, "sortDir": direction, "start": start, "category": category}}
            data = self.http.post_json(GRAPHQL, body, headers={"Referer": "https://store.epicgames.com/tr/browse"})
            store = (((data or {}).get("data") or {}).get("Catalog") or {}).get("searchStore") or {}
            elements = store.get("elements") or []
            if not elements:
                return
            for el in elements:
                if el.get("offerType") not in (None, "BASE_GAME", "BUNDLE"):
                    continue
                key = el.get("id") or el.get("title")
                if key in seen:
                    continue
                tp = (el.get("price") or {}).get("totalPrice") or {}
                if tp.get("originalPrice") is None or not el.get("title"):
                    continue
                div = 10 ** int((tp.get("currencyInfo") or {}).get("decimals", 2))
                orig, disc = tp["originalPrice"] / div, (tp.get("discountPrice") or 0) / div
                if orig <= 0 and disc <= 0:
                    continue                           # ücretsiz oyun: fiyat karşılaştırması yok
                seen.add(key)
                slug = page_slug(el)
                yield RawOffer(
                    title=str(el["title"]), store_slug=self.slug, shop_id=self.shop_id, shop_title=self.name,
                    price=disc, regular=max(orig, disc), currency=str(tp.get("currencyCode") or "TRY"),
                    url=f"https://store.epicgames.com/tr/p/{slug}" if slug else "https://store.epicgames.com/tr/",
                    drm=["Epic Games Launcher"], platforms=["Windows"], image=best_image(el))
                got[0] += 1
                if limit and got[0] >= limit:
                    return
            barren = 0 if got[0] > before else barren + 1
            if not first_pass and barren >= self.barren_pages:
                return
            start += self.page_size
            total = int((store.get("paging") or {}).get("total") or 0)
            if total and start >= total:
                return
