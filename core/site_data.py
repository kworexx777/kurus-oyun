"""Sitenin hızlı açılması için küçük dosyalar ve fiyat geçmişi.

vitrin.json  : ana sayfa (birkaç on KB)
arama.json   : arama/liste dizininin en popüler SEARCH_FIRST oyunu + parça sayısı; ilk sonuçlar bundan anında çıkar
arama_N.json : dizinin geri kalanı (popülerlik sırasıyla), arkadan paralel indirilir
Geçmiş, oyun sayfası parçalarına (`games/xx.json`) "history" ve "low" olarak eklenir.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

from .bolge import OFFICIAL_SHOPS
from .titles import base_id

SEARCH_FIRST = 6000          # arama.json: ilk parçadaki oyun (gzip ile ~150 KB)
SEARCH_CHUNK = 20000         # arama_N.json başına oyun

_STEAM_IMG = re.compile(r"steamstatic\.com/.*/apps/(\d+)/(?:header|capsule_231x87)\.jpg")
_STEAM_HASHED = re.compile(r"steamstatic\.com/.*/apps/(\d+/[0-9a-f]{40}/(?:header|capsule_231x87))\.jpg")      # yeni biçim: "id/karma/dosya" olarak kısaltılır


def attach_history(conn: sqlite3.Connection, games: List[Dict[str, Any]], shown=None) -> None:
    """`shown`: sitede görünen (oyun, mağaza) çiftleri; verilirse Türkiye'de geçersiz eski teklifler "en düşük"ü bozmaz.
    Gün gün "o an bilinen en ucuz fiyat". Yalnızca kayıtlı fiyatlardan hesaplanır, tahmin yok."""
    wanted = {g["id"]: g for g in games}
    names = {(r[0], r[1]): r[2] for r in conn.execute("SELECT game_id, shop_id, shop_title FROM offers")}
    current: Dict[int, float] = {}
    points: List[list] = []
    game_id = day = None

    def close_day() -> None:
        if current:
            shop_id, price = min(current.items(), key=lambda kv: kv[1])
            if not points or points[-1][1] != price:
                points.append([day, price, names.get((game_id, shop_id), "")])

    def close_game() -> None:
        close_day()
        g = wanted.get(game_id)
        if g and points and day != points[0][0]:              # tek günlük kayıt grafik/rekor için yetmez
            g["history"] = points + ([[day, points[-1][1], points[-1][2]]] if points[-1][0] != day else [])
            g["low"] = min(p[1] for p in points)

    for gid, shop_id, price, at in conn.execute(
            "SELECT game_id, shop_id, price_try, recorded_at FROM price_history ORDER BY game_id, recorded_at, id"):
        if shown is not None and shop_id not in OFFICIAL_SHOPS and (gid, shop_id) not in shown:
            continue
        if gid != game_id:
            if game_id is not None:
                close_game()
            game_id, day, current, points = gid, at[:10], {}, []
        elif at[:10] != day:
            close_day()
            day = at[:10]
        current[shop_id] = price
    if game_id is not None:
        close_game()


def is_record(g: Dict[str, Any]) -> bool:
    """Kayıtlı en düşükte mi? Fiyat hiç değişmediyse "rekor" sayılmaz."""
    history = g.get("history") or []
    return bool(history) and g["best_price_try"] <= g["low"] + 0.005 and max(p[1] for p in history) > g["low"] + 0.005


def _image(g: Dict[str, Any]):
    url = g.get("image") or ""
    m = _STEAM_IMG.search(url)
    if m:
        return int(m.group(1))
    m = _STEAM_HASHED.search(url)
    if m:
        return m.group(1)
    return url or g.get("steam_app_id") or ""


def _write(path: Path, data: Any) -> bool:
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    try:
        if path.read_text(encoding="utf-8") == text:
            return False
    except OSError:
        pass
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return True


HOME_GENRES = ("Aksiyon", "Macera", "RYO", "Strateji", "Simülasyon", "Yarış", "Basit Eğlence", "Bağımsız Yapımcı")


def home_lists(rows: List[list], genres: List[str]) -> Dict[str, Any]:
    """Ana sayfanın kategori rafları: yalnızca indirimdeki oyunlar. `rows`: popülerlik sırasındaki arama satırları (write_site_files > row).
    Birden çok mağazada satılan oyunlar önce gelir: karşılaştırılacak fiyatı olan onlar."""
    def pick(cond, n: int = 14) -> list:
        found = [r for r in rows if r[7] and r[4] > 0 and cond(r)]
        return sorted(found, key=lambda r: r[6] < 2)[:n]

    by_genre = []
    for name in HOME_GENRES:
        if name in genres:
            no = genres.index(name)
            by_genre.append({"name": name, "count": sum(no in r[11] and r[4] > 0 for r in rows), "games": pick(lambda r: no in r[11])})
    return {"by_genre": [g for g in by_genre if g["games"]],
            "under": {str(top): pick(lambda r: 0 < r[2] <= top) for top in (50, 100, 200)},
            "record": pick(lambda r: r[9] and r[4] >= 25)}


def write_site_files(folder: Path, games: List[Dict[str, Any]], ranks: Dict[str, int], *, generated_at: str, prices_at: str = "", usd_try,
                     reviews: Dict[str, int] = {}, pinned=()) -> None:
    games = [g for g in games if not g.get("adult")]          # +18 vitrine ve aramaya hiç girmez
    count: Counter = Counter(o["shop"] for g in games for o in g["offers"])
    shops = [name for name, _ in count.most_common()]
    shop_no = {name: i for i, name in enumerate(shops)}
    genre_count: Counter = Counter(x for g in games for x in g.get("genres", []))
    genres = [name for name, _ in genre_count.most_common(30)]
    genre_no = {name: i for i, name in enumerate(genres)}

    def row(g: Dict[str, Any]) -> list:
        best, image = g["offers"][0], _image(g)
        cells = [g["id"], g["title"], best["price_try"], best["regular_try"], best["cut"], shop_no[best["shop"]],
                len(g["offers"]), image, 1 if g.get("turkish") else 0, 1 if is_record(g) else 0,
                sorted({shop_no[o["shop"]] for o in g["offers"]}), [genre_no[x] for x in g.get("genres", []) if x in genre_no]]
        if g.get("steam_app_id") and str(image).startswith("http"):       # görsel Steam'den değilse afiş için Steam numarası
            cells.append(g["steam_app_id"])
        return cells

    def popular(g: Dict[str, Any]) -> float:                  # 0..1; Steam ilgi sırası + mağaza sayısı
        rank = ranks.get(g["id"])
        return (max(0.0, 1 - rank / 30000) if rank is not None else 0.0) + min(len(g["offers"]), 8) / 16

    def value(g: Dict[str, Any]) -> float:                    # "gerçek değer": rekora yakın + bilinen oyun + indirim
        best = g["offers"][0]
        return popular(g) * 100 + (40 if is_record(g) else 0) + min(best["cut"], 90) * 0.5

    def by_popularity(g: Dict[str, Any]) -> tuple:
        rank = ranks.get(g["id"])
        return (rank if rank is not None else 10 ** 9, -len(g["offers"]), g["title"].casefold())

    # Vitrinde yalnızca indirimdekiler durur; indirimsiz oyun aramayla bulunur.
    paid = [g for g in games if g["best_price_try"] > 0 and g["offers"][0]["cut"] > 0 and _image(g)]
    deals = sorted((g for g in paid if g["offers"][0]["cut"] >= 30 and len(g["offers"]) >= 2), key=value, reverse=True)
    turkish = sorted((g for g in paid if g.get("turkish") and g["offers"][0]["cut"] >= 25), key=value, reverse=True)
    promo = sorted((g for g in games if g["best_price_try"] == 0 and g["offers"][0]["regular_try"] > 0), key=popular, reverse=True)
    free = promo[:12]                                         # normalde ücretli olup şimdi bedava olanlar
    best_known = sorted((g for g in paid if ranks.get(g["id"]) is not None), key=by_popularity)
    cuts = sorted((g for g in best_known[:3000] if g["offers"][0]["cut"] >= 60),
                  key=lambda g: (g["offers"][0]["cut"] + popular(g) * 60), reverse=True)
    drops = []
    for g in paid:
        h = g.get("history") or []
        if len(h) > 1:
            changes = [p for i, p in enumerate(h) if not i or p[1] != h[i - 1][1]]
            if len(changes) > 1 and changes[-1][1] < changes[-2][1] * 0.9:
                drops.append((changes[-1][0], popular(g), g))
    drops.sort(key=lambda t: (t[0], t[1]), reverse=True)
    surprise = sorted((g for g in deals if g["offers"][0]["cut"] >= 50), key=popular, reverse=True)[:120]

    common = {"generated_at": generated_at, "fiyat_tarihi": prices_at or generated_at, "usd_try": usd_try, "shops": shops, "genres": genres}
    # Öne çıkanlar: herkesin bildiği ücretli oyunlar. Önce config.json > one_cikanlar, sonra Steam'de en çok yorum alanlar.
    # Mağazada yalnız başka sürümü varsa (GTA V Enhanced, Sekiro GOTY) o sürümün kartı seçilir.
    have, by_base = {g["id"] for g in paid}, {}
    for g in sorted(paid, key=lambda g: reviews.get(g["id"], 0)):
        by_base[base_id(g["id"])] = g["id"]
    order = {gid if gid in have else by_base.get(gid, gid): i for i, gid in enumerate(pinned)}
    famous, seen = [], set()
    for g in sorted((g for g in paid if g["id"] in order or reviews.get(g["id"], 0) >= 20000),
                    key=lambda g: (order.get(g["id"], len(order)), -reviews.get(g["id"], 0))):
        series = " ".join(re.findall(r"[a-z]+", g["title"].lower())[:2])       # aynı serinin iki oyunu yan yana gelmesin
        if g["id"] in order or series not in seen:
            seen.add(series)
            famous.append(g)
    featured = sorted((g for g in famous[:40] if g.get("steam_app_id")), key=lambda g: g["offers"][0]["cut"] < 20)[:24]     # tam ekran: indirimdekiler önce
    ordered = [row(g) for g in sorted(games, key=by_popularity)]
    _write(folder / "vitrin.json", {**common, **home_lists(ordered, genres), "featured": [row(g) for g in featured],
                                    "famous": [row(g) for g in famous[:12]],
                                    "popular": [row(g) for g in best_known if g not in famous[:12]][:18], "cuts": [row(g) for g in cuts[:18]], "game_count": len(games), "deals": [row(g) for g in deals[:12]],
                                    "turkish": [row(g) for g in turkish[:12]], "free": [row(g) for g in free[:12]],
                                    "drops": [row(t[2]) for t in drops[:12]], "surprise": [row(g) for g in surprise]})
    rest = [ordered[i:i + SEARCH_CHUNK] for i in range(SEARCH_FIRST, len(ordered), SEARCH_CHUNK)]
    for n, part in enumerate(rest, 1):
        _write(folder / f"arama_{n}.json", {"generated_at": generated_at, "games": part})
    _write(folder / "arama.json", {**common, "count": len(ordered), "parts": len(rest), "games": ordered[:SEARCH_FIRST]})
    for old in folder.glob("arama_*.json"):                     # önceki turdan kalan fazla parça
        if old.stem[6:].isdigit() and int(old.stem[6:]) > len(rest):
            old.unlink()
