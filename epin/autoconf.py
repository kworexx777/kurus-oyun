"""Otomatik mağaza kurulumu: ana sayfadan Valorant/PUBG/Robux... sayfalarını bulur, her adayı gerçekten
okuyup (en az MIN_OFFERS teklif) doğrular ve `pages` listesini üretir. Doğrulanamayan aday yazılmaz."""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List

from providers._html import HTML_HEADERS

from .catalog import Product, REGIONS, fold
from .discover import find_product_links
from .parse import extract
from .sources import is_challenge

log = logging.getLogger("oyunfiyat.epin")
MIN_OFFERS = 2
CANDIDATES = 3         # ürün başına en fazla kaç aday sayfa denenir
KEEP_PER_PRODUCT = 2   # ürün başına en fazla kaç sayfa kaydedilir (kod + ID yükleme gibi)


def region_from_url(url: str) -> str:
    path = fold(re.sub(r"https?://[^/]+", "", url)).replace("-", " ").replace("_", " ").replace("/", " ")
    for name, pat in REGIONS:
        if re.search(pat, path):
            return name
    return ""


SKIP_URL = re.compile(r"hesap(?!\.com)|account|random|/blog|/haber|/news|gundem|kampanya|ilan|/en/|/ru/|/ar(?:-\w+)?/|elo-|boost|skin|bize-sat|satis-yap|sepet|cart|login|giris|"
                      r"pass|bilet|-usa\b|usd|eur|rise-online.*mobil|search|arama|\?|\.(?:png|jpe?g|webp|svg|css|js|xml)$", re.I)


def _candidates(markup: str, base: str, products: Dict[str, Product], slug: str, allowed: Any) -> List[str]:
    out = []
    for u in find_product_links(markup, base, products).get(slug, []):
        path = re.sub(r"https?://[^/]+", "", u)
        region = region_from_url(u)
        if u.rstrip("/") == base.rstrip("/") or SKIP_URL.search(path) or (allowed and region and region not in allowed):
            continue
        out.append(u)
    unit = re.compile(rf"\b(?:{products[slug].unit_re}|kart\w*|kod\w*|cuzdan|tr|turkiye)\b")
    # önce birimi/TR'yi söyleyen ve tek paket sayfası olmayan (adresinde büyük sayı geçmeyen) liste sayfaları
    return sorted(out, key=lambda u: (bool(re.search(r"[-/]\d{2,6}-", u)), not unit.search(fold(re.sub(r"[-_/]", " ", u)))))


def discover_pages(cfg: Dict[str, Any], products: Dict[str, Product], http: Any, allowed: Any = None) -> List[Dict[str, Any]]:
    """Ana sayfa -> ürün sayfası; ürün sayfası yalnızca alt kategorilere bağlıyorsa bir seviye daha iner.
    `allowed`: izinli bölgeler (örn. ['TR']); adresinden başka bölge anlaşılan sayfalar hiç indirilmez."""
    home = str(cfg.get("ana_sayfa") or "")
    if not home:
        return []
    markup = http.get_text(home, headers=HTML_HEADERS)
    currency = str(cfg.get("currency") or "TRY")
    pages: List[Dict[str, Any]] = []
    fails = 0
    for slug in products:
        if slug == "delta_force_mobile":                   # Steam sürümüyle aynı sayfalar bulunur; adresinde Garena yazan aşağıda ayrılır
            continue
        kept, seen, queue = 0, set(), _candidates(markup, home, products, slug, allowed)[:CANDIDATES]
        tried: set = set()
        while queue and kept < KEEP_PER_PRODUCT and len(tried) < CANDIDATES + 2:
            url = queue.pop(0)
            if url in tried:
                continue
            tried.add(url)
            try:
                page = http.get_text(url, headers=HTML_HEADERS)
            except Exception as exc:  # noqa: BLE001
                if is_challenge(exc):
                    raise                                  # korumalı site: aday denemeye devam edip yüklenme
                if type(exc).__name__ == "BudgetExceeded":
                    log.warning("[epin:%s] keşif süresi doldu, bulunan %d sayfayla devam", cfg.get("slug"), len(pages))
                    return pages
                fails += 1
                log.info("[epin:%s] aday okunamadı %s: %s", cfg.get("slug"), url, exc)
                if fails >= 6:
                    return pages
                continue
            offers = [o for o in extract(page, url, products, slug, currency) if o["product"].startswith(slug)]
            sig = {(o["amount"], round(o["price"], 2)) for o in offers}
            if len(offers) < MIN_OFFERS:
                queue = [u for u in _candidates(page, url, products, slug, allowed) if u not in tried][:3] + queue
                continue
            if not sig - seen:
                continue
            seen |= sig
            entry = {"product": "delta_force_mobile" if slug == "delta_force" and "garena" in url else slug, "url": url}
            region = region_from_url(url)
            if region:
                entry["region"] = region
            pages.append(entry)
            kept += 1
    return pages
