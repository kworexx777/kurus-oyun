"""Ubisoft Store (Türkiye) - resmi mağaza, TL fiyat.

Ürün adresleri mağazanın ana sayfası, oyun ve çok satanlar sayfaları ile kendi site haritasından alınır. Ürünlerin çoğu artık
www.ubisoft.com'daki oyun sayfasına yönleniyor; o sayfa oyunun bütün sürümlerini fiyatıyla verir. Kalanlar eski mağaza sayfasındadır.

store.ubisoft.com robots.txt ile istekler arasında 10 saniye istiyor, www.ubisoft.com istemiyor. Bu yüzden hangi ürünün hangi oyun
sayfasına gittiği `data/ubisoft_durum.json` dosyasında saklanır: sonraki taramalar doğrudan www.ubisoft.com'u okur (~4 dk; adresler
ilk kez öğrenilirken ~25 dk). İki sunucu aynı anda, her biri kendi hız sınırıyla okunur.
"""
import html
import json
import logging
import re
import threading
from pathlib import Path

from core.webhttp import WebError, WebHttp
from providers._html import HTML_HEADERS
from providers.base import BaseProvider, RawOffer

log = logging.getLogger("oyunfiyat.ubisoft")
BASE = "https://store.ubisoft.com"
PRODUCT = re.compile(r'(?:store\.ubisoft\.com)?/tr/([^/?#"<\s]+/[0-9a-f]{16,}\.html)')
SKIP = re.compile(r"pack|credits|season-pass|year-\d+-pass|battle-pass|currency|dlc|expansion", re.I)
RECORD = re.compile(r'"simpleProductName":"(?P<name>[^"]+)","editionName":"(?P<edition>[^"]*)"[^{}]*?"platform":"pcdl"[^{}]*?"productTypeDetail":"games",'
                    r'"availability":"(?P<stock>[^"]*)"[^{}]*?"unitSalePrice":(?P<price>[\d.]+),"originalUnitSalePrice":(?P<regular>[\d.]+)')


def read_product(markup: str):
    """(ad, fiyat, eski fiyat, stokta) ya da None: sayfada PC oyunu fiyatı yok."""
    m = RECORD.search(html.unescape(markup))
    if not m or '"currency":"TRY"' not in html.unescape(markup):
        return None
    edition = m["edition"].strip()
    title = m["name"].strip() + ("" if edition.lower() in ("", "standard edition", "standard") or edition.lower() in m["name"].lower() else " " + edition)
    price = float(m["price"])
    return title, price, max(price, float(m["regular"])), m["stock"] == "available"


GAME_PAGE = re.compile(r'https://www\.ubisoft\.com/[a-z-]+/games/([a-z0-9-]+)')
UUID = r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
EDITION = re.compile(r'\["(' + UUID + r')",\{"subscriptionOfferIds":(.*?)"editionTitle":"((?:[^"\\]|\\.)*)"\}\]', re.S)
PRICING = re.compile(r'\["(' + UUID + r')",\{"basePrice":([\d.]+)[^{}]*?"salePrice":([\d.]+|null)[^{}]*?"currency":"([A-Z]{3})"')
PLAIN_EDITIONS = ("", "standard edition", "standard")


def _text(value: str) -> str:
    try:
        value = json.loads(f'"{value}"')
    except ValueError:
        pass
    return re.sub(r"\s+", " ", html.unescape(value).replace("FARCRY", "Far Cry")).strip()


def _with_edition(game: str, edition: str) -> str:
    return game if edition.lower() in PLAIN_EDITIONS or edition.lower() in game.lower() else f"{game} {edition}"


def read_game_page(markup: str):
    """www.ubisoft.com oyun sayfası: [(ad, fiyat, eski fiyat)]. Sayfa Türkiye için değilse ya da fiyat TL değilse None."""
    t = html.unescape(markup).replace('\\"', '"')
    if '"country":"TR"' not in t:
        return None
    prices = {m[1]: m for m in PRICING.finditer(t)}
    out = []
    for uid, info, edition in EDITION.findall(t):
        p, name = prices.get(uid), re.search(r'"gameTitle":"((?:[^"\\]|\\.)*)"', info)
        if (not p or p[4] != "TRY" or not name or '"id":"pcdl"' not in info or '"productType":"GAME"' not in info
                or '"isAvailable":true' not in info or '"isComingSoon":true' in info):
            continue
        base = float(p[2])
        price = base if p[3] == "null" else float(p[3])
        if price > 0:
            out.append((_with_edition(_text(name[1]), _text(edition)), price, max(base, price)))
    return out


