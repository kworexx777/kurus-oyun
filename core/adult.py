"""Pornografik oyunların ayıklanması. Şiddet/korku yüzünden 18+ olan oyunlara DOKUNULMAZ.

Ölçüt kelime tahmini değil, Steam'in kendi sınıfıdır:
  * Steam, "Adult Only Sexual Content" işaretli oyunları varsayılan (giriş yapılmamış) listesinde hiç göstermez. Cinsellikle ilgili
    etiketlerin (Hentai, Sexual Content, Nudity) tam listesi ile varsayılan listesi arasındaki FARK bu oyunları verir.
  * Fark listesinde olup Hentai etiketi OLMAYAN ve korku/vahşet etiketi taşıyanlar (örn. Fear & Hunger) "emin değilim" sayılır: silinmez.
  * Steam kaydı bulunmayan (yalnızca başka mağazada satılan) oyunlarda ad eşleşmesi ve açık kelimeler gizleme nedenidir, silme nedeni değildir.

Sonuç `data/yetiskin_engel.json` dosyasında durur; taramalar bu listedeki oyunları bir daha eklemez.
Elle düzeltme: data/filter_overrides.json > {"adult_ids": [...], "not_adult_ids": [...]} (oyun kimliği, örn. "d-oyun-adi").
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import time
import unicodedata
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from .titles import base_id, game_id_for

log = logging.getLogger("oyunfiyat.adult")

HENTAI, SEXUAL, NUDITY = 9130, 12095, 6650
SWEEP_TAGS = (HENTAI, SEXUAL, NUDITY)
HORROR_TAGS = (1667, 1721, 4345, 4667)       # Horror, Psychological Horror, Gore, Violent
FILE_NAME = "yetiskin_engel.json"

_TITLE_RE = re.compile(
    r"\b(hentai|eroge|erotic(?:a|s)?|nsfw|xxx|porn(?:o|ography)?|nudes?|nudist|lewd|futanari|ahegao|bdsm|milfs?|"
    r"fetish|uncensored|sex|sexual|adults? only|r18|r-18|ecchi|strip poker)\b", re.I)
_URL_RE = re.compile(r"(hentai|adults?-only|nsfw|erotic|porn|[/-]xxx[/-])", re.I)
_INNOCENT = re.compile(r"\b(sexy brutale|sex education)\b", re.I)


def is_adult_text(title: str = "", url: str = "") -> bool:
    """Başlık/adres açıkça cinsel mi? Yalnızca Steam kaydı olmayan oyunlarda (gizlemek için) kullanılır."""
    t = unicodedata.normalize("NFKC", title or "")
    if _INNOCENT.search(t):
        return False
    return bool(_TITLE_RE.search(t) or (url and _URL_RE.search(url)))


class AdultList:
    """Engel listesi: `sure` (silinir, bir daha eklenmez) ve `unsure` (sitede kalır, yalnızca raporlanır)."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path else None
        self.sure: Dict[int, str] = {}
        self.unsure: Dict[int, str] = {}
        self.updated = 0.0
        if self.path:
            try:
                d = json.loads(self.path.read_text(encoding="utf-8"))
                self.sure = {int(k): str(v) for k, v in d["kesin"].items()}
                self.unsure = {int(k): str(v) for k, v in d.get("emin_degil", {}).items()}
                self.updated = float(d.get("guncellendi", 0))
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass
        self._ids: Optional[Set[str]] = None

    @property
    def title_ids(self) -> Set[str]:
        """Başka mağazalardaki aynı adlı kayıtlar için oyun kimlikleri."""
        if self._ids is None:
            self._ids = {base_id(game_id_for(t)) for t in self.sure.values()} - {"d-bos"}
        return self._ids

    def add(self, sure: Dict[int, str], unsure: Dict[int, str]) -> None:
        self.sure.update(sure)
        self.unsure.update(unsure)
        for a in self.unsure:
            self.sure.pop(a, None)
        self._ids, self.updated = None, time.time()

    def save(self) -> None:
        if not self.path:
            return
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"guncellendi": self.updated, "kesin": {str(k): v for k, v in sorted(self.sure.items())},
                                   "emin_degil": {str(k): v for k, v in sorted(self.unsure.items())}}, ensure_ascii=False, indent=0), encoding="utf-8")
        os.replace(tmp, self.path)


