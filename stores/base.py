"""Tüm mağaza modüllerinin taban sınıfı.

Yeni mağaza eklemek: stores/_sablon.py dosyasını kopyalayıp adını değiştirin. Motor
stores/ klasöründeki her dosyayı otomatik bulur; başka bir yere kayıt gerekmez.

Bir mağaza bozulursa (parse hatası, saçma fiyat vb.) sadece o mağaza durur, diğerleri devam eder.
Düzeltme için genelde sadece o mağazanın dosyasına bakmak yeter.
"""
from __future__ import annotations

import re
from typing import Optional, Tuple

from core.models import Offer


def norm_shop_name(name: str) -> str:
    """'Epic Game Store' / 'epic-game-store' / 'EpicGameStore' -> 'epicgamestore'"""
    return re.sub(r"[^a-z0-9]", "", name.lower())


class BaseStore:
    slug: str = ""                       # dosya/veritabanı kimliği (küçük harf, boşluksuz)
    name: str = ""                       # görünen ad
    match_titles: Tuple[str, ...] = ()   # ITAD'deki mağaza adı (tam eşleşme, boşluk/noktalama önemsiz)
    match_prefixes: Tuple[str, ...] = () # ITAD adı bunlarla BAŞLIYORSA da eşleş (bölgesel varyantlar için)
    enabled: bool = True
    max_price_try: float = 50_000.0      # bunun üstü parse hatası sayılır

    def matches(self, shop_title: str) -> bool:
        n = norm_shop_name(shop_title)
        if n in {norm_shop_name(t) for t in self.match_titles}:
            return True
        return any(n.startswith(norm_shop_name(p)) for p in self.match_prefixes)

    def accept(self, offer: Offer) -> Optional[str]:
        """None -> fiyat kabul. Metin döndürürse o fiyat atlanır (metin = red nedeni).

        Mağazaya özel kural gerekirse alt sınıfta ezin ve önce super().accept(offer) çağırın.
        """
        if offer.price_try < 0:
            return "fiyat_negatif"
        if offer.price_try > self.max_price_try:
            return "fiyat_asiri_yuksek"
        if offer.regular_try > 0 and offer.price_try > offer.regular_try * 1.05:
            return "fiyat_normalden_yuksek"
        return None

    def transform(self, offer: Offer) -> Offer:
        """Kabul edilen fiyatı kaydetmeden önce düzenleme noktası (ör. link temizleme)."""
        return offer

    def __repr__(self) -> str:  # pragma: no cover
        return f"<{self.__class__.__name__} {self.slug}>"


class GenericStore(BaseStore):
    """stores/ altında modülü olmayan ama ITAD'nin ülke listesinde bulunan mağazalar için
    motorun otomatik oluşturduğu mağaza. Özel kural gerekirse stores/_sablon.py'den modül yazın."""

    def __init__(self, shop_title: str) -> None:
        self.name = shop_title
        self.slug = norm_shop_name(shop_title) or "magaza"
        self.match_titles = (shop_title,)
