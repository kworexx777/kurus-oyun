"""Mağazanın resmi ürün akışından (XML) okuyan çekicilerin ortak araçları.

Tek istekte tüm katalog gelir: sayfa sayfa HTML okumaktan çok daha hızlı ve sağlamdır.
"""
from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from typing import Iterator, Optional

from core.webhttp import WebError
from providers.base import BaseProvider, RawOffer

log = logging.getLogger("oyunfiyat.feed")
XML_HEADERS = {"Accept": "application/xml,text/xml;q=0.9,*/*;q=0.8"}


def text(node: ET.Element, path: str) -> str:
    return (node.findtext(path) or "").strip()


def number(value: str) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def countries(node: Optional[ET.Element]) -> set:
    """Düğümün (ve alt düğümlerinin) içindeki iki harfli ülke kodları."""
    if node is None:
        return set()
    return set(re.findall(r"\b[A-Z]{2}\b", " ".join(node.itertext())))


class FeedProvider(BaseProvider):
    """Alt sınıf `feed_url`, `item_tag` ve `parse()` verir."""
    feed_url: str = ""
    item_tag: str = ""
    country: str = "TR"

    def parse(self, node: ET.Element) -> Optional[RawOffer]:
        raise NotImplementedError

    def fetch(self, limit: int) -> Iterator[RawOffer]:
        raw = self.http.get_text(self.feed_url, headers=XML_HEADERS)
        try:
            root = ET.fromstring(raw.lstrip("﻿ \r\n").encode("utf-8"))
        except ET.ParseError as exc:
            raise WebError(f"{self.slug}: ürün akışı XML değil (engel sayfası olabilir): {exc}") from exc
        got = 0
        for node in root.iter(self.item_tag):
            offer = self.parse(node)
            if offer is None:
                continue
            yield offer
            got += 1
            if limit and got >= limit:
                return
        log.info("%s: akıştan %d fiyat okundu", self.name, got)
        if not got:
            raise WebError(f"{self.slug}: akışta okunabilir ürün yok (biçim değişmiş olabilir)")
