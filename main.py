#!/usr/bin/env python3
"""Kuruş Oyun motoru - komut satırı.

    python main.py canli          # siteyi aç + arka planda düzenli tara
    python main.py scrape         # tam tarama (yarım kalırsa aynı komut kaldığı yerden sürer)
    python main.py scrape --quick # popüler oyunlar, birkaç dakika
    python main.py epin           # e-pin fiyatları -> data/epin.json
    python main.py yetiskin       # pornografik oyun listesini yenile ve sil
    python main.py detay          # Steam oyun ayrıntıları (tür, yapımcı, ekran görüntüsü)
    python main.py paket          # paylaşım zip'i (veritabanı/önbellek/log girmez)
    python main.py --help         # bütün komutlar
"""
from __future__ import annotations

import argparse
import copy
import json
import logging
import os
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, List, Optional, Set

from core.config import Settings
from core.currency import CurrencyConverter, FXError
from core.direct import DirectEngine, DirectReport
from core.filters import GameFilter
from core.logger import setup_logging
from core.storage import Storage
from core.titles import game_id_for
from providers import LOAD_ERRORS as PROVIDER_ERRORS, load_provider_classes

log = logging.getLogger("oyunfiyat")

TRUSTED_SHOPS = (61, 16, 35)        # Steam, Epic, GOG (ITAD mağaza numaraları)
LOCK_MAX_AGE = 6 * 3600             # bundan eski kilit bayat sayılır
LOCK_WRITE_GRACE = 60               # yeni açılmış, PID'i henüz yazılmamış kilit
NOT_RETRYABLE = ("", None, "durduruldu", "süre doldu")   # kullanıcı durdurması / süre / 429 tekrar denenmez

# --------------------------------------------------------------------------- kilit

def _is_pid_alive(pid: int) -> bool:
    """Süreç hâlâ çalışıyor mu? (Windows: ctypes, diğerleri: signal 0)"""
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            SYNCHRONIZE = 0x00100000
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid)
            if not h:
                return False
            try:
                exit_code = ctypes.c_ulong()
                if kernel32.GetExitCodeProcess(h, ctypes.byref(exit_code)):
                    return exit_code.value == 259  # STILL_ACTIVE
                return False
            finally:
                kernel32.CloseHandle(h)
        except Exception:  # noqa: BLE001
            return False
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:          # süreç var ama başka kullanıcıya ait
        return True
    except OSError:
        return False


class ProcessLock:
    """Aynı anda tek tarama çalışmasını sağlar (PID + zaman damgası içeren .lock dosyası).

    Bayat, boş veya bozuk kilit dosyası otomatik temizlenir.
    """

    def __init__(self, lock_path: Path):
        self.lock_path = Path(lock_path)
        self._held = False

    def _create(self) -> None:
        fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            os.write(fd, f"{os.getpid()} {int(time.time())}\n".encode("utf-8"))
        finally:
            os.close(fd)
        self._held = True

    def _owner(self) -> tuple:
        """(pid, yaş_saniye); okunamayan alanlar 0 döner."""
        pid, age = 0, 0.0
        try:
            age = time.time() - self.lock_path.stat().st_mtime
            pid = int(self.lock_path.read_text(encoding="utf-8", errors="ignore").split()[0])
        except (OSError, ValueError, IndexError):
            pass
        return pid, age

    def acquire(self) -> bool:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._create()
            return True
        except FileExistsError:
            pid, age = self._owner()
        just_created = not pid and age < LOCK_WRITE_GRACE
        running = pid != os.getpid() and age < LOCK_MAX_AGE and _is_pid_alive(pid)
        if just_created or running:
            log.warning("Başka bir tarama çalışıyor olabilir (PID %s). Kilidi elle silmek için: del \"%s\"",
                        pid or "?", self.lock_path)
            return False
        try:
            self.lock_path.unlink(missing_ok=True)
            self._create()
        except OSError as exc:       # araya başka bir süreç girdi veya dosya kilitli
            log.warning("Kilit dosyası alınamadı: %s", exc)
            return False
        return True

    def release(self) -> None:
        if not self._held:
            return
        self._held = False
        try:
            if self._owner()[0] == os.getpid():
                self.lock_path.unlink(missing_ok=True)
        except OSError:
            pass


def _lock_for(settings: Settings) -> ProcessLock:
    return ProcessLock(settings.path("db_path").parent / ".tarama.lock")


# --------------------------------------------------------------------------- ortak yardımcılar

@contextmanager
def open_storage(settings: Settings, **kwargs) -> Iterator[Storage]:
    """Veritabanını açar, hata olsa da kapatır."""
    storage = Storage(settings.path("db_path"), **kwargs)
    try:
        yield storage
    finally:
        storage.close()


