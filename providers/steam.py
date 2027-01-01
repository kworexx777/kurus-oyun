"""Steam - TL fiyatı doğrudan mağazadan (cc=tr).

Katalog: store.steampowered.com/search/results (category1=998 = sadece oyun, DLC/yazılım yok),
Steam'in ilgi sırasıyla -> popüler oyunlar önce gelir.
Fiyat: store.steampowered.com/api/appdetails?filters=price_overview (toplu).
NOT: Biçimler bilgiye dayanır; canlı sitede `python main.py scrape --stores steam -v` ile doğrulayın.
"""
from __future__ import annotations

import html
import logging
import re
from typing import Dict, Iterator, List, Optional, Tuple

from core.webhttp import BudgetExceeded
from providers.base import BaseProvider, RawOffer

log = logging.getLogger("oyunfiyat.steam")
SEARCH = "https://store.steampowered.com/search/results/"
DETAILS = "https://store.steampowered.com/api/appdetails"
_ROW = re.compile(r'<a\b[^>]*data-ds-appid="(\d+)"[^>]*>(.*?)</a>', re.S)
_TITLE = re.compile(r'<span class="title">(.*?)</span>', re.S)


def parse_search_html(markup: str) -> List[Tuple[int, str]]:
    out = []
    for m in _ROW.finditer(markup):
        t = _TITLE.search(m.group(2))
        if t:
            out.append((int(m.group(1)), html.unescape(t.group(1)).strip()))
    return out


_PRICE = re.compile(r'data-price-final="(\d+)"')
_DISC = re.compile(r'data-discount="(-?\d+)"')
_FREE = re.compile(r'class="[^"]*\bdiscount_final_price free\b')
_NO_DISC = re.compile(r'class="[^"]*\bdiscount_block\b[^"]*\bno_discount\b')   # oradaki yüzde paket indirimidir, oyunun değil


def parse_search_rows(markup: str) -> List[Tuple[int, str, Optional[int], int]]:
    """(appid, başlık, bitmiş fiyat kuruş/cent veya None, indirim %) - fiyat arama sonucunun içinden."""
    out = []
    for m in _ROW.finditer(markup):
        t = _TITLE.search(m.group(2))
        if not t:
            continue
        if _FREE.search(m.group(2)):                   # ücretsiz oyun: data-price-final ek paketin fiyatıdır (CS2: Prime üyeliği)
            out.append((int(m.group(1)), html.unescape(t.group(1)).strip(), 0, 0))
            continue
        pm, dm = _PRICE.search(m.group(2)), _DISC.search(m.group(2))
        out.append((int(m.group(1)), html.unescape(t.group(1)).strip(), int(pm.group(1)) if pm else None,
                    abs(int(dm.group(1))) if dm and not _NO_DISC.search(m.group(2)) else 0))
    return out


_ORIGINAL = re.compile(r'discount_original_price">([^<]+)<')


def parse_original_prices(markup: str) -> Dict[int, float]:
    """{appid: indirimsiz fiyat}; yalnızca %100 indirimli (geçici ücretsiz) satırlar için gerekir."""
    out: Dict[int, float] = {}
    for m in _ROW.finditer(markup):
        if 'data-discount="100"' not in m.group(2):
            continue
        o = _ORIGINAL.search(m.group(2))
        digits = re.sub(r"[^\d.,]", "", html.unescape(o.group(1))) if o else ""
        if digits:
            whole, _, frac = digits.replace(",", ".").rpartition(".")
            try:
                out[int(m.group(1))] = float((whole.replace(".", "") or "0") + "." + frac) if len(frac) == 2 else float(digits.replace(".", "").replace(",", ""))
            except ValueError:
                pass
    return out


_REVIEWS = re.compile(r"of the\s+([\d.,\s\u00a0\u202f]+?)\s+user reviews", re.I)


_CAPSULE = re.compile(r'/apps/\d+/([0-9a-f]{40}/capsule_231x87\.jpg)')


