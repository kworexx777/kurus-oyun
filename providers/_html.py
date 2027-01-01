"""HTML mağaza çekicileri için ortak araçlar (başında '_' olduğu için yükleyici bunu mağaza saymaz).

Mantık (siteye özel sınıf adı bilmeden çalışır):
  1) Sayfada schema.org JSON-LD ürün/fiyat varsa onu kullan (en güvenilir).
  2) Yoksa ürün bağlantılarını (product_re ile) bul, her bağlantıdan bir sonrakine kadar olan HTML
     penceresinde başlık + fiyat(lar)ı ara. İki fiyat varsa küçüğü güncel, büyüğü normal fiyattır.
Siteler JS ile çiziliyorsa (HTML'de fiyat yoksa) çalışmaz: `python main.py probe <mağaza>` bunu söyler.
"""
from __future__ import annotations

import html as htmllib
import json
import logging
import re
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple
from urllib.parse import urljoin

from core.webhttp import BudgetExceeded, WebError
from providers.base import BaseProvider, RawOffer

log = logging.getLogger("oyunfiyat.html")

CUR_SYM = {"₺": "TRY", "TL": "TRY", "TRY": "TRY", "$": "USD", "US$": "USD", "USD": "USD",
           "€": "EUR", "EUR": "EUR", "£": "GBP", "GBP": "GBP"}