def is_hidden_title(lst: AdultList, gid: str, title: str, app: Optional[int], url: str = "") -> bool:
    """Steam kaydı olmayan kayıt: adı engelli bir oyunla aynıysa ya da açıkça cinselse gizlenir (aynı adlı başka oyun olabilir, silinmez)."""
    return not app and (base_id(gid) in lst.title_ids or is_adult_text(title, url))


Walk = Callable[[str, bool, int], Dict[int, str]]


def classify(walk: Walk, *, pages: int = 0) -> Tuple[Dict[int, str], Dict[int, str]]:
    """(kesin, emin değil). `walk(etiketler, hepsi_mi, sayfa)` -> {appid: başlık}; pages > 0 yalnızca en yeni o kadar sayfaya bakar.

    Varsayılan liste tam listenin alt kümesi ve aynı sıradadır; bu yüzden aynı sayfa sayısında en az o kadar geriye gider ve fark eksik kalmaz."""
    hidden: Dict[int, str] = {}
    hentai: Set[int] = set()
    for tag in SWEEP_TAGS:
        full, visible = walk(str(tag), True, pages), walk(str(tag), False, pages)
        if not visible or not full:
            raise RuntimeError(f"Steam etiket listesi {tag} boş geldi; yetişkin listesi güncellenmedi")
        if tag == HENTAI:
            hentai = set(full)
        hidden.update({a: t for a, t in full.items() if a not in visible})
    horror: Set[int] = set()
    for tag in HORROR_TAGS:
        for base in (SEXUAL, NUDITY):
            horror |= set(walk(f"{base},{tag}", True, pages))
    unsure = {a: t for a, t in hidden.items() if a not in hentai and a in horror and not is_adult_text(t)}
    return {a: t for a, t in hidden.items() if a not in unsure}, unsure


def steam_walker(http: Any) -> Walk:
    from providers.steam import SEARCH, parse_search_html

    def walk(tags: str, everything: bool, pages: int) -> Dict[int, str]:
        out: Dict[int, str] = {}
        page = 0
        while not pages or page < pages:
            params = {"query": "", "start": page * 100, "count": 100, "cc": "tr", "l": "english", "category1": 998, "tags": tags,
                      "sort_by": "Released_DESC", "infinite": 1}
            if everything:
                params["ignore_preferences"] = 1
            data = http.get_json(SEARCH, params) or {}
            rows = parse_search_html(str(data.get("results_html") or ""))
            out.update(rows)
            page += 1
            if not rows or page * 100 >= int(data.get("total_count") or 0):
                break
        return out
    return walk


def refresh(path: Path, *, http: Any = None, full: bool = False, new_pages: int = 6) -> AdultList:
    """Listeyi yeniler: ilk kez (ya da full=True) tamamı (~15 dk), sonra yalnızca en yeni oyunlar (~2-3 dk)."""
    lst = AdultList(path)
    if http is None:
        from .webhttp import WebHttp
        http = WebHttp(min_interval=2.0, scalable=False, max_retries=4, rate_limit_wait=20.0)
    sure, unsure = classify(steam_walker(http), pages=0 if full or not lst.sure else new_pages)
    lst.add(sure, unsure)
    lst.save()
    log.info("Yetişkin listesi: %d pornografik (engelli), %d emin olunmayan (sitede kalır)", len(lst.sure), len(lst.unsure))
    return lst


