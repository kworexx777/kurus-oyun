"""Yardımcı komutlar: yerel site sunucusu (serve) ve kurulum/bağlantı denetimi (doctor)."""
from __future__ import annotations

import http.server
import json
import re
import socketserver
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple
import urllib.parse

from core.webhttp import USER_AGENT

ROOT = Path(__file__).resolve().parent.parent


_REDIRECT_HOSTS = ("cheapshark.com",)
_JS_TARGET = [re.compile(p, re.I) for p in (
    r'<meta[^>]+http-equiv=["\']refresh["\'][^>]+url=([^"\'>\s]+)',
    r'(?:window\.)?location(?:\.href)?\s*=\s*["\'](https?://[^"\']+)["\']',
    r'location\.(?:replace|assign)\(\s*["\'](https?://[^"\']+)["\']',
    r'(?:data-url|data-href|data-redirect)=["\'](https?://[^"\']+)["\']')]


class _NoFollow(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # noqa: D401
        return None


def _host(u: str) -> str:
    try:
        p = urllib.parse.urlparse(u)
    except ValueError:
        return ""
    return (p.hostname or "").lower() if p.scheme in ("http", "https") else ""


def _is_redirector(host: str) -> bool:
    return any(host == h or host.endswith("." + h) for h in _REDIRECT_HOSTS)


def _extract_target(body: str) -> Optional[str]:
    import html as _h
    for rx in _JS_TARGET:
        for m in rx.finditer(body):
            u = _h.unescape(m.group(1)).replace("\\/", "/")
            host = _host(u)
            if host and not _is_redirector(host):          # eskiden u.split("/")[2] ve "içerir" kontrolü: bozuk adreste IndexError / sahte eşleşme
                return u
    return None


def resolve_deal(deal_id: str, base: str = "https://www.cheapshark.com/redirect?dealID=", timeout: float = 15.0) -> Optional[str]:
    """CheapShark yönlendirmesini sunucu tarafında çözüp mağazanın gerçek adresini döndürür (bulamazsa None)."""
    opener = urllib.request.build_opener(_NoFollow)
    url = base + urllib.parse.quote(urllib.parse.unquote(deal_id), safe="")
    for _ in range(4):                                  # birkaç yönlendirme adımı izle
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with opener.open(req, timeout=timeout) as r:
                body = r.read(200_000).decode("utf-8", "replace")
                target = _extract_target(body)
                return target
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location")
            if e.code in (301, 302, 303, 307, 308) and loc:
                loc = urllib.parse.urljoin(url, loc)
                host = _host(loc)
                if not host:
                    return None                              # http(s) olmayan / bozuk Location (mailto:, javascript: ...) asla döndürülmez
                if not _is_redirector(host):
                    return loc
                url = loc
                continue
            return None
        except Exception:  # noqa: BLE001
            return None
    return None


class _Resolver:
    """Önbellekli + hız sınırlı çözücü (aynı anda tek istek, istekler arası ~1 sn)."""
    lock = threading.Lock()
    last = 0.0
    db_path: Optional[Path] = None
    fetch = staticmethod(resolve_deal)

    @classmethod
    def get(cls, deal_id: str) -> Optional[str]:
        if not cls.db_path:
            return None
        from core.storage import Storage
        db = Storage(cls.db_path)
        try:
            cached = db.get_deal_url(deal_id)
            if cached:
                return cached
            with cls.lock:
                wait = 1.0 - (time.monotonic() - cls.last)
                if wait > 0:
                    time.sleep(wait)
                url = cls.fetch(deal_id)
                cls.last = time.monotonic()
            if url:
                db.set_deal_url(deal_id, url)
            return url
        finally:
            db.close()


_DEAL_OK = re.compile(r"^[A-Za-z0-9%_=\-]{10,120}$")


_TYPES = {".json": "application/json", ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
          ".webmanifest": "application/manifest+json"}
_GZ: dict = {}
_GZ_LOCK = threading.Lock()


def _gz_cached(path: Path) -> bytes:
    """Dosyayı gzip'ler; değişmediği sürece (mtime) önbellekten verir. prices.json 10 kat küçülür."""
    import gzip
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    with _GZ_LOCK:
        hit = _GZ.get(str(path))
        if hit and hit[0] == key:
            return hit[1]
    data = gzip.compress(path.read_bytes(), compresslevel=6)
    with _GZ_LOCK:
        _GZ[str(path)] = (key, data)
    return data


class _Handler(http.server.SimpleHTTPRequestHandler):
    """Sadece web/ ve data/*.json sunar (veritabanı, log, config dışarı verilmez)."""
    ALLOWED = ("web", "data")

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def _local(self) -> bool:
        """İstek bu bilgisayardan mı? Site internete açıldıysa (tünel, vekil) Host başlığı farklı gelir."""
        return re.sub(r":\d+$", "", self.headers.get("Host") or "").lower() in ("", "localhost", "127.0.0.1", "[::1]")

    def _file(self, path: str) -> Optional[Path]:
        """İzin verilen dosyanın yolu. Karar çözülmüş (%2e%2e, ters eğik çizgi) gerçek yola göre verilir, adresin yazılışına göre değil."""
        try:
            f = (ROOT / urllib.parse.unquote(path).replace("\\", "/").lstrip("/")).resolve()
            if not f.is_file():
                return None
        except (OSError, ValueError):
            return None
        for name in self.ALLOWED:
            if (ROOT / name).resolve() in f.parents:
                return f if name != "data" or f.suffix == ".json" else None
        return None

    def do_HEAD(self):  # noqa: N802
        path = self.path.split("?")[0]
        if path not in ("/", "") and not self._file(path):
            self.send_error(404)
            return
        super().do_HEAD()

    def list_directory(self, path):
        self.send_error(404)

    def do_GET(self):  # noqa: N802
        path = self.path.split("?")[0]
        if path in ("/", ""):
            self.send_response(302)
            self.send_header("Location", "/web/index.html")
            self.end_headers()
            return
        if path == "/api/resolve" and self._local():
            q = urllib.parse.parse_qs(self.path.partition("?")[2])
            deal = (q.get("deal") or [""])[0]
            if not _DEAL_OK.match(deal):
                self.send_error(400)
                return
            url = _Resolver.get(deal)
            body = json.dumps({"url": url}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        f = self._file(path)
        if not f:
            self.send_error(404)
            return
        if f.suffix in _TYPES and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            body = _gz_cached(f)
            self.send_response(200)
            self.send_header("Content-Type", _TYPES[f.suffix] + "; charset=utf-8")
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        if hasattr(self, "headers") and not self._local():
            self.send_header("X-Robots-Tag", "noindex, nofollow")      # geçici paylaşım adresi arama motorlarına girmesin
        super().end_headers()

    def log_message(self, *args):  # sessiz
        pass


class _Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve(host: str = "127.0.0.1", port: int = 8000, open_browser: bool = True, db_path: Optional[Path] = None) -> int:
    _Resolver.db_path = db_path
    if not any((ROOT / "data" / n).exists() for n in ("meta.json", "prices.json")):
        print("UYARI: data/ altında fiyat verisi henüz yok. Önce `python main.py scrape --max-games 300` çalıştırın.")
    for p in range(port, port + 20):
        try:
            srv = _Server((host, p), _Handler)
            break
        except OSError:
            continue
    else:
        print(f"Port {port}-{port + 19} dolu.")
        return 1
    url = f"http://{'localhost' if host in ('127.0.0.1', '0.0.0.0') else host}:{p}/"
    print(f"Site hazır: {url}   (durdurmak için Ctrl+C)")
    if host == "0.0.0.0":
        print("Ağdaki diğer cihazlar bilgisayarınızın IP adresiyle erişebilir.")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nDurduruldu.")
    finally:
        srv.server_close()
    return 0


def _ping(url: str) -> Tuple[str, float]:
    t0 = time.monotonic()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            r.read(2048)
            return f"OK (HTTP {r.status})", time.monotonic() - t0
    except urllib.error.HTTPError as e:
        label = {403: "ENGELLİ (bot koruması, 403)", 429: "HIZ SINIRI (429)"}.get(e.code, f"HTTP {e.code}")
        return label, time.monotonic() - t0
    except Exception as e:  # noqa: BLE001
        if "CERTIFICATE" in str(e).upper() or "SSL" in str(e).upper():
            return "SSL sertifika sorunu (motor yedek yolla dener)", time.monotonic() - t0
        return f"ULAŞILAMADI ({type(e).__name__})", time.monotonic() - t0


def _functional(cls) -> Tuple[str, float]:
    """Web sayfası bot korumalı ama API'si açık mağazalar için gerçek test: bir ürün çekmeyi dene."""
    t0 = time.monotonic()
    box: list = []

    def run() -> None:
        try:
            off = next(iter(cls().fetch(1)), None)
            box.append(f"OK (API; örnek: {off.title[:24]} {off.price:g} {off.currency})" if off else "BOŞ yanıt")
        except Exception as exc:  # noqa: BLE001
            box.append(f"HATA ({type(exc).__name__}: {str(exc)[:50]})")
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(90)
    return (box[0] if box else "ZAMAN AŞIMI (90 sn)"), time.monotonic() - t0


def data_report(folder: Path, now: Optional[float] = None) -> List[str]:
    """Fiyat ve e-pin dosyalarının varlığı ve yaşı (6 saatten eskiyse site de uyarır)."""
    now = time.time() if now is None else now
    out = []
    for name, label, key, cmd in (("vitrin.json", "Oyun fiyatları", "generated_at", "scrape"), ("epin.json", "E-Pin fiyatları", "updated", "epin")):
        try:
            doc = json.loads((folder / name).read_text(encoding="utf-8"))
            hours = (now - datetime.fromisoformat(str(doc[key]).replace("Z", "+00:00")).timestamp()) / 3600
        except (OSError, ValueError, KeyError):
            out.append(f"{label}: YOK veya okunamadı (`python main.py {cmd}`)")
            continue
        if doc.get("demo"):
            out.append(f"{label}: ÖRNEK (uydurma) veri; yayına girmez (`python main.py {cmd}`)")
        else:
            out.append(f"{label}: {hours:.0f} saat önce" + (" — ESKİ, yenileyin" if hours >= 6 else " OK"))
    return out


def doctor(settings, provider_classes: List[type]) -> int:
    ok = True
    print(f"Python {sys.version.split()[0]}", "OK" if sys.version_info >= (3, 9) else "ESKİ (3.9+ gerekir)")
    ok &= sys.version_info >= (3, 9)
    dirs = []
    for key in ("db_path", "json_export_path", "log_dir"):
        d = settings.path(key)
        d = d if key == "log_dir" else d.parent
        if d in dirs:
            continue
        dirs.append(d)
        try:
            d.mkdir(parents=True, exist_ok=True)
            probe = d / ".yazma_testi"
            probe.write_text("x")
            probe.unlink()
            print(f"Yazma izni {d}: OK")
        except OSError as exc:
            ok = False
            print(f"Yazma izni {d}: HATA {exc}")
    print("\nMağaza bağlantıları (gerçek ürün çekme testi, en çok ~2 dk):", flush=True)
    with ThreadPoolExecutor(8) as ex:
        results = list(ex.map(_functional, provider_classes))
    for cls, (msg, dt) in zip(provider_classes, results):
        flag = "" if cls.default_on else "  [varsayılan kapalı]"
        print(f"  {cls.slug:<15} {msg:<44} {dt:4.1f}s{flag}", flush=True)
        if msg.startswith(("ULAŞILAMADI", "HATA", "ZAMAN", "BOŞ")) and cls.default_on:
            ok = False
    try:
        from core.currency import CurrencyConverter
        print("Kur kontrol ediliyor...", flush=True)
        fx = CurrencyConverter(settings.path("fx_cache_path"))
        fx.refresh()
        print(f"\nKur: 1 USD = {fx.rate('USD'):.2f} TL (kaynak: {fx.source})")
    except Exception as exc:  # noqa: BLE001
        ok = False
        print(f"\nKur alınamadı: {exc}")
    print("\nVeri durumu:")
    for line in data_report(settings.path("json_export_path").parent):
        print("  " + line)
    print("  Ek Python kütüphanesi gerekmez (yalnızca standart kütüphane).")
    print("\nSONUÇ:", "hazır, `python main.py scrape` çalıştırabilirsiniz." if ok else "yukarıdaki HATA satırlarını düzeltin (internet/izin).")
    return 0 if ok else 1
