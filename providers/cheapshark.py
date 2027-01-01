"""CheapShark - anahtarsız, birçok mağazanın (GamersGate, GreenManGaming, Humble, Fanatical, ...) fiyatı.

Fiyatlar USD gelir, motor TCMB kuruyla TL'ye çevirir (mağazanın gerçek TL fiyatı değildir).
Sadece Türkiye'de desteklenen mağazalar (TR_STORES) alınır; Steam/Epic/GOG zaten doğrudan çekilir.
NOT: Mağazaların Türkiye'ye satışı ITAD'nin TR listesine göre seçildi; canlı doğrulayın.
"""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Dict, Iterator, Optional, Set

from core.webhttp import BudgetExceeded, WebError, WebHttp
from providers.base import BaseProvider, RawOffer

log = logging.getLogger("oyunfiyat.cheapshark")
BASE = "https://www.cheapshark.com/api/1.0"

# ITAD'nin TR listesindeki mağazalardan (normalize ad), doğrudan çekilenler hariç
# Doğrudan okunamayan mağazalar (Cloudflare engeli / JS ile çizilen sayfa). Diğerleri kendi dosyalarından okunur.
# Daha fazlası için: "gamersgate", "greenmangaming", "fanatical", "wingamestore", "indiegala", "dlgamer", "nuuvem" ekleyin.
TR_STORES: Set[str] = {"humblestore", "gamesplanet", "indiegala", "fanatical", "greenmangaming",
                       "dlgamer", "nuuvem", "gamesload", "dreamgame", "allyouplay"}
# Önce önemli mağazalar; kalanlar sonra. 429 ile yarıda kesilirse en değerliler elde kalır.
DIRECT_FEEDS = {"gamesplanet", "indiegala"}      # artık kendi resmi akışlarından çekiliyor: çift kayıt olmasın
PRIORITY = ["greenmangaming", "humblestore", "fanatical", "gamersgate", "gamesplanet", "wingamestore",
            "indiegala", "gamesload", "dlgamer", "nuuvem", "gamebillet", "dreamgame", "allyouplay"]
FRESH_HOURS = 12.0       # bu süre içinde tamamlanan mağaza tekrar taranmaz (yeniden başlatılabilir tarama)
SHOP_ID_BASE = 1000
MAX_PAGES = 50           # CheapShark pageNumber üst sınırı (51. sayfa HTTP 400 verir) -> sorgu başına ~3060 ürün
REQUESTS_PER_STORE = 700 # mağaza başına istek bütçesi (hız sınırına takılmamak için)
# Her sorgu ~3000 ürünle sınırlı olduğundan mağaza FİYAT ARALIKLARINA (USD) bölünür; dolan aralık
# farklı sıralamalarla yeniden taranır. Böylece mağaza başına 3000'in çok üstüne çıkılır.
PRICE_BANDS = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (5, 6), (6, 7), (7, 8), (8, 9), (9, 10), (10, 12),
               (12, 15), (15, 20), (20, 25), (25, 30), (30, 40), (40, 50), (50, 60), (60, 100), (100, 1000)]
SORTS = [("Reviews", 0), ("Title", 0), ("Title", 1), ("Release", 0), ("Release", 1), ("Savings", 1)]

def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