def purge(conn: sqlite3.Connection, lst: AdultList, *, forced: Iterable[str] = (), allowed: Iterable[str] = ()) -> Dict[str, List[Tuple[str, str]]]:
    """Pornografik oyunları siler, şüphelileri gizler, eski yanlış işaretleri kaldırır.

    Döner: {"silinen": [(id, başlık)], "gizlenen": [...], "geri_acilan": [...]}"""
    forced, allowed = set(forced), set(allowed)
    out: Dict[str, List[Tuple[str, str]]] = {"silinen": [], "gizlenen": [], "geri_acilan": []}
    hide: List[str] = []
    show: List[str] = []
    for gid, title, app, mature in conn.execute("SELECT id, title, steam_app_id, mature FROM games").fetchall():
        title = title or ""
        if gid in allowed:
            bad = suspect = False
        else:
            bad = gid in forced or bool(app and app in lst.sure)
            suspect = not bad and is_hidden_title(lst, gid, title, app)
        if bad:
            out["silinen"].append((gid, title))
        elif suspect:
            out["gizlenen"].append((gid, title))
            if not mature:
                hide.append(gid)
        elif mature and lst.sure:                    # liste varsa eski (kelime/etiket tahminiyle konmuş) işaret kaldırılır
            out["geri_acilan"].append((gid, title))
            show.append(gid)
    ids = [g for g, _ in out["silinen"]]
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        marks = ",".join("?" * len(part))
        for table, col in (("offers", "game_id"), ("price_history", "game_id"), ("games", "id")):
            conn.execute(f"DELETE FROM {table} WHERE {col} IN ({marks})", part)
    conn.executemany("UPDATE games SET mature = 1 WHERE id = ?", [(g,) for g in hide])
    conn.executemany("UPDATE games SET mature = 0 WHERE id = ?", [(g,) for g in show])
    if lst.sure:
        conn.execute("CREATE TEMP TABLE IF NOT EXISTS engel (app INTEGER PRIMARY KEY)")
        conn.executemany("INSERT OR IGNORE INTO engel VALUES (?)", [(a,) for a in lst.sure])
        conn.execute("DELETE FROM game_details WHERE steam_app_id IN (SELECT app FROM engel)")
    conn.commit()
    return out


def write_report(folder: Path, lst: AdultList, result: Dict[str, List[Tuple[str, str]]], conn: Optional[sqlite3.Connection] = None) -> Path:
    """data/yetiskin_raporu.md: silinenler (birikimli engel listesi), gizlenenler ve emin olunmayanlar."""
    in_db = {r[0] for r in conn.execute("SELECT steam_app_id FROM games WHERE steam_app_id IS NOT NULL")} if conn else set()
    lines = ["# Yetişkin içerik raporu", "", time.strftime("Güncelleme: %Y-%m-%d %H:%M"), "",
             f"## Emin olunmayanlar ({len(lst.unsure)}) - sitede KALIYOR", "",
             "Steam bunları yetişkinlere özel cinsel içerik sayıyor ama korku/vahşet oyunları. Silmek için oyun kimliğini "
             "`data/filter_overrides.json > adult_ids` listesine ekleyin.", ""]
    lines += [f"- {t} ({'sitede' if a in in_db else 'veritabanında yok'}) - `{game_id_for(t)}` - https://store.steampowered.com/app/{a}/"
              for a, t in sorted(lst.unsure.items(), key=lambda kv: (kv[0] not in in_db, kv[1].casefold()))]
    lines += ["", f"## Gizlenenler ({len(result['gizlenen'])}) - silinmedi, sitede görünmüyor", "",
              "Steam kaydı yok; adı engelli bir oyunla aynı ya da açıkça cinsel kelime içeriyor. Göstermek için `not_adult_ids` listesine ekleyin.", ""]
    lines += [f"- {t} - `{g}`" for g, t in sorted(result["gizlenen"], key=lambda x: x[1].casefold())]
    lines += ["", f"## Pornografik: silinen ve engellenenler ({len(lst.sure)})", ""]
    lines += [f"- {t} ({a})" for a, t in sorted(lst.sure.items(), key=lambda kv: kv[1].casefold())]
    path = Path(folder) / "yetiskin_raporu.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
