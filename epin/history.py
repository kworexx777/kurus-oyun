"""E-pin fiyat geçmişi: her paket+bölge için günlük en düşük (şüpheli olmayan) fiyat.

Dosya: data/epin_gecmis.json   {"v": 1, "series": {"valorant|1000|TR": [["2026-12-19", 449.9], ...]}}
Gün başına tek nokta tutulur (aynı gün tekrar çalışırsa son değer yazılır), en çok KEEP_DAYS gün saklanır.
"""
from __future__ import annotations

import json
import logging
import random
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

log = logging.getLogger("oyunfiyat.epin")

KEEP_DAYS = 120
WINDOW_DAYS = 30
MIN_POINTS = 3          # istatistik için gereken önceki gün sayısı


def key_of(product: str, amount: int, region: str) -> str:
    return f"{product}|{amount}|{region or ''}"


def empty() -> Dict[str, Any]:
    return {"v": 1, "series": {}}


def load(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("series"), dict):
            return data
    except (OSError, ValueError):
        pass
    return empty()


def best_prices(doc: Dict[str, Any]) -> Dict[str, float]:
    """Belgedeki her paket+bölge için en ucuz, şüpheli olmayan fiyat."""
    out: Dict[str, float] = {}
    for p in doc.get("products", []):
        for d in p["denoms"]:
            for o in d["offers"]:
                if o.get("sus") or o.get("stock") is False:
                    continue
                k = key_of(p["slug"], d["amount"], o.get("region", ""))
                if k not in out or o["price_try"] < out[k]:
                    out[k] = o["price_try"]
    return out


def stats(hist: Dict[str, Any], key: str, current: float, today: str) -> Optional[Dict[str, Any]]:
    """Önceki günlere göre: low/avg/hi (30 gün), n (gün sayısı), chg (dünkü/son önceki fiyata göre oran), is_low."""
    cutoff = (date.fromisoformat(today) - timedelta(days=WINDOW_DAYS)).isoformat()
    prior = [(d, p) for d, p in hist.get("series", {}).get(key, []) if cutoff <= d < today]
    if len(prior) < MIN_POINTS:
        return {"n": len(prior)} if prior else None
    prices = [p for _, p in prior]
    last = prior[-1][1]
    return {"n": len(prior), "low": round(min(prices), 2), "hi": round(max(prices), 2),
            "avg": round(sum(prices) / len(prices), 2), "chg": round(current / last - 1, 4) if last else 0.0,
            "is_low": bool(current <= min(prices) and len(prior) >= 7)}


def update(hist: Dict[str, Any], doc: Dict[str, Any], today: str) -> int:
    """Bugünün noktalarını ekler/günceller, eskileri budar. Döner: yazılan nokta sayısı."""
    series = hist.setdefault("series", {})
    n = 0
    for k, price in best_prices(doc).items():
        pts: List[list] = series.setdefault(k, [])
        if pts and pts[-1][0] == today:
            pts[-1][1] = price
        else:
            pts.append([today, price])
        n += 1
    cutoff = (date.fromisoformat(today) - timedelta(days=KEEP_DAYS)).isoformat()
    for k in list(series):
        series[k] = [pt for pt in series[k] if pt[0] >= cutoff]
        if not series[k]:
            del series[k]
    hist["updated"] = today
    return n


def demo_history(doc_prices: Dict[str, float], today: str, days: int = 30, seed: int = 7) -> Dict[str, Any]:
    """Arayüzü denemek için UYDURMA geçmiş (yalnızca --demo; gerçek epin_gecmis.json'a yazılmaz)."""
    rnd = random.Random(seed)
    t0 = date.fromisoformat(today)
    series: Dict[str, list] = {}
    for k, price in doc_prices.items():
        v, pts = price, []
        for i in range(1, days + 1):                      # bugünden geriye doğru: son nokta bugünkü fiyata yakın olsun
            v = max(price * 0.82, min(price * 1.28, v * (1 + rnd.uniform(-0.03, 0.03))))
            pts.append([(t0 - timedelta(days=i)).isoformat(), round(v, 2)])
        series[k] = pts[::-1]
    return {"v": 1, "series": series, "demo": True}


def today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")
