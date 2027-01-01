"""Genel web istemcisi (API anahtarsız doğrudan mağaza çekme için).

Mağaza başına ayrı örnek kullanılır; istekler arası bekleme, 429/5xx'te yeniden deneme vardır.
Sadece standart kütüphane.
"""
from __future__ import annotations

import gzip
import zlib
import http.client
import json
import logging
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, FrozenSet, Optional

from core import robots

log = logging.getLogger("oyunfiyat.web")

# Dürüst kimlik: tarayıcı taklidi yok. Bunu reddeden mağaza olursa aşılmaz; kapatılır ya da resmi API/ortaklık yolu kullanılır.
USER_AGENT = "KurusOyun/2.0 (oyun fiyat karsilastirma botu)"


class WebError(Exception):
    def __init__(self, message: str, status: Optional[int] = None) -> None:
        super().__init__(message)
        self.status = status


class RobotsDisallowed(WebError):
    """Mağazanın robots.txt dosyası bu adresi yasaklıyor (ya da okunamadı): istek hiç gönderilmedi, yeniden denenmez."""


class BudgetExceeded(WebError):
    """Bu mağazaya ayrılan tarama süresi doldu (bkz. config.json > time_budgets_min). Hata sayılmaz: tarama burada bırakılır."""


# robots.txt'i uygulanmayacak sunucular (config.json > robots_exceptions). Varsayılan BOŞ: yalnızca mağazadan yazılı izniniz varsa ekleyin.
ROBOTS_EXCEPTIONS: FrozenSet[str] = frozenset()


def set_robots_exceptions(hosts) -> None:
    global ROBOTS_EXCEPTIONS
    ROBOTS_EXCEPTIONS = frozenset(str(h).strip().lower() for h in hosts if str(h).strip())


# Bekleme sürelerinin çarpanı (config.json > interval_scale). 1.0 = çekicilerin kendi değeri, 0.6 = %40 daha hızlı.
INTERVAL_SCALE = 1.0


def set_interval_scale(value: float) -> None:
    global INTERVAL_SCALE
    INTERVAL_SCALE = max(0.2, min(float(value), 3.0))