def yetiskin_temizle(storage: Storage, settings: Settings) -> int:
    """Pornografik oyunları siler (data/yetiskin_engel.json), raporu yazar. Silinen oyun sayısını döndürür."""
    from core.adult import FILE_NAME, AdultList, purge, write_report
    folder = settings.path("db_path").parent
    try:
        ov = json.loads(settings.path("filter_overrides_path").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        ov = {}
    lst = AdultList(folder / FILE_NAME)
    if not lst.sure:
        print("Not: pornografik oyun listesi henüz yok; oluşturmak için: python main.py yetiskin")
    res = purge(storage.conn, lst, forced=ov.get("adult_ids", []), allowed=ov.get("not_adult_ids", []))
    write_report(folder, lst, res, storage.conn)
    if res["silinen"]:
        print(f"{len(res['silinen'])} pornografik oyun veritabanından silindi.")
    return len(res["silinen"])


def tl(value: Optional[float]) -> str:
    if value is None:
        return "-"
    s = f"{value:,.2f}"                     # 1,234.56 -> 1.234,56
    return s.replace(",", "X").replace(".", ",").replace("X", ".") + " TL"


def parse_slugs(text: Optional[str]) -> Optional[Set[str]]:
    """'steam, gog' -> {'steam', 'gog'}; boşsa None."""
    slugs = {x.strip().lower() for x in (text or "").split(",") if x.strip()}
    return slugs or None


def check_slugs(wanted: Set[str], known: Set[str]) -> bool:
    unknown = wanted - known
    if unknown:
        print(f"Bilinmeyen mağaza: {', '.join(sorted(unknown))}. Mevcut: {', '.join(sorted(known))}",
              file=sys.stderr)
    return not unknown


def build_converter(settings: Settings) -> CurrencyConverter:
    return CurrencyConverter(
        settings.path("fx_cache_path"), ttl_hours=settings.fx_ttl_hours,
        rate_field=settings.fx_rate_field, fallback_usd_try=settings.usd_try_fallback)


def current_usd_try(settings: Settings) -> Optional[float]:
    conv = build_converter(settings)
    try:
        conv.refresh()
        return conv.usd_try
    except FXError as exc:
        log.warning("Kur alınamadı: %s", exc)
        return None


def export_prices(storage: Storage, settings: Settings, usd_try: Optional[float]) -> int:
    return storage.export_json(settings.path("json_export_path"), country=settings.country, usd_try=usd_try,
                               hide_adult=settings.hide_adult, stale_hours=settings.stale_hours)


def load_filter(settings: Settings) -> GameFilter:
    return GameFilter.from_file(settings.path("filter_overrides_path"), settings.allowed_types)


# --------------------------------------------------------------------------- API'siz tarama

def _direct_status(p: dict) -> str:
    error = p.get("hata")
    if p.get("tamamlandi"):
        return "ok" if p.get("alinan") else "UYARI: hiç ürün alınamadı (-v ile çalıştırıp logs/oyunfiyat.log'a bakın)"
    if error == "durduruldu":
        return "yarım (durduruldu)"
    if error == "süre doldu":
        return "yarım (süre doldu, eski fiyatlar korundu)"
    if error not in ("", None):
        return f"HATA: {error}"
    if p.get("not"):
        return f"ok - {p['not']}"
    return "KISMİ (süre sınırı / site 429 verdi; eski fiyatlar korundu)"


def print_direct_report(r: DirectReport) -> None:
    print("\n=== API'SİZ ÇALIŞTIRMA ÖZETİ ===")
    print(f"Kur         : 1 USD = {r.usd_try:.4f} TL  ({r.fx_source})")
    if r.interrupted:
        print("DURDURULDU  : Ctrl+C ile kesildi; o ana kadarki veriler kaydedildi (eski fiyatlar silinmedi).")
    print(f"Oyun        : {r.games}   Kaydedilen fiyat: {r.offers_saved}   JSON'a yazılan oyun: {r.exported_games}")
    if r.trusted_games and r.trusted_games < 1000:
        print(f"UYARI       : Steam/Epic/GOG'da yalnızca {r.trusted_games} oyun var; DLC/ek içerik temizliği kısmi. "
              "Tam tarama (calistir.bat > 3) yapıp `python main.py clean` çalıştırın.")
    if getattr(r, "timed_out", False):
        print("SÜRE DOLDU  : toplam süre sınırına ulaşıldı; o ana kadar alınanlar kaydedildi, "
              "bitmeyen mağazaların eski fiyatları korundu.")
    if getattr(r, "duration_sec", 0):
        print(f"Süre        : {r.duration_sec / 60:.1f} dk")
    if r.adult_games:
        print(f"Pornografik : {r.adult_games} oyun silindi (liste: data/yetiskin_raporu.md)")
    if r.rejected:
        print("Elenenler   : " + ", ".join(f"{k}={v}" for k, v in r.rejected.most_common(6)))
    print("\nMağaza        alınan  kaydedilen  süre(dk)  durum")
    for slug, p in sorted(r.providers.items(), key=lambda kv: -(kv[1].get("sure_sn") or 0)):
        print(f"{slug:<13} {p.get('alinan', 0):>6}  {p.get('fiyat', 0):>10}  {(p.get('sure_sn') or 0) / 60:>8.1f}  {_direct_status(p)}")
    print(f"Taramadan sonra birleştirme + temizlik + site dosyaları: {r.finalize_sec / 60:.1f} dk")
    print("\nNot: epic, gog ve ubisoft doğrudan TL'dir. Steam Türkiye mağazası USD fiyat verir; steam, humble ve "
          "diğerleri\nUSD/EUR'dan TCMB kuruyla TL'ye çevrilir (mağazanın TL fiyatı olmayabilir).")


def _build_providers(classes, settings: Settings, only: Optional[Set[str]], *, all_stores: bool,
                     max_games: Optional[int], force: bool, quick: bool, steam_full: bool) -> list:
    """Seçilen çekicileri oluşturur ve ayarları üzerlerine yazar. Bozuk bir çekici diğerlerini durdurmaz."""
    data_dir = settings.path("db_path").parent
    providers = []
    for cls in classes:
        if not (cls.slug in only if only else (all_stores or cls.default_on)):
            continue
        try:
            pr = cls()
        except Exception as exc:  # noqa: BLE001
            log.error("%s çekicisi başlatılamadı, atlanıyor: %s", cls.slug, exc)
            continue
        if hasattr(pr, "state_path"):
            pr.state_path = data_dir / f"{pr.slug}_durum.json"
            pr.force = bool(force)
            if quick or settings.refresh_hours:
                pr.fresh_hours = max(0.5, settings.refresh_hours * 0.75)   # döngüde CheapShark da yenilensin
        pr.quick = bool(quick)
        if hasattr(pr, "blocked_ids"):
            from core.adult import FILE_NAME, AdultList
            pr.blocked_ids = frozenset(AdultList(data_dir / FILE_NAME).sure)
        budgets = settings.quick_time_budgets_min if quick else settings.time_budgets_min
        if pr.slug in budgets and hasattr(pr, "time_budget"):
            pr.time_budget = max(0.0, float(budgets[pr.slug])) * 60.0
        if steam_full and pr.slug == "steam":
            pr.time_budget = 0.0                  # --steam-hepsi: tüm liste, süre sınırı yok
        if hasattr(pr, "cursor_path"):
            pr.cursor_path = data_dir / f"{pr.slug}_imlec.json"
        if hasattr(pr, "hot_limit"):              # Steam dönüşümlü tarama: popülerler her turda + uzun kuyruktan bir dilim
            rotate = not steam_full and max_games is None
            hot, tail = ((settings.steam_quick_hot, settings.steam_quick_tail) if quick
                         else (settings.steam_hot_games, settings.steam_tail_chunk))
            pr.hot_limit = max(0, int(hot)) if rotate else 0
            pr.tail_chunk = max(0, int(tail)) if rotate else 0
            pr.resume_hours = 0.0 if quick else float(settings.resume_hours)
        if hasattr(pr, "turkish_cache_hours"):    # hızlı turlar mevcut Türkçe önbelleğini kullanır
            pr.turkish_cache_hours = 24 * 365.0 if quick else float(settings.steam_list_cache_hours)
        if hasattr(pr, "collect_turkish"):
            pr.collect_turkish = bool(settings.steam_turkish)
            pr.turkish_cache_path = data_dir / f"{pr.slug}_turkish.json"
        if hasattr(pr, "min_reviews"):
            pr.min_reviews = max(0, int(settings.steam_min_reviews))
        providers.append(pr)
    return providers


def _quick_settings(settings: Settings, classes) -> Settings:
    """Hızlı tarama ayarları: popüler oyunlar + sınıra takılan mağazada eski fiyat silme YOK."""
    quick = copy.copy(settings)
    default = settings.quick_limits.get("_default", 4000)
    quick.provider_limits = {c.slug: settings.quick_limits.get(c.slug, default) for c in classes}
    quick.prune_on_limit = []
    quick.details_per_run = settings.details_per_run_quick
    quick.details_time_budget_min = min(settings.details_time_budget_min or 1.0, 1.0)
    return quick


class ScanState:
    """Yarım kalan TAM taramanın durumu (data/tarama_durumu.json): hangi mağazalar eksiksiz bitti.

    Elektrik kesintisi / Ctrl+C sonrası `resume_hours` içinde yeniden başlatılan tam tarama biten mağazaları atlar.
    Steam ayrıca kendi imlecinden (steam_imlec.json) devam eder."""

    def __init__(self, path: Path, hours: float) -> None:
        self.path, self.hours = path, hours
        self.done: Set[str] = set()

    def load(self) -> Set[str]:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            if self.hours > 0 and time.time() - float(d["basladi"]) < self.hours * 3600:
                self.done = {str(s) for s in d["biten"]}
                self.started = float(d["basladi"])
                return set(self.done)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return set()

    started = 0.0

    def mark(self, slug: str) -> None:
        self.done.add(slug)
        self.started = self.started or time.time()
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"basladi": self.started, "biten": sorted(self.done)}), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            log.warning("Tarama durumu yazılamadı: %s", exc)

    def finish(self) -> None:
        self.path.unlink(missing_ok=True)


