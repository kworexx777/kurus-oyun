"""Oyun açıklamaları sitede hep Türkçe görünür.

Steam'de Türkçesi olan metin aynen kalır. Yoksa önce elle hazırlanmış çeviriye bakılır (data/aciklama_tr.json: Steam numarası -> metin);
o da yoksa yabancı dildeki metin yerine eldeki kesin bilgilerden (tür, yapımcı, çıkış tarihi) kısa bir Türkçe tanıtım kurulur.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict

PATH = Path(__file__).resolve().parent.parent / "data" / "aciklama_tr.json"
_EN = re.compile(r"\b(the|and|of|you|your|with|is|in|to|a|an|from|for|are|as|on|who|that|their|this|by|its|it|where|has|have|will|can|into|through|at|"
                 r"der|die|das|und|les|des|une|est|el|los|que|una|para|com|dans|sa|să|într|uniu|du|sur)\b", re.I)
_TR_LETTERS = re.compile(r"[ğışĞİŞ]")                       # re.I ile yazılmaz: "İ" küçük "i" harfini de yakalar, İngilizce metin Türkçe sanılır
_TR_WORDS = re.compile(r"\b(ve|bir|bu|ile|için|oyun|oyunu|sen|kendi|olan|da|de|çok|daha|gibi)\b", re.I)
_NAMES = {"Bağımsız Yapımcı": "bağımsız yapım", "RYO": "rol yapma", "Basit Eğlence": "basit eğlence", "Devasa Çok Oyunculu": "devasa çok oyunculu"}
_SKIP = {"Erken Erişim", "Oynaması Ücretsiz", "Şiddet", "Kan", "Cinsel İçerik", "Çıplaklık"}


def is_turkish(text: str) -> bool:
    letters = re.findall(r"[^\W\d_]", text)
    if letters and sum(ord(c) > 0x24F for c in letters) > len(letters) * 0.3:      # Çince, Japonca, Kiril...
        return False
    tr, other = len(_TR_LETTERS.findall(text)) + len(_TR_WORDS.findall(text)), len(_EN.findall(text))
    return tr > other or (not other and bool(re.search("[çöüÇÖÜ]", text)))


def load() -> Dict[str, str]:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def from_facts(det: Dict[str, Any]) -> str:
    genres = [_NAMES.get(g, g.replace("I", "ı").replace("İ", "i").lower()) for g in det.get("genres") or [] if g not in _SKIP][:3]
    if not genres:
        return ""
    kinds = genres[0] if len(genres) == 1 else ", ".join(genres[:-1]) + " ve " + genres[-1]
    parts = [("Tür" if len(genres) == 1 else "Türler") + f": {kinds}."]
    if det.get("developers"):
        parts.append("Yapımcı: " + ", ".join(det["developers"][:2]).rstrip(".") + ".")
    if re.search(r"\d{4}", str(det.get("released") or "")):
        parts.append(f"Çıkış: {det['released']}.")
    return " ".join(parts)


def turkce(app_id: Any, det: Dict[str, Any], ceviri: Dict[str, str]) -> Dict[str, Any]:
    """Ayrıntının Türkçe açıklamalı kopyası. Açıklaması zaten Türkçe olana dokunmaz."""
    text = det.get("short") or ""
    if not text or is_turkish(text):
        return det
    new = ceviri.get(str(app_id)) or from_facts(det)
    out = {k: v for k, v in det.items() if k != "short"}
    return {"short": new, **out} if new else out
