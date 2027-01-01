"""Teklif doğruluk kontrolü ve "en ucuz" seçim kuralı.

`flag_offers`: başka bölgenin ürünü (475 VP = Avrupa paketi), yabancı para değerli kart ya da okuma hatası gibi duran teklifler `sus` alır;
fiyat listesine girmez, ayrı listelenir. `rank_of`: en ucuz seçiminde öncelik; sitedeki DS.epinBest aynı kuralı uygular.
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from typing import Any, Dict, Iterable, Optional

MIN_FOR_PRODUCT = 6          # birim fiyat medyanı en az bu kadar teklifle hesaplanır
MIN_FOR_PACK = 3             # aynı paketi satan en az bu kadar mağaza varsa paket medyanıyla da karşılaştırılır
UNIT_LOW, UNIT_HIGH = 0.62, 1.60     # birim fiyat / ürün medyanı (TR ve Avrupa paketleri arasında ~2 kat fark var)
PACK_LOW, PACK_HIGH = 0.75, 1.45     # fiyat / paket medyanı
CARD_LOW, CARD_HIGH = 0.85, 1.20     # hediye kartı: fiyat / nominal
NOT_BUYABLE = 2
REASONS = {"ucuz": "benzerlerinden çok ucuz (kampanya şartı, farklı ürün ya da okuma hatası olabilir)",
           "pahali": "benzerlerinden çok pahalı (başka bölgenin paketi olabilir)",
           "bolge": "hangi ülkenin paketi olduğu yazmıyor (Türkiye hesabında çalışmayabilir)",
           "dolar": "kodun miktarı dolar (USD) hesabına göre; Türkiye hesabına daha az Robux gelebilir",
           "surum": "Steam mi Garena sürümü mü olduğu yazmıyor",
           "kart": "fiyat kart değeriyle uyuşmuyor (yabancı para değerli kart olabilir)"}


def rank_of(stock: Optional[bool], age_hours: Optional[float], fresh_hours: float) -> int:
    """0: stokta ve güncel, 1: güncel ama stok bilinmiyor, 2: fiyat eski, 3: stokta yok. 2 ve üstü asla "en ucuz" olmaz."""
    if stock is False:
        return 3
    if age_hours is None or age_hours > fresh_hours:
        return 2
    return 0 if stock else 1


def flag_offers(rows: Iterable[Dict[str, Any]], products: Dict[str, Any]) -> Dict[str, int]:
    """`rows`: price_try, amount, product, region alanlı sözlükler (yerinde değiştirilir). Döner: {neden: adet}."""
    rows = list(rows)
    count = {k: 0 for k in REASONS}

    def mark(r: Dict[str, Any], why: str) -> None:
        if not r.get("sus"):
            r["sus"] = why
            count[why] += 1

    by_prod = defaultdict(list)
    for r in rows:
        if r.get("sus"):                                     # bölgesi belirsiz: ortalamayı da etkilemesin
            count[r["sus"]] += 1
            continue
        by_prod[(r["product"], r["region"])].append(r)
    for (slug, _reg), grp in by_prod.items():
        prod = products.get(slug)
        if prod is not None and getattr(prod, "kind", "") == "kart":
            for r in grp:
                if not CARD_LOW <= r["price_try"] / r["amount"] <= CARD_HIGH:
                    mark(r, "kart")
        elif len(grp) >= MIN_FOR_PRODUCT:
            med = statistics.median(r["price_try"] / r["amount"] for r in grp)
            for r in grp:
                u = r["price_try"] / r["amount"]
                if u < med * UNIT_LOW:
                    mark(r, "ucuz")
                elif u > med * UNIT_HIGH:
                    mark(r, "pahali")
    by_pack = defaultdict(list)
    for r in rows:
        if not r.get("sus"):
            by_pack[(r["product"], r["amount"], r["region"])].append(r)
    for grp in by_pack.values():
        if len(grp) >= MIN_FOR_PACK:
            med = statistics.median(r["price_try"] for r in grp)
            for r in grp:
                if r["price_try"] < med * PACK_LOW:
                    mark(r, "ucuz")
                elif r["price_try"] > med * PACK_HIGH:
                    mark(r, "pahali")
    return count