def _scrape_once(settings: Settings, classes, providers: list, *, max_games: Optional[int],
                 quick: bool, on_store_done=None) -> DirectReport:
    run_settings = _quick_settings(settings, classes) if quick else settings
    with open_storage(settings, keep_history=settings.keep_history) as storage:
        engine = DirectEngine(run_settings, build_converter(settings), storage, providers, load_filter(settings),
                              on_store_done=on_store_done)
        limit_min = settings.quick_time_limit_min if quick else settings.time_limit_min
        report = engine.run(max_games=max_games, time_limit_s=max(0.0, float(limit_min or 0.0)) * 60.0,
                            mode="hizli" if quick else "tam")
    return report


def _failed_stores(report: DirectReport) -> Set[str]:
    return {slug for slug, p in report.providers.items()
            if not p.get("tamamlandi") and p.get("hata") not in NOT_RETRYABLE}


def _merge_reports(base: DirectReport, extra: DirectReport) -> None:
    """Tekrar denemesinin sonucunu ana rapora ekler."""
    base.providers.update(extra.providers)
    base.offers_saved += extra.offers_saved
    base.exported_games = extra.exported_games
    base.interrupted = base.interrupted or extra.interrupted


def run_scrape(settings: Settings, *, stores: Optional[str] = None, max_games: Optional[int] = None,
               force: bool = False, quick: bool = False, steam_full: bool = False,
               all_stores: bool = False, retries: int = 1, bulut: bool = False):
    """Tek bir tarama çalıştırır; (rapor | None, çıkış kodu) döndürür.

    quick=True: popüler oyunlar, eski fiyat silme yok.
    retries: hata veren mağazalar (yalnız onlar) kaç kez yeniden denensin.
    bulut=True: yurt dışındaki sunucuda çalışıyor; Türkiye fiyatı olduğu doğrulanamayan mağaza atlanır (bkz. core/kalkan.py).
    """
    from core.webhttp import set_interval_scale, set_robots_exceptions
    set_interval_scale(settings.interval_scale)
    set_robots_exceptions(settings.robots_exceptions)

    classes = load_provider_classes()
    for name, err in PROVIDER_ERRORS.items():
        print(f"YÜKLENEMEYEN DOSYA providers/{name}.py -> {err}", file=sys.stderr)
    only = parse_slugs(stores)
    if only and not check_slugs(only, {c.slug for c in classes}):
        return None, 2

    lock = _lock_for(settings)
    if not lock.acquire():
        print("Başka bir tarama zaten çalışıyor (bkz. .tarama.lock). Çıkılıyor.", file=sys.stderr)
        return None, 3
    options = dict(all_stores=all_stores, max_games=max_games, force=force, quick=quick, steam_full=steam_full)
    kayit = None

    def build(stores_only):
        made = _build_providers(classes, settings, stores_only, **options)
        if kayit is None:
            return made
        made = [p for p in made if p.slug not in kalkan.BULUTTA_KAPALI]
        for p in made:
            kalkan.koru(p, kayit)
        return made

    try:
        if bulut:
            from core import kalkan
            with open_storage(settings) as storage:
                kayit = kalkan.kayitli_fiyatlar(storage.conn)
        providers = build(only)
        if not providers:
            print("Hiç çekici yüklenemedi.", file=sys.stderr)
            return None, 2
        t0 = time.monotonic()
        state = None                                   # yalnızca olağan tam tarama kaldığı yerden devam eder
        if not quick and not only and max_games is None and not force:
            state = ScanState(settings.path("db_path").parent / "tarama_durumu.json", settings.resume_hours)
            done = state.load()
            left = [p for p in providers if p.slug not in done]
            if done and left:
                print(f"Yarım kalan tarama sürdürülüyor; az önce biten mağazalar atlandı: {', '.join(sorted(done))}")
                providers = left
            elif done:
                state.finish()
                state.done, state.started = set(), 0.0
        report = _scrape_once(settings, classes, providers, max_games=max_games, quick=quick,
                              on_store_done=state.mark if state else None)
        if state and not report.interrupted:
            state.finish()
            _yetiskin_yenile(settings)

        for attempt in range(1, max(0, retries) + 1):
            failed = _failed_stores(report)
            if not failed or report.interrupted:
                break
            print(f"Hata veren mağazalar yeniden deneniyor ({attempt}/{retries}): {', '.join(sorted(failed))}")
            time.sleep(5 * attempt)
            try:
                again = build(failed)
                _merge_reports(report, _scrape_once(settings, classes, again, max_games=max_games, quick=quick))
            except Exception as exc:  # noqa: BLE001 - ilk turun sonucu kaybolmasın
                log.warning("Yeniden deneme başarısız: %s", exc)
                break

        if settings.region_check_min > 0 and not report.interrupted and max_games is None and not bulut:
            bolge_denetle(settings, settings.region_check_min)
        report.duration_sec = time.monotonic() - t0
        try:
            from core.status import write_status
            write_status(settings.path("json_export_path").parent / "status.json", report)
        except Exception as exc:  # noqa: BLE001
            log.warning("status.json yazılamadı: %s", exc)
    except FXError as exc:
        log.error("Kur alınamadı, durdu: %s", exc)
        return None, 1
    finally:
        lock.release()
    return report, 0


