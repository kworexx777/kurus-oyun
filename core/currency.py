"""Kur çevirici: USD (ve diğer dövizler) -> TL.

Kaynak zinciri:
    1. Geçerli önbellek (fx_ttl_hours içinde)
    2. TCMB today.xml          (resmi kur, ForexSelling varsayılan)
    3. open.er-api.com         (yedek)
    4. Eski önbellek           (uyarıyla)
    5. config'teki usd_try_fallback (sadece USD)
Hiçbiri yoksa FXError fırlatır; motor kuru bilmeden fiyat yazmaz.
"""
from __future__ import annotations

import json
import logging
import os
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

log = logging.getLogger("oyunfiyat.fx")

TCMB_URL = "https://www.tcmb.gov.tr/kurlar/today.xml"
ERAPI_URL = "https://open.er-api.com/v6/latest/USD"

Rates = Dict[str, float]  # {"USD": 34.2, "EUR": 37.1, "TRY": 1.0}  (1 birim = kaç TL)


class FXError(Exception):
    pass


def _num(text: Optional[str]) -> Optional[float]:
    if text is None:
        return None
    text = text.strip().replace(",", ".")
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value > 0 else None


def parse_tcmb_xml(text: str, field: str = "ForexSelling") -> Rates:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise FXError(f"TCMB XML okunamadı: {exc}") from exc
    rates: Rates = {}
    for cur in root.findall("Currency"):
        code = (cur.get("Kod") or cur.get("CurrencyCode") or "").upper()
        if not code:
            continue
        unit = _num(cur.findtext("Unit")) or 1.0
        value = None
        for name in (field, "ForexSelling", "ForexBuying", "BanknoteSelling", "BanknoteBuying"):
            value = _num(cur.findtext(name))
            if value:
                break
        if value:
            rates[code] = value / unit
    if "USD" not in rates:
        raise FXError("TCMB yanıtında USD kuru yok")
    rates["TRY"] = 1.0
    return rates


def parse_erapi(text: str) -> Rates:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise FXError(f"er-api JSON okunamadı: {exc}") from exc
    per_usd = data.get("rates") or {}
    if data.get("result") != "success" or "TRY" not in per_usd:
        raise FXError("er-api yanıtı geçersiz")
    try_per_usd = float(per_usd["TRY"])
    rates: Rates = {}
    for code, value in per_usd.items():
        try:
            if float(value) > 0:
                rates[code.upper()] = try_per_usd / float(value)
        except (TypeError, ValueError):
            continue
    rates["TRY"] = 1.0
    return rates


def _http_text(url: str, timeout: float = 15.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "KurusOyun/2.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


class CurrencyConverter:
    def __init__(
        self,
        cache_path: Path,
        *,
        ttl_hours: float = 6.0,
        rate_field: str = "ForexSelling",
        fallback_usd_try: Optional[float] = None,
        sources: Optional[List[Tuple[str, Callable[[], Rates]]]] = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.cache_path = Path(cache_path)
        self.ttl = ttl_hours * 3600
        self.rate_field = rate_field
        self.fallback_usd_try = fallback_usd_try
        self._clock = clock
        self._sources = sources if sources is not None else [
            ("TCMB", lambda: parse_tcmb_xml(_http_text(TCMB_URL), self.rate_field)),
            ("er-api", lambda: parse_erapi(_http_text(ERAPI_URL))),
        ]
        self._rates: Optional[Rates] = None
        self.source = ""
        self.fetched_at = 0.0

    # ------------------------------------------------------------------
    def _read_cache(self) -> Optional[dict]:
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if isinstance(data.get("rates"), dict) and "USD" in data["rates"]:
                return data
        except (OSError, json.JSONDecodeError):
            pass
        return None

    def _write_cache(self) -> None:
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"fetched_at": self.fetched_at, "source": self.source,
                                       "rates": self._rates}, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.cache_path)
        except OSError as exc:
            log.warning("Kur önbelleği yazılamadı: %s", exc)

    def refresh(self, force: bool = False) -> None:
        cache = self._read_cache()
        now = self._clock()
        if cache and not force and now - float(cache.get("fetched_at", 0)) < self.ttl:
            self._rates = {k.upper(): float(v) for k, v in cache["rates"].items()}
            self.source = f"önbellek ({cache.get('source', '?')})"
            self.fetched_at = float(cache["fetched_at"])
            return

        errors = []
        for name, fetch in self._sources:
            try:
                rates = fetch()
                if "USD" not in rates:
                    raise FXError("USD kuru yok")
                self._rates, self.source, self.fetched_at = rates, name, now
                self._write_cache()
                log.info("Kur alındı (%s): 1 USD = %.4f TL", name, rates["USD"])
                return
            except Exception as exc:  # noqa: BLE001 - her kaynak izole
                errors.append(f"{name}: {exc}")
                log.warning("Kur kaynağı başarısız -> %s: %s", name, exc)

        if cache:
            self._rates = {k.upper(): float(v) for k, v in cache["rates"].items()}
            self.source = f"ESKİ önbellek ({cache.get('source', '?')})"
            self.fetched_at = float(cache.get("fetched_at", 0))
            log.warning("Canlı kur alınamadı, eski önbellek kullanılıyor.")
            return
        if self.fallback_usd_try:
            self._rates = {"USD": float(self.fallback_usd_try), "TRY": 1.0}
            self.source = "config usd_try_fallback"
            self.fetched_at = now
            log.warning("Canlı kur alınamadı, config'teki sabit kur kullanılıyor.")
            return
        raise FXError("Kur alınamadı: " + " | ".join(errors))

    # ------------------------------------------------------------------
    @property
    def usd_try(self) -> float:
        return self.rate("USD")

    def rate(self, currency: str) -> float:
        if self._rates is None:
            self.refresh()
        assert self._rates is not None
        code = currency.upper()
        if code in ("TRY", "TL"):
            return 1.0
        try:
            return self._rates[code]
        except KeyError:
            raise FXError(f"'{code}' için kur bulunamadı") from None

    def to_try(self, amount: float, currency: str) -> Tuple[float, float]:
        """(TL tutarı, kullanılan kur) döndürür."""
        rate = self.rate(currency)
        return round(amount * rate, 2), rate