class UbisoftProvider(BaseProvider):
    slug, name, shop_id = "ubisoft", "Ubisoft Store", 62
    min_interval = 10.0
    no_scale = True
    max_products = 220
    state_path = None                 # main.py: data/ubisoft_durum.json

    def __init__(self, http=None) -> None:
        super().__init__(http)
        self.web = http or WebHttp(min_interval=1.5, scalable=False)

    def _get(self, url: str) -> str:
        return self.http.get_text(url, headers=HTML_HEADERS)

    def _products(self):
        found = {}
        for path in ("/tr/home", "/tr/games", "/tr/category-best-sellers", "/tr/sitemap_0.xml"):
            try:
                for p in PRODUCT.findall(self._get(BASE + path)):
                    if not SKIP.search(p):
                        found.setdefault(p.rsplit("/", 1)[1], p)
            except WebError as exc:
                self.incomplete = True
                log.info("ubisoft: %s okunamadı: %s", path, exc)
        return list(found.values())[: self.max_products]

    def _load(self) -> dict:
        try:
            return {str(k): str(v) for k, v in json.loads(Path(self.state_path).read_text(encoding="utf-8")).items()}
        except (OSError, ValueError, TypeError, AttributeError):
            return {}

    def _save(self, pages: dict) -> None:
        try:
            if self.state_path:
                Path(self.state_path).write_text(json.dumps(pages, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
        except OSError as exc:
            log.warning("ubisoft: adres listesi yazılamadı: %s", exc)

    def _offer(self, title, price, regular, url) -> RawOffer:
        return RawOffer(title=title, store_slug=self.slug, shop_id=self.shop_id, shop_title=self.name, price=price, regular=regular,
                        currency="TRY", url=url)

    def _read_games(self, games: list, out: list, gone: set, stop: threading.Event) -> None:
        """Adresi bilinen oyun sayfalarını okur (ayrı iş parçacığı)."""
        failed = 0
        for game in games:
            if stop.is_set() or failed >= 5:
                self.incomplete = True
                return
            url = f"https://www.ubisoft.com/en-gb/games/{game}"
            try:
                items = read_game_page(self.web.get_text(url, headers=HTML_HEADERS))
                failed = 0
            except WebError as exc:
                if exc.status in (404, 410):
                    gone.add(game)
                else:
                    failed += 1
                    self.incomplete = True
                continue
            except Exception as exc:  # noqa: BLE001 - tek sayfa taramayı durdurmasın
                log.warning("ubisoft: %s okunamadı: %s", url, exc)
                self.incomplete = True
                continue
            if items is None:
                self.incomplete = True                         # Türkiye fiyatı değil (sayfa bağlanan ülkeye göre gelir): gerisi okunmaz, eski fiyat silinmez
                log.info("ubisoft: oyun sayfaları Türkiye fiyatı göstermiyor, atlandı")
                return
            out += [self._offer(*item, url) for item in items]

    def fetch(self, limit: int):
        pages = self._load()
        known = list(dict.fromkeys(pages.values()))
        results, gone, stop, done = [], set(), threading.Event(), set(known)
        reader = threading.Thread(target=self._read_games, args=(known, results, gone, stop), daemon=True, name="ubisoft-oyun")
        reader.start()
        got = failed = 0
        try:
            products = self._products()
            for path in products:
                key = path.rsplit("/", 1)[1]
                if key in pages:
                    continue
                if failed >= 5:
                    self.incomplete = True
                    break
                url = f"{BASE}/tr/{path}"
                try:
                    markup = self._get(url)
                    failed = 0
                except WebError as exc:
                    failed += exc.status not in (404, 410)
                    continue
                item = read_product(markup)
                offers = [self._offer(item[0], item[1], item[2], url)] if item and item[3] and item[1] > 0 else []
                canonical = None if item else re.search(r'"url":"' + GAME_PAGE.pattern, html.unescape(markup).replace('\\"', '"'))
                if canonical:
                    game = canonical[1]
                    items = read_game_page(markup)
                    pages[key] = game
                    self._save(pages)                          # tarama yarıda kalırsa öğrenilen adresler kaybolmasın
                    if items is None:
                        self.incomplete = True
                        continue
                    if game in done:
                        continue
                    done.add(game)
                    offers = [self._offer(*i, f"https://www.ubisoft.com/en-gb/games/{game}") for i in items]
                for offer in offers:
                    yield offer
                    got += 1
                    if limit and got >= limit:
                        return
            reader.join()
            if gone:                                           # kaldırılan oyun sayfası: ürün sonraki taramada mağazadan yeniden aranır
                self._save({k: g for k, g in pages.items() if g not in gone})
            for offer in results:
                yield offer
                got += 1
                if limit and got >= limit:
                    return
            log.info("ubisoft: %d ürün, %d oyun sayfası, %d teklif okundu", len(products), len(done), got)
        finally:
            stop.set()