def cmd_scrape(args: argparse.Namespace, settings: Settings) -> int:
    if args.bekleme is not None:
        if args.bekleme <= 0:
            print("--bekleme 0'dan büyük olmalı.", file=sys.stderr)
            return 2
        settings.interval_scale = args.bekleme
    report, code = run_scrape(settings, stores=args.stores, max_games=args.max_games, force=args.force,
                              quick=args.quick, steam_full=args.steam_hepsi,
                              all_stores=args.hepsi_magaza, retries=args.tekrar, bulut=args.bulut)
    if report is None:
        return code
    print_direct_report(report)
    return 0


def cmd_magazalar(args: argparse.Namespace, settings: Settings) -> int:
    classes = load_provider_classes()
    for c in sorted(classes, key=lambda c: c.slug):
        print(f"  {c.slug:<16} {'açık' if c.default_on else 'kapalı (--hepsi-magaza veya --stores ile açılır)'}")
    for name, err in PROVIDER_ERRORS.items():
        print(f"YÜKLENEMEYEN DOSYA providers/{name}.py -> {err}", file=sys.stderr)
    return 0


# --------------------------------------------------------------------------- ayrıntı / katalog / site

def cmd_detay(args: argparse.Namespace, settings: Settings) -> int:
    """Steam oyun ayrıntılarını (ekran görüntüsü, tür, yapımcı, hikaye) çek ve prices.json'u yeniden üret."""
    from core.details import DetailsFetcher
    with open_storage(settings) as storage:
        fetcher = DetailsFetcher(storage, lang=settings.details_lang, skip_adult=settings.hide_adult)
        n = fetcher.run(args.limit or settings.details_per_run, settings.details_refresh_days)
        total = storage.conn.execute("SELECT COUNT(*) FROM game_details WHERE data IS NOT NULL").fetchone()[0]
        print(f"{n} oyunun ayrıntısı çekildi (veritabanında toplam {total} oyun ayrıntılı).")
        export_prices(storage, settings, current_usd_try(settings))
    return 0


def bolge_denetle(settings: Settings, minutes: float, shops=None) -> None:
    """Anahtar mağazalarının ürün sayfasından "Türkiye'de çalışır mı" bilgisini okur ve siteyi yeniden yazar."""
    from datetime import datetime, timedelta, timezone
    from core.bolge import check
    since = (datetime.now(timezone.utc) - timedelta(hours=settings.stale_hours or 96)).replace(microsecond=0).isoformat()
    with open_storage(settings) as storage:
        for name, s in check(storage.conn, minutes, since=since, shops=shops).items():
            print(f"  {name:<14} bekleyen {s['bekleyen']}: Türkiye'de geçerli {s['uygun']}, çalışmaz {s['calismaz']}, stokta yok {s['stokta_yok']}, "
                  f"belirsiz {s['belirsiz']}, fiyatı düzeltilen {s['fiyat_duzeltildi']}, okunamayan {s['hata']}")
        export_prices(storage, settings, current_usd_try(settings))


def cmd_bolge(args: argparse.Namespace, settings: Settings) -> int:
    print(f"Türkiye'de geçerlilik denetleniyor (en fazla {args.dakika:g} dk; kaldığı yerden sürer)...", flush=True)
    bolge_denetle(settings, args.dakika, parse_slugs(args.stores))
    return 0


def cmd_yetiskin(args: argparse.Namespace, settings: Settings) -> int:
    """Steam'in yetişkin sınıfına göre pornografik oyun listesini yeniler, veritabanından siler ve siteyi yeniden yazar."""
    from core.adult import FILE_NAME, refresh
    print("Steam etiket listeleri okunuyor (ilk sefer ~15 dk, sonra ~2 dk)...", flush=True)
    lst = refresh(settings.path("db_path").parent / FILE_NAME, full=args.tam)
    print(f"Pornografik: {len(lst.sure)}   Emin olunmayan (sitede kalır): {len(lst.unsure)}")
    with open_storage(settings) as storage:
        yetiskin_temizle(storage, settings)
        export_prices(storage, settings, current_usd_try(settings))
    print("Ayrıntılı liste: data/yetiskin_raporu.md")
    return 0


def _yetiskin_yenile(settings: Settings) -> None:
    """Tam taramadan sonra haftada bir: yeni çıkan pornografik oyunlar listeye eklenir. Hata taramayı bozmaz."""
    from core.adult import FILE_NAME, AdultList, refresh
    path = settings.path("db_path").parent / FILE_NAME
    lst = AdultList(path)
    if not lst.sure or time.time() - lst.updated < 7 * 86400:
        return
    try:
        refresh(path)
    except Exception as exc:  # noqa: BLE001
        log.warning("Yetişkin listesi yenilenemedi: %s", exc)


_EPIN_KILIDI = threading.Lock()


