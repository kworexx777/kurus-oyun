"""Loglama: hem konsola hem logs/oyunfiyat.log dosyasına (dönen dosya)."""
from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def setup_logging(log_dir: Path, verbose: bool = False) -> None:
    root = logging.getLogger("oyunfiyat")
    if getattr(root, "_configured", False):
        root.setLevel(logging.DEBUG if verbose else logging.INFO)
        return
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    root.propagate = False

    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(logging.Formatter("%(levelname)-7s %(message)s"))
    root.addHandler(console)

    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(log_dir / "oyunfiyat.log", maxBytes=1_000_000,
                                 backupCount=3, encoding="utf-8")
        fh.setFormatter(logging.Formatter(_FORMAT))
        fh.setLevel(logging.DEBUG)
        root.addHandler(fh)
    except OSError as exc:  # log dosyası açılamıyorsa program durmasın
        root.warning("Log dosyası açılamadı (%s), sadece konsola yazılacak.", exc)

    root._configured = True  # type: ignore[attr-defined]
