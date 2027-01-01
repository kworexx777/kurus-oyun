"""E-pin fiyat kaynakları.

1) ManualSource  : data/epin_manuel.json (elle/başka araçla girilen fiyatlar) - hemen çalışır.
2) HtmlSource    : data/epin_magazalar.json içinde tanımlı mağaza liste sayfalarını okur (providers/_html.py ayrıştırıcısı).
                   Mağaza adresleri SİZİN tarafınızdan doğrulanıp `enabled: true` yapılmalıdır (bkz. README).
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from .catalog import Product, classify, detect_region, offer_region, region_unsure

log = logging.getLogger("oyunfiyat.epin")

STOP = threading.Event()          # Ctrl+C: çalışan mağaza iş parçacıkları bir sonraki sayfada durur
CHALLENGE_RE = re.compile(r"just a moment|attention required|cf-chl|challenge-platform|enable javascript and cookies", re.I)


def is_challenge(exc: BaseException) -> bool:
    """Cloudflare vb. 'tarayıcı doğrulaması' sayfası mı? (otomatik okunamaz; denemeye devam etmeyiz)"""
    return getattr(exc, "status", None) in (403, 429, 503) and bool(CHALLENGE_RE.search(str(exc)))


def short_error(exc: BaseException) -> str:
    if is_challenge(exc):
        return "Cloudflare/bot doğrulaması: site otomatik okumaya izin vermiyor"
    msg = str(exc).split(" | yanıt:")[0]
    st = getattr(exc, "status", None)
    if st == 503:
        msg += " (site geçici olarak yanıt vermiyor ya da isteği reddediyor)"
    return msg[:220]


@dataclass
class EpinOffer:
    product: str
    amount: int
    shop_slug: str
    shop: str
    price: float
    currency: str
    url: str
    region: str = ""
    regular: Optional[float] = None
    updated: str = ""
    stock: Optional[bool] = None      # True: satılıyor, False: tükendi, None: sayfadan anlaşılmadı
    note: str = ""                    # "Google Play" / "App Store": oyun parası değil, o mağazanın bakiyesi teslim edilir
    unsure: str = ""                  # neden emin değiliz (quality.REASONS anahtarı): fiyat listesine girmez, ayrı listelenir


def doubt(product: str, amount: int, title: str, urls: str, page: Dict[str, Any], tr_robux: set) -> str:
    """Paketin Türkiye hesabında yazan miktarı vereceğinden neden emin değiliz? ('' = sorun yok)
    Robux kodlarını satan mağazalar tam miktarın yalnızca dolar hesabına geldiğini yazıyor; aksi yazmayan kod kesin sayılmaz.
    Sayfa ayarı: `kesin` true ya da miktar listesi (mağaza açıkça söylüyor), `supheli` neden (sayfanın kendi ürünü için)."""
    sure = page.get("kesin")
    if sure is True or amount in (sure or ()):
        return ""
    if page.get("supheli") and product == page.get("product"):
        return str(page["supheli"])
    if product == "roblox":
        return "" if amount in tr_robux else "dolar"
    return "bolge" if region_unsure(product, amount, title, urls) else ""


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())


class ManualSource:
    def __init__(self, path: Path, products: Dict[str, Product]) -> None:
        self.path, self.products = Path(path), products
        self.skipped = 0

    def load(self) -> List[EpinOffer]:
        if not self.path.is_file():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            rows = data["offers"] if isinstance(data, dict) else data
            mtime = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(self.path.stat().st_mtime))
        except (OSError, ValueError, KeyError) as exc:
            log.warning("epin_manuel.json okunamadı: %s", exc)
            return []
        out: List[EpinOffer] = []
        for r in rows:
            try:
                prod = str(r["product"])
                if prod not in self.products:
                    raise KeyError(prod)
                price = float(r["price"])
                amount = int(r["amount"])
                if price <= 0 or amount <= 0:
                    raise ValueError("fiyat/miktar > 0 olmalı")
                shop = str(r["shop"]).strip()
                out.append(EpinOffer(
                    product=prod, amount=amount, shop_slug=str(r.get("shop_slug") or shop.lower().replace(" ", "-")),
                    shop=shop, price=price, currency=str(r.get("currency") or "TRY").upper(),
                    url=str(r.get("url") or ""), region=str(r.get("region") or ""),
                    regular=float(r["regular"]) if r.get("regular") else None,
                    updated=str(r.get("updated") or mtime), stock=r.get("stock", True)))
            except (KeyError, ValueError, TypeError) as exc:
                self.skipped += 1
                log.warning("epin_manuel.json: geçersiz satır atlandı (%s): %s", exc, str(r)[:120])
        return out


class HtmlSource:
    """epin_magazalar.json'daki tek bir mağazayı okur."""

    def __init__(self, cfg: Dict[str, Any], products: Dict[str, Product], http: Any = None) -> None:
        self.cfg, self.products = cfg, products
        self.slug = str(cfg["slug"])
        self.name = str(cfg.get("name") or self.slug)
        self.currency = str(cfg.get("currency") or "TRY").upper()
        self.default_region = str(cfg.get("region") or "")
        self.error = ""
        self.tr_only = False          # True: başka bölgenin aynı miktarlı paketi, Türkiye paketinin fiyatı yerine geçemez
        self.blocked = ""
        self.failed_pages: List[str] = []
        if http is None:
            from core.webhttp import WebHttp
            # hızlı vazgeç: 1 yeniden deneme, 20 sn zaman aşımı (engelleyen/yanıt vermeyen siteyi dakikalarca bekletme)
            http = WebHttp(min_interval=float(cfg.get("min_interval") or 2.0), timeout=20.0, max_retries=1, ssl_fallback=True)
            http.set_budget(float(cfg.get("sure_sn") or 240))
        self.http = http

    def fetch(self) -> Iterator[EpinOffer]:
        from providers._html import HTML_HEADERS
        from .parse import extract, robux_for_tr
        self.page_counts: List[tuple] = []
        consecutive_fail = 0
        for page_cfg in self.cfg.get("pages", []):
            hint = page_cfg.get("product")
            region = str(page_cfg.get("region") or "")
            tpl = str(page_cfg["url"])
            seen = set()
            total = 0
            failed = False
            for page in range(1, int(page_cfg.get("max_pages") or 1) + 1):
                url = tpl.format(page=page) if "{page}" in tpl else tpl
                if STOP.is_set():
                    return
                try:
                    markup = self.http.get_text(url, headers=HTML_HEADERS)
                    consecutive_fail = 0
                except Exception as exc:  # noqa: BLE001 - tek sayfa çökerse diğer sayfalar sürsün
                    self.error = short_error(exc)
                    self.failed_pages.append(url)
                    failed = True
                    if is_challenge(exc):
                        self.blocked = self.error
                        log.warning("[epin:%s] %s", self.slug, self.error)
                        return                                      # korumalı siteye daha fazla istek atma
                    log.warning("[epin:%s] %s okunamadı: %s", self.slug, url, self.error)
                    consecutive_fail += 1
                    if type(exc).__name__ == "BudgetExceeded":
                        self.error = "süre sınırı doldu"
                        return
                    if consecutive_fail >= 2:
                        self.error += " (art arda 2 sayfa okunamadı; bu mağaza şimdilik atlandı)"
                        return
                    break
                fresh = 0
                tr_robux = robux_for_tr(markup) if hint == "roblox" else set()
                for c in extract(markup, url, self.products, hint, self.currency, tr_only=self.tr_only):
                    key = (c["product"], c["amount"], c["url"])
                    if key in seen:
                        continue
                    seen.add(key)
                    fresh += 1
                    link = c.get("url") or url
                    prod = self.products.get(c["product"])
                    yield EpinOffer(
                        product=c["product"], amount=c["amount"], shop_slug=self.slug, shop=self.name, price=float(c["price"]),
                        currency=c["currency"] or self.currency, url=c["url"],
                        region=offer_region(c["product"], getattr(prod, "kind", ""), c["title"], link + " " + url, region, self.default_region),
                        unsure=doubt(c["product"], c["amount"], c["title"], link + " " + url, page_cfg, tr_robux),
                        regular=float(c["regular"]) if c.get("regular") else None, updated=_now_iso(), stock=c.get("stock"), note=c.get("note") or str(page_cfg.get("not") or "") or ("Kod gelir; miktar yaklaşık, Türkiye hesabı için yazılmış" if c["product"] == "roblox" and c["amount"] in tr_robux else ""))
                total += fresh
                if "{page}" not in tpl or not fresh:
                    break
            if failed:
                continue                                           # ağ hatası: "adres yanlış" uyarısı verme
            self.page_counts.append((tpl, total))
            if total == 0:
                log.warning("[epin:%s] 0 teklif: %s (adres yanlış ya da sayfa JavaScript ile çiziliyor olabilir)", self.slug, tpl)