class CheapSharkProvider(BaseProvider):
    slug, name, shop_id = "cheapshark", "CheapShark", 0
    no_scale = True               # ~300 istekte 429 verdi: hız çarpanı uygulanmaz
    min_interval = 4.0
    page_size = 60
    experimental = True
    cooldown = 240         # 429 sonrası sonraki mağazadan önce bekleme (sn)
    http_deadline = True   # time_budget (config.json > time_budgets_min > cheapshark) 429 beklemelerini de kapsar
    default_on = False      # sadece Cloudflare engelli Humble ve Gamesplanet için yedek kaynak (TR_STORES)

    def __init__(self, http=None) -> None:
        # 429'da 30/60/90/120 sn bekler; yine olmazsa çekici o ana kadarki fiyatları koruyup durur
        super().__init__(http or WebHttp(min_interval=self.min_interval, max_retries=4, rate_limit_wait=30.0, scalable=False))
        self.state_path: Optional[Path] = None      # doluysa tamamlanan mağazalar hatırlanır (main.py ayarlar)
        self.force = False
        self.fresh_hours = FRESH_HOURS
        self._sleep = time.sleep

    def _load_state(self) -> Dict[str, Dict]:
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8")) if self.state_path else {}
        except (OSError, ValueError):
            return {}

    def _mark_done(self, state: Dict[str, Dict], sid: str, count: int) -> None:
        state[sid] = {"done_at": time.time(), "count": count}
        if self.state_path:
            try:
                self.state_path.parent.mkdir(parents=True, exist_ok=True)
                self.state_path.write_text(json.dumps(state), encoding="utf-8")
            except OSError as exc:
                log.warning("CheapShark durum dosyası yazılamadı: %s", exc)

    def fetch(self, limit: int) -> Iterator[RawOffer]:
        stores = self.http.get_json(f"{BASE}/stores") or []
        wanted: Dict[str, Dict] = {str(s["storeID"]): s for s in stores
                                   if norm(str(s.get("storeName", ""))) in TR_STORES - DIRECT_FEEDS
                                   and str(s.get("isActive", 1)) != "0"}
        if not wanted:
            log.warning("CheapShark: Türkiye listesinde eşleşen mağaza bulunamadı")
            return
        self.shop_ids = set()          # yalnızca bu turda eksiksiz taranan mağazalar eklenir (atlanan/429'lu mağazanın fiyatları silinmesin)
        state = self._load_state()
        # En uzun süredir taranmamış mağaza önce: hız sınırı kotası dolunca hep aynı (sondaki) mağazalar aç kalmasın.
        order = sorted(wanted, key=lambda k: (float((state.get(k) or {}).get("done_at", 0)),
                                              PRIORITY.index(norm(str(wanted[k]["storeName"])))
                                              if norm(str(wanted[k]["storeName"])) in PRIORITY else 99))
        blocked = 0
        for sid in order:
            if blocked >= 2:
                self.incomplete = True
                log.error("CheapShark: üst üste 2 mağazada hız sınırı, kalanlar atlandı. 15 dk sonra tekrar çalıştırın "
                          "(biten mağazalar hatırlanır, kaldığı yerden devam eder).")
                return
            s = wanted[sid]
            done = state.get(sid)
            if done and not self.force and (time.time() - float(done.get("done_at", 0))) < self.fresh_hours * 3600:
                log.info("CheapShark/%s: %d saat içinde alındı, atlanıyor (zorlamak için --force)",
                         s["storeName"], int(self.fresh_hours))
                continue
            try:
                n = 0
                for offer in self._store(sid, str(s["storeName"]), limit):
                    n += 1
                    yield offer
                self._mark_done(state, sid, n)
                self.shop_ids.add(SHOP_ID_BASE + int(sid))
                blocked = 0
            except BudgetExceeded:
                self.incomplete = True
                log.warning("CheapShark: ayrılan süre doldu (%s mağazasında bırakıldı); kalan mağazalar sonraki turda", s.get("storeName"))
                return
            except WebError as exc:
                if exc.status == 429:        # hız sınırı: soğumayı bekle, sonraki mağazayı dene (alınanlar kalır)
                    blocked += 1
                    self.incomplete = True
                    over = getattr(self.http, "over_budget", None)
                    if over and over(self.cooldown):              # soğuma süreye sığmıyorsa boşuna bekleme
                        log.error("CheapShark hız sınırı (429): %s mağazasında duruldu; ayrılan süre bittiği için soğuma beklenmeden çıkıldı.",
                                  s.get("storeName"))
                        return
                    log.error("CheapShark hız sınırı (429): %s mağazasında duruldu; %d sn soğuma, sonra sonraki mağaza.",
                              s.get("storeName"), self.cooldown)
                    self._sleep(self.cooldown)
                    continue
                log.error("CheapShark/%s atlandı: %s", s.get("storeName"), exc)       # diğer hata: sonraki mağaza

    def _store(self, sid: str, sname: str, limit: int) -> Iterator[RawOffer]:
        seen: Set[str] = set()
        st = {"got": 0, "requests": 0}
        for lo, hi in PRICE_BANDS:
            for sort, desc in SORTS:
                full = False                                   # bu sorgu 3000'lik sınıra dayandı mı
                new_in_pass = 0
                for page in range(MAX_PAGES + 1):
                    if st["requests"] >= REQUESTS_PER_STORE:
                        log.warning("CheapShark/%s: istek bütçesi doldu (%d fiyat)", sname, st["got"])
                        return
                    st["requests"] += 1
                    try:
                        deals = self.http.get_json(f"{BASE}/deals", {
                            "storeID": sid, "pageSize": self.page_size, "pageNumber": page, "onSale": 0,
                            "lowerPrice": lo, "upperPrice": hi, "sortBy": sort, "desc": desc})
                    except WebError as exc:
                        if exc.status == 400 and page > 0:     # sayfa sınırı
                            full = True
                            break
                        raise
                    if not isinstance(deals, list) or not deals:
                        break
                    for d in deals:
                        key = str(d.get("dealID") or d.get("gameID") or d.get("title"))
                        if key in seen:
                            continue
                        seen.add(key)
                        try:
                            price, regular = float(d["salePrice"]), float(d["normalPrice"])
                        except (KeyError, TypeError, ValueError):
                            continue
                        if not d.get("title") or price <= 0:
                            continue
                        app = d.get("steamAppID")
                        new_in_pass += 1
                        st["got"] += 1
                        yield RawOffer(
                            title=str(d["title"]), store_slug=norm(sname), shop_id=SHOP_ID_BASE + int(sid),
                            shop_title=sname, price=price, regular=max(regular, price), currency="USD",
                            url=f"https://www.cheapshark.com/redirect?dealID={d.get('dealID', '')}",
                            steam_app_id=int(app) if str(app or "").isdigit() else None,
                            image=str(d.get("thumb") or "") or None)
                        if limit and st["got"] >= limit:
                            log.info("CheapShark/%s: %d fiyat (hedefe ulaştı)", sname, st["got"])
                            return
                    if len(deals) < self.page_size:
                        break
                    if page == MAX_PAGES:
                        full = True
                # aralık 3000'e dayanmadıysa tamamı alındı: diğer sıralamalara gerek yok.
                # Dayandıysa sonraki sıralama farklı ürünler getirir; yeni ürün azalırsa bırak.
                if not full or new_in_pass < 0.15 * self.page_size * 5:
                    break
        log.info("CheapShark/%s: %d fiyat", sname, st["got"])
