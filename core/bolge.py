"""Türkiye'de geçerlilik denetimi.

Steam, Epic, GOG, Ubisoft ve Microsoft kendi Türkiye mağazasından okunur; orada görünen oyun Türkiye'de satılıyordur.
Anahtar satan mağazalar ise Türkiye'de ÇALIŞMAYAN anahtarları da aynı listede gösterir. Kural: mağazanın kendisi
"Türkiye'de çalışır" demedikçe teklif siteye çıkmaz. Bilgi iki yerden gelir:
  * çekicinin kendisi (Eneba, Voidu, yalnızca Türkiye'ye satan Playstore.com): `verdicts` sözlüğünü doldurur,
  * ürün sayfası (GameBillet, WinGameStore, GamersGate, Allyouplay): `check()` sırayla okur, sonucu saklar.
"""
from __future__ import annotations

import html
import logging
import queue
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, NamedTuple, Optional, Set, Tuple

from core.webhttp import WebError, WebHttp

log = logging.getLogger("oyunfiyat.bolge")

OFFICIAL_SHOPS = frozenset({61, 16, 35, 62, 48})       # Steam, Epic, GOG, Ubisoft, Microsoft: Türkiye mağazası
# IndieGala: ürün listesindeki dolar fiyatı, Türkiye'ye gösterdiği TL fiyatla tutmuyor (2026-12-29: 14 üründen 6'sı farklı). Sitede gösterilmez.
WRONG_PRICE_SHOPS = frozenset({42})
REGION_DAYS = 60                                        # bölge kararı bu kadar gün geçerli
RETRY_DAYS = 3                                          # stokta yok / anlaşılamadı: bu kadar gün sonra yeniden bak

SCHEMA = """CREATE TABLE IF NOT EXISTS url_durum (
    url TEXT PRIMARY KEY, tr INTEGER, stok INTEGER, checked_at TEXT NOT NULL) WITHOUT ROWID;"""


class Verdict(NamedTuple):
    tr: Optional[bool]                    # None: sayfada anlaşılır bir bilgi yok
    stock: Optional[bool] = None
    price: Optional[float] = None         # mağazanın kendi para biriminde
    regular: Optional[float] = None