def _epin_guvenli(settings: Settings) -> None:
    """Otomatik turlarda e-pin fiyatlarını yeniler; hata sitenin ve oyun taramasının çalışmasını bozmaz."""
    if not _EPIN_KILIDI.acquire(blocking=False):
        return
    try:
        from epin.engine import run as epin_run
        r = epin_run(settings)
        log.info("E-pin güncellendi: %d teklif / %d ürün", r["saved"], r["products"])
    except Exception as exc:  # noqa: BLE001
        log.warning("E-pin güncellenemedi (oyun taraması etkilenmedi): %s", exc)
    finally:
        _EPIN_KILIDI.release()


def cmd_canli(args: argparse.Namespace, settings: Settings) -> int:
    """Siteyi açar ve arka planda her `refresh_hours` saatte bir otomatik tarama yapar."""
    from core.scheduler import AutoRefresher
    from core.tools import serve
    Storage.WAL = True            # tarama yazarken site okuyucuları kilitlenmesin
    hours = args.hours if args.hours else settings.refresh_hours
    def epin_baslat() -> None:
        threading.Thread(target=_epin_guvenli, args=(settings,), daemon=True, name="epin").start()

    def scan(quick: bool):
        epin_baslat()                      # oyun taramasıyla paralel; e-pin kilidi çakışmayı önler
        return run_scrape(settings, quick=quick)[0]

    refresher = AutoRefresher(
        run=scan,
        data_dir=settings.path("json_export_path").parent, every_hours=hours,
        full_every_hours=settings.full_every_hours, first_delay=args.ilk_bekleme)
    refresher.start()
    epin_baslat()                          # ilk oyun taraması beklenmeden e-pin fiyatları hazır olsun
    print(f"Otomatik tarama açık: her {hours:g} saatte bir hızlı tarama, "
          f"her {settings.full_every_hours:g} saatte bir tam tarama.")
    try:
        return serve(host=args.host, port=args.port, open_browser=not args.no_browser,
                     db_path=settings.path("db_path"))
    finally:
        refresher.stop()


def cmd_serve(args: argparse.Namespace, settings: Settings) -> int:
    from core.tools import serve
    return serve(args.host, args.port, not args.no_browser, settings.path("db_path"))


def cmd_build(args: argparse.Namespace, settings: Settings) -> int:
    """Statik yayın klasörü (dist/) hazırlar: web + data + robots.txt + sitemap.xml."""
    from core.build import build_site
    try:
        n = build_site(settings, out=Path(args.out), site_url=args.url or settings.site_url)
    except ValueError as exc:
        print(f"HATA: {exc}", file=sys.stderr)
        return 2
    print(f"Yayın klasörü hazır: {args.out}  ({n} dosya). Bunu statik hosting'e "
          "(Cloudflare Pages, Netlify, GitHub Pages) yükleyin.")
    return 0


def cmd_paket(args: argparse.Namespace, settings: Settings) -> int:
    """Paylaşım zip'i: kod + site; veritabanı, önbellek, log ve geçici dosyalar girmez, bilgisayardan da silinmez."""
    from core.build import make_package
    n, raw, size = make_package(Path(args.out), site_data=args.veri)
    print(f"{args.out}: {n} dosya, {raw / 1e6:.2f} MB -> zip {size / 1e6:.2f} MB")
    return 0


# --------------------------------------------------------------------------- bakım ve araçlar

def cmd_compact(args: argparse.Namespace, settings: Settings) -> int:
    """Veritabanını küçültür: yedek indeksler, türetilebilir sütunlar, eski geçmiş, VACUUM."""
    db_path = settings.path("db_path")
    if not db_path.exists():
        print(f"Veritabanı yok: {db_path}")
        return 1
    lock = _lock_for(settings)          # tarama ile aynı anda VACUUM çalışmasın
    if not lock.acquire():
        print("Bir tarama çalışıyor; bitince tekrar deneyin.", file=sys.stderr)
        return 3
    try:
        with open_storage(settings, keep_history=settings.keep_history) as db:
            r = db.compact()
    finally:
        lock.release()
    print(f"Veritabanı: {r['before_mb']:.1f} MB -> {r['after_mb']:.1f} MB  "
          f"({r['before_mb'] - r['after_mb']:.1f} MB küçüldü)")
    print(f"  türetilebilir sütun boşaltıldı: {int(r['columns'])}   eski geçmiş silindi: {int(r['history_pruned'])}")
    return 0


def cmd_probe(args: argparse.Namespace, settings: Settings) -> int:
    """Mağaza sayfalarını indirip ne okunduğunu gösterir; ham sayfalar logs/probe/ altına kaydedilir."""
    classes = load_provider_classes()
    names = [s.lower() for s in args.stores] or [c.slug for c in classes if c.default_on]
    if not check_slugs(set(names), {c.slug for c in classes}):
        return 2
    out = settings.path("log_dir") / "probe"
    failed = 0
    for c in classes:
        if c.slug in names:
            try:
                print(c().probe(out) + "\n")
            except Exception as exc:  # noqa: BLE001 - bir mağaza diğerlerini durdurmasın
                failed += 1
                log.error("%s denetlenemedi: %s", c.slug, exc)
    print(f"Ham sayfalar ve özetler: {out}\nSorun varsa bu klasörü zip'leyip bana gönderin.")
    return 1 if failed else 0


def cmd_rate(args: argparse.Namespace, settings: Settings) -> int:
    conv = build_converter(settings)
    try:
        conv.refresh(force=True)
    except FXError as exc:
        print(f"Kur alınamadı: {exc}", file=sys.stderr)
        return 1
    print(f"1 USD = {conv.usd_try:.4f} TL   (kaynak: {conv.source}, alan: {settings.fx_rate_field})")
    return 0


def cmd_search(args: argparse.Namespace, settings: Settings) -> int:
    with open_storage(settings) as storage:
        results = storage.search(args.term, args.limit)
    if not results:
        print("Sonuç yok.")
        return 0
    for g in results:
        print(f"\n{g['title']}" + ("   [gizli]" if g.get("adult") else ""))
        for o in g["offers"]:
            disc = f"  (-%{o['cut']})" if o["cut"] else ""
            print(f"   {o['shop_title']:<22} {tl(o['price_try']):>16}{disc}")
    return 0


