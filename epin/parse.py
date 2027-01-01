"""E-pin sayfa ayrıştırıcı (HTML -> teklif listesi). Öncelik sırasıyla:

1) JSON-LD (schema.org Product/Offer) : mağazanın arama motorlarına verdiği yapısal veri; ad, fiyat, STOK ve ürün linki kesindir.
2) BAĞLANTI kartları : <a href=...>başlık + fiyat(lar)</a>
3) METİN blokları    : "375 VP" satırı + altındaki fiyat ve stok satırları
4) Diğer gömülü JSON (Next.js vb.)

Yapısal veri en az 3 paket verdiyse metin tahmini kullanılmaz. Fiyat okunurken başlıktaki nominal ("100 TL Hediye Kartı"), puan ve
"siteye sat" tutarları fiyat sayılmaz. Teklifin `stock` alanı: True (satılıyor) / False (tükendi) / None (bilinmiyor).
"""
from __future__ import annotations

import html as htmllib
import json
import re
import statistics
from collections import Counter, OrderedDict
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

from providers._html import PRICE_RE, find_prices, parse_number

from .catalog import Product, classify, detect_region, fold, offer_region, parse_amount, store_balance, url_region

_BLOCK = re.compile(r"</?(?:div|p|li|ul|ol|tr|td|th|table|h[1-6]|br|section|article|header|footer|form|button|option|dd|dt|figure|figcaption)\b[^>]*>", re.I)
_A = re.compile(r"""<a\b[^>]*?\bhref\s*=\s*["']([^"']+)["'][^>]*>(.*?)</a>""", re.I | re.S)
MAX_TITLE_LINE = 110
WINDOW = 9
CARD = 16              # ekrandaki kartın en çok kaç satır sürdüğü (adından düğmesine kadar)


def to_lines(markup: str) -> List[str]:
    m = re.sub(r"(?is)<(script|style|noscript|svg|head)\b.*?</\1>", " ", markup)
    m = re.sub(r"(?s)<!--.*?-->", " ", m)
    m = _BLOCK.sub("\n", m)
    m = re.sub(r"<[^>]+>", " ", m)
    m = htmllib.unescape(m)
    out = []
    for ln in m.split("\n"):
        ln = re.sub(r"[ \t\u00a0\u202f\u2009]+", " ", ln).strip()
        if ln:
            out.append(ln)
    return out


_NOISE = re.compile(r"(?:puan|siteye sat|bize sat|kazanc|iade|kargo)\D{0,12}\d[\d.,]*\s*(?:₺|TL)?", re.I)
_PERCENT = re.compile(r"%\s*\d+(?:[.,]\d+)?|(?<![\d.,])\d+\s*%")         # "319,20 ₺ % 25 240,00 ₺": indirim oranı fiyata yapışmasın
_OUT = re.compile(r"stok(?:ta|lar[iı]m[iı]zda)?\s*(?:yok|kalmad[iı])|t[uü]kendi|gelince\s+haber|haber\s+ver|sold\s*out|out\s*of\s*stock", re.I)
_IN = re.compile(r"stokta(?!\s*yok)|sepete\s+ekle|sat[iı]n\s+al|hemen\s+al|in\s*stock", re.I)


def _tidy(text: str) -> str:
    """İndirim oranını atar, ayrı etikette yazılmış kuruşu birleştirir: "₺117, 60" ve "237 ,50 ₺"."""
    text = _PERCENT.sub(" ", text)
    text = re.sub(r"(₺\s?[\d.]+),\s+(\d{2})(?!\d)", r"\1,\2", text)
    return re.sub(r"(\d)\s+,(\d{2})(?=\s*(?:₺|TL))", r"\1,\2", text)


def stock_of(text: str) -> Optional[bool]:
    """Kart metninden stok: tükendi yazısı varsa False, satın alma düğmesi/stok yazısı varsa True, ikisi birden ya da hiçbiri yoksa None."""
    no, yes = bool(_OUT.search(text)), bool(_IN.search(_OUT.sub(" ", text)))
    return None if no == yes else yes