def page_text(markup: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", markup, flags=re.S | re.I))).strip()


def _num(s: Optional[str]) -> Optional[float]:
    try:
        return float(s.replace(",", "").rstrip(".")) if s else None
    except ValueError:
        return None


def _prices(m) -> Tuple[Optional[float], Optional[float]]:
    a, b = _num(m.group(1)), _num(m.group(2))
    vals = [v for v in (a, b) if v is not None]
    return (min(vals), max(vals)) if vals else (None, None)


_TR = r"T(?:urkey|ürkiye|urkiye)"


def gamebillet(t: str) -> Verdict:
    m = re.search(r"Add to cart \$([\d.,]+)(?: \$([\d.,]+))?", t)
    p, r = _prices(m) if m else (None, None)
    if re.search(rf"Doesn.t activate in {_TR}", t):
        return Verdict(False, bool(m), p, r)
    return Verdict(True if re.search(rf"Activates in {_TR}", t) else None, bool(m), p, r)


def wingamestore(t: str) -> Verdict:
    m = re.search(r"\$ ([\d.,]+) (?:\$ ([\d.,]+) )?(?:Sale )?(Add to Cart|Not Available|Back Order|Sold Out)", t)
    p, r = _prices(m) if m else (None, None)
    stock = m.group(3) == "Add to Cart" if m else None
    if re.search(rf"Will not activate within {_TR}", t):
        return Verdict(False, stock, p, r)
    ok = re.search(rf"Activates within {_TR}", t) or ("Region restrictions" not in t and "Provided as Direct Download" in t)
    return Verdict(True if ok else None, stock, p, r)


def gamersgate(t: str) -> Verdict:
    if t.startswith("GamersGate - Buy and download games now!"):      # ürün Türkiye'ye satılmıyor: ana sayfaya atar
        return Verdict(False, False)
    m = re.search(r"₺([\d.,]+)(?: ₺([\d.,]+))? Add to cart", t)
    p, r = _prices(m) if m else (None, None)
    if re.search(rf"(?:not|n.t) activate in {_TR}", t, re.I):
        return Verdict(False, bool(m), p, r)
    return Verdict(True if re.search(rf"Activates in {_TR}", t) else None, bool(m), p, r)


def allyouplay(t: str) -> Verdict:
    m = re.search(r"((?:₺[\d.]+,\d\d ){1,2})(Anında teslimat mevcut|Şu anda tükendi|[^₺]{0,80}?)!? ?(?::\( )?(?=T(?:ü|u)rk|Ülke|Bu ürün)", t)
    vals = [float(x.replace(".", "").replace(",", ".")) for x in re.findall(r"₺([\d.]+,\d\d)", m.group(1))] if m else []
    stock = (m.group(2) == "Anında teslimat mevcut") if m else None
    ok = re.search(rf"{_TR} ülkesinde etkinleştirilir", t)
    no = re.search(rf"{_TR} ülkesinde etkinleştirilemez|{_TR} ülkesinde (?:kullanılamaz|etkinleşmez)", t)
    return Verdict(False if no else True if ok else None, stock, min(vals) if vals else None, max(vals) if vals else None)


# mağaza numarası -> (ad, ürün sayfası okuyucu, istek aralığı sn)
PAGE_SHOPS = {20: ("gamebillet", gamebillet, 1.0), 64: ("wingamestore", wingamestore, 1.0),
              24: ("gamersgate", gamersgate, 1.2), 1102: ("allyouplay", allyouplay, 1.0)}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def save(conn: sqlite3.Connection, verdicts: Dict[str, Tuple[Optional[bool], Optional[bool]]]) -> None:
    conn.executescript(SCHEMA)
    at = _now().isoformat()
    as_int = lambda v: None if v is None else int(v)                                  # noqa: E731
    conn.executemany("INSERT OR REPLACE INTO url_durum (url, tr, stok, checked_at) VALUES (?,?,?,?)",
                     [(u, as_int(tr), as_int(st), at) for u, (tr, st) in verdicts.items()])
    conn.commit()


def valid_urls(conn: sqlite3.Connection) -> Set[str]:
    """Mağazanın "Türkiye'de çalışır" dediği ve stokta olan ürün adresleri."""
    conn.executescript(SCHEMA)
    return {r[0] for r in conn.execute("SELECT url FROM url_durum WHERE tr = 1 AND stok = 1")}


def invalid_urls(conn: sqlite3.Connection) -> Set[str]:
    """Türkiye'de çalışmadığı bilinen adresler: tarama bunları almaz, aynı oyunun Türkiye'de geçerli sürümü varsa o kalır."""
    conn.executescript(SCHEMA)
    return {r[0] for r in conn.execute("SELECT url FROM url_durum WHERE tr = 0")}


def pending(conn: sqlite3.Connection, shop_id: int, since: str = "") -> list:
    """Bakılacak teklifler: hiç bakılmamış ya da süresi dolmuş. Popüler oyunlar önce."""
    conn.executescript(SCHEMA)
    old = (_now() - timedelta(days=REGION_DAYS)).isoformat()
    retry = (_now() - timedelta(days=RETRY_DAYS)).isoformat()
    return conn.execute(
        """SELECT o.game_id, o.url, o.orig_price, o.regular_try, o.fx_rate FROM offers o JOIN games g ON g.id = o.game_id
           LEFT JOIN url_durum d ON d.url = o.url
           WHERE o.shop_id = ? AND g.mature = 0 AND o.updated_at >= ?
             AND (d.url IS NULL OR d.checked_at < ? OR ((d.tr IS NULL OR (d.tr = 1 AND d.stok IS NOT 1)) AND d.checked_at < ?))
           ORDER BY g.steam_rank IS NULL, g.steam_rank""", (shop_id, since, old, retry)).fetchall()


def _fix_price(conn: sqlite3.Connection, shop_id: int, row, v: Verdict) -> bool:
    """Ürün sayfasındaki fiyat listedekinden farklıysa sayfadaki geçerlidir."""
    if not v.price or not row["orig_price"] or abs(v.price - row["orig_price"]) <= max(0.02, row["orig_price"] * 0.005):
        return False
    rate = row["fx_rate"] or 1.0
    price, regular = round(v.price * rate, 2), round((v.regular or v.price) * rate, 2)
    conn.execute("UPDATE offers SET orig_price=?, price_try=?, regular_try=?, cut=? WHERE game_id=? AND shop_id=?",
                 (v.price, price, regular, round((1 - price / regular) * 100) if regular > price else 0, row["game_id"], shop_id))
    conn.commit()                                       # yazma kilidi uzun tutulmasın (aynı anda tarama sürebilir)
    return True


def check(conn: sqlite3.Connection, minutes: float, *, since: str = "", shops=None, http_factory=None) -> Dict[str, Dict[str, int]]:
    """Ürün sayfalarını mağaza başına bir iş parçacığıyla (mağazalar paralel, mağaza içi hız sınırlı) okur."""
    deadline = time.monotonic() + minutes * 60
    make = http_factory or (lambda gap: WebHttp(min_interval=gap, scalable=False, max_retries=2, rate_limit_wait=20.0))
    results: "queue.Queue" = queue.Queue()
    stats: Dict[str, Dict[str, int]] = {}
    jobs = []
    for sid, (name, parse, gap) in PAGE_SHOPS.items():
        if shops and name not in shops:
            continue
        rows = pending(conn, sid, since)
        stats[name] = {"bekleyen": len(rows), "uygun": 0, "calismaz": 0, "stokta_yok": 0, "belirsiz": 0, "fiyat_duzeltildi": 0, "hata": 0}
        if rows:
            jobs.append((sid, name, parse, gap, rows))

    def work(sid, name, parse, gap, rows) -> None:
        http, failed = make(gap), 0
        try:
            for row in rows:
                if time.monotonic() > deadline or failed >= 8:
                    break
                try:
                    v = parse(page_text(http.get_text(row["url"])))
                    failed = 0
                except WebError as exc:
                    if exc.status in (404, 410):
                        v = Verdict(None, False)
                    else:
                        failed += 1
                        results.put((sid, name, row, None))
                        continue
                results.put((sid, name, row, v))
        finally:
            results.put((sid, name, None, None))

    threads = [threading.Thread(target=work, args=j, daemon=True, name=f"bolge-{j[1]}") for j in jobs]
    for t in threads:
        t.start()
    left, batch = len(threads), {}
    while left:
        sid, name, row, v = results.get()
        s = stats[name]
        if row is None:
            left -= 1
        elif v is None:
            s["hata"] += 1
        else:
            batch[row["url"]] = (v.tr, v.stock)
            s["calismaz" if v.tr is False else "belirsiz" if v.tr is None else "stokta_yok" if v.stock is False else "uygun"] += 1
            if _fix_price(conn, sid, row, v):
                s["fiyat_duzeltildi"] += 1
        if len(batch) >= 50 or (not left and batch):
            save(conn, batch)
            batch = {}
            log.info("Türkiye denetimi: %s", ", ".join(f"{n} {x['uygun']}+/{x['calismaz']}-" for n, x in stats.items()))
    conn.commit()
    return stats