def cmd_stats(args: argparse.Namespace, settings: Settings) -> int:
    with open_storage(settings) as storage:
        s = storage.stats()
    print(f"Oyun: {s['games']} (gizlenen: {s['adult_games']})   Fiyat: {s['offers']}   "
          f"Geçmiş kaydı: {s['history_rows']}")
    for slug, n in s["offers_per_store"].items():
        print(f"  {slug:<14} {n}")
    if s["last_run"]:
        print(f"Son çalıştırma: {s['last_run']['finished_at']}")
    return 0


def cmd_resolve(args: argparse.Namespace, settings: Settings) -> int:
    from core.tools import resolve_deal
    ok = bad = 0
    with open_storage(settings) as db:
        deals = db.unresolved_deals(args.limit)
        print(f"{len(deals)} fırsat çözülecek (Ctrl+C ile durdurabilirsiniz, çözülenler kaydedilir)...")
        try:
            for i, d in enumerate(deals, 1):
                try:
                    url = resolve_deal(d)
                except Exception as exc:  # noqa: BLE001 - tek hata tüm turu bitirmesin
                    log.debug("Fırsat çözülemedi: %s", exc)
                    url = None
                if url:
                    db.set_deal_url(d, url)
                    ok += 1
                else:
                    bad += 1
                if i % 25 == 0:
                    print(f"  {i}/{len(deals)}  çözülen {ok}, çözülemeyen {bad}", flush=True)
                if bad >= 20 and ok == 0:
                    print("İlk 20 denemede hiçbiri çözülemedi: CheapShark yönlendirme sayfası beklenen biçimde "
                          "değil. Bir bağlantıyı tarayıcıda açıp bana HTML kaynağını gönderin.")
                    return 1
                time.sleep(1.2)
        except KeyboardInterrupt:
            print("Durduruldu.")
        n = export_prices(db, settings, current_usd_try(settings))
        print(f"Çözülen {ok}, çözülemeyen {bad}. prices.json yenilendi ({n} oyun).")
    return 0


def cmd_clean(args: argparse.Namespace, settings: Settings) -> int:
    with open_storage(settings) as db:
        n = db.purge_games(load_filter(settings))
        merged = db.regroup(TRUSTED_SHOPS, fuzzy=settings.fuzzy_merge)
        if merged:
            print(f"{merged} kayıt aynı oyunun diğer adlarıyla (ör. GTA 5 = Grand Theft Auto V) birleştirildi.")
            for a, b in getattr(db, "last_merges", [])[:15]:
                print(f"  birleşti: {a}  ->  {b}")
        res = (db.purge_untrusted(TRUSTED_SHOPS) if settings.strict_games
               else {"gurultulu_fiyat": 0, "dlc_oneki": 0})
        print(f"{n} kayıt filtreyle, {res['gurultulu_fiyat']} Eneba/CheapShark fiyatı (Steam/Epic/GOG'da olmayan) "
              f"ve {res['dlc_oneki']} DLC/ek içerik silindi.")
        yetiskin_temizle(db, settings)
        usd = current_usd_try(settings)
        if db.conn.execute("SELECT COUNT(*) FROM games").fetchone()[0] == 0:
            print("DİKKAT: Bu klasörün veritabanı BOŞ (" + str(settings.path("db_path")) + ").\n"
                  "  Yeni sürümü yeni klasöre açtıysanız eski klasörün data\\ içindeki oyunfiyat.db dosyasını "
                  "(ve yetiskin_engel.json) buraya kopyalayın,\n"
                  "  ya da tarama (calistir.bat > 3) çalıştırın.")
        if settings.strict_games and getattr(db, "last_trusted", 0) < 1000:
            print(f"UYARI: Steam/Epic/GOG'da yalnızca {getattr(db, 'last_trusted', 0)} oyun var; katı temizlik için "
                  "en az 1000 gerekir. Önce tam tarama (calistir.bat > 3) çalıştırın.")
        for t in getattr(db, "last_dropped", [])[:15]:
            print("  silindi:", t)
        m = export_prices(db, settings, usd)
        print(f"Site verisi yenilendi: {m} oyun ({settings.path('json_export_path')}). "
              "Tarayıcıda sayfayı yenileyin (Ctrl+F5).")
    return 0


def _epin_http(settings: Settings):
    from core.webhttp import WebHttp
    return WebHttp(min_interval=2.0, ssl_fallback=True)


def _epin_dene(url: str, urun: str, bolge: str, settings: Settings) -> int:
    """Tek bir sayfayı indirir, hangi e-pin tekliflerinin okunduğunu gösterir (mağaza eklemeden önce deneme)."""
    from epin.catalog import load_products
    from epin.engine import paths
    from epin.parse import extract
    from providers._html import HTML_HEADERS
    products = load_products(paths()["products"])
    if urun and urun not in products:
        print(f"Bilinmeyen ürün '{urun}'. Seçenekler: {', '.join(products)}")
        return 2
    from epin.sources import short_error
    try:
        markup = _epin_http(settings).get_text(url, headers=HTML_HEADERS)
    except Exception as exc:  # noqa: BLE001
        print(f"{url}\n  sayfa indirilemedi: {short_error(exc)}")
        return 1
    offers = extract(markup, url, products, urun or None)
    print(f"{url}\n  sayfa boyutu: {len(markup):,} karakter, okunan teklif: {len(offers)}")
    for o in sorted(offers, key=lambda o: (o["product"], o["amount"])):
        print(f"  {o['product']:<15} {o['amount']:>7}  {o['price']:>10,.2f} {o['currency']}  (liste {o['regular']:,.2f})  [{o['mode']}]")
    if not offers:
        print("  Hiç teklif okunamadı. Olası nedenler: sayfa JavaScript ile çiziliyor (sayfa kaynağında fiyat yok), --urun verilmedi "
              "ya da başlıkta miktar+birim (ör. '1000 VP') yok. Bu mağaza için data/epin_manuel.json kullanabilirsiniz.")
        if not urun:
            print("  İpucu: --urun valorant|roblox|pubg_mobile|lol|... ekleyin (sayfa tek ürüne aitse başlıkta oyun adı aranmaz).")
    return 0 if offers else 1