def _prices_of(text: str, default_currency: str, nominal: int = 0):
    text = _tidy(_NOISE.sub(" ", text))
    if nominal:                                       # hediye kartı: "100 TL" / "1.000 TL" nominaldir, "100,00 TL" fiyattır
        n = f"(?:{nominal}|{nominal:,})".replace(",", r"[.,]?")
        text = re.sub(rf"(?<![\d.,]){n}\s*(?:TL|TRY|₺)(?!\w)", " ", text, flags=re.I)
    # "120,00 ₺ 115,20 ₺": ardışık sonek-₺ fiyatlarını PRICE_RE birleştiremiyor (₺ arkasında rakam var) -> TL'ye çevir
    found = find_prices(re.sub(r"(\d)\s*₺", r"\1 TL", text))
    if not found:
        return None
    cur = found[0][1] or default_currency
    vals = [p for p, c in found[:4] if c == cur and p > 0]
    if not vals or cur != default_currency:           # "475 VP / 5 EUR" tablosu: fiyat değil, yabancı para değeri
        return None
    return min(vals), max(vals), cur


def _nominal(hit) -> int:
    return hit[1] if hit[0].kind == "kart" else 0


def _anchor_offers(markup: str, page_url: str, products, hint, default_currency) -> List[Dict[str, Any]]:
    out = []
    for m in _A.finditer(markup):
        href = m.group(1).strip()
        if href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        text = " ".join(to_lines(m.group(2)))
        if not text or len(text) > 400:
            continue
        pm = PRICE_RE.search(text)
        if not pm:
            continue
        hit = classify(text[:pm.start()], products, hint)
        if not hit:                                   # "Steam Cüzdan 100 TL 98 ₺": nominal de fiyat gibi görünür -> tam metinle dene (yalnız hediye kartı)
            full = classify(text, products, hint)
            hit = full if full and full[0].kind == "kart" else None
        pr = _prices_of(text, default_currency, _nominal(hit)) if hit else None
        if pr:
            out.append({"product": hit[0].slug, "amount": hit[1], "price": pr[0], "regular": pr[1], "currency": pr[2],
                        "url": urljoin(page_url, href), "title": text[:pm.start()].strip() or text[:80], "mode": "link", "stock": stock_of(text) if stock_of(text) is not None else _stock_after(markup, m.end())})
    return out


def _stock_after(markup: str, pos: int) -> Optional[bool]:
    """Düğmesi bağlantının dışında kalan kart (DurmaPlay "Stokta Yok"): bir sonraki ürün bağlantısına kadarki kısa düğme yazılarına bakar."""
    end = min(len(markup), pos + 6000)
    for a in _A.finditer(markup, pos, end):
        if not a.group(1).strip().startswith(("#", "javascript:")):
            end = a.start()
            break
    return stock_of(" ".join(ln for ln in to_lines(markup[pos:end]) if len(ln) <= 40))


# Açıklama ve soru-cevap cümlesi paket adı değildir: "hem 45 Robux fazla hem 54,40 ₺ ucuz.", "Örneğin 800 Robux için ...", "1350 RP ... yeterli mi?"
_SENTENCE = re.compile(r"[.?!,:;]$|^[*•]|\b(?:icin|olarak|degerinde\w*|ornegin|yeterli|fazla|ucuz|tutarken|secenek\w*|yuklenir|yuklenmez|teslim edilir)\b")


def is_sentence(line: str) -> bool:
    return bool(_SENTENCE.search(fold(line).strip()))


def _card_end(lines: List[str], i: int, j: int, default_currency: str, nominal: int) -> int:
    """Kartın bittiği satır: fiyat görüldükten sonraki ilk stok/düğme yazısı kartı kapatır; sonrası tanınmayan komşu ürünün fiyatı olabilir."""
    priced, stocked = _prices_of(lines[i], default_currency, nominal) is not None, False
    for k in range(i + 1, min(j, len(lines))):
        if len(lines[k]) <= 40 and stock_of(lines[k]) is not None:
            if priced:
                return k if stocked else k + 1            # stok yazısı zaten okunduysa bu satır sonraki kartındır
            stocked = True
        priced = priced or _prices_of(lines[k], default_currency, nominal) is not None
    return j


