"""Veri modelleri."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Union


@dataclass
class Game:
    id: str
    title: str
    slug: str = ""
    type: Optional[str] = None
    mature: bool = False
    steam_app_id: Optional[int] = None
    image: Optional[str] = None
    rank: Optional[int] = None   # Steam ilgi sırası (1 = en popüler); ayrıntı çekerken öncelik için
    reviews: Optional[int] = None
    turkish: bool = False        # Türkçe dil desteği var mı (şimdilik yalnızca Steam'den bilinir)

    @classmethod
    def from_raw(cls, raw: Dict[str, Any]) -> Optional["Game"]:
        gid, title = raw.get("id"), raw.get("title")
        if not gid or not title:
            return None
        return cls(
            id=str(gid),
            title=str(title),
            slug=str(raw.get("slug") or ""),
            type=(str(raw["type"]) if raw.get("type") else None),
            mature=bool(raw.get("mature")),
        )


@dataclass
class Offer:
    """Bir oyunun bir mağazadaki güncel fiyatı (TL cinsinden)."""
    game_id: str
    shop_id: int
    shop_title: str
    store_slug: str
    price_try: float
    regular_try: float
    cut: int
    orig_price: Optional[float] = None
    orig_regular: Optional[float] = None
    currency: Optional[str] = None
    fx_rate: Optional[float] = None
    url: str = ""
    voucher: Optional[str] = None
    drm: Union[str, List[str]] = "[]"           # veritabanına JSON metni olarak yazılır
    platforms: Union[str, List[str]] = "[]"
    expiry: Optional[str] = None
    itad_timestamp: Optional[str] = None
    label: Optional[str] = None

    def __post_init__(self) -> None:
        if not isinstance(self.drm, str):
            self.drm = json.dumps(self.drm, ensure_ascii=False)
        if not isinstance(self.platforms, str):
            self.platforms = json.dumps(self.platforms, ensure_ascii=False)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
