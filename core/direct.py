"""API'siz doğrudan çekme motoru: mağazalardan fiyat al -> TL'ye çevir -> oyunları eşle -> kaydet.

Mağaza çekicileri (providers/) paralel çalışır; biri çökerse diğerleri devam eder ve çöken mağazanın
eski fiyatları silinmez. Aynı oyun mağazalar arasında başlık normalleştirme (ve Steam AppID) ile eşlenir.
"""
from __future__ import annotations

import json
import logging
import queue
import threading
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set

from .adult import FILE_NAME as ADULT_FILE, AdultList, is_hidden_title, purge as purge_adult, write_report
from . import bolge
from .config import Settings
from .currency import CurrencyConverter, FXError
from .filters import GameFilter
from .models import Game, Offer
from .storage import Storage, utcnow
from .titles import edition_of, game_id_for
from core.webhttp import BudgetExceeded
from providers.base import BaseProvider, RawOffer

# Güvenilir katalog mağazaları (Steam, Epic, GOG). Tek bir mağaza taransa bile temizlik/birleştirme veritabanındaki bunlara göre yapılır.
TRUSTED_SHOP_IDS = (61, 16, 35)

log = logging.getLogger("oyunfiyat.direct")


@dataclass
class ProviderResult:
    slug: str
    offers: List[RawOffer] = field(default_factory=list)
    error: str = ""
    complete: bool = False
    shop_ids: Set[int] = field(default_factory=set)
    count: int = 0
    slugs: Set[str] = field(default_factory=set)
    note: str = ""
    seconds: float = 0.0


@dataclass
class DirectReport:
    started: str = ""
    finished: str = ""
    usd_try: float = 0.0
    fx_source: str = ""
    games: int = 0
    offers_saved: int = 0
    rejected: Counter = field(default_factory=Counter)
    providers: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    exported_games: int = 0
    adult_games: int = 0
    interrupted: bool = False
    trusted_games: int = 0
    mode: str = "tam"
    finalize_sec: float = 0.0          # taramadan sonraki birleştirme + temizlik + JSON yazımı

    def to_dict(self) -> Dict[str, Any]:
        return {"started": self.started, "finished": self.finished, "usd_try": self.usd_try,
                "fx_source": self.fx_source, "games": self.games, "offers_saved": self.offers_saved,
                "rejected": dict(self.rejected), "providers": self.providers,
                "exported_games": self.exported_games, "adult_games": self.adult_games,
                "interrupted": self.interrupted, "trusted_games": self.trusted_games, "mode": self.mode,
                "finalize_sec": round(self.finalize_sec, 1)}


TRUSTED_TITLES = ('steam', 'epic', 'gog')      # bu mağazaların başlıkları (Key/GLOBAL eki yok) tercih edilir
IMAGE_PRIORITY = {'steam': 5, 'epic': 4, 'gog': 3, 'cheapshark': 0}    # kapak görseli kaynağı (yüksek = tercih)
FLUSH_OFFERS = 4000        # bu kadar yeni fiyat birikince DB'ye yaz (Ctrl+C / çökme veri kaybettirmesin)
FLUSH_SECONDS = 90.0


