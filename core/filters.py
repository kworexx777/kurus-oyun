"""Oyun filtresi: DLC, ses paketi, geliştirici araçları (REDkit vb.) elenir.

Karar iki aşamalıdır:
  1) ITAD'nin `type` alanı (varsayılan: sadece "game")
  2) Başlık desenleri (soundtrack, REDkit, SDK, season pass, demo ...)

Yanlış eleme/geçirme olursa kodu değiştirmeden data/filter_overrides.json ile düzeltilir:
    {
      "include_ids": ["<oyun-uuid>"],        # desen yanlışlıkla elediyse zorla dahil et
      "exclude_ids": ["<oyun-uuid>"],        # kaçan bir şeyi zorla ele
      "exclude_title_regex": ["\\\\bfoo\\\\b"]   # ekstra başlık desenleri
    }
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Iterable, List, Optional, Pattern, Tuple

from .models import Game

# (etiket, desen)  -- başlık küçük harfe çevrilip aranır
BUILTIN_PATTERNS: List[Tuple[str, str]] = [
    ("soundtrack", r"\b(soundtrack|original score|game score|ost)\b"),
    ("ses_paketi", r"\b(sound ?pack|voice ?pack|audio ?pack|music ?pack|song ?pack|bonus music|voiceover pack)\b"),
    ("artbook", r"\b(art ?book|digital art ?book|wallpapers?|making of|behind the scenes|concept art)\b"),
    ("season_pass", r"\b(season pass|expansion pass|dlc pass)\b"),
    ("dlc", r"\b(dlc|add-?on)\b"),
    ("ek_paket", r"\b(skin|costume|outfit|weapon|cosmetic|supporter|booster|bonus|loot|starter|upgrade|character|item|resource|currency|coin|gem|credit)s? pack\b"),
    ("paket", r"\b(packs?|bundles?)\b"),
    ("genisleme", r"\b(expansions?|booster|battle pass|pre-?order bonus|(bonus|extra|digital|deluxe) content)\b"),
    ("hediye_kart", r"\b(gift ?cards?|top ?up|v-?bucks|robux|wallet (code|card)|prepaid)\b"),
    ("oyun_ici_para", r"\b\d[\d.,]*\s*(?:uc|vp|rp|cp|diamonds?|gems?|crystals?|coins?|points?|tokens?|credits?|cash|robux|v-?bucks|gold|bells?)\b"
                      r"|\b(?:uc|vp|diamonds?|gems?|crystals?|coins?|tokens?|credits?)\s+\d{2,}\b"
                      r"|\b(?:unknown cash|riot points|valorant points|genesis crystals?|primogems?|apex coins|call of duty points|cod points|"
                      r"fifa points|ea fc points|gold bars?|nexon cash|(?:pubg|free fire|mobile legends|genshin impact|honkai|brawl stars|clash \w+) mobile|"
                      r"mobile legends|free fire)\b"),
    ("upgrade", r"\b(edition|deluxe|ultimate|premium|digital|gold|complete) upgrade\b|\bupgrade to\b"),
    ("gelistirici_araci", r"\b(red ?kit|creation ?kit|modding tools?|mod(ding)? ?kit|mod tools?|sdk|dev(elopment)? ?kit|tool ?kit|authoring tools?|workshop tools?|dedicated server|source filmmaker|level editor|map editor|scenario editor|campaign editor|content creation tools?)\b"),
    ("demo_test", r"\b(demo|playtest|(open|closed|public|technical) (beta|test)|beta (test|version)|test server)\b"),
]


def _norm(title: str) -> str:
    return unicodedata.normalize("NFKC", title).replace("_", " ").lower()


class GameFilter:
    def __init__(
        self,
        allowed_types: Iterable[str] = ("game",),
        extra_regex: Iterable[str] = (),
        include_ids: Iterable[str] = (),
        exclude_ids: Iterable[str] = (),
    ) -> None:
        self.allowed_types = {t.strip().lower() for t in allowed_types}
        self.include_ids = {str(i) for i in include_ids}
        self.exclude_ids = {str(i) for i in exclude_ids}
        self._patterns: List[Tuple[str, Pattern[str]]] = [
            (label, re.compile(p, re.IGNORECASE)) for label, p in BUILTIN_PATTERNS
        ]
        for i, pattern in enumerate(extra_regex):
            self._patterns.append((f"ekstra{i + 1}", re.compile(pattern, re.IGNORECASE)))

    @classmethod
    def from_file(cls, path: Path, allowed_types: Iterable[str] = ("game",)) -> "GameFilter":
        data = {}
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path} geçerli JSON değil: {exc}") from exc
        return cls(
            allowed_types=allowed_types,
            extra_regex=data.get("exclude_title_regex", []),
            include_ids=data.get("include_ids", []),
            exclude_ids=data.get("exclude_ids", []),
        )

    def check(self, game: Game) -> Optional[str]:
        """None -> oyun kabul. Aksi halde red nedeni (ör. 'type:dlc', 'baslik:soundtrack')."""
        if game.id in self.include_ids:
            return None
        if game.id in self.exclude_ids:
            return "elle_haric"
        gtype = (game.type or "none").lower()
        if gtype not in self.allowed_types:
            return f"type:{gtype}"
        title = _norm(game.title)
        for label, pattern in self._patterns:
            if pattern.search(title):
                return f"baslik:{label}"
        return None
