"""YENİ MAĞAZA ŞABLONU  (başında '_' olduğu için motor bu dosyayı yüklemez)

Kullanım:
  1. Bu dosyayı kopyalayın:  stores/ornekmagaza.py
  2. slug / name / match_titles alanlarını doldurun
  3. `python main.py shops` çalıştırın -> ITAD'deki gerçek mağaza adlarını ve eşleşmeyi gösterir
"""
from core.models import Offer
from stores.base import BaseStore


class OrnekMagazaStore(BaseStore):
    slug = "ornekmagaza"                 # küçük harf, boşluksuz, benzersiz
    name = "Örnek Mağaza"
    match_titles = ("Ornek Magaza",)     # ITAD'deki ad; büyük/küçük harf, boşluk, nokta önemsiz
    # match_prefixes = ("Ornek",)        # 'Ornek DE', 'Ornek US' gibi bölgesel varyantlar için

    # İsteğe bağlı: mağazaya özel kural. None = kabul, metin = o fiyatı atla (metin red nedeni).
    # def accept(self, offer: Offer):
    #     reason = super().accept(offer)
    #     if reason:
    #         return reason
    #     if "bundle" in offer.url:
    #         return "paket_linki"
    #     return None

    # İsteğe bağlı: kaydetmeden önce düzenleme (ör. link temizleme).
    # def transform(self, offer: Offer) -> Offer:
    #     offer.url = offer.url.split("?")[0]
    #     return offer