class WebHttp:
    def __init__(self, *, min_interval: float = 1.0, timeout: float = 30.0, max_retries: int = 3, rate_limit_wait: float = 0.0, ssl_fallback: bool = False, scalable: bool = True,
                 headers: Optional[Dict[str, str]] = None,
                 sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.min_interval, self.timeout, self.max_retries = min_interval, timeout, max_retries
        self.rate_limit_wait = rate_limit_wait      # >0: 429'da bu kadar x deneme sırası bekle (Retry-After yoksa)
        self.headers = {"User-Agent": USER_AGENT, "Accept": "application/json, text/plain, */*",
                        "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8", "Accept-Encoding": "gzip"}
        self.headers.update(headers or {})
        self._sleep, self._clock = sleep, clock
        self._last = float("-inf")
        self._slot_lock = threading.Lock()   # aynı mağazada eşzamanlı istekler de aynı hız sınırını paylaşır
        self.scalable = scalable            # False: hız çarpanı uygulanmaz (429 veren mağazalar)
        self.penalty = 1.0                  # kendi kendine ayarlanan yavaşlatma: 429'da artar, sorunsuz isteklerle azalır (yalnız scalable)
        self._ok_streak = 0
        self.ssl_fallback = ssl_fallback     # sertifika zinciri doğrulanamazsa (eksik ara sertifika) doğrulamasız dene
        self._insecure = False
        self.crawl_delay = 0.0               # robots.txt > Crawl-delay (hız çarpanı uygulanmaz)
        self.deadline = 0.0                  # >0: bu saat (clock) geçince istek/bekleme yapılmaz, BudgetExceeded fırlatılır

    def set_budget(self, seconds: float) -> None:
        """Bu andan itibaren `seconds` sn içinde bitmeyen istek/bekleme BudgetExceeded ile kesilir (0 = sınırsız)."""
        self.deadline = self._clock() + seconds if seconds and seconds > 0 else 0.0

    def over_budget(self, extra: float = 0.0) -> bool:
        return bool(self.deadline) and self._clock() + extra >= self.deadline

    def _wait(self, delay: float) -> None:
        """Yeniden deneme beklemesi; süre sınırını aşacaksa hiç beklemeden BudgetExceeded."""
        if self.over_budget(delay):
            raise BudgetExceeded("süre sınırı doldu (429/hata beklemesi sığmıyor)")
        self._sleep(delay)

    def _on_throttled(self) -> None:
        """429 alındı: bu mağazaya giden istekleri yavaşlat (en fazla 3 kat)."""
        self._ok_streak = 0
        if self.scalable:
            self.penalty = min(self.penalty * 1.5, 3.0)

    def _on_ok(self) -> None:
        """Sorunsuz istek: 25 başarılı istekte yavaşlatma biraz gevşer, 1.0'a kadar iner."""
        self._ok_streak += 1
        if self.penalty > 1.0 and self._ok_streak >= 25:
            self.penalty = max(1.0, self.penalty / 1.25)
            self._ok_streak = 0

    def _throttle(self) -> None:
        with self._slot_lock:
            gap = self.min_interval * (INTERVAL_SCALE * self.penalty if self.scalable else 1.0)
            wait = self._last + max(gap, self.crawl_delay) - self._clock()
            if wait > 0:
                self._sleep(wait)
            self._last = self._clock()

    def _check_robots(self, url: str) -> None:
        """Yasak adrese istek göndermez. Yerel sunucular (testler) ve yazılı izinli sunucular denetlenmez."""
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
        if not host or host in ROBOTS_EXCEPTIONS or host in ("127.0.0.1", "localhost", "::1"):
            return
        rules = robots.check(url, self.headers["User-Agent"])
        if not rules.reachable:
            raise RobotsDisallowed(f"{host}: robots.txt okunamadı (sunucuya ulaşılamıyor); izin doğrulanamadığı için istek gönderilmedi")
        if not rules.allowed(robots.target_of(url)):
            raise RobotsDisallowed(f"{host}: robots.txt bu adresi yasaklıyor: {robots.target_of(url)[:80]}")
        self.crawl_delay = min(rules.delay, 30.0)

    def _request(self, method: str, url: str, params: Optional[Dict[str, Any]] = None,
                 body: Any = None, headers: Optional[Dict[str, str]] = None) -> bytes:
        params = {k: v for k, v in (params or {}).items() if v is not None}
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        self._check_robots(url)
        hdrs = dict(self.headers)
        hdrs.update(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        last: Optional[WebError] = None
        for attempt in range(self.max_retries + 1):
            if self.over_budget():
                raise BudgetExceeded("süre sınırı doldu")
            self._throttle()
            try:
                req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
            except ValueError as exc:
                raise WebError(f"{method} geçersiz adres: {exc}") from exc
            try:
                ctx = ssl._create_unverified_context() if self._insecure else None  # noqa: SLF001
                with urllib.request.urlopen(req, timeout=self.timeout, context=ctx) as resp:
                    raw = resp.read()
                    if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
                        raw = gzip.decompress(raw)
                    self._on_ok()
                    return raw
            except (ValueError, http.client.InvalidURL) as exc:   # ör. adreste boşluk/kontrol karakteri
                raise WebError(f"{method} geçersiz adres: {exc}") from exc
            except urllib.error.HTTPError as exc:
                status = exc.code
                if status == 429 or status >= 500:
                    if status == 429:
                        self._on_throttled()
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    try:
                        if retry_after:
                            delay = min(float(retry_after), 180.0)
                        elif status == 429 and self.rate_limit_wait > 0:
                            delay = min(self.rate_limit_wait * (attempt + 1), 180.0)
                        else:
                            delay = float(min(2 ** attempt * 2, 60))
                    except ValueError:
                        delay = 5.0
                    last = WebError(f"{method} {urllib.parse.urlparse(url).netloc}: HTTP {status}", status)
                    exc.close()  # Avoid ResourceWarning
                    if attempt < self.max_retries:
                        log.warning("%s -> HTTP %s, %.0fs sonra tekrar (%d/%d)", url[:90], status, delay,
                                    attempt + 1, self.max_retries + 1)
                        self._wait(delay)
                        continue
                    raise last from exc
                hint = " (site botu engellemiş olabilir)" if status in (403, 401) else ""
                try:
                    raw_err = exc.read()  # Read full body to avoid ResourceWarning
                    if (exc.headers.get("Content-Encoding") or "").lower() == "gzip":      # gzip'li hata sayfası (yarım olabilir)
                        raw_err = zlib.decompressobj(31).decompress(raw_err)
                    body_txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw_err[:4000].decode("utf-8", "replace"))).strip()[:140]
                except Exception:  # noqa: BLE001
                    body_txt = ""
                exc.close()  # Avoid ResourceWarning
                raise WebError(f"{method} {url[:90]}: HTTP {status}{hint}" + (f" | yanıt: {body_txt}" if body_txt else ""),
                               status) from exc
            except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
                if self.ssl_fallback and not self._insecure and "CERTIFICATE_VERIFY_FAILED" in str(exc):
                    self._insecure = True
                    log.warning("SSL sertifika zinciri doğrulanamadı (%s); herkese açık fiyat sayfası için "
                                "doğrulamasız bağlantıyla tekrar deneniyor.", urllib.parse.urlparse(url).netloc)
                    continue
                last = WebError(f"{method} {url[:90]}: bağlantı hatası: {exc}")
                if attempt < self.max_retries:
                    self._wait(float(min(2 ** attempt * 2, 30)))
                    continue
                raise last from exc
        raise last or WebError("bilinmeyen hata")

    def get_text(self, url: str, params: Optional[Dict[str, Any]] = None,
                 headers: Optional[Dict[str, str]] = None) -> str:
        return self._request("GET", url, params, None, headers).decode("utf-8", "replace")

    def get_json(self, url: str, params: Optional[Dict[str, Any]] = None,
                 headers: Optional[Dict[str, str]] = None) -> Any:
        raw = self._request("GET", url, params, None, headers)
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise WebError(f"GET {url[:90]}: yanıt JSON değil (site HTML/engel sayfası döndürmüş olabilir)") from exc

    def post_json(self, url: str, body: Any, params: Optional[Dict[str, Any]] = None,
                  headers: Optional[Dict[str, str]] = None) -> Any:
        raw = self._request("POST", url, params, body, headers)
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise WebError(f"POST {url[:90]}: yanıt JSON değil") from exc
