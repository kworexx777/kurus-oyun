"""providers/ klasöründeki çekicileri otomatik bulur. Bozuk dosya sadece kendini atlatır."""
from __future__ import annotations

import importlib
import inspect
import logging
import pkgutil
from typing import Dict, List

from .base import BaseProvider

log = logging.getLogger("oyunfiyat.providers")
LOAD_ERRORS: Dict[str, str] = {}


def load_provider_classes() -> List[type]:
    LOAD_ERRORS.clear()
    found: List[type] = []
    for info in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):  # type: ignore[name-defined]
        if info.name.startswith("_") or info.name == "base":
            continue
        name = f"{__name__}.{info.name}"
        try:
            module = importlib.import_module(name)
            found += [c for _, c in inspect.getmembers(module, inspect.isclass)
                      if issubclass(c, BaseProvider) and c is not BaseProvider and c.__module__ == name]
        except Exception as exc:  # noqa: BLE001
            LOAD_ERRORS[info.name] = f"{type(exc).__name__}: {exc}"
            log.error("Çekici yüklenemedi (providers/%s.py): %s", info.name, exc)
    return found