def _block_offers(markup: str, page_url: str, products, hint, default_currency) -> List[Dict[str, Any]]:
    lines = to_lines(markup)
    idx = [i for i, ln in enumerate(lines)
           if len(ln) <= MAX_TITLE_LINE and len(ln.split()) <= 14 and classify(ln, products, hint) and not is_sentence(ln)]
    out = []
    for n, i in enumerate(idx):
        j = min(idx[n + 1] if n + 1 < len(idx) else i + WINDOW, i + WINDOW)
        hit = classify(lines[i], products, hint)
        j = _card_end(lines, i, j, default_currency, _nominal(hit))
        window = " ".join(lines[i:j])
        pr = _prices_of(window, default_currency, _nominal(hit))
        if not pr:
            continue
        note = next((ln for ln in lines[i + 1:i + 3] if len(ln) < 220 and detect_region(ln) not in ("", "TR")), "")   # "Yalnızca Avrupa için geçerlidir"
        out.append({"product": hit[0].slug, "amount": hit[1], "price": pr[0], "regular": pr[1], "currency": pr[2],
                    "url": page_url, "title": (lines[i] + " " + note).strip(), "mode": "metin", "stock": stock_of(" ".join(ln for ln in lines[i:j] if len(ln) <= 40))})      # cümle içindeki "satın al" düğme değildir
    if any(o["stock"] is not None for o in out):      # sayfada satın alma düğmeli kartlar var: düğmesiz satır fiyat tablosu ya da yazıdır
        out = [o for o in out if o["stock"] is not None]
    return out


# ------------------------------------------------------------ JSON-LD (schema.org)
_LD = re.compile(r"""<script\b[^>]*ld\+json[^>]*>(.*?)</script>""", re.I | re.S)


def _ld_stock(v: Any) -> Optional[bool]:
    t = str(v or "").rsplit("/", 1)[-1].lower()
    if t in ("instock", "limitedavailability", "onlineonly"):
        return True
    return False if t in ("outofstock", "soldout", "discontinued", "backorder", "preorder", "presale") else None


def _ld_rows(node: Any, out: List[Dict[str, Any]], parent: str = "", depth: int = 0) -> None:
    if depth > 14:
        return
    if isinstance(node, list):
        for v in node[:2000]:
            _ld_rows(v, out, parent, depth + 1)
        return
    if not isinstance(node, dict):
        return
    kind = str(node.get("@type") or "")
    name = str(node.get("name") or "")
    if "Offer" in kind and "Aggregate" not in kind:
        price = _num(node.get("price") or (node.get("priceSpecification") or {}).get("price") if isinstance(node.get("priceSpecification"), dict) else node.get("price"))
        if price and (name or parent):
            out.append({"title": name or parent, "price": price, "currency": str(node.get("priceCurrency") or "").upper(),
                        "url": node.get("url"), "stock": _ld_stock(node.get("availability"))})
        return
    for k, v in node.items():
        if k not in ("review", "aggregateRating"):
            _ld_rows(v, out, name if "Product" in kind else parent, depth + 1)


def _ld_offers(markup: str, page_url: str, products, hint, default_currency) -> List[Dict[str, Any]]:
    raw: List[Dict[str, Any]] = []
    for m in _LD.finditer(markup):
        try:
            _ld_rows(json.loads(htmllib.unescape(m.group(1)) if "&quot;" in m.group(1) else m.group(1), strict=False), raw)
        except ValueError:
            continue
    out = []
    for r in raw:
        hit = classify(r["title"], products, hint)
        cur = {"TL": "TRY", "": default_currency}.get(r["currency"], r["currency"])
        if not hit:
            continue
        url = r["url"] if isinstance(r["url"], str) else ""
        out.append({"product": hit[0].slug, "amount": hit[1], "price": r["price"], "regular": r["price"], "currency": cur,
                    "url": urljoin(page_url, url) if url else page_url, "title": r["title"], "mode": "ld", "stock": r["stock"]})
    return out


