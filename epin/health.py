"""Mağaza sağlık takibi: bir mağazanın ayrıştırıcısı bozulursa (teklif sayısı birden düşerse) ya da mağaza engelliyse sitede görünsün.

Dosya: data/epin_saglik.json  {"v": 1, "stores": {"vatangame": [["2026-12-19T10:00:00+00:00", 124], ...]}}  (son KEEP çalıştırma)
Durumlar: "ok" | "dustu" (önceki medyanın yarısından az) | "bos" (0 teklif) | "engelli" (kapatılmış) | "yeni" (geçmiş yok)
"""
from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any, Dict, List

KEEP = 10
MIN_PRIOR_RUNS = 3
MIN_PRIOR_MEDIAN = 8
DROP_RATIO = 0.5


def load(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("stores"), dict):
            return data
    except (OSError, ValueError):
        pass
    return {"v": 1, "stores": {}}


def assess(hist: Dict[str, Any], slug: str, offers_now: int) -> Dict[str, Any]:
    """Bu çalıştırmadan ÖNCEKİ kayıtlara göre durum. Döner: {"status", "prev"}."""
    prior = [n for _, n in hist.get("stores", {}).get(slug, [])]
    prev = int(statistics.median(prior)) if prior else None
    if offers_now <= 0:
        return {"status": "bos", "prev": prev}
    if len(prior) < MIN_PRIOR_RUNS:
        return {"status": "yeni", "prev": prev}
    if prev is not None and prev >= MIN_PRIOR_MEDIAN and offers_now < prev * DROP_RATIO:
        return {"status": "dustu", "prev": prev}
    return {"status": "ok", "prev": prev}


def rows(stores_cfg: List[Dict[str, Any]], results: Dict[str, Dict[str, Any]], hist: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Siteye yazılacak satırlar: kapalı (engelli) mağazalar da nedeniyle birlikte listelenir."""
    out: List[Dict[str, Any]] = []
    for c in stores_cfg:
        slug = str(c.get("slug", "?"))
        name = str(c.get("name") or slug)
        rep = results.get(slug)
        if rep is None:
            if c.get("enabled") is False:
                out.append({"slug": slug, "shop": name, "offers": 0, "status": "engelli",
                            "note": str(c.get("engelli") or "kapalı")[:160]})
            continue
        a = assess(hist, slug, int(rep.get("offers", 0)))
        row = {"slug": slug, "shop": name, "offers": int(rep.get("offers", 0)), **a}
        note = rep.get("blocked") or rep.get("error")
        if note:
            row["note"] = str(note)[:160]
        if rep.get("blocked"):
            row["status"] = "engelli"
        out.append(row)
    return out


def update(hist: Dict[str, Any], results: Dict[str, Dict[str, Any]], now_iso: str) -> None:
    stores = hist.setdefault("stores", {})
    for slug, rep in results.items():
        if rep.get("blocked"):
            continue                                       # engelli mağaza geçmişi bozmasın
        series = stores.setdefault(slug, [])
        series.append([now_iso, int(rep.get("offers", 0))])
        stores[slug] = series[-KEEP:]
