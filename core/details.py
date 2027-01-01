"""Oyun ayrıntıları (Steam): kapak/ekran görüntüleri, kategori, tür, yapımcı/yayıncı, hikaye/açıklama, çıkış tarihi, diller.

Steam'in appdetails uç noktası ayrıntıları yalnızca TEK oyun için verir (toplu istek sadece fiyat içindir), bu yüzden:
  * en popüler (yorum sırasına göre) oyunlardan başlanır,
  * her turda en fazla `limit` oyun çekilir (diğerleri sonraki turlarda; sonuçlar veritabanında kalır),
  * bir oyun `refresh_days` gün boyunca tekrar çekilmez (bulunamayanlar da hatırlanır),
  * 429 gelirse tur nazikçe biter, Ctrl+C güvenlidir.
Metinler Türkçe istenir (l=turkish); mağaza sayfasında Türkçe yoksa Steam İngilizce döndürür.
"""
from __future__ import annotations

import html as htmllib
import logging
import re
import time
from typing import Any, Dict, List, Optional

from core.webhttp import WebError, WebHttp

log = logging.getLogger("oyunfiyat.details")
DETAILS_URL = "https://store.steampowered.com/api/appdetails"
ABOUT_MAX = 2500
SHOTS_MAX = 8


def clean_text(markup: Optional[str], limit: int = 0) -> str:
    """Steam HTML'ini düz metne çevirir; paragraf kırılmaları (boş satır) korunur."""
    if not markup:
        return ""
    s = re.sub(r"<(script|style)\b.*?</\1>", " ", str(markup), flags=re.S | re.I)
    s = re.sub(r"<\s*br\s*/?\s*>|</\s*(p|div|h[1-6]|li|ul|ol)\s*>", "\n", s, flags=re.I)
    s = re.sub(r"<\s*(img|hr|source)\b[^>]*>", " ", s, flags=re.I)      # görsel/ayraç: kelimeleri ayır
    s = re.sub(r"<[^>]+>", "", s)                                          # satır içi etiketler (b, i, a...): metni bölme
    s = htmllib.unescape(s).replace("\xa0", " ")
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r" ?\n ?", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    if limit and len(s) > limit:
        cut = s[:limit]
        end = max(cut.rfind(". "), cut.rfind("\n"))
        s = (cut[:end + 1] if end > limit * 0.6 else cut.rstrip()) + ("" if end > limit * 0.6 else "…")
    return s


def _names(items: Any) -> List[str]:
    out: List[str] = []
    for it in items or []:
        name = it.get("description") if isinstance(it, dict) else it
        name = clean_text(name)
        if name and name not in out:
            out.append(name)
    return out


def parse_details(data: Dict[str, Any]) -> Dict[str, Any]:
    """appdetails 'data' nesnesinden sitenin kullanacağı küçük sözlük."""
    shots = []
    for s in data.get("screenshots") or []:
        u = (s or {}).get("path_full") or (s or {}).get("path_thumbnail")
        if u and u not in shots:
            shots.append(str(u))
    langs = clean_text(data.get("supported_languages"))
    rel = data.get("release_date") or {}
    meta = data.get("metacritic") or {}
    out: Dict[str, Any] = {
        "short": clean_text(data.get("short_description"), 500),
        "about": clean_text(data.get("about_the_game") or data.get("detailed_description"), ABOUT_MAX),
        "developers": _names(data.get("developers"))[:4],
        "publishers": _names(data.get("publishers"))[:4],
        "genres": _names(data.get("genres"))[:6],
        "categories": _names(data.get("categories"))[:14],
        "screenshots": shots[:SHOTS_MAX],
        "header": str(data.get("header_image") or ""),
        "background": str(data.get("background_raw") or data.get("background") or ""),
        "released": str(rel.get("date") or ""),
        "coming_soon": bool(rel.get("coming_soon")),
        "metacritic": meta.get("score") if isinstance(meta, dict) else None,
        "languages": langs[:400],
        "turkish": bool(re.search(r"türk|turk", langs, re.I)),
        "website": str(data.get("website") or ""),
        "age": data.get("required_age"),
    }
    return {k: v for k, v in out.items() if v not in ("", [], None, False) or k in ("turkish",)}