def _match_visible(rows: List[Dict[str, Any]], markup: str, products, hint, default_currency) -> List[Dict[str, Any]]:
    """Yapısal veri ile ekrandaki kart çelişirse müşterinin gördüğü geçerlidir (Hesap.com.tr Razer Gold: veri 9,96, kart 10,00 TL)."""
    lines = to_lines(markup)
    idx = [(i, hit) for i, ln in enumerate(lines) if len(ln) <= MAX_TITLE_LINE and not is_sentence(ln) for hit in [classify(ln, products, hint)] if hit]
    cards: Dict[tuple, List[tuple]] = {}
    for n, (i, hit) in enumerate(idx):
        j = min(idx[n + 1][0] if n + 1 < len(idx) else i + CARD, i + CARD)
        if "PASS" in lines[i:j]:                      # Hesap.com.tr: PASS satırından sonrası üyelere özel fiyat
            j = lines.index("PASS", i)
        text = _tidy(" | ".join(lines[i:j]))
        prices = [p for p, c in find_prices(re.sub(r"(\d)\s*₺", r"\1 TL", text))]
        if prices:
            cards.setdefault((hit[0].slug, hit[1]), []).append((prices, stock_of(" ".join(ln for ln in lines[i:j] if len(ln) <= 40))))
    for r in rows:
        seen = cards.get((r["product"], r["amount"]))
        if not seen:
            continue
        near = [p for prices, _ in seen for p in prices if 0.6 * r["price"] <= p <= 1.4 * r["price"]]
        if near and all(abs(p - r["price"]) > 0.011 for p in near):
            r["price"] = min(near)
            r["regular"] = max(r["regular"], r["price"])
        if all(st is False for _, st in seen):
            r["stock"] = False
    return rows


# ------------------------------------------------------------ gömülü JSON (Next.js/Nuxt/JSON-LD)
_SCRIPT = re.compile(r"<script\b([^>]*)>(.*?)</script>", re.I | re.S)
_TITLE_KEYS = ("name", "title", "productName", "product_name", "urunAdi", "adi", "label")
_PRICE_KEYS = ("price", "salePrice", "sale_price", "finalPrice", "final_price", "discountedPrice", "discounted_price",
               "sellingPrice", "selling_price", "currentPrice", "current_price", "fiyat", "indirimliFiyat", "lowPrice")
_REG_KEYS = ("regularPrice", "regular_price", "listPrice", "list_price", "oldPrice", "old_price", "originalPrice",
             "original_price", "basePrice", "base_price", "marketPrice", "normalFiyat", "highPrice")
_URL_KEYS = ("url", "link", "href", "slug", "path", "permalink")


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if v > 0 else None
    if isinstance(v, str):
        n = parse_number(re.sub(r"[^\d.,]", "", v))
        return n if n and n > 0 else None
    return None


def _first(d: Dict[str, Any], keys) -> Any:
    for k in keys:
        if k in d and d[k] not in (None, "", [], {}):
            return d[k]
    return None


def _walk(o: Any, out: List[Dict[str, Any]], depth: int = 0) -> None:
    if depth > 12:
        return
    if isinstance(o, dict):
        title = _first(o, _TITLE_KEYS)
        node = o
        offers = o.get("offers")
        if isinstance(offers, list) and offers:
            offers = offers[0]
        if isinstance(offers, dict):
            node = {**o, **offers}
        price = _num(_first(node, _PRICE_KEYS))
        if isinstance(title, str) and price:
            out.append({"title": title, "price": price, "regular": _num(_first(node, _REG_KEYS)),
                        "currency": str(node.get("priceCurrency") or node.get("currency") or "").upper(),
                        "url": _first(o, _URL_KEYS)})
        for v in o.values():
            _walk(v, out, depth + 1)
    elif isinstance(o, list):
        for v in o[:2000]:
            _walk(v, out, depth + 1)