def _epin_kesfet(hedef: str, settings: Settings) -> int:
    """Ana sayfalardan Valorant/PUBG/Robux... ürün sayfası adaylarını bulur ve epin_magazalar.json'a eklenecek JSON'u yazar."""
    import json as _json
    from epin.catalog import load_products
    from epin.discover import find_product_links
    from epin.engine import paths
    from providers._html import HTML_HEADERS
    products = load_products(paths()["products"])
    http = _epin_http(settings)
    targets = []
    if hedef == "all":
        cfg = _json.loads(paths()["stores"].read_text(encoding="utf-8"))["stores"]
        targets = [(c["slug"], c["ana_sayfa"]) for c in cfg if c.get("ana_sayfa") and not c.get("pages")]
        if not targets:
            print("Keşfedilecek mağaza yok (hepsinin pages listesi dolu). Belirli bir adres için: --kesfet https://site.com/")
    else:
        targets = [("yeni-magaza", hedef)]
    for slug, url in targets:
        print(f"\n== {slug}: {url}")
        try:
            links = find_product_links(http.get_text(url, headers=HTML_HEADERS), url, products)
        except Exception as exc:  # noqa: BLE001
            print(f"  okunamadı: {type(exc).__name__}: {exc}")
            continue
        if not links:
            print("  Ana sayfada ürün bağlantısı bulunamadı (site JavaScript ile çiziliyor olabilir).")
            continue
        pages = []
        for prod, urls in links.items():
            print(f"  {prod}: " + " | ".join(urls[:3]))
            pages.append({"product": prod, "url": urls[0]})
        print("  -> epin_magazalar.json'a şunu ekleyip doğrulayın (`--dene URL`), sonra enabled:true yapın:")
        print("     " + _json.dumps({"slug": slug, "pages": pages}, ensure_ascii=False))
    return 0


def cmd_epin(args: argparse.Namespace, settings: Settings) -> int:
    """E-pin / oyun içi bakiye fiyatlarını (Valorant VP, Robux, PUBG UC, LoL RP ...) toplayıp data/epin.json yazar."""
    from epin.engine import run as epin_run
    if args.dene:
        return _epin_dene(args.dene, args.urun, args.bolge, settings)
    if args.kesfet is not None:
        return _epin_kesfet(args.kesfet, settings)
    only = [x.strip() for x in args.stores.split(",") if x.strip()] if args.stores else None
    try:
        r = epin_run(settings, only=only, demo=args.demo, use_manual=not args.no_manual, rediscover=args.kur)
    except KeyboardInterrupt:
        print("\nİptal edildi (e-pin verisi güncellenmedi).")
        return 130
    if r["demo"]:
        print("DEMO: uydurma örnek fiyatlar yazıldı (yalnızca arayüzü denemek için; `build` bunu yayına almaz).")
    else:
        print(f"Elle girilen teklif: {r['manual']} (geçersiz atlanan: {r['manual_skipped']})")
        for slug, st in r["stores"].items():
            print(f"  {slug}: {st['offers']} teklif" + (f"  HATA: {st['error']}" if st["error"] else ""))
            if st.get("blocked"):
                print(f"     ✗ {st['blocked']}. Bu mağaza kapatıldı (data/epin_magazalar.json > engelli). "
                      "Fiyatlarını data/epin_manuel.json'a elle girebilir ya da mağazanın resmi API/ortaklık programına başvurabilirsiniz.")
            if st.get("discovered"):
                print(f"     + {st['discovered']} ürün sayfası otomatik bulundu ve data/epin_magazalar.json'a yazıldı")
            for u in st.get("empty_pages", []):
                print(f"     ! 0 teklif: {u}  (adres yanlış ya da JavaScript ile çiziliyor; `--dene {u}` ile bakın)")
        if not r["stores"]:
            print("  Etkin mağaza yok (data/epin_magazalar.json > enabled:true) - yalnızca elle girilenler kullanıldı.")
    if r.get("kept_old"):
        print("UYARI: hiç teklif okunamadı; mevcut data/epin.json eski fiyatlarıyla korundu (üzerine yazılmadı).")
    print(f"{r['saved']} teklif / {r['products']} ürün {'bulundu (dosya değişmedi)' if r.get('kept_old') else 'kaydedildi'} -> {r['out']}  (elenen: {r['rejected'] or 'yok'})")
    if r.get("uncertain"):
        print(f"Emin olunmayan {r['uncertain']} teklif karşılaştırmaya alınmadı: data/epin_emin_olunmayan.md")
    return 0


def cmd_doctor(args: argparse.Namespace, settings: Settings) -> int:
    from core.tools import doctor
    return doctor(settings, load_provider_classes())


def cmd_export(args: argparse.Namespace, settings: Settings) -> int:
    with open_storage(settings) as storage:
        storage.purge_games(load_filter(settings))
        storage.regroup(TRUSTED_SHOPS, fuzzy=settings.fuzzy_merge)
        if settings.strict_games:
            storage.purge_untrusted(TRUSTED_SHOPS)
        yetiskin_temizle(storage, settings)
        n = export_prices(storage, settings, current_usd_try(settings))
    print(f"{n} oyun {settings.path('json_export_path')} dosyasına yazıldı.")
    return 0


