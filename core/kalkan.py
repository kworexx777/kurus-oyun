"""Bulut taramasında bölge kalkanı: bilgisayar yurt dışındayken mağaza başka ülkenin fiyatını gösterirse o fiyat siteye girmez.

Türkiye'den okunmuş kayıtlı fiyatlar ölçüdür. Her mağazanın ilk teklifleri bekletilir; para birimi ya da normal (indirimsiz) fiyatlar
kayıttakiyle uyuşmuyorsa mağaza o turda tamamen atlanır ve eski fiyatları korunur. Yeterli karşılaştırma yapılamazsa da atlanır.
"""
from __future__ import annotations

import logging
import sqlite3
from collections import Counter, defaultdict
from typing import Dict, Iterator, Tuple

log = logging.getLogger("oyunfiyat.kalkan")

# Türkiye'de çalışır bilgisini bağlanan ülkeye göre veren mağaza: fiyat aynı olsa da bilgi yurt dışından okunamaz
BULUTTA_KAPALI = frozenset({"eneba"})
# "Türkiye'de çalışır" bilgisini ülkeyi açıkça yazarak veren ya da yalnızca Türkiye'ye satan mağazalar
ULKESI_BELLI = frozenset({"voidu", "playstore"})
ORNEK, EN_AZ, UYUM, TOLERANS = 40, 10, 0.85, 0.03

Kayit = Dict[int, Tuple[str, Dict[str, float]]]


def kayitli_fiyatlar(conn: sqlite3.Connection) -> Kayit:
    """{mağaza no: (para birimi, {adres: indirimsiz fiyat})}"""
    para, fiyat = defaultdict(Counter), defaultdict(dict)
    for shop, cur, url, regular, rate in conn.execute("SELECT shop_id, currency, url, regular_try, fx_rate FROM offers WHERE regular_try > 0"):
        para[shop][cur] += 1
        fiyat[shop][url] = (cur, regular / (rate or 1.0))
    out: Kayit = {}
    for shop, sayim in para.items():
        cur = sayim.most_common(1)[0][0]
        out[shop] = (cur, {u: f for u, (c, f) in fiyat[shop].items() if c == cur})
    return out


def koru(provider, kayit: Kayit) -> None:
    """Çekicinin fetch() çıktısını denetimden geçirir."""
    asil = provider.fetch

    def atla(neden: str) -> None:
        provider.incomplete = True                              # eski fiyatlar silinmesin
        provider.verdicts = {}
        provider.note = f"bölge kalkanı: {neden}"
        log.warning("[%s] bu turda atlandı, eski fiyatları korunuyor: %s", provider.slug, neden)

    def fetch(limit: int) -> Iterator:
        bekleyen, ayni, bakilan, gecti, yabanci = [], 0, 0, False, 0
        for raw in asil(limit):
            para, fiyatlar = kayit.get(raw.shop_id, ("", {}))
            if raw.currency != para:
                yabanci += 1
                if not gecti and yabanci >= ORNEK and yabanci > len(bekleyen):
                    return atla(f"fiyatlar {para or 'kayıtlı para birimi'} yerine {raw.currency} geldi")
                continue
            if gecti:
                yield raw
                continue
            bekleyen.append(raw)
            eski = fiyatlar.get(raw.url)
            if eski:
                bakilan += 1
                ayni += abs(raw.regular - eski) <= max(0.02, eski * TOLERANS)
            if bakilan >= ORNEK:
                if ayni < bakilan * UYUM:
                    return atla(f"{bakilan} oyunun yalnızca {ayni} tanesinde normal fiyat Türkiye ile aynı")
                gecti = True
                yield from bekleyen
                bekleyen = []
        if gecti:
            return
        if bakilan < EN_AZ or ayni < bakilan * UYUM or yabanci > len(bekleyen):
            return atla(f"Türkiye fiyatı olduğu doğrulanamadı ({bakilan} karşılaştırma, {ayni} aynı, {yabanci} farklı para birimi)")
        yield from bekleyen

    provider.fetch = fetch
    if provider.slug not in ULKESI_BELLI:
        provider.verdicts = _Bos()


class _Bos(dict):
    """Ülkeye göre değişen "Türkiye'de çalışır" bilgisi bulutta kaydedilmez."""
    def __setitem__(self, key, value) -> None:
        pass