def normalize(det: Dict[str, Any]) -> Dict[str, Any]:
    """Veritabanındaki eski biçimi (bilgiler.py: kisa_aciklama, turler ...) sitenin okuduğu biçime çevirir ve yalnız gösterilen alanları bırakır."""
    if "kisa_aciklama" in det or "steam_appid" in det:
        det = {"short": clean_text(det.get("kisa_aciklama"), 500), "developers": _names(det.get("yapimcilar"))[:4], "publishers": _names(det.get("yayincilar"))[:4],
               "genres": _names(det.get("turler"))[:6], "screenshots": det.get("ekran_goruntuleri") or [], "released": det.get("cikis_tarihi") or "",
               "metacritic": det.get("metacritic")}
    keep = {k: det.get(k) for k in ("short", "developers", "publishers", "genres", "released", "metacritic", "languages", "turkish", "background")}
    keep["screenshots"] = list(det.get("screenshots") or [])[:6]
    return {k: v for k, v in keep.items() if v}


class DetailsFetcher:
    def __init__(self, storage, http: Optional[WebHttp] = None, *, lang: str = "turkish", min_interval: float = 1.6, skip_adult: bool = False) -> None:
        self.db = storage
        self.skip_adult = skip_adult
        self.lang = lang
        self.http = http or WebHttp(min_interval=min_interval, max_retries=2, rate_limit_wait=30.0, scalable=False)
        self.fetched = self.missing = self.errors = 0

    def _one(self, app_id: int) -> Optional[Dict[str, Any]]:
        resp = self.http.get_json(DETAILS_URL, {"appids": app_id, "cc": "tr", "l": self.lang}) or {}
        entry = resp.get(str(app_id)) or {}
        if not entry.get("success") or not isinstance(entry.get("data"), dict):
            return None
        return parse_details(entry["data"])

    def run(self, limit: int, refresh_days: int = 30, budget_seconds: float = 0.0) -> int:
        """En fazla `limit` oyunun ayrıntısını (ve en fazla `budget_seconds` sn boyunca; 0 = sınırsız) çeker; kaydedilen oyun sayısını döndürür."""
        if limit <= 0:
            return 0
        todo = self.db.details_candidates(limit, refresh_days, include_adult=not self.skip_adult)
        if not todo:
            log.info("Oyun ayrıntıları: çekilecek yeni/eski kayıt yok")
            return 0
        log.info("Oyun ayrıntıları çekiliyor: %d oyun (popülerden başlanır, ~%.0f dk)", len(todo), len(todo) * self.http.min_interval / 60)
        consecutive_errors = 0
        t_end = time.monotonic() + budget_seconds if budget_seconds and budget_seconds > 0 else 0.0
        try:
            for i, app_id in enumerate(todo, 1):
                if t_end and time.monotonic() >= t_end:
                    log.info("Oyun ayrıntıları: ayrılan süre doldu (%d/%d); kalanlar sonraki turlarda çekilecek", i - 1, len(todo))
                    break
                try:
                    data = self._one(app_id)
                except WebError as exc:
                    self.errors += 1
                    consecutive_errors += 1
                    if exc.status == 429 or consecutive_errors >= 8:
                        log.warning("Oyun ayrıntıları: Steam hız sınırı/hata (%s); bu tur burada bırakıldı, sonraki turda devam edilir", exc)
                        break
                    continue
                consecutive_errors = 0
                self.db.save_details(app_id, data)
                if data is None:
                    self.missing += 1
                else:
                    self.fetched += 1
                if i % 25 == 0:
                    self.db.commit()
                    log.info("Oyun ayrıntıları: %d/%d", i, len(todo))
        except KeyboardInterrupt:
            log.warning("Oyun ayrıntıları durduruldu (Ctrl+C); o ana kadarkiler kaydedildi")
        self.db.commit()
        log.info("Oyun ayrıntıları bitti: %d kaydedildi, %d Steam'de bulunamadı, %d hata", self.fetched, self.missing, self.errors)
        return self.fetched + self.missing