# --------------------------------------------------------------------------- komut satırı

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Kuruş Oyun motoru")
    p.add_argument("-v", "--verbose", action="store_true", help="ayrıntılı log")
    sub = p.add_subparsers(dest="cmd", required=True)

    def command(name: str, func, help_text: str) -> argparse.ArgumentParser:
        parser = sub.add_parser(name, help=help_text)
        parser.set_defaults(func=func)
        return parser

    sc = command("scrape", cmd_scrape, "API'siz: mağazalardan doğrudan fiyat çek")
    sc.add_argument("--max-games", type=int, default=None,
                    help="mağaza başına en fazla ürün (0 = sınırsız; verilirse Steam dönüşümlü taraması kapanır)")
    sc.add_argument("--stores", help="sadece bunlar, virgülle: steam,gog")
    sc.add_argument("--hepsi-magaza", action="store_true", help="varsayılan olarak kapalı mağazaları da tara")
    sc.add_argument("--tekrar", type=int, default=1, help="hata veren mağaza kaç kez yeniden denensin (varsayılan 1)")
    sc.add_argument("--bekleme", type=float, default=None,
                    help="bu tur için config.json > interval_scale yerine kullanılır (küçük = daha sık istek)")
    sc.add_argument("--quick", action="store_true", help="hızlı tarama: sadece popüler oyunlar, eski fiyat silinmez")
    sc.add_argument("--bulut", action="store_true", help="yurt dışındaki sunucuda tarama: Türkiye fiyatı doğrulanamayan mağaza atlanır")
    sc.add_argument("--steam-hepsi", action="store_true",
                    help="Steam'in tüm listesini süre sınırı olmadan tara (60+ dk sürebilir)")
    sc.add_argument("--force", action="store_true",
                    help="son 12 saatte tamamlanan CheapShark mağazalarını da yeniden tara")

    command("magazalar", cmd_magazalar, "API'siz tarayıcıdaki mağazaları listele")

    pr = command("probe", cmd_probe, "mağaza sayfalarını dene ve teşhis dosyası üret (logs/probe)")
    pr.add_argument("stores", nargs="*", help="mağaza adları (boşsa hepsi)")

    sv = command("serve", cmd_serve, "siteyi yerel olarak aç")
    sv.add_argument("--port", type=int, default=8000)
    sv.add_argument("--host", default="127.0.0.1", help="ağdan erişim için 0.0.0.0")
    sv.add_argument("--no-browser", action="store_true")

    cl = command("canli", cmd_canli, "siteyi aç + düzenli aralıklarla otomatik tara")
    cl.add_argument("--port", type=int, default=8000)
    cl.add_argument("--host", default="127.0.0.1", help="internete/ağa açmak için 0.0.0.0")
    cl.add_argument("--hours", type=float, default=None, help="tarama aralığı (saat), varsayılan refresh_hours")
    cl.add_argument("--ilk-bekleme", type=float, default=None, help="ilk taramadan önce bekleme (sn)")
    cl.add_argument("--no-browser", action="store_true")

    bd = command("build", cmd_build, "statik yayın klasörü hazırla (dist/)")
    bd.add_argument("--out", default="dist")
    bd.add_argument("--url", default="", help="sitenin adresi, örn. https://kurusoyun.com (sitemap için)")

    pk = command("paket", cmd_paket, "paylaşım zip'i hazırla (veritabanı, önbellek, log girmez)")
    pk.add_argument("--out", default="KurusOyun-paylasim.zip")
    pk.add_argument("--veri", action="store_true", help="hazır site verisini (fiyat JSON'ları) de ekle")

    rs = command("resolve", cmd_resolve, "CheapShark fırsatlarının mağaza adreslerini önceden çöz")
    rs.add_argument("--limit", type=int, default=500, help="en fazla kaç fırsat (varsayılan 500)")

    dt = command("detay", cmd_detay, "Steam oyun ayrıntılarını çek ve siteyi güncelle")
    dt.add_argument("--limit", type=int, default=0, help="en fazla kaç oyun (varsayılan details_per_run)")

    bl = command("bolge", cmd_bolge, "anahtar mağazalarında Türkiye'de çalışmayan ürünleri ayıkla")
    bl.add_argument("--dakika", type=float, default=30, help="en fazla kaç dakika (varsayılan 30)")
    bl.add_argument("--stores", default=None, help="gamebillet,wingamestore,gamersgate")

    yk = command("yetiskin", cmd_yetiskin, "pornografik oyun listesini yenile ve veritabanından sil")
    yk.add_argument("--tam", action="store_true", help="listenin tamamını yeniden topla (~15 dk)")

    command("clean", cmd_clean, "DLC/paket/soundtrack ve pornografik oyunları sil")

    command("doctor", cmd_doctor, "kurulum ve mağaza bağlantı denetimi")
    command("rate", cmd_rate, "güncel USD/TL kuru")

    s = command("search", cmd_search, "veritabanında oyun ara")
    s.add_argument("term")
    s.add_argument("--limit", type=int, default=10)

    command("stats", cmd_stats, "veritabanı özeti")
    command("compact", cmd_compact, "veritabanını küçült")
    command("export", cmd_export, "prices.json üret")

    ep = command("epin", cmd_epin, "e-pin / oyun içi bakiye fiyatları (Valorant VP, Robux, PUBG UC ...) -> data/epin.json")
    ep.add_argument("--stores", help="sadece bu mağazalar (epin_magazalar.json slug'ları), virgülle")
    ep.add_argument("--no-manual", action="store_true", help="data/epin_manuel.json okunmasın")
    ep.add_argument("--dene", metavar="URL", help="tek bir sayfayı indirip okunan e-pin tekliflerini göster (mağaza eklemeden önce dene)")
    ep.add_argument("--urun", help="--dene için: sayfanın ürünü (valorant, roblox, pubg_mobile, lol, free_fire, mobile_legends, ...)")
    ep.add_argument("--bolge", help="--dene için bilgi amaçlı bölge (TR/EU/NA/Global)")
    ep.add_argument("--kesfet", nargs="?", const="all", metavar="URL",
                    help="ana sayfadan ürün sayfalarını bul (URL yoksa epin_magazalar.json'daki sayfası boş mağazalar)")
    ep.add_argument("--kur", action="store_true", help="sayfaları otomatik bulunan mağazaları yeniden keşfet (adres değiştiyse)")
    ep.add_argument("--demo", action="store_true", help="arayüzü denemek için UYDURMA örnek veri yaz (yayına alınmaz)")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]


    args = build_parser().parse_args(argv)
    try:
        settings = Settings.load()
    except ValueError as exc:
        print(f"Ayar hatası: {exc}", file=sys.stderr)
        return 2
    setup_logging(settings.path("log_dir"), args.verbose)
    Storage.CHUNK_GAMES = max(200, int(settings.export_chunk_games))
    Storage.SLIM_EXPORT = bool(settings.slim_export)
    Storage.REGION_CHECK = True
    Storage.FEATURED = tuple(game_id_for(t) for t in settings.one_cikanlar)
    Storage.PRICE_CHUNKS = bool(settings.export_price_chunks)
    Storage.HISTORY_KEEP_DAYS = int(settings.history_keep_days)
    try:
        return args.func(args, settings)
    except KeyboardInterrupt:
        print("\nDurduruldu.", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001 - ayrıntı log dosyasına gitsin
        log.exception("Beklenmeyen hata: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
