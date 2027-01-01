"""Eneba - doğrudan site okuma. probe ile doğrulandı: liste sayfasına gömülü veriden TL fiyat, stok ve Türkiye bilgisi okunuyor.
Mağaza oyun dışı ürünler (top-up, hediye kartı, abonelik) ve konsol anahtarları da satar; accept() bunları eler.
"""
import json
import re

from providers._html import HtmlStoreProvider

_NOT_PC = re.compile(r"\b(xbox|playstation|ps[345]|psn|nintendo|switch|eshop|game ?pass|gift ?card|top ?up|"
                     r"subscription|membership|v-?bucks|robux|coins?|points|credits?|wallet|prepaid|"
                     r"dlcs?|season pass|expansion pass|soundtrack|add-?ons?|"
                     r"mobile|uc|diamonds?|gems?|crystals?|live gold|ea play|ubisoft\+|twitch prime|nitro|netflix|spotify|(?:steam |pc )?accounts?|steam gift)\b", re.I)


class EnebaProvider(HtmlStoreProvider):
    slug, name, shop_id = "eneba", "Eneba", 1204
    base_url = "https://www.eneba.com"
    list_urls = ("https://www.eneba.com/store/pc-game-keys?page={page}",)     # /store/all artık boş dönüyor; bu liste en popüler anahtardan başlar
    product_re = r"eneba\.com/[a-z0-9-]+-[a-z0-9-]{4,}/?$"
    default_currency = "TRY"
    first_page = 1
    max_pages = 4000
    # /store/all sayfa derinliğini sınırlıyorsa daha fazla oyun için ek listeler gezilir. Her ek liste, ana listede zaten görülen ürünleri
    # atlar; yeni ürün vermeyen (desteklenmeyen parametre / aynı liste) tek istekle bırakılır, yani yanlış tahmin zarar vermez.
    max_category_listings = 25
    SORT_PARAMS = ("sortBy=POPULARITY_DESC", "sortBy=PRICE_ASC", "sortBy=PRICE_DESC", "sortBy=RELEASE_DATE_DESC",
                   "sortBy=NAME_ASC", "sort=name", "sort=price_asc", "sort=price_desc", "sort=newest", "sort=popularity")
    max_sort_variants = len(SORT_PARAMS)
    min_interval = 2.0              # 0.9 sn'de her sayfada 429 verdi; hız çarpanı uygulanmaz
    no_scale = True
    http_deadline = True            # 429 beklemeleri de süre sınırına dahil (yoksa 8 dk'lık sınır 11 dk'ya uzuyordu); sonraki tur kaldığı listeden sürer
    rate_limit_wait = 30.0          # 30/60/90/120 sn bekler
    http_retries = 4
    cooldown_waits = (90.0, 180.0, 300.0)    # bunlar da biterse sayfa atlanır, tarama DURMAZ; 429 yedikçe istek aralığı 3 kata kadar açılır
    max_failed_pages = 4
    # Oyun olmayan kategoriler (e-gift-cards 360+ sayfa, software 70+ sayfa) taramanın çoğunu yiyordu; gezilmez.
    exclude_listing_re = (r"gift|card|software|xbox|playstation|psn|nintendo|switch|subscri|prepaid|top-?up|wallet|game-?pass|"
                          r"mobile|currency|v-?bucks|robux|roblox|membership|ea-play|ubisoft-plus|netflix|spotify|nitro|vpn|antivirus|office|windows")
    time_budget = 20 * 60.0         # config.json > time_budgets_min / quick_time_budgets_min ile ezilir (tam 20 dk, hızlı 8 dk)

    # Sitedeki kategorileri keşfetmek yerine sadece oyun kategorileri gezilir: keşif dlcs (150+ sayfa DLC), esim, game-points,
    # refund, tek tek ürün sayfaları gibi oyun olmayan listeleri de getiriyordu.
    GAME_CATEGORIES = ("store/steam-games", "store/games-under-10", "store/upcoming-games")

    def _category_templates(self, main_tpl: str):
        return [f"{self.base_url}/{c}?page={{page}}" for c in self.GAME_CATEGORIES]

    def _sort_templates(self, main_tpl: str):
        """Eneba listeleri ~50 sayfada kesiliyor; farklı sıralamalar farklı ürünler getirir. Hem /store/all hem pc-game-keys için."""
        out = list(super()._sort_templates(main_tpl))
        pc = f"{self.base_url}/store/pc-game-keys?page={{page}}"
        out += super()._sort_templates(pc)
        return out

    def parse_page(self, markup):
        """Sayfaya gömülü veri: ürünün bölgesi, `countryInclusive` (Türkiye'de etkinleşir mi), stok ve TL fiyat."""
        m = re.search(r'id="__APOLLO_STATE__"[^>]*>(.*?)</script>', markup, re.S)
        if not m:
            return []
        state, cards = json.loads(m.group(1)), []
        for key, p in state.items():
            if not key.startswith("Product::") or not p.get("name") or not p.get("slug"):
                continue
            auction = state.get((p.get("cheapestAuction") or {}).get("__ref") or "", {})
            money = auction.get('promotionalPrice({"currency":"TRY"})') or auction.get('price({"currency":"TRY"})') or {}
            url = f"{self.base_url}/{p['slug']}"
            ok = bool(p.get("countryInclusive"))
            stock = bool(money.get("amount") and auction.get("isInStock") and auction.get("isAddableToCart"))
            self.verdicts[url] = (ok, stock)
            price = (money.get("amount") or 0) / 100
            regular = ((auction.get('msrp({"currency":"TRY"})') or {}).get("amount") or 0) / 100
            cards.append({"title": p["name"], "price": price, "regular": max(regular, price), "currency": "TRY", "url": url,
                          "image": (p.get('cover({"width":300})') or {}).get("src"), "skip": not (ok and stock)})
        return cards

    def accept(self, title: str) -> bool:
        return not _NOT_PC.search(title)
