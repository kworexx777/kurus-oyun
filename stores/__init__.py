"""Mağaza modüllerini otomatik bulur ve yükler.

Dosya adı '_' ile başlıyorsa (ör. _sablon.py) ve 'base.py' ise atlanır.
Bozuk bir mağaza dosyası import edilemezse sadece o atlanır; hata LOAD_ERRORS'a yazılır.
"""
from __future__ import annotations

import importlib
import inspect
import logging
import pkgutil
from typing import Dict, List

from .base import BaseStore

log = logging.getLogger("oyunfiyat.stores")

LOAD_ERRORS: Dict[str, str] = {}


def load_stores() -> List[BaseStore]:
    LOAD_ERRORS.clear()
    found: List[BaseStore] = []
    for info in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):  # type: ignore[name-defined]
        if info.name.startswith("_") or info.name == "base":
            continue
        module_name = f"{__name__}.{info.name}"
        try:
            module = importlib.import_module(module_name)
            classes = [
                c for _, c in inspect.getmembers(module, inspect.isclass)
                if issubclass(c, BaseStore) and c is not BaseStore and c.__module__ == module_name
            ]
            if not classes:
                raise RuntimeError("dosyada BaseStore'dan türeyen sınıf yok")
            for cls in classes:
                store = cls()
                if not store.slug or not store.name:
                    raise RuntimeError(f"{cls.__name__}: slug ve name zorunlu")
                if not store.match_titles and not store.match_prefixes:
                    raise RuntimeError(f"{cls.__name__}: match_titles veya match_prefixes zorunlu")
                found.append(store)
        except Exception as exc:  # noqa: BLE001 - bozuk dosya diğerlerini durdurmasın
            LOAD_ERRORS[info.name] = f"{type(exc).__name__}: {exc}"
            log.error("Mağaza modülü yüklenemedi (stores/%s.py): %s", info.name, exc)

    slugs = [s.slug for s in found]
    dupes = {s for s in slugs if slugs.count(s) > 1}
    if dupes:
        raise RuntimeError(f"Aynı slug birden fazla mağazada kullanılmış: {', '.join(sorted(dupes))}")
    return found