_SYM = r"(?:₺|TRY|TL|US\$|USD|\$|€|EUR|£|GBP)"
_NUM = r"\d[\d.,   ]*\d|\d"
# önek: "₺649,50" "$39.99"   sonek: "19,99 €" "649,50 TL"  ("Far Cry 6 ₺649" içindeki 6'yı fiyat sanmamak için
# ₺ $ £ sonek olarak sadece arkasında rakam yoksa kabul edilir)
PRICE_RE = re.compile(rf"(?<![A-Za-z])({_SYM})\s*({_NUM})|({_NUM})\s*(?:(€|EUR|TL|TRY|USD|GBP)(?![A-Za-z])|(₺|\$|£)(?!\s*\d))")
HTML_HEADERS = {"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}


def parse_number(s: str) -> Optional[float]:
    """'1.299,00' / '1,299.00' / '19,99' / '19.99' / '1.299' -> float"""
    s = re.sub(r"[\s  ]", "", s)
    if not s or not re.search(r"\d", s):
        return None
    last_c, last_d = s.rfind(","), s.rfind(".")
    if last_c >= 0 and last_d >= 0:
        dec = "," if last_c > last_d else "."
        s = s.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif last_c >= 0 or last_d >= 0:
        sep = "," if last_c >= 0 else "."
        tail = s.split(sep)[-1]
        if s.count(sep) > 1 or len(tail) == 3:       # '1.299' / '1,299,000' -> binlik
            s = s.replace(sep, "")
        else:
            s = s.replace(sep, ".")
    try:
        return float(s)
    except ValueError:
        return None


def find_prices(text: str) -> List[Tuple[float, str]]:
    out = []
    for m in PRICE_RE.finditer(text):
        sym, num = (m.group(1), m.group(2)) if m.group(1) else (m.group(4) or m.group(5), m.group(3))
        val = parse_number(num)
        if val is not None and val >= 0:
            out.append((val, CUR_SYM.get(sym.upper(), CUR_SYM.get(sym, "USD"))))
    return out


def strip_tags(s: str) -> str:
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def _clean(markup: str) -> str:
    markup = re.sub(r"<!--.*?-->", " ", markup, flags=re.S)
    return re.sub(r"<(script|style|noscript|svg)\b.*?</\1>", " ", markup, flags=re.S | re.I)


# ---------------------------------------------------------------- JSON-LD
def _ld_image(v: Any, base: str) -> Optional[str]:
    if isinstance(v, list) and v:
        v = v[0]
    if isinstance(v, dict):
        v = v.get("url")
    return urljoin(base, v) if isinstance(v, str) and v else None


def jsonld_products(markup: str, base_url: str) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for n in node:
                walk(n)
        elif isinstance(node, dict):
            typ = node.get("@type")
            types = typ if isinstance(typ, list) else [typ]
            if "Product" in types and node.get("name") and node.get("offers"):
                offers = node["offers"]
                offers = offers[0] if isinstance(offers, list) and offers else offers
                if isinstance(offers, dict):
                    price = offers.get("price") or (offers.get("priceSpecification") or {}).get("price") \
                        or offers.get("lowPrice")
                    val = parse_number(str(price)) if price is not None else None
                    if val is not None:
                        item = {"title": strip_tags(str(node["name"])), "price": val,
                                "currency": str(offers.get("priceCurrency") or "").upper() or None,
                                "url": urljoin(base_url, str(node.get("url") or offers.get("url") or ""))}
                        img = _ld_image(node.get("image"), base_url)
                        if img:
                            item["image"] = img
                        found.append(item)
            for v in node.values():
                if isinstance(v, (list, dict)):
                    walk(v)
    for m in re.finditer(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', markup, re.S | re.I):
        try:
            walk(json.loads(htmllib.unescape(m.group(1)).strip()))
        except ValueError:
            continue
    return found


# ---------------------------------------------------------------- kartlar
_IMG_TAG = re.compile(r"<img\b[^>]*>", re.I)
_IMG_SRC = re.compile(r'\b(?:data-src|data-lazy-src|data-original|data-srcset|srcset|src)=["\']([^"\']+)["\']', re.I)
_BAD_IMG = re.compile(r"(?:^data:|placeholder|spacer|blank|loading|logo|icon|sprite|flag|\.svg|\.gif|pixel)", re.I)


def _image_of(window: str, base: str) -> Optional[str]:
    for tag in _IMG_TAG.finditer(window):
        for m in _IMG_SRC.finditer(tag.group(0)):
            src = m.group(1).split(",")[0].strip().split(" ")[0]
            if src and not _BAD_IMG.search(src):
                u = urljoin(base, src)
                if u.startswith(("http://", "https://")):
                    return u
    return None

_TITLE_ATTR = re.compile(r'\b(?:title|aria-label)=(?:"([^"]{2,140})"|\'([^\']{2,140})\')', re.I)
_ALT = re.compile(r'<img\b[^>]*\balt=(?:"([^"]{2,140})"|\'([^\']{2,140})\')', re.I)
_PREFIX = re.compile(r"^(?:show details for|go to product|view details for|view product|buy|details for|"
                     r"ürüne git|ürün detayı)\s*[:\-]?\s*", re.I)
_HEAD = re.compile(r"<h[1-6][^>]*>(.*?)</h[1-6]>", re.S | re.I)
_CLASS_TITLE = re.compile(r'class=["\'][^"\']*(?:title|name)[^"\']*["\'][^>]*>(.*?)<', re.S | re.I)


def _title_of(window: str) -> Optional[str]:
    tag_end = window.find(">")
    cands: List[str] = []
    m = _TITLE_ATTR.search(window[:tag_end + 1] if tag_end > 0 else window)
    if m:
        cands.append(m.group(1) or m.group(2))
    for rx in (_HEAD, _CLASS_TITLE):
        for mm in rx.finditer(window):
            cands.append(strip_tags(mm.group(1)))
    m = _ALT.search(window)
    if m:
        cands.append(m.group(1) or m.group(2))
    m = re.match(r"<a\b[^>]*>(.*?)</a>", window, re.S | re.I)
    if m:
        cands.append(strip_tags(m.group(1)))
    for c in cands:
        c = _PREFIX.sub("", htmllib.unescape(c).strip()).strip()
        if 2 <= len(c) <= 120 and "{{" not in c and "}}" not in c and "<" not in c and not find_prices(c) and not re.fullmatch(r"[-+%\d\s.,]+", c) \
                and c.lower() not in {"buy now", "add to cart", "sepete ekle", "satın al", "wishlist", "details"}:
            return c
    return None


def _bad_href(h: str) -> bool:
    return any(x in h for x in ("{{", "}}", "<", "\n", "\t")) or h.strip().startswith(("javascript:", "mailto:", "tel:"))


def _anchors(html: str, base_url: str) -> List[Tuple[int, str]]:
    out = []
    for m in re.finditer(r'<a\b[^>]*?\bhref=["\']([^"\'#]+)', html, re.I):
        if _bad_href(m.group(1)):
            continue
        full = urljoin(base_url, htmllib.unescape(m.group(1)).strip().replace(" ", "%20"))
        out.append((m.start(), full.split("?")[0].split("#")[0]))
    return out


def _slug_title(url: str) -> Optional[str]:
    seg = [s for s in url.split("?")[0].rstrip("/").split("/") if s][-1] if url else ""
    seg = re.sub(r"[-_](pc|steam|key|global|eu|row)$", "", seg, flags=re.I)
    words = [w for w in re.split(r"[-_]+", seg) if w]
    return " ".join(w.capitalize() for w in words) if len(words) >= 1 and len(seg) >= 3 else None


def _cards_from(html: str, firsts: Dict[str, int], default_currency: str, slug_titles: bool = False) -> Tuple[List[Dict[str, Any]], int]:
    items = sorted(firsts.items(), key=lambda kv: kv[1])
    cards: List[Dict[str, Any]] = []
    for i, (url, pos) in enumerate(items):
        end = items[i + 1][1] if i + 1 < len(items) else pos + 5000
        window = html[pos:min(end, pos + 6000)]
        title = _title_of(window) or (_slug_title(url) if slug_titles else None)
        prices = find_prices(strip_tags(window))
        if not title or not prices:
            continue
        cur = prices[0][1] if prices[0][1] != "USD" or "$" in strip_tags(window) else default_currency
        pos_prices = sorted({p for p, c in prices[:4] if c == cur and p > 0})
        if not pos_prices:
            continue
        card = {"title": title, "price": pos_prices[0], "regular": pos_prices[-1], "currency": cur, "url": url}
        img = _image_of(window, url)
        if img:
            card["image"] = img
        cards.append(card)
    return cards, len(items)


def extract_cards(markup: str, base_url: str, product_re: str,
                  default_currency: str = "USD", slug_titles: bool = False) -> List[Dict[str, Any]]:
    html = _clean(markup)
    pat = re.compile(product_re)
    firsts: Dict[str, int] = {}
    for pos, url in _anchors(html, base_url):
        if pat.search(url):
            firsts.setdefault(url, pos)
    return _cards_from(html, firsts, default_currency, slug_titles)[0]


def _shape(url: str, host: str) -> Optional[str]:
    """/DD-X1/elden-ring -> '*/*'   /game/elden-ring -> 'game/*'   /en/pc -> 'en/pc'"""
    from urllib.parse import urlparse
    p = urlparse(url)
    if p.netloc != host:
        return None
    segs = [s for s in p.path.split("/") if s]
    if not segs or len(segs) > 5:
        return None
    return "/".join(s if (s.isalpha() and len(s) <= 14) else "*" for s in segs)


def auto_cards(markup: str, base_url: str, default_currency: str = "USD", slug_titles: bool = False) -> Tuple[List[Dict[str, Any]], str]:
    """Ürün-bağlantı deseni bilinmiyorsa: bağlantıları biçimine göre gruplar, en çok başlık+fiyat veren
    grubu ürün listesi sayar. Dönen: (kartlar, seçilen biçim)."""
    from urllib.parse import urlparse
    html = _clean(markup)
    host = urlparse(base_url).netloc
    groups: Dict[str, Dict[str, int]] = {}
    for pos, url in _anchors(html, base_url):
        sh = _shape(url, host)
        if sh:
            groups.setdefault(sh, {}).setdefault(url, pos)
    best: Tuple[float, List[Dict[str, Any]], str] = (0.0, [], "")
    for sh, firsts in groups.items():
        if len(firsts) < 5:
            continue
        cards, n = _cards_from(html, firsts, default_currency, slug_titles)
        ratio = len(cards) / max(n, 1)
        if len(cards) >= 5 and ratio >= 0.6 and len(cards) * ratio > best[0]:
            best = (len(cards) * ratio, cards, sh)
    return best[1], best[2]


def parse_listing(markup: str, base_url: str, product_re: str, default_currency: str, slug_titles: bool = False) -> List[Dict[str, Any]]:
    ld = jsonld_products(markup, base_url)
    if len(ld) >= 3:
        return [{"title": d["title"], "price": d["price"], "regular": d["price"],
                 "currency": d["currency"] or default_currency, "url": d["url"],
                 **({"image": d["image"]} if d.get("image") else {})} for d in ld]
    cards = extract_cards(markup, base_url, product_re, default_currency, slug_titles) if product_re else []
    if len(cards) >= 3:
        return cards
    return auto_cards(markup, base_url, default_currency, slug_titles)[0]


_PAGE_PARAM = re.compile(r"([?&](?:page|p|pg|pagenumber|pageno|paged|pagina)=)(\d+)", re.I)
_PAGE_PATH = re.compile(r"(/page[/-])(\d+)", re.I)
_LISTING_WORDS = re.compile(r"(game|browse|catalog|all|new|top|best|deal|sale|search|store|categor|release|pc|"
                            r"oyun|urun|product)", re.I)


def pagination_templates(markup: str, page_url: str) -> List[str]:
    """Sayfadaki 'sonraki sayfa' bağlantılarından {page} içeren adres şablonları çıkarır."""
    from collections import Counter
    from urllib.parse import urlparse
    host = urlparse(page_url).netloc
    counts: Counter = Counter()
    for m in re.finditer(r'<a\b[^>]*?\bhref=["\']([^"\'#]+)', _clean(markup), re.I):
        if _bad_href(m.group(1)):
            continue
        u = urljoin(page_url, htmllib.unescape(m.group(1)).strip().replace(" ", "%20"))
        if urlparse(u).netloc != host or "{" in u or "}" in u:
            continue
        if _PAGE_PARAM.search(u):
            counts[_PAGE_PARAM.sub(lambda x: x.group(1) + "{page}", u, count=1)] += 1
        elif _PAGE_PATH.search(u):
            counts[_PAGE_PATH.sub(lambda x: x.group(1) + "{page}", u, count=1)] += 1
    return [u for u, _ in counts.most_common(4)]


def with_page_param(url: str, name: str) -> str:
    base = url.split("#")[0]
    return base + ("&" if "?" in base else "?") + f"{name}={{page}}"


def listing_links(markup: str, page_url: str, limit: int = 12) -> List[str]:
    """Ürün olmayan, liste/kategori gibi görünen aynı-site bağlantıları (tarama adayları)."""
    from collections import Counter
    from urllib.parse import urlparse
    host = urlparse(page_url).netloc
    seen: Dict[str, int] = {}
    for pos, url in _anchors(_clean(markup), page_url):
        pu = urlparse(url)
        if pu.netloc != host or url.rstrip("/") == page_url.rstrip("/"):
            continue
        segs = [s for s in pu.path.split("/") if s]
        if not segs or len(segs) > 3 or not _LISTING_WORDS.search(pu.path):
            continue
        if re.search(r"(login|cart|account|blog|faq|help|cookie|privacy|terms|contact|about|bundle/)", pu.path, re.I):
            continue
        seen.setdefault(url, pos)
    return list(seen)[:limit]


def digest(raw: str, base_url: str) -> str:
    """Kart okunamayan sayfanın kısa özeti: yapıyı yapıştırarak paylaşabilmek için."""
    from collections import Counter
    from urllib.parse import urlparse
    host = urlparse(base_url).netloc
    body = _clean(raw)
    m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.S | re.I)
    shapes: Counter = Counter()
    sample: Dict[str, str] = {}
    for _, url in _anchors(body, base_url):
        sh = _shape(url, host)
        if sh:
            shapes[sh] += 1
            sample.setdefault(sh, url)
    hints = sorted({h.lower() for h in re.findall(r"algolia|__NEXT_DATA__|__NUXT__|ng-app|data-reactroot|"
                                                    r"window\.__[A-Z_]+__|cf-chl|Just a moment|captcha", raw, re.I)})
    api = []
    for u in re.findall(r"[\"'](https?://[^\"'\s]{0,120}(?:algolia|/api/|search|graphql)[^\"'\s]{0,80})[\"']", raw, re.I):
        if u not in api:
            api.append(u)
    out = [f"    -- ÖZET: <title>={strip_tags(m.group(1))[:80] if m else '-'}",
           f"    -- ipuçları: {', '.join(hints) or '-'}",
           f"    -- fiyat benzeri metin sayısı: {len(find_prices(strip_tags(body)))}",
           "    -- bağlantı biçimleri: " + "; ".join(f"{s} x{n} (örn {sample[s][:90]})" for s, n in shapes.most_common(6)),
           "    -- api/arama adresleri: " + (" | ".join(a[:110] for a in api[:6]) or "-"),
           "    -- sayfa metni: " + strip_tags(body)[:220]]
    return "\n".join(out)


class HtmlStoreProvider(BaseProvider):
    """Sayfalı liste sayfalarından okuyan mağaza. Alt sınıf sadece ayar verir."""
    base_url: str = ""
    list_urls: Tuple[str, ...] = ()      # {page} içeren aday adresler; ilk işe yarayan seçilir
    product_re: str = ""                 # ürün bağlantısını tanıyan regex
    default_currency: str = "USD"
    first_page: int = 1
    extra_listing_re: str = ""            # doluysa: ana listeden başka, bu desene uyan tüm liste sayfaları da gezilir
    max_extra_listings: int = 40
    max_sort_variants: int = 11          # 0: sıralama varyantları kapalı
    max_category_listings: int = 40      # 0: kategori gezme kapalı
    slug_titles: bool = False            # başlık sayfada yoksa (şablon artığı) bağlantı adından üret
    max_pages: int = 400
    experimental = True
    min_interval = 1.5
    rate_limit_wait = 0.0     # >0: 429'da bu kadar x deneme sırası bekle (sn)
    http_retries = 3
    # 429/5xx/bağlantı hatası: WebHttp'nin kendi denemeleri bitince burada sırayla bu kadar saniye soğuma beklenip sayfa yeniden denenir.
    cooldown_waits: Tuple[float, ...] = (30.0, 60.0, 120.0)
    max_failed_pages = 3      # üst üste bu kadar sayfa (soğumalara rağmen) okunamazsa geçişi bırak; tek bozuk sayfa atlanıp devam edilir
    exclude_listing_re: str = ""       # doluysa: adresi bu desene uyan kategori/liste sayfaları gezilmez (oyun olmayan kategoriler)
    max_barren_pages = 6               # üst üste bu kadar sayfada hiç ürün kabul edilmezse (hepsi oyun dışı) o listeyi bırak
    time_budget = 0.0                  # >0: mağaza taraması bu kadar saniyeden uzun sürmesin (aşılırsa yarım sayılır, eski fiyatlar korunur)
    workers = 1               # >1: sayfalar önceden istenir; istek BAŞLATMA aralığı (min_interval) değişmez, yalnızca bekleme süreleri üst üste biner
    error_waits: Tuple[float, ...] = (5.0,)     # 429 dışı hata (ör. tek bozuk sayfa, HTTP 500): kısa dene, atla, liste sonunda bir kez daha dene
    max_slowdown = 3.0        # 429 yedikçe sabit hızlı (no_scale) mağazada istek aralığı en fazla bu kadar katına çıkar

    def __init__(self, http=None) -> None:
        from core.webhttp import WebHttp
        super().__init__(http or WebHttp(min_interval=self.min_interval, ssl_fallback=True, scalable=not self.no_scale,
                                         rate_limit_wait=self.rate_limit_wait, max_retries=self.http_retries))
        self._deadline = 0.0
        self._t0 = time.monotonic()
        self._pages_done = 0
        self._cooldowns = 0
        self._slow = 1.0          # no_scale mağazada kendi kendine ayarlanan yavaşlatma çarpanı
        self._ok_streak = 0
        self.verdicts: Dict[str, Tuple[Optional[bool], Optional[bool]]] = {}    # adres -> (Türkiye'de çalışır, stokta); bkz. core/bolge.py

    def accept(self, title: str) -> bool:
        """Alt sınıf: oyun olmayan / başka platform ürünlerini (gift card, top-up, konsol anahtarı) ele."""
        return True

    def _url(self, tpl: str, page: int) -> str:
        return tpl.format(page=page)

    def _get(self, url: str) -> str:
        return self.http.get_text(url, headers=HTML_HEADERS)

    @staticmethod
    def _retryable(exc: WebError) -> bool:
        return exc.status is None or exc.status == 429 or exc.status >= 500

    def _set_slow(self, factor: float) -> None:
        """Sabit hızlı (no_scale) mağazada 429'dan sonra istek aralığını açar/gevşetir; ölçekli mağazada WebHttp zaten yapıyor."""
        if self.http.scalable:
            return
        self._slow = max(1.0, min(factor, self.max_slowdown))
        self.http.min_interval = self.min_interval * self._slow

    def _pause(self, seconds: float) -> None:
        """Bekler; mağazaya ayrılan süreye sığmıyorsa BudgetExceeded fırlatır."""
        (getattr(self.http, "_wait", None) or self.http._sleep)(seconds)     # noqa: SLF001

    def _get_patient(self, url: str) -> str:
        """Sayfayı alır; 429/5xx olursa pes etmez: soğuma bekler, hızı kısar, yeniden dener (cooldown_waits bitince hata fırlatır)."""
        waits = list(self.cooldown_waits)
        others = 0
        while True:
            try:
                text = self._get(url)
            except BudgetExceeded:
                raise
            except WebError as exc:
                if exc.status != 429:
                    if others >= len(self.error_waits) or not self._retryable(exc):
                        raise
                    others += 1
                    self._pause(self.error_waits[others - 1])
                    continue
                if not waits:
                    raise
                wait = waits.pop(0)
                self._cooldowns += 1
                if exc.status == 429:
                    self._set_slow(self._slow * 1.5)
                log.warning("%s: %s -> %s; %.0f sn soğuma bekleniyor, sonra bu sayfa yeniden denenecek (%d hak kaldı)",
                            self.slug, url[:80], exc, wait, len(waits))
                self._pause(wait)
                continue
            self._ok_streak += 1
            if self._slow > 1.0 and self._ok_streak >= 25:
                self._set_slow(self._slow / 1.25)
                self._ok_streak = 0
            return text

    def _cards(self, url: str) -> List[Dict[str, Any]]:
        return self.parse_page(self._get_patient(url))

    def parse_page(self, markup: str) -> List[Dict[str, Any]]:
        """Kartlarda `skip`: ürün görüldü ama satılmıyor / Türkiye'de geçerli değil (teklif üretilmez)."""
        return parse_listing(markup, self.base_url, self.product_re, self.default_currency, self.slug_titles)

    # ---- şablon seçimi ----------------------------------------------------
    def _paginated(self, tpl: str):
        """(sayfa-1 kartları, sayfalama çalışıyor mu)"""
        first = self._cards(self._url(tpl, self.first_page))
        if len(first) < 3:
            return first, False
        second = self._cards(self._url(tpl, self.first_page + 1))
        return first, bool({c["url"] for c in second} - {c["url"] for c in first})

    MAX_TEMPLATE_TRIES = 14

    def _try_tpl(self, tpl: str, state: Dict[str, Any]) -> bool:
        state["n"] = state.get("n", 0) + 1
        if state["n"] > self.MAX_TEMPLATE_TRIES:          # sonsuz aday listesine takılma
            return False
        try:
            first, ok = self._paginated(tpl)
        except WebError as exc:
            log.info("%s: %s çalışmadı: %s", self.slug, tpl, exc)
            return False
        if len(first) >= 3 and (state.get("fallback") is None or len(first) > state["fallback"][1]):
            state["fallback"] = (tpl, len(first))
        return ok

    def _pick_template(self) -> Optional[str]:
        state: Dict[str, Any] = {"fallback": None}
        for tpl in self.list_urls:                                   # 1) ayarlı adaylar
            if self._try_tpl(tpl, state):
                return tpl
        seeds = [self._url(state["fallback"][0], self.first_page)] if state["fallback"] else []
        seeds.append(self.base_url + "/")
        tried = set(self.list_urls)
        for seed in seeds:                                           # 2) sayfadaki sayfalama bağlantıları
            try:
                html = self._get(seed)
            except WebError:
                continue
            for tpl in pagination_templates(html, seed):
                if tpl not in tried:
                    tried.add(tpl)
                    if self._try_tpl(tpl, state):
                        log.info("%s: sayfalama otomatik bulundu: %s", self.slug, tpl)
                        return tpl
        try:                                                         # 3) liste/kategori sayfalarını tara
            root = self._get(self.base_url + "/")
        except WebError:
            root = ""
        for link in listing_links(root, self.base_url + "/"):
            try:
                html = self._get(link)
            except WebError:
                continue
            if len(parse_listing(html, self.base_url, self.product_re, self.default_currency, self.slug_titles)) < 10:
                continue
            cands = pagination_templates(html, link) + [with_page_param(link, n) for n in ("page", "p", "pg")]
            for tpl in cands:
                if tpl not in tried:
                    tried.add(tpl)
                    if self._try_tpl(tpl, state):
                        log.info("%s: liste sayfası ve sayfalama otomatik bulundu: %s", self.slug, tpl)
                        return tpl
        if state["fallback"]:                                        # 4) sayfalama yok: tek sayfa
            log.warning("%s: sayfalama bulunamadı, sadece ilk sayfa alınacak (%s)", self.slug, state["fallback"][0])
            return state["fallback"][0]
        return None

    # Süre sınırına takılan mağazada her tur aynı listelerle başlamasın: ek listelerde kalınan yer saklanır, sonraki tur oradan döner.
    cursor_path = None

    def _load_extra_cursor(self) -> int:
        try:
            return max(0, int(json.loads(self.cursor_path.read_text(encoding="utf-8"))["ek_liste"]))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return 0

    def _save_extra_cursor(self, index: int) -> None:
        try:
            if self.cursor_path and self.time_budget:
                self.cursor_path.write_text(json.dumps({"ek_liste": index}), encoding="utf-8")
        except OSError:
            pass

    def _over_budget(self) -> bool:
        return bool(self.time_budget and self._deadline and time.monotonic() > self._deadline)

    def fetch(self, limit: int) -> Iterator[RawOffer]:
        self._t0 = time.monotonic()
        self._deadline = self._t0 + self.time_budget if self.time_budget else 0.0
        template = self._pick_template()
        if not template:
            raise WebError(f"{self.slug}: hiçbir liste adresinden fiyat okunamadı (site JS ile çiziyor / bot engeli / "
                           f"adres değişmiş olabilir). 'python main.py probe {self.slug}' çalıştırıp logs/probe "
                           f"klasörünü gönderin")
        seen: set = set()
        got = 0
        for offer in self._walk_template(template, seen):
            yield offer
            got += 1
            if limit and got >= limit:
                return
        extras = self._extra_templates(template) if self.extra_listing_re else self._category_templates(template)
        extras = list(extras) + self._sort_templates(template)
        if extras:                                                  # diğer liste/kategori/tür/sıralama sayfaları
            first = self._load_extra_cursor() % len(extras)
            for i in range(len(extras)):
                index = (first + i) % len(extras)
                tpl = extras[index]
                self._save_extra_cursor(index)
                for offer in self._walk_template(tpl, seen):
                    yield offer
                    got += 1
                    if limit and got >= limit:
                        return

    SORT_PARAMS = ("sort=name", "sort=title", "sort=price_asc", "sort=price-asc", "sort=price_desc", "sort=newest",
                   "sort=release_date", "sort=popularity", "sort=discount", "order=name", "orderby=price")

    def _sort_templates(self, main_tpl: str) -> List[str]:
        """Aynı listeyi farklı sıralamalarla yeniden gez: site sayfa sayısını sınırlıyorsa başka ürünler çıkar.
        Desteklenmeyen parametre aynı ürünleri döndürür -> yeni ürün yok, tek istekle bırakılır."""
        if "?" not in main_tpl or "{page}" not in main_tpl:
            return []
        return [main_tpl + "&" + p for p in self.SORT_PARAMS[: self.max_sort_variants]]

    def _drop_excluded(self, urls):
        if not self.exclude_listing_re:
            return list(urls)
        rx = re.compile(self.exclude_listing_re, re.I)
        return [u for u in urls if not rx.search(u)]

    def _category_templates(self, main_tpl: str) -> List[str]:
        """Ana liste sayfalamayı aştıktan sonra: sitedeki tür/kategori/liste sayfalarını aynı sayfa parametresiyle gez.
        Ana listede zaten görülen ürünler atlanır; yeni ürün çıkmayan kategori tek istekle bırakılır."""
        m = re.search(r"[?&](\w+)=\{page\}", main_tpl)
        if not m or self.max_category_listings <= 0:
            return []
        seeds = [self.base_url + "/", self._url(main_tpl, self.first_page)]
        found: Dict[str, None] = {}
        main_base = main_tpl.split("?")[0].rstrip("/")
        for seed in seeds:
            try:
                html = self._get(seed)
            except WebError:
                continue
            for link in self._drop_excluded(listing_links(html, seed, limit=self.max_category_listings * 4)):
                base = link.split("?")[0].split("#")[0]
                if base.rstrip("/") != main_base:
                    found[base] = None
        out = [b + f"?{m.group(1)}={{page}}" for b in list(found)[: self.max_category_listings]]
        log.info("%s: %d kategori/tür sayfası bulundu: %s", self.slug, len(out),
                 ", ".join(b.rsplit("/", 1)[-1].split("?")[0] for b in found)[:300])
        return out

    def _extra_templates(self, main_tpl: str) -> List[str]:
        pat = re.compile(self.extra_listing_re)
        seeds = [self.base_url + "/", self._url(main_tpl, self.first_page)]
        found: Dict[str, None] = {}
        for seed in seeds:
            try:
                html = self._get(seed)
            except WebError:
                continue
            for _, url in _anchors(_clean(html), seed):
                if pat.search(url) and url.split("?")[0].rstrip("/") != main_tpl.split("?")[0].rstrip("/").replace("{page}", ""):
                    found[url.split("?")[0]] = None
        out = []
        for link in list(found)[: self.max_extra_listings]:
            out.append(with_page_param(link, "page"))
        log.info("%s: %d ek liste sayfası bulundu", self.slug, len(out))
        return out

    def _pages(self, template: str):
        """(sayfa, kartlar, hata) üretir; `workers` > 1 ise sıradaki sayfalar önceden istenir (sonuç sırası korunur)."""
        numbers = range(self.first_page, self.first_page + self.max_pages)

        def load(page: int):
            try:
                return page, self._cards(self._url(template, page)), None
            except WebError as exc:
                return page, [], exc

        if self.workers <= 1:
            for page in numbers:
                yield load(page)
            return
        pool = ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix=f"sayfa-{self.slug}")
        try:
            todo = iter(numbers)
            queue = deque(pool.submit(load, n) for n in islice(todo, self.workers))
            while queue:
                yield queue.popleft().result()
                queue.extend(pool.submit(load, n) for n in islice(todo, 1))
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    def _offers(self, cards: List[Dict[str, Any]], seen: set):
        """Yeni kartları teklife çevirir: (yeni kart sayısı, teklifler)."""
        fresh = [c for c in cards if c["url"] not in seen]
        seen.update(c["url"] for c in fresh)
        return len(fresh), [RawOffer(title=c["title"], store_slug=self.slug, shop_id=self.shop_id, shop_title=self.name,
                                     price=c["price"], regular=max(c["regular"], c["price"]), currency=c["currency"],
                                     url=c["url"], image=c.get("image")) for c in fresh if not c.get("skip") and self.accept(c["title"])]

    def _walk_template(self, template: str, seen: set) -> Iterator[RawOffer]:
        got = 0
        failed_in_row = 0
        barren = 0
        retry: List[int] = []                  # atlanan sayfalar: liste bitince bir kez daha denenir
        for page, cards, exc in self._pages(template):
            if self._over_budget():
                self.incomplete = True
                log.warning("%s: süre sınırı (%.0f dk) doldu, tarama burada bırakıldı (eski fiyatlar silinmeyecek)",
                            self.slug, self.time_budget / 60)
                return
            if isinstance(exc, BudgetExceeded):
                self.incomplete = True
                raise exc
            if exc is not None:
                if exc.status in (404, 400, 410):
                    break
                failed_in_row += 1
                if failed_in_row >= self.max_failed_pages:
                    self.incomplete = True      # yarım kalan mağazanın eski fiyatları silinmez
                    log.warning("%s: %s üst üste %d sayfa okunamadı (%s) -> bu mağaza YARIM kaldı, eski fiyatları silinmeyecek",
                                self.slug, template, failed_in_row, exc)
                    return
                retry.append(page)
                log.warning("%s: %s sayfa %d okunamadı (%s) -> şimdilik atlandı", self.slug, template, page, exc)
                continue
            failed_in_row = 0
            n_fresh, offers = self._offers(cards, seen)
            if not n_fresh:
                break
            yield from offers
            got += len(offers)
            barren = 0 if offers else barren + 1
            if self.max_barren_pages and barren >= self.max_barren_pages:
                log.info("%s: %s üst üste %d sayfada oyun yok (hepsi elendi), bu liste bırakıldı", self.slug, template.split("?")[0], barren)
                break
            self._pages_done += 1
            if self._pages_done % 25 == 0:
                mins = max((time.monotonic() - self._t0) / 60.0, 1e-9)
                log.info("%s: %d sayfa, %.1f dk, %.0f sayfa/dk, %d adet 429 soğuması, %d fiyat", self.slug, self._pages_done, mins,
                         self._pages_done / mins, self._cooldowns, got)
        for page in retry:
            try:
                cards = self._cards(self._url(template, page))
            except BudgetExceeded:
                self.incomplete = True
                raise
            except WebError as exc:
                self.incomplete = True
                log.warning("%s: sayfa %d yine okunamadı (%s); mağaza YARIM sayılacak", self.slug, page, exc)
                continue
            yield from self._offers(cards, seen)[1]

    # ---- teşhis -----------------------------------------------------------
    def probe(self, out_dir: Path) -> str:
        out_dir.mkdir(parents=True, exist_ok=True)
        lines = [f"== {self.slug} ({self.name}) =="]
        for i, tpl in enumerate(self.list_urls, 1):
            url = self._url(tpl, self.first_page)
            lines.append(f"[{i}] {url}")
            try:
                raw = self._get(url)
            except WebError as exc:
                lines.append(f"    HATA: {exc}")
                continue
            (out_dir / f"{self.slug}_{i}.html").write_text(raw, encoding="utf-8")
            ld = jsonld_products(raw, self.base_url)
            cards = parse_listing(raw, self.base_url, self.product_re, self.default_currency, self.slug_titles)
            n_re = len(extract_cards(raw, self.base_url, self.product_re, self.default_currency, self.slug_titles)) if self.product_re else 0
            auto, shape = auto_cards(raw, self.base_url, self.default_currency, self.slug_titles)
            hints = []
            if re.search(r"cloudflare|just a moment|captcha|access denied", raw[:5000], re.I):
                hints.append("BOT ENGELİ olabilir")
            if "__NEXT_DATA__" in raw or "window.__" in raw or len(re.findall(r"<a\b", raw)) < 30:
                hints.append("JS ile çiziliyor olabilir")
            lines.append(f"    {len(raw)} bayt, JSON-LD ürün: {len(ld)}, okunan kart: {len(cards)} "
                         f"(product_re: {n_re}, otomatik desen: {len(auto)} '{shape}') {' '.join(hints)}")
            for c in cards[:3]:
                lines.append(f"      - {c['title']} | {c['price']} {c['currency']} (normal {c['regular']}) | {c['url']}")
            if cards:
                try:
                    p2 = self._cards(self._url(tpl, self.first_page + 1))
                    new = len({c["url"] for c in p2} - {c["url"] for c in cards})
                    lines.append(f"    sayfa 2: {len(p2)} kart, sayfa 1'de olmayan: {new}"
                                 + ("" if new else "  <- SAYFALAMA ÇALIŞMIYOR (adresteki sayfa parametresi yanlış)"))
                except WebError as exc:
                    lines.append(f"    sayfa 2 HATA: {exc}")
            broken_paging = bool(cards) and "SAYFALAMA ÇALIŞMIYOR" in lines[-1]
            if len(cards) < 10 or broken_paging:
                lines.append(digest(raw, self.base_url))
        try:
            chosen = self._pick_template()
            lines.append(f"SEÇİLEN ŞABLON: {chosen or 'YOK (hiçbir adresten sayfalı liste okunamadı)'}")
        except Exception as exc:  # noqa: BLE001
            lines.append(f"SEÇİLEN ŞABLON: hata {exc}")
        text = "\n".join(lines)
        (out_dir / f"{self.slug}_ozet.txt").write_text(text, encoding="utf-8")
        return text
