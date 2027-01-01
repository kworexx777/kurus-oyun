"""Doğrudan mağaza çekicilerinin (provider) taban sınıfı. API anahtarı gerekmez.

Yeni mağaza: providers/ altına dosya ekleyin, BaseProvider'dan türetin, fetch() içinde RawOffer üretin.
Motor providers/ klasöründeki her dosyayı otomatik bulur.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, List, Optional, Set

from core.webhttp import WebHttp


@dataclass
class RawOffer:
    title: str
    store_slug: str
    shop_id: int
    shop_title: str
    price: float              # güncel fiyat (currency cinsinden)
    regular: float            # indirimsiz fiyat
    currency: str             # "TRY", "USD" ...
    url: str
    steam_app_id: Optional[int] = None
    drm: List[str] = field(default_factory=list)
    platforms: List[str] = field(default_factory=list)
    image: Optional[str] = None   # kapak görseli adresi (varsa)
    adult: bool = False       # mağaza bu ürünü +18 olarak işaretlediyse True
    rank: Optional[int] = None    # popülerlik sırası (Steam mağazasının ilgi sırası, 1 = en popüler)
    reviews: Optional[int] = None # kullanıcı yorumu sayısı (bilinirlik ölçüsü)
    label: Optional[str] = None   # sürüm / paket adı (örn. Deluxe Edition)


class BaseProvider:
    slug: str = ""
    name: str = ""
    shop_id: int = 0                  # ITAD ile aynı numara (steam 61, epic 16, gog 35) -> veriler uyumlu kalır
    min_interval: float = 1.0         # istekler arası saniye
    incomplete: bool = False          # çekici hata/429 yüzünden yarım kaldıysa True: eski fiyatlar silinmesin
    no_scale: bool = False            # True: config.json > interval_scale bu mağazaya uygulanmaz (hız sınırı sert)
    experimental: bool = False        # canlı sitede doğrulanmadıysa True
    default_on: bool = True           # False: sadece --stores ile açıkça istenince çalışır
    time_budget: float = 0.0          # >0: bu çekiciye ayrılan en fazla tarama süresi (sn); main.py config.json > time_budgets_min'den doldurur
    http_deadline: bool = False       # True: motor süreyi http katmanına da uygular (429 beklemeleri süreyi aşmaz); sınır dolunca çekici yarım kalır
    note: str = ""                    # özet tablosunda "yarım" nedeni (örn. Steam dönüşümlü tarama)

    def __init__(self, http: Optional[WebHttp] = None) -> None:
        self.http = http or WebHttp(min_interval=self.min_interval, scalable=not self.no_scale)
        self.shop_ids: Set[int] = {self.shop_id} if self.shop_id else set()

    def fetch(self, limit: int) -> Iterator[RawOffer]:
        """limit: en fazla kaç ürün (0 = sınırsız). Sayfa sayfa RawOffer üretir."""
        raise NotImplementedError

    def probe(self, out_dir: Path) -> str:
        """Teşhis: ilk birkaç ürünü çekip ne geldiğini yazar."""
        lines = [f"== {self.slug} ({self.name}) =="]
        try:
            offers = list(self.fetch(5))
            lines.append(f"    {len(offers)} ürün okundu")
            for o in offers[:3]:
                lines.append(f"      - {o.title} | {o.price} {o.currency} (normal {o.regular}) | {o.url}")
        except Exception as exc:  # noqa: BLE001
            lines.append(f"    HATA: {type(exc).__name__}: {exc}")
        text = "\n".join(lines)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{self.slug}_ozet.txt").write_text(text, encoding="utf-8")
        return text
