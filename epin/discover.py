"""Mağaza keşfi: bir ana sayfadaki bağlantılardan ürün (Valorant, PUBG, Robux ...) sayfalarını bulur."""
from __future__ import annotations

import re
from collections import OrderedDict
from typing import Dict, List
from urllib.parse import urljoin, urlparse

from .catalog import Product, fold
from .parse import _A, to_lines


def find_product_links(markup: str, base_url: str, products: Dict[str, Product]) -> Dict[str, List[str]]:
    host = urlparse(base_url).netloc.replace("www.", "")
    found: Dict[str, "OrderedDict[str, int]"] = {}
    for m in _A.finditer(markup):
        href = m.group(1).strip()
        if href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        url = urljoin(base_url, href).split("#")[0]
        if urlparse(url).netloc.replace("www.", "") != host:
            continue
        hay = fold(" ".join(to_lines(m.group(2))) + " " + urlparse(url).path.replace("-", " ").replace("_", " "))
        for p in products.values():
            if re.search(p.game_re, hay) or re.search(rf"\b(?:{p.unit_re})\b", hay) and re.search(p.game_re, hay):
                found.setdefault(p.slug, OrderedDict())
                found[p.slug][url] = found[p.slug].get(url, 0) + 1
    return {k: sorted(v, key=lambda u: (-v[u], len(u))) for k, v in found.items()}