def parse_images(markup: str) -> Dict[int, str]:
    """Kapak adresleri. Steam yeni oyunlarda dosyayı karmalı klasöre koyuyor; orada eski `/apps/<id>/header.jpg` adresi 404 verir."""
    out = {}
    for m in _ROW.finditer(markup):
        c = _CAPSULE.search(m.group(2))
        if c:
            out[int(m.group(1))] = f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{m.group(1)}/{c.group(1)}"
    return out


def parse_review_counts(markup: str) -> Dict[int, int]:
    """{appid: kullanıcı yorumu sayısı}. Arama sonucundaki yorum özeti ("96% of the 12,345 user reviews ...") okunur.
    Yeterli yorumu olmayan oyunların özeti yoktur, sözlükte de yer almaz (= 0 sayılır)."""
    out: Dict[int, int] = {}
    for m in _ROW.finditer(markup):
        r = _REVIEWS.search(html.unescape(m.group(2)))
        if r:
            digits = re.sub(r"\D", "", r.group(1))
            out[int(m.group(1))] = int(digits) if digits else 0
    return out


class SteamProvider(BaseProvider):
    slug, name, shop_id = "steam", "Steam", 61
    min_interval = 2.0            # 1.2 sn'de ~30 sayfada bir 429 + 20-60 sn bekleme oluyordu (ort. ~19 sayfa/dk); 2.0 sn sabit hız ~30 sayfa/dk, bekleme yok
    no_scale = True               # 0.72 sn'de 429 verdi
    blocked_ids = frozenset()     # main.py: data/yetiskin_engel.json (pornografik oyunlar hiç alınmaz)
    page_size = 100
    price_batch = 50
    min_reviews = 10              # bundan az kullanıcı yorumu olan oyunlar alınmaz (config.json > steam_min_reviews; 0 = kapalı)
    collect_turkish = True        # Türkçe dil destekli oyunların AppID listesi toplanır (config.json > steam_turkish)
    turkish_cache_path = None     # main.py: data/steam_turkish.json
    turkish_cache_hours = 72.0    # Türkçe liste ~110 istek (~4 dk) tuttuğu için 72 saat önbellekte kalır
    turkish_max_pages = 300       # en fazla 30.000 oyun
    turkish_app_ids = None        # fetch() sonrası: set(AppID). None = toplanamadı
    turkish_complete = False      # liste eksiksiz toplandıysa True (DB'deki eski işaretler ancak o zaman yenilenir)
    low_review_pages_stop = 3     # yorum sırasına göre inerken üst üste bu kadar sayfada uygun oyun kalmadıysa geçiş biter
    http_deadline = True          # time_budget (config.json > time_budgets_min > steam) 429 beklemelerini de kapsar

    # Dönüşümlü tarama: Steam arama sayfaları ~30 sayfa/dk'dan hızlı çekilemez (429). 60 bin oyunun hepsi 20+ dk tutar; bu yüzden
    # en popüler `hot_limit` oyun HER turda, geri kalanı (uzun kuyruk) `tail_chunk` oyunluk dilimlerle sırayla taranır; kaldığı yer
    # `cursor_path` dosyasında saklanır. hot_limit = 0: kapalı (her turda tüm liste, eski davranış).
    hot_limit = 0
    tail_chunk = 0
    cursor_path = None
    resume_hours = 6.0
    checkpoint_pages = 10
    checkpoint_margin = 50
    free_rank_limit = 3000        # listenin bu kadarlık en popüler kısmındaki ücretsiz (free to play) oyunlar da 0 TL olarak alınır
    _phase = ""
    _tail_from = 0

    # "_ASC" = Steam'in varsayılan sırası: Türkiye'de şu an en çok ilgi gören oyunlar önce (CS2, Elden Ring, RDR 2 ...), yorumu olmayanlar sonda.
    # "Reviews_DESC" yorum SAYISINA değil beğeni YÜZDESİNE göre sıralar (başa az bilinen oyunlar gelir); popülerlik için kullanılmaz.
    SORTS = ("_ASC",)              # limit config.json > provider_limits > steam
    page_retries = 3
    max_bad_pages = 6          # üst üste bu kadar sayfa okunamazsa geçişi bırak
    empty_pages_stop = 12      # üst üste bu kadar sayfada yeni oyun yoksa geçişi bitir

    def __init__(self, http=None) -> None:
        from core.webhttp import WebHttp
        super().__init__(http or WebHttp(min_interval=self.min_interval, max_retries=4, rate_limit_wait=20.0, scalable=False))
        self._fast: Optional[bool] = None      # arama sonucundaki fiyat kullanılabilir mi (ilk sayfada doğrulanır)
        self._reviews_ok: Optional[bool] = None   # arama sonucunda yorum sayısı okunabiliyor mu (ilk sayfada doğrulanır)
        self._currency = "TRY"

    # ---- Türkçe dil desteği ---------------------------------------------------
    def _turkish_ids(self) -> Optional[set]:
        """Steam'in kendi 'Desteklenen dil: Türkçe' filtresiyle (supportedlang=turkish) oyun listesini toplar. Oyun başına istek YOK,
        sayfa başına 100 oyun. En çok yorumlu oyunlardan başlar; yorum alt sınırının altına inince durur. 24 saat önbellekte kalır.
        Hata olursa None döner (fiyat çekmeyi bozmaz, DB'deki eski Türkçe işaretleri korunur)."""
        cached = self._load_json_ids(self.turkish_cache_path, self.turkish_cache_hours)
        if cached is not None:
            log.info("Steam: %d Türkçe destekli oyun önbellekten alındı", len(cached))
            return cached
        ids: set = set()
        low = 0
        for page in range(self.turkish_max_pages):
            try:
                data = self._search_page("Reviews_DESC", page * self.page_size, {"supportedlang": "turkish"})
            except Exception as exc:  # noqa: BLE001
                log.warning("Steam Türkçe dil listesi okunamadı (sayfa %d): %s -> Türkçe işaretleri bu turda güncellenmedi", page + 1, str(exc)[:120])
                return None
            markup = str((data or {}).get("results_html") or "")
            rows = parse_search_html(markup)
            if not rows:
                break
            counts = parse_review_counts(markup) if self.min_reviews > 0 else {}
            kept = [a for a, _ in rows if self.min_reviews <= 0 or counts.get(a, 0) >= self.min_reviews or not counts]
            ids.update(kept)
            low = 0 if kept else low + 1
            if low >= self.low_review_pages_stop:
                break
            total = int((data or {}).get("total_count") or 0)
            if total and (page + 1) * self.page_size >= total:
                break
        if not ids:
            log.warning("Steam: Türkçe dil listesi boş geldi; filtre biçimi değişmiş olabilir, işaretler güncellenmedi")
            return None
        log.info("Steam: %d Türkçe destekli oyun bulundu", len(ids))
        self._save_json_ids(self.turkish_cache_path, ids)
        return ids

    @staticmethod
    def _load_json_ids(path, hours: float):
        import json, time
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            if time.time() - float(d["at"]) < hours * 3600:
                return {int(x) for x in d["ids"]}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        return None

    @staticmethod
    def _save_json_ids(path, ids) -> None:
        import json, time
        try:
            if path:
                path.write_text(json.dumps({"at": time.time(), "ids": sorted(ids)}), encoding="utf-8")
        except OSError:
            pass

    # ---- dönüşümlü tarama imleci ----------------------------------------------
    def _load_cursor(self) -> int:
        import json
        try:
            return max(0, int(json.loads(self.cursor_path.read_text(encoding="utf-8")).get("next", 0)))
        except (OSError, ValueError, TypeError, AttributeError):
            return 0

    def _save_cursor(self, nxt: int, hot_next: int = 0) -> None:
        """`hot_next` > 0: popüler bölüm yarıda (kesinti olursa oradan devam edilir)."""
        import json, time
        try:
            if self.cursor_path:
                self.cursor_path.write_text(json.dumps({"next": int(nxt), "hot_next": int(hot_next), "at": time.time()}), encoding="utf-8")
        except OSError:
            pass

    def _load_hot(self) -> int:
        """Son `resume_hours` içinde kesilen taramanın popüler bölümde kaldığı yer (yoksa 0)."""
        import json, time
        try:
            d = json.loads(self.cursor_path.read_text(encoding="utf-8"))
            if time.time() - float(d["at"]) < self.resume_hours * 3600:
                return min(max(0, int(d.get("hot_next", 0))), self.hot_limit)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        return 0

    def _checkpoint(self, pos: int) -> None:
        """Her birkaç sayfada bir kaldığı yeri yazar. Motor fiyatları 90 sn'de bir kaydettiği için güvenli pay bırakılır."""
        if self._phase and pos // self.page_size % self.checkpoint_pages == 0:
            safe = pos - self.checkpoint_margin * self.page_size
            tail = self._load_cursor()
            if self._phase == "hot":
                self._save_cursor(tail, max(0, safe))
            elif safe > max(tail, self._tail_from):
                self._save_cursor(safe)

    def _rotating(self, limit: int) -> bool:
        return self.hot_limit > 0 and self.tail_chunk > 0 and (not limit or limit > self.hot_limit)

    def _over_budget(self) -> bool:
        fn = getattr(self.http, "over_budget", None)
        return bool(fn and fn())

    def _pause(self, seconds: float) -> None:
        """Yeniden deneme beklemesi (süre sınırını aşacaksa BudgetExceeded fırlatır)."""
        wait = getattr(self.http, "_wait", None)
        (wait or self.http._sleep)(seconds)           # noqa: SLF001

    def fetch(self, limit: int) -> Iterator[RawOffer]:
        if self.collect_turkish:
            self.turkish_app_ids = self._turkish_ids()
            self.turkish_complete = self.turkish_app_ids is not None
        seen: set = set(self.blocked_ids)             # engelli oyunlar "görülmüş" sayılır, teklif üretilmez
        got = [0]
        self._pos, self._end = 0, False
        for sort in self.SORTS:                       # her sıralama farklı ürünler getirir; görülenler atlanır
            before = got[0]
            if self._rotating(limit):
                yield from self._rotate(sort, limit, seen, got)
            else:
                yield from self._pass(sort, limit, seen, got)
            log.info("Steam: sıralama %s bitti, +%d yeni (toplam %d)", sort, got[0] - before, got[0])
            if limit and got[0] >= limit:
                return

    def _rotate(self, sort: str, limit: int, seen: set, got: list) -> Iterator[RawOffer]:
        """1) en popüler hot_limit oyun, 2) uzun kuyruktan imleçten başlayarak tail_chunk oyun (listenin sonunda başa sarar)."""
        ps = self.page_size
        self._phase = "hot"
        hot = self._load_hot()
        if hot:
            log.info("Steam: yarım kalan tarama popüler bölümde %d. oyundan sürüyor", hot)
        yield from self._pass(sort, limit, seen, got, start=hot, stop_at=self.hot_limit)
        if self._end:                                  # liste hot_limit'ten kısa: hepsi alındı
            return
        if self._over_budget():                        # popüler kısım sürede bitmediyse kuyruğa geçme (imleç değişmez)
            self.incomplete = True
            return
        cursor = self._load_cursor()
        if cursor < self.hot_limit or cursor % ps:
            cursor = self.hot_limit
        todo = self.tail_chunk
        self._phase, self._tail_from = "tail", cursor
        self._save_cursor(cursor)                      # popüler bölüm bitti
        log.info("Steam: dönüşümlü tarama - popüler %d oyun tamam, uzun kuyruk %d. sıradan başlıyor (en fazla +%d oyun)",
                 self.hot_limit, cursor, todo)
        wrapped = 0
        while todo > 0:
            yield from self._pass(sort, limit, seen, got, start=cursor, stop_at=cursor + todo)
            todo -= max(0, self._pos - cursor)
            if self._end and todo > 0 and wrapped < 2 and not self._over_budget():
                wrapped += 1                           # listenin sonuna gelindi: kuyruğun başından devam
                cursor = self.hot_limit
                continue
            break
        nxt = self.hot_limit if self._end else max(self.hot_limit, self._pos - ps)   # 1 sayfa geri: sıralama kaydığında araya düşenler kaçmasın
        self._save_cursor(nxt)
        self.incomplete = True                         # kuyruğun tamamı bu turda taranmadı: Steam'in eski fiyatları silinmez
        self.note = f"dönüşümlü tarama: popüler {self.hot_limit} oyun + uzun kuyruk dilimi; sonraki tur {nxt}. oyundan devam eder"

    def _search_page(self, sort: str, start: int, extra=None):
        last: Optional[Exception] = None
        for attempt in range(self.page_retries):
            try:
                params = {"query": "", "start": start, "count": self.page_size, "cc": "tr", "l": "english",
                          "sort_by": sort, "category1": 998, "infinite": 1}      # varsayılan liste: Steam pornografik oyunları kendisi göstermez
                params.update(extra or {})
                return self.http.get_json(SEARCH, params)
            except BudgetExceeded:
                raise
            except Exception as exc:  # noqa: BLE001
                last = exc
                log.warning("Steam %s sayfa %d okunamadı (%d/%d): %s", sort, start // self.page_size, attempt + 1,
                            self.page_retries, str(exc)[:120])
                self._pause(15.0 * (attempt + 1))
        raise last  # type: ignore[misc]

    def _details(self, chunk: List[int]) -> Dict:
        try:
            return self.http.get_json(DETAILS, {"appids": ",".join(map(str, chunk)), "cc": "tr",
                                                "filters": "price_overview"}) or {}
        except BudgetExceeded:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("Steam fiyat grubu atlandı: %s", str(exc)[:120])
            return {}

    @staticmethod
    def _po(det: Dict, appid: int):
        entry = det.get(str(appid)) or {}
        po = (entry.get("data") or {}) if entry.get("success") else {}
        po = po.get("price_overview") if isinstance(po, dict) else None
        return po if po and po.get("final") is not None else None

    def _calibrate(self, rows) -> Dict:
        """İlk sayfada appdetails ile arama sonucundaki fiyatı karşılaştır; uyuyorsa sonraki sayfalarda appdetails
        çağrılmaz (3 kat hızlı). Uymuyorsa eski yavaş-ama-doğrulanmış yol sürer."""
        det: Dict = {}
        sample = [r for r in rows if r[2] is not None][:50]
        if sample:
            det = self._details([r[0] for r in sample])
        ok = bad = 0
        for appid, _t, cents, _d in sample:
            po = self._po(det, appid)
            if po:
                if po["final"] == cents:
                    ok += 1
                    self._currency = str(po.get("currency") or self._currency)
                else:
                    bad += 1
        self._fast = ok >= 10 and ok >= 0.9 * (ok + bad)
        log.info("Steam: hızlı mod %s (arama fiyatı uyuşan %d, uyuşmayan %d)", "AÇIK" if self._fast else "kapalı", ok, bad)
        return det

    def _pass(self, sort: str, limit: int, seen: set, got: list, start: int = 0, stop_at: int = 0) -> Iterator[RawOffer]:
        """Sıralı listeyi `start` ofsetinden `stop_at` ofsetine (0 = liste sonu) kadar tarar.
        Bitince self._pos = sıradaki ofset, self._end = listenin sonuna (veya yorum alt sınırına) gelindi mi."""
        bad_pages, empty_pages, low_pages, skipped = 0, 0, 0, 0
        self._pos, self._end = start, False
        while True:
            if stop_at and start >= stop_at:
                return
            try:
                data = self._search_page(sort, start)
            except BudgetExceeded:
                self.incomplete = True                          # ayrılan süre doldu: şimdiye kadarki fiyatlar kalır, imleç burada
                log.warning("Steam: ayrılan süre doldu, tarama %d. oyunda bırakıldı", start)
                return
            except Exception as exc:  # noqa: BLE001
                bad_pages += 1
                if got[0] == 0 and start == 0 and sort == self.SORTS[0]:
                    raise
                if bad_pages >= self.max_bad_pages:
                    log.error("Steam %s: üst üste %d sayfa okunamadı, geçiş bırakıldı", sort, bad_pages)
                    return
                start += self.page_size                         # tek sayfa bozuksa atla, devam et
                continue
            bad_pages = 0
            markup = str((data or {}).get("results_html") or "")
            rows = parse_search_rows(markup)
            if not rows:
                self._end = True
                return
            ranks = {r[0]: start + i + 1 for i, r in enumerate(rows)}      # mutlak popülerlik sırası (kısmi taramada da tutarlı)
            fresh = [r for r in rows if r[0] not in seen]
            seen.update(r[0] for r in rows)
            empty_pages = 0 if fresh else empty_pages + 1
            originals, images = parse_original_prices(markup), parse_images(markup)
            det_cache: Dict = {}
            if self._fast is None and fresh:
                det_cache = self._calibrate(fresh)
            counts = parse_review_counts(markup)
            if self.min_reviews > 0:
                if self._reviews_ok is None:        # en çok yorumlu ilk sayfada yorum özeti hiç yoksa Steam biçimi değişmiştir: filtreyi kapat
                    self._reviews_ok = bool(counts)
                    if not self._reviews_ok:
                        log.warning("Steam: arama sonucunda yorum sayısı okunamadı; %d yorum alt sınırı bu çalıştırmada UYGULANMADI", self.min_reviews)
                if self._reviews_ok:
                    enough = lambda r: counts.get(r[0], 0) >= self.min_reviews          # noqa: E731
                    low_pages = 0 if any(enough(r) for r in rows) else low_pages + 1
                    skipped += sum(1 for r in fresh if not enough(r))
                    fresh = [r for r in fresh if enough(r)]
            need: List[int] = []
            for appid, _t, cents, _d in fresh:
                if not (self._fast and cents is not None):
                    need.append(appid)
            if need:
                try:
                    for i in range(0, len(need), self.price_batch):
                        ch = need[i:i + self.price_batch]
                        det_cache.update({k: v for k, v in self._details(ch).items()} if ch else {})
                except BudgetExceeded:
                    self.incomplete = True
                    return
            for appid, title, cents, disc in fresh:
                if self._fast and cents is not None:
                    final = cents / 100.0
                    initial = final / (1 - disc / 100.0) if 0 < disc < 100 else final
                    cur = self._currency
                else:
                    po = self._po(det_cache, appid)
                    if not po:
                        continue
                    final = po["final"] / 100.0
                    initial = (po.get("initial") or po["final"]) / 100.0
                    cur = str(po.get("currency") or "TRY")
                if final <= 0:
                    rank = ranks.get(appid, start + 1)
                    if cents != 0 or not (disc == 100 or rank <= self.free_rank_limit):
                        continue                        # fiyatsız ya da az bilinen ücretsiz oyun
                    initial = originals.get(appid, 0.0) if disc == 100 else 0.0      # %100 indirim: normal fiyatı da göster
                yield RawOffer(
                    title=title, store_slug=self.slug, shop_id=self.shop_id, shop_title=self.name,
                    price=final, regular=max(initial, final), currency=cur,
                    url=f"https://store.steampowered.com/app/{appid}/", steam_app_id=appid,
                    drm=["Steam"], platforms=["Windows"], rank=ranks.get(appid, start + 1), reviews=counts.get(appid),
                    image=images.get(appid) or f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/header.jpg")
                got[0] += 1
                if limit and got[0] >= limit:
                    self._pos = start + self.page_size
                    return
            self._pos = start + self.page_size                  # bu sayfa bitti
            self._checkpoint(self._pos)
            log.info("Steam (%s): %d oyun fiyatı alındı%s", sort, got[0],
                     f" ({skipped} oyun {self.min_reviews} yorumdan az olduğu için atlandı)" if skipped else "")
            if low_pages >= self.low_review_pages_stop:
                log.info("Steam %s: %d sayfadır %d+ yorumlu oyun yok, geçiş bitti", sort, low_pages, self.min_reviews)
                self._end = True
                return
            if empty_pages >= self.empty_pages_stop:
                log.info("Steam %s: %d sayfadır yeni oyun yok, geçiş bitti", sort, empty_pages)
                self._end = True
                return
            start += self.page_size
            total = int((data or {}).get("total_count") or 0)
            if total and start >= total:
                self._end = True
                return