def _json_offers(markup: str, page_url: str, products, hint, default_currency) -> List[Dict[str, Any]]:
    raw: List[Dict[str, Any]] = []
    for m in _SCRIPT.finditer(markup):
        attrs, body = m.group(1).lower(), m.group(2).strip()
        if not body or not ("json" in attrs or "__next_data__" in attrs or body[:1] in "{["):
            continue
        try:
            _walk(json.loads(body), raw)
        except ValueError:
            continue
    out = []
    for r in raw:
        hit = classify(r["title"], products, hint)
        if not hit:
            continue
        cur = {"TL": "TRY", "": default_currency}.get(r["currency"], r["currency"])
        url = r["url"] if isinstance(r["url"], str) else ""
        out.append({"product": hit[0].slug, "amount": hit[1], "price": r["price"],
                    "regular": max(r["regular"] or r["price"], r["price"]), "currency": cur,
                    "url": urljoin(page_url, url) if url else page_url, "title": r["title"], "mode": "json", "stock": None})
    return out


def _vote(cands: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """(ürün, miktar) başına en çok tekrar eden fiyatı seç; eşitlikte ilk görüleni."""
    groups: "OrderedDict[tuple, List[Dict[str, Any]]]" = OrderedDict()
    for c in cands:
        groups.setdefault((c["product"], c["amount"]), []).append(c)
    out = []
    for items in groups.values():
        if any(c.get("stock") is not None for c in items):       # satın alma düğmeli gerçek ürün kartı, SSS/tablo satırından önce gelir
            items = [c for c in items if c.get("stock") is not None]
        votes = Counter((round(c["price"], 2), c["currency"]) for c in items)
        top = max(votes.values())
        winner = next(c for c in items if votes[(round(c["price"], 2), c["currency"])] == top)
        out.append(winner)
    return out


def _sanity(offers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if len(offers) < 4:
        return offers
    units: Dict[str, List[float]] = {}
    for o in offers:
        units.setdefault(o["product"], []).append(o["price"] / o["amount"])
    med = {k: statistics.median(v) for k, v in units.items()}
    return [o for o in offers if med[o["product"]] / 3 <= o["price"] / o["amount"] <= med[o["product"]] * 3]


def _store_balance(found: List[List[Dict[str, Any]]], products: Dict[str, Product]) -> List[List[Dict[str, Any]]]:
    """"Brawl Stars 30 Elmas - Google Play": elmas değil, Google Play bakiyesi gelir; elması oyuncu oyundan kendisi alır. Paketin oyunda gerçekten
    satıldığı, mağazanın aynı miktarı hem Google hem Apple için sunmasından anlaşılır; tek tarafta kalan eski paket alınmaz. Kalanlar etiketlenir."""
    sides: Dict[tuple, set] = {}
    for c in (c for lst in found for c in lst):
        c["note"] = store_balance(products[c["product"]].kind, c["title"])
        if c["note"]:
            sides.setdefault((c["product"], c["amount"]), set()).add(c["note"])
    return [[c for c in lst if not c["note"] or len(sides[(c["product"], c["amount"])]) == 2] for lst in found]


_SEGMENT = re.compile(r"(?<!\d)\d+[-_.+]\d+(?!\d)")                       # "600-60-uc": hangi miktar olduğu adresten anlaşılmaz


def _pack_links(markup: str, page_url: str, products, hint) -> Dict[tuple, str]:
    """Paketin kendi sayfası: adresinin son bölümünde paket adı yazan bağlantılar (…/urun/1000-robux-global). İki ayrı adres çıkarsa kullanılmaz."""
    found: Dict[tuple, set] = {}
    for m in _A.finditer(markup):
        url = urljoin(page_url, htmllib.unescape(m.group(1).strip())).split("#")[0]
        if url.split("/")[2:3] != page_url.split("/")[2:3] or "?" in url or url.rstrip("/") == page_url.rstrip("/"):
            continue
        last = url.rstrip("/").rsplit("/", 1)[-1]
        hit = None if _SEGMENT.search(last) else classify(re.sub(r"[-_]+", " ", re.sub(r"\.html?$", "", last)), products, hint)
        if hit and url_region(url) in ("", "Global"):
            found.setdefault((hit[0].slug, hit[1]), set()).add(url)
    return {k: next(iter(v)) for k, v in found.items() if len(v) == 1}


_ROBUX_TR = re.compile(r"(\d[\d.]*)\s*~\s*robux.{0,80}turkiye bolgesi icin")
_ROBUX_KOD = re.compile(r"(\d[\d.]*)\s*robux degerinde kod")


def robux_for_tr(markup: str) -> set:
    """Kartında miktarın Türkiye hesabı için yazıldığı söylenen Robux paketleri (Kabasakal: "255~ Robux ... Türkiye bölgesi için belirtilmiştir")."""
    text = [fold(ln) for ln in to_lines(markup)]
    pick = lambda pat: {parse_amount(m.group(1)) for ln in text for m in [pat.search(ln)] if m}      # noqa: E731
    return pick(_ROBUX_TR) - pick(_ROBUX_KOD)


def page_hint(markup: str, page_url: str, products: Dict[str, Product], hint: Optional[str]) -> Optional[str]:
    """Sayfa gerçekten o ürünün sayfası mı? "Supercell" gibi karışık sayfada ipucu kullanılmaz; kart başlığı oyunu kendisi söylemeli."""
    p = products.get(hint or "")
    if p is None:
        return None
    m = re.search(r"<title[^>]*>(.*?)</title>", markup, re.I | re.S)
    where = fold(re.sub(r"[-_/.]", " ", re.sub(r"https?://[^/]+", "", page_url)) + " " + htmllib.unescape(m.group(1) if m else ""))
    if not m or re.search(p.game_re, where):
        return hint
    return None


def extract(markup: str, page_url: str, products: Dict[str, Product], hint: Optional[str] = None,
            default_currency: str = "TRY", tr_only: bool = False) -> List[Dict[str, Any]]:
    hint = page_hint(markup, page_url, products, hint)

    found = [fn(markup, page_url, products, hint, default_currency) for fn in (_ld_offers, _anchor_offers, _block_offers, _json_offers)]
    found = _store_balance(found, products)
    if tr_only:                                                  # yabancı paket oylamaya hiç girmez
        region = lambda c: offer_region(c["product"], products[c["product"]].kind, c["title"], c.get("url") or "")      # noqa: E731
        foreign = {(c["product"], c["amount"]) for lst in found for c in lst if region(c) not in ("", "TR")}
        # Aynı miktarın yabancı paketi de varsa, düğmesiz satır (soru-cevap metni) hangi bölgeden söz ettiğini söylemiyordur: alınmaz
        found = [[c for c in lst if region(c) in ("", "TR") and
                  not (c.get("stock") is None and (c["product"], c["amount"]) in foreign and detect_region(c["title"]) != "TR")] for lst in found]
    ld_rows, link_rows, block_rows, json_rows = found
    lds = _match_visible(_vote(ld_rows), markup, products, hint, default_currency)
    if len(lds) >= 3:
        link_rows = block_rows = json_rows = []
    have = {(o["product"], o["amount"]) for o in lds}
    links = [o for o in _vote(link_rows)
             if (o["product"], o["amount"]) not in have]
    have |= {(o["product"], o["amount"]) for o in links}
    blocks = [o for o in _vote(block_rows)
              if (o["product"], o["amount"]) not in have]
    have |= {(o["product"], o["amount"]) for o in blocks}
    jsons = [o for o in _vote(json_rows)
             if (o["product"], o["amount"]) not in have]
    out = _sanity(lds + links + blocks + jsons)
    packs = _pack_links(markup, page_url, products, hint) if any(o["url"] == page_url for o in out) else {}
    for o in out:
        if o["url"] == page_url:                                 # liste sayfası yerine paketin kendi sayfası
            o["url"] = packs.get((o["product"], o["amount"]), page_url)
    return out