class DirectEngine:
    def __init__(self, settings: Settings, converter: CurrencyConverter, storage: Storage,
                 providers: Sequence[BaseProvider], game_filter: GameFilter, on_store_done=None) -> None:
        self.on_store_done = on_store_done          # eksiksiz biten mağaza (kaydedildikten sonra) bildirilir: kaldığı yerden devam için
        self.s, self.fx, self.db, self.providers, self.filter = settings, converter, storage, providers, game_filter
        self.adult = AdultList(storage.db_path.parent / ADULT_FILE)
        self._adult_yes: Set[str] = set()
        self._adult_no: Set[str] = set()
        try:
            data = json.loads(settings.path("filter_overrides_path").read_text(encoding="utf-8"))
            self._adult_yes, self._adult_no = set(data.get("adult_ids", [])), set(data.get("not_adult_ids", []))
        except (OSError, ValueError, AttributeError):
            pass

    # ---- mağaza iş parçacığı -------------------------------------------------
    @staticmethod
    def _worker(provider: BaseProvider, limit: int, q: "queue.Queue", stop: threading.Event) -> None:
        res = ProviderResult(slug=provider.slug)
        n, t0 = 0, time.monotonic()
        try:
            if getattr(provider, "http_deadline", False) and getattr(provider, "time_budget", 0) and getattr(provider, "http", None):
                provider.http.set_budget(float(provider.time_budget))   # 429 beklemeleri de bu süreye dahil
            for raw in provider.fetch(limit):
                q.put(("offer", provider.slug, raw))
                res.slugs.add(raw.store_slug)
                n += 1
                if stop.is_set():
                    break
            res.complete = not stop.is_set() and not getattr(provider, "incomplete", False)
        except BudgetExceeded:
            provider.incomplete = True
            log.warning("[%s] ayrılan süre doldu (%.0f dk); %d fiyat alındı, eski fiyatlar korundu", provider.slug,
                        float(getattr(provider, "time_budget", 0)) / 60, n)
        except Exception as exc:  # noqa: BLE001 - tek mağaza çökerse diğerleri sürsün
            res.error = f"{type(exc).__name__}: {exc}"
            log.error("[%s] durdu: %s (o ana kadar %d fiyat alındı)", provider.slug, res.error, n)
        res.note = str(getattr(provider, "note", "") or "")
        res.shop_ids = set(provider.shop_ids)
        res.count = n
        res.seconds = time.monotonic() - t0
        q.put(("done", provider.slug, res))

    # ---- toplu işleme ---------------------------------------------------------
    def _process(self, batch: List[RawOffer], st: "_State") -> Set[str]:
        """Ham fiyatları oyunlara eşler; değişen oyun kimliklerini döndürür."""
        for raw in batch:                                    # önce Steam AppID eşlemesi güncellensin
            if raw.steam_app_id and raw.store_slug == "steam":
                gid = game_id_for(raw.title)
                if st.owner.setdefault(gid, raw.steam_app_id) != raw.steam_app_id:     # Steam'de aynı adlı ikinci oyun: ilk gelen (daha popüler) adı tutar
                    gid = f"{gid}-app{raw.steam_app_id}"
                st.by_app[raw.steam_app_id] = gid
        touched: Set[str] = set()
        for raw in batch:
            c = st.stats[raw.store_slug]
            if raw.url in self._no_tr:
                c["trde_calismaz"] += 1
                continue
            st.shop_slug[raw.shop_id] = raw.store_slug
            gid = game_id_for(raw.title)
            known = st.by_app.get(raw.steam_app_id or -1)
            if known and edition_of(known[2:]) == edition_of(raw.title):      # aynı Steam numarasıyla satılan "Deluxe" paketi temel oyun değildir
                gid = known
            if gid not in self._adult_no and (raw.adult or gid in self._adult_yes or (raw.steam_app_id or 0) in self.adult.sure):
                st.report.rejected["pornografik"] += 1
                continue
            game = st.games.get(gid) or Game(id=gid, title=raw.title, slug=gid[2:], type="game")
            reason = self.filter.check(Game(id=gid, title=raw.title, type=game.type))   # ham başlığa bak: DLC/paket birleşmesin
            if reason:
                st.report.rejected[reason] += 1
                c["elenen"] += 1
                continue
            try:
                price_try, rate = self.fx.to_try(raw.price, raw.currency)
                regular_try, _ = self.fx.to_try(raw.regular, raw.currency)
            except FXError as exc:
                c["kursuz"] += 1
                log.warning("[%s] %s", raw.store_slug, exc)
                continue
            if price_try < 0 or price_try > 50_000:
                c["saçma_fiyat"] += 1
                continue
            regular_try = max(regular_try, price_try)
            cut = min(99 if price_try > 0 else 100, round((1 - price_try / regular_try) * 100)) if regular_try > 0 else 0
            st.games.setdefault(gid, game)
            score = (1 if raw.store_slug in TRUSTED_TITLES else 0, -len(raw.title))      # en temiz başlık gösterilsin
            if score > st.tscore.get(gid, (-1, -10 ** 6)):
                st.tscore[gid] = score
                game.title = raw.title
            if raw.image:
                pr = IMAGE_PRIORITY.get(raw.store_slug, 1)
                if pr > st.iprio.get(gid, 0):
                    st.iprio[gid] = pr
                    game.image = raw.image
            if raw.steam_app_id and not game.steam_app_id:
                game.steam_app_id = raw.steam_app_id
            if raw.rank is not None and (game.rank is None or raw.rank < game.rank):
                game.rank = raw.rank
            if raw.reviews:
                game.reviews = max(raw.reviews, game.reviews or 0)
            game.mature = gid not in self._adult_no and is_hidden_title(self.adult, gid, raw.title, game.steam_app_id, raw.url)   # kesin değil: yalnızca gizlenir
            touched.add(gid)
            prev = st.offers[gid].get(raw.shop_id)
            if prev and prev.price_try <= price_try:
                continue                                     # aynı mağazada çift kayıt: ucuzu tut
            st.offers[gid][raw.shop_id] = Offer(
                game_id=gid, shop_id=raw.shop_id, shop_title=raw.shop_title, store_slug=raw.store_slug,
                price_try=price_try, regular_try=regular_try, cut=int(cut),
                url=raw.url, voucher=getattr(raw, "voucher", None), orig_price=raw.price,
                currency=raw.currency, fx_rate=rate, drm=json.dumps(getattr(raw, "drm", [])),
                platforms=json.dumps(getattr(raw, "platforms", [])), expiry=getattr(raw, "expiry", None),
                label=getattr(raw, "label", None) or raw.title)
            c["fiyat"] += 1
        return touched

    def _save_verdicts(self, slug: str = "") -> None:
        """Çekicilerin listede gördüğü "Türkiye'de çalışır / stokta" bilgisini saklar (bkz. core/bolge.py)."""
        for pr in self.providers:
            if getattr(pr, "verdicts", None) and slug in ("", pr.slug):
                bolge.save(self.db.conn, dict(pr.verdicts))

    def _flush(self, st: "_State") -> None:
        if not st.pending:
            return
        batch, st.pending = st.pending, []
        touched = self._process(batch, st)
        self.db.upsert_games(st.games[g] for g in touched)
        for gid in touched:
            self.db.replace_offers(gid, list(st.offers[gid].values()), None)   # silme sadece sonda
        self.db.commit()
        log.info("Kaydedildi: toplam %d oyun / %d fiyat (veritabanına yazıldı)", len(st.games),
                 sum(len(v) for v in st.offers.values()))

    def _fetch_details(self, report: "DirectReport") -> None:
        """Steam oyun ayrıntıları (kapak, ekran görüntüsü, tür, yapımcı, hikaye). Hata taramayı bozmaz."""
        if report.interrupted or not getattr(self.s, "details_enabled", False):
            return
        if not any(getattr(pr, "slug", "") == "steam" for pr in self.providers):
            return                                  # Steam taranmadıysa popülerlik sırası güncel değil; ayrıntıyı `detay` komutu çeker
        try:
            from core.details import DetailsFetcher
            DetailsFetcher(self.db, lang=self.s.details_lang, skip_adult=self.s.hide_adult).run(
                self.s.details_per_run, self.s.details_refresh_days,
                budget_seconds=float(getattr(self.s, "details_time_budget_min", 0) or 0) * 60.0)
        except Exception as exc:  # noqa: BLE001
            log.warning("Oyun ayrıntıları çekilemedi (tarama etkilenmedi): %s", exc)

    def _write_merge_list(self) -> None:
        """Otomatik birleştirilen adları data/birlesenler.txt dosyasına yazar (yanlış birleşeni "ayir" listesine ekleyebilmen için)."""
        pairs = getattr(self.db, "last_merges", [])
        if not pairs:
            return
        try:
            path = self.s.path("filter_overrides_path").parent / "birlesenler.txt"
            path.write_text("\n".join(f"{a}  ->  {b}" for a, b in pairs) + "\n", encoding="utf-8")
            log.info("%d kısa ad katalogdaki oyunla birleştirildi (liste: %s)", len(pairs), path)
        except OSError:
            pass

    def run(self, max_games: Optional[int] = None, time_limit_s: float = 0.0, mode: str = "tam") -> DirectReport:
        report = DirectReport(started=utcnow(), mode=mode)
        self._no_tr = bolge.invalid_urls(self.db.conn)
        deadline = time.monotonic() + time_limit_s if time_limit_s > 0 else 0
        default_limit = self.s.max_games if max_games is None else max_games
        limit_of = (lambda slug: default_limit) if max_games is not None else \
                   (lambda slug: self.s.provider_limits.get(slug, default_limit))
        self.fx.refresh()
        report.usd_try, report.fx_source = self.fx.rate("USD"), self.fx.source

        q: "queue.Queue" = queue.Queue(maxsize=20000)
        stop = threading.Event()
        threads = [threading.Thread(target=self._worker, args=(p, limit_of(p.slug), q, stop), daemon=True,
                                    name=f"prov-{p.slug}") for p in self.providers]
        st = _State(report=report)
        st.owner = self.db.steam_owners()
        results: Dict[str, ProviderResult] = {}
        counts: Counter = Counter()
        for t in threads:
            t.start()
        last_flush = time.monotonic()
        try:
            while len(results) < len(threads):
                if deadline and time.monotonic() > deadline:
                    log.warning("Zaman sınırı (%.0f dk) doldu; tarama durduruluyor...", time_limit_s / 60)
                    report.interrupted = True
                    stop.set()
                    break
                try:
                    kind, slug, payload = q.get(timeout=1.0)
                except queue.Empty:
                    kind = None
                if kind == "offer":
                    st.pending.append(payload)
                    counts[slug] += 1
                elif kind == "done":
                    results[slug] = payload
                    self._flush(st)
                    self._save_verdicts(slug)
                    last_flush = time.monotonic()
                    if self.on_store_done and not payload.error and not stop.is_set():
                        self.on_store_done(slug)
                    log.info("[%s] bitti (%.1f dk): %d fiyat%s", slug, payload.seconds / 60, payload.count,
                             f" (HATA: {payload.error})" if payload.error else "")
                if len(st.pending) >= FLUSH_OFFERS or (st.pending and time.monotonic() - last_flush > FLUSH_SECONDS):
                    self._flush(st)
                    last_flush = time.monotonic()
        except KeyboardInterrupt:
            report.interrupted = True
            log.warning("Durduruldu (Ctrl+C): şimdiye kadar alınan veriler kaydediliyor, lütfen bekleyin...")
            stop.set()
            try:                                             # kuyrukta kalanları da al
                while True:
                    kind, slug, payload = q.get_nowait()
                    if kind == "offer":
                        st.pending.append(payload)
                        counts[slug] += 1
            except queue.Empty:
                pass
        stop.set()
        self._flush(st)
        t_final = time.monotonic()

        # Eski fiyatları silme: sadece sınıra takılmadan eksiksiz bitmiş mağazalar, kesintisiz çalışmada
        if not report.interrupted:
            scope: Set[int] = set()
            for res in results.values():
                lim = limit_of(res.slug)
                if res.complete and (not (lim and res.count >= lim) or res.slug in self.s.prune_on_limit):
                    scope |= res.shop_ids
            log.info("Eski fiyatlar temizleniyor...")
            removed = self.db.delete_stale(scope, report.started)
            if removed:
                log.info("%d eski (artık satılmayan) fiyat silindi", removed)

        for pr in self.providers:                           # Türkçe dil desteği (Steam'in kendi filtresi); eksik toplandıysa eski işaretler korunur
            ids = getattr(pr, "turkish_app_ids", None)
            if ids and getattr(pr, "turkish_complete", False) and not report.interrupted:
                n_tr = self.db.apply_turkish(ids)
                log.info("Türkçe dil destekli oyun işaretlendi: %d", n_tr)
        self._save_verdicts()
        merged = self.db.regroup(TRUSTED_SHOP_IDS, fuzzy=self.s.fuzzy_merge)
        self._fetch_details(report)
        self._write_merge_list()
        if merged:
            log.info("%d kayıt takma ad/başlık kurallarıyla başka kartlarla birleştirildi", merged)
        if self.s.strict_games:
            res = self.db.purge_untrusted(TRUSTED_SHOP_IDS)
            report.trusted_games = getattr(self.db, "last_trusted", 0)
            if report.trusted_games < 1000:
                log.warning("Steam/Epic/GOG'da yalnızca %d oyun var: katı DLC temizliği KISMİ çalıştı. Tam tarama yapın "
                            "(calistir.bat > 3), sonra `python main.py clean` çalıştırın.", report.trusted_games)
            if any(res.values()):
                log.info("Oyun olmayanlar silindi: %d gürültülü-mağaza fiyatı (Steam/Epic/GOG'da olmayan), %d DLC/ek içerik",
                         res["gurultulu_fiyat"], res["dlc_oneki"])
        report.games = self.db.conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]
        purged = purge_adult(self.db.conn, self.adult, forced=self._adult_yes, allowed=self._adult_no)
        report.adult_games = len(purged["silinen"])
        if purged["silinen"]:
            log.info("Pornografik oyun silindi: %d", report.adult_games)
        try:
            write_report(self.adult.path.parent, self.adult, purged, self.db.conn)
        except OSError as exc:
            log.warning("Yetişkin raporu yazılamadı: %s", exc)
        report.offers_saved = sum(len(v) for v in st.offers.values())
        for p in self.providers:
            res = results.get(p.slug)
            agg: Counter = Counter(st.stats[p.slug])
            for sl in (res.slugs if res else ()):        # CheapShark: fiyatlar mağaza adlarıyla sayılır, toplayıp göster
                if sl != p.slug:
                    agg.update(st.stats[sl])
            report.providers[p.slug] = {"alinan": counts[p.slug], "hata": res.error if res else "durduruldu",
                                        "tamamlandi": bool(res and res.complete), "not": (res.note if res else ""),
                                        "sure_sn": round(res.seconds, 1) if res else None, **dict(agg)}
        log.info("prices.json yazılıyor (%d oyun, 1-2 dk sürebilir, lütfen bekleyin)...", len(st.games))
        report.exported_games = self.db.export_json(
            self.s.path("json_export_path"), country=self.s.country, usd_try=report.usd_try,
            hide_adult=self.s.hide_adult, stale_hours=self.s.stale_hours)
        report.finished = utcnow()
        report.finalize_sec = time.monotonic() - t_final
        self.db.record_run(report.started, report.finished, report.to_dict())
        return report


@dataclass
class _State:
    report: DirectReport
    pending: List[RawOffer] = field(default_factory=list)
    by_app: Dict[int, str] = field(default_factory=dict)
    owner: Dict[str, int] = field(default_factory=dict)          # oyun kimliği -> o adı taşıyan Steam oyunu
    games: Dict[str, Game] = field(default_factory=dict)
    tscore: Dict[str, tuple] = field(default_factory=dict)
    iprio: Dict[str, int] = field(default_factory=dict)
    offers: Dict[str, Dict[int, Offer]] = field(default_factory=lambda: defaultdict(dict))
    stats: Dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))
    shop_slug: Dict[int, str] = field(default_factory=dict)
