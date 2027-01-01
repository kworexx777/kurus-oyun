"""E-pin ürün kataloğu ve başlık çözümleyici.

Bir mağaza başlığından ("Valorant 1000 VP TR", "Roblox 800 Robux Gift Card") ürünü ve miktarı çıkarır.
Yeni oyun eklemek için kod değiştirmeye gerek yok: data/epin_urunler.json içine ekleyin:
    [{"slug": "brawl_stars", "name": "Brawl Stars Elmas", "short": "Elmas", "emoji": "⭐",
      "game_re": "brawl stars", "unit_re": "gems?|elmas"}]
"""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

log = logging.getLogger("oyunfiyat.epin")


@dataclass(frozen=True)
class Product:
    slug: str
    name: str            # sitede görünen ad
    short: str           # birim kısaltması (VP, UC ...)
    emoji: str
    game_re: str         # başlıkta oyunu tanıyan regex (küçük harf, aksansız)
    unit_re: str         # miktarın yanındaki birim sözcüğü (regex)
    cat: str = "mobil"   # mobil | pc | mmo | kart   (sitedeki kategori sekmesi)
    kind: str = "bakiye" # bakiye: oyun içi para (birim fiyat karşılaştırılır) | kart: TL değerli hediye kodu (indirim % gösterilir)
    denoms: Tuple[int, ...] = ()   # doluysa yalnızca bu miktarlar kabul edilir (hediye kartı nominalleri; yanlış eşleşmeyi önler)


_NOM = (10, 15, 20, 25, 30, 40, 50, 60, 75, 100, 150, 200, 250, 300, 400, 500, 750, 1000, 1500, 2000, 2500, 3000, 5000)

BUILTIN: List[Product] = [
    Product("valorant", "Valorant Points", "VP", "🎯", r"valorant", r"vp|valorant points?|points?", "pc"),
    Product("lol", "League of Legends RP", "RP", "⚔️", r"league of legends|\blol\b", r"rp|riot points?", "pc"),
    Product("roblox", "Roblox Robux", "Robux", "🧱", r"roblox|robux", r"robux|rbx", "pc"),
    Product("pubg_mobile", "PUBG Mobile UC", "UC", "🪖", r"pubg", r"uc|unknown cash", "mobil"),
    Product("pubg_pc", "PUBG PC G-Coin", "G-Coin", "🔫", r"pubg", r"g-? ?coins?", "pc"),
    Product("free_fire", "Free Fire Elmas", "Elmas", "🔥", r"free ?fire", r"diamonds?|elmas", "mobil"),
    Product("mobile_legends", "Mobile Legends Elmas", "Elmas", "🗡️", r"mobile legends|mlbb", r"diamonds?|elmas", "mobil"),
    Product("wild_rift", "Wild Rift Vahşi Çekirdek", "Çekirdek", "🐉", r"wild rift", r"wild cores?|vahsi cekirdek(?:ler)?|cekirdek", "mobil"),
    Product("genshin", "Genshin Impact Kristal", "Kristal", "🌌", r"genshin", r"genesis crystals?|crystals?|kristal", "pc"),
    Product("fortnite", "Fortnite V-Bucks", "V-Bucks", "🛡️", r"fortnite|v-? ?bucks", r"v-? ?bucks|v-? ?papel", "pc"),
    Product("cod_mobile", "Call of Duty Mobile CP", "CP", "🎖️", r"call of duty mobile|cod mobile|codm", r"cp|cod points?", "mobil"),
    Product("brawl_stars", "Brawl Stars Elmas", "Elmas", "⭐", r"brawl stars", r"gems?|elmas", "mobil"),
    Product("clash_of_clans", "Clash of Clans Elmas", "Elmas", "🏰", r"clash of clans|\bcoc\b", r"gems?|elmas|yesil tas", "mobil"),
    Product("clash_royale", "Clash Royale Elmas", "Elmas", "👑", r"clash royale", r"gems?|elmas", "mobil"),
    Product("honor_of_kings", "Honor of Kings Token", "Token", "🛡", r"honor of kings|\bhok\b", r"tokens?", "mobil"),
    Product("whiteout_survival", "Whiteout Survival Frost Star", "Frost Star", "❄️", r"whiteout", r"frost stars?|ayaz yildizi|gems?|elmas|diamonds?", "mobil"),
    Product("lords_mobile", "Lords Mobile Elmas", "Elmas", "🏯", r"lords mobile", r"gems?|elmas", "mobil"),
    Product("metin2", "Metin2 Ejder Parası", "EP", "🐲", r"metin ?2(?!\d)", r"ep|ejder(?:ha)? parasi|dragon coins?", "mmo"),
    Product("rise_online", "Rise Online World Cash", "Cash", "⚜️", r"rise online", r"cash|world cash", "mmo"),
    Product("black_desert", "Black Desert A-Coin", "A-Coin", "🏜️", r"black desert", r"a-? ?coins?|acoin", "mmo"),
    Product("apex", "Apex Legends Coins", "Coins", "🦅", r"apex", r"coins?|apex coins?", "pc"),
    Product("ea_fc", "EA SPORTS FC Points", "FC Points", "⚽", r"ea sports fc|\bea fc\b|\bfc ?2\d\b", r"fc points?|points?", "pc"),
    Product("minecraft", "Minecraft Minecoins", "Minecoins", "⛏️", r"minecraft", r"minecoins?", "pc"),
    Product("delta_force", "Delta Force Coins (Steam)", "Coins", "🎖", r"delta force", r"delta coins?|coins?", "pc"),
    Product("delta_force_mobile", "Delta Force Coins (Garena)", "Coins", "🎖", r"delta force", r"delta coins?|coins?", "mobil"),
    Product("zula", "Zula Altın", "Altın", "🪙", r"\bzula\b", r"altin|gold", "pc"),
    Product("wolfteam", "Wolfteam Nakit", "Nakit", "🐺", r"wolf ?team", r"nakit|cash|wolf ?coins?", "pc"),
    Product("steam_cuzdan", "Steam Cüzdan Kodu", "TL", "♨️", r"steam (?:cuzdan|wallet|gift)", r"tl|try", "kart", "kart", _NOM),
    Product("google_play", "Google Play Hediye Kodu", "TL", "▶️", r"google play", r"tl|try", "kart", "kart", _NOM),
    Product("playstation", "PlayStation Store Kartı", "TL", "🎮", r"playstation|\bpsn\b", r"tl|try", "kart", "kart", _NOM),
    Product("xbox", "Xbox Hediye Kartı", "TL", "🟩", r"xbox", r"tl|try", "kart", "kart", _NOM),
    Product("app_store", "App Store & iTunes Kartı", "TL", "🍎", r"app store|itunes", r"tl|try", "kart", "kart", _NOM),
    Product("razer_gold", "Razer Gold", "TL", "🐍", r"razer gold", r"tl|try", "kart", "kart", _NOM),
]

# Sıra önemli: "Avrupa (TR hesapta çalışmaz)" gibi başlıklarda yabancı bölge TR'den önce yakalanır.
REGIONS: List[Tuple[str, str]] = [
    ("EU", r"\b(?:eu|euw|eune|europe|avrupa|euro?)\b|\u20ac"),
    ("NA", r"\b(?:na|us|usa|usd|north america|amerika)\b|\$"),
    ("Diğer", r"\b(?:rusya|russia|rub|idr|endonezya|indonesia|brezilya|brazil|hindistan|india|inr|filipin\w*|philippines?|phl|ksa|sar|riyal|ru|cis|bdt|almanya|germany|poland|polonya|kuveyt|dinar\w*|singapur|malezya|myr|mena|asya|asia|uk|gbp|tayland|thailand|thb|vietnam|japonya|japan|kore|korea|kanada|canada|avustralya|australia|meksika|mexico|suudi\w*|birlesik arap\w*)\b"),
    ("Global", r"\b(?:global|worldwide|dunya|all regions?|tum bolgeler)\b"),
    ("TR", r"\b(?:tr|try|turkiye|turkey|turk)\b"),
]
# Bakiye olmayan ya da miktarı bakiye fiyatıyla karşılaştırılamayan ürünler (hesap ilanı, bilet, ilk yükleme kampanyası, bakiye alım)
NOT_BALANCE = re.compile(r"\b(?:hesap(?:lar)?|account|random|ilan|pass|bilet\w*|weekly|haftalik|aylik|monthly|skin|bundle|ilk yukleme|ilk (?:id|kez|alim)|first (?:top|re)|safak kristali|nadir kostum|"
                         r"kupon\w*|siteye sat|bize sat|kac tl|basina|= ?\d)")


_BALANCE = (("Google Play", re.compile(r"google play")), ("App Store", re.compile(r"app(?:le)? store|itunes")))


def store_balance(kind: str, title: str) -> str:
    """Oyun paketi diye satılan ama mağaza bakiyesi olarak teslim edilen ürün: hangi mağazanın bakiyesi (değilse '')."""
    t = fold(title) if kind != "kart" else ""
    return next((name for name, pat in _BALANCE if pat.search(t)), "")


def fold(text: str) -> str:
    """Küçük harf + aksansız (ı->i, ü->u ...). Regex'ler bu biçime göre yazılır."""
    t = unicodedata.normalize("NFKD", (text or "").replace("İ", "i").replace("ı", "i")).lower()
    return "".join(c for c in t if not unicodedata.combining(c))


def parse_amount(s: str) -> Optional[int]:
    """'1.380' / '1,380' / '11000' -> int. Ondalıklı sayı miktar sayılmaz (None)."""
    s = s.strip().strip(".,")
    if not s or not s[0].isdigit():
        return None
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", s):
        return int(re.sub(r"[.,]", "", s))
    if s.isdigit():
        return int(s)
    return None


_NUM = r"\d[\d.,]*"


def load_products(extra_path: Optional[Path] = None) -> Dict[str, Product]:
    prods = {p.slug: p for p in BUILTIN}
    if extra_path and Path(extra_path).is_file():
        try:
            for d in json.loads(Path(extra_path).read_text(encoding="utf-8")):
                p = Product(str(d["slug"]), str(d["name"]), str(d.get("short") or d["name"]), str(d.get("emoji") or "🎮"),
                            str(d["game_re"]), str(d["unit_re"]), str(d.get("cat") or "mobil"), str(d.get("kind") or "bakiye"),
                            tuple(int(x) for x in d.get("denoms") or ()))
                re.compile(p.game_re), re.compile(p.unit_re)
                prods[p.slug] = p
        except (OSError, ValueError, KeyError, TypeError, re.error) as exc:
            log.warning("data/epin_urunler.json okunamadı (yerleşik ürünlerle devam): %s", exc)
    return prods


# Bakiyesi hesabın bölgesine kilitli oyunlar: "Global" paket Türkiye hesabında çalışmaz (Dijipin, VatanGame, Kabasakal ürün açıklamaları).
# Hediye kartları da (kind="kart") ülkeye kilitlidir. Diğerlerinde (PUBG Mobile, Roblox, Genshin ...) "Global" paket Türkiye'de de geçerlidir.
REGION_LOCKED = frozenset({"valorant", "lol", "wild_rift", "mobile_legends", "free_fire"})
_TR_EU = re.compile(r"\b(?:tr\s*[/&+-]?\s*eu|eu\s*[/&+-]?\s*tr)\b")          # Free Fire: Türkiye ve Avrupa aynı paketi kullanır
_DOUBLE = re.compile(r"(?<!\d)(\d+)\s*\+\s*\1(?!\d)")                         # Mobile Legends 50+50: hesap başına bir kez alınan ilk yükleme
FREE_FIRE_TR_PACKS = frozenset({125, 263, 663, 1350, 2750})                    # "TR/EU" etiketli kod paketleri


def offer_region(product: str, kind: str, title: str, url: str, page_region: str = "", default: str = "") -> str:
    """Teklifin geçerli olduğu bölge. Başlıkta ya da adreste yazan bölge, sayfaya elle verilen bölgeden önce gelir."""
    for reg in (detect_region(title), *(url_region(u) for u in url.split())):
        if reg == "Global" and product not in REGION_LOCKED and kind != "kart":
            return "TR"
        if reg and reg != "TR":
            return reg
    if detect_region(title) == "TR":
        return "TR"
    return page_region or default


def region_unsure(product: str, amount: int, title: str, url: str) -> bool:
    """Free Fire: başlıkta/adreste Türkiye yazmıyor ve miktar Türkiye paketlerinden değil -> hangi bölge olduğu belli değil."""
    if product != "free_fire" or amount in FREE_FIRE_TR_PACKS:
        return False
    return "TR" not in (detect_region(title), *(detect_region(_path_words(u)) for u in url.split()))


def detect_region(title: str, default: str = "") -> str:
    t = fold(title)
    if _TR_EU.search(t):
        return "TR"
    for name, pat in REGIONS:
        if re.search(pat, t):
            return name
    return default


def _path_words(url: str) -> str:
    """Adresin sunucu ve dil bölümü atılmış hali, sözcüklere ayrılmış."""
    return re.sub(r"[-_/.]+", " ", re.sub(r"^https?://[^/]+/(?:(?:tr|en|tr-tr|en-us)/)?", "", url or "", flags=re.I))


def url_region(url: str) -> str:
    """Adresinde başka bölge yazan sayfa (…-vp-tayland, …-kanada-vp): başlıkta yazmasa da TR sayılmaz. Bilgi yoksa ''."""
    reg = detect_region(_path_words(url))
    return "" if reg == "TR" else reg


def _amount_for(t: str, unit_re: str) -> Optional[int]:
    # "300+25 uc" (bonus dahil toplam) / "1000 vp" / "vp 1000"
    m = re.search(rf"(?<![\w.,])({_NUM})\s*\+\s*({_NUM})\s*(?:{unit_re})\b", t)
    if m:
        a, b = parse_amount(m.group(1)), parse_amount(m.group(2))
        if a and b:
            return a + b
    m = re.search(rf"(?<![\w.,])({_NUM})\s*(?:{unit_re})\b", t)
    if m:
        return parse_amount(m.group(1))
    m = re.search(rf"\b(?:{unit_re})\s*[:\-]?\s*({_NUM})(?![\w.,]*\s*(?:tl|try|usd|eur|euro|gbp|\u20ac|\$|\u00a3|\u20ba))", t)
    if m:
        return parse_amount(m.group(1))
    return None


# Aynı adla satılan ama birbirinin yerine geçmeyen sürümler: Garena kodu Steam sürümünde çalışmaz
_GARENA = re.compile(r"\bgarena\b|\be-?pin\b")


def _edition(p: Product, text: str, products: Dict[str, Product]) -> Product:
    return products.get("delta_force_mobile", p) if p.slug == "delta_force" and _GARENA.search(text) else p


def classify(title: str, products: Dict[str, Product], hint: Optional[str] = None) -> Optional[Tuple[Product, int]]:
    """(ürün, miktar) ya da None. `hint`: sayfa zaten tek ürüne aitse başlıkta oyun adı aranmaz."""
    t = fold(title)
    if NOT_BALANCE.search(t) or (re.search(r"mobile legends|mlbb|elmas", t) and _DOUBLE.search(t)):
        return None
    if hint:
        p = products.get(hint)
        cands = [p] if p else []
        if p and not re.search(p.game_re, t) and any(re.search(o.game_re, t) for o in products.values() if o is not p):
            return None                                      # sayfadaki "benzer ürünler" kutusu: başka oyunun kartı
    else:
        cands = [p for p in products.values() if re.search(p.game_re, t)]
    for p in cands:
        amt = _amount_for(t, p.unit_re) or _amount_for(re.sub(rf"(?:{p.game_re})(?:\s+mobile?)?", " ", t), p.unit_re)     # "60 PUBG Mobil UC"
        if amt and 5 <= amt <= 1_000_000 and (not p.denoms or amt in p.denoms):
            return _edition(p, t, products), amt
    return None


def signature(products: Dict[str, Product]) -> str:
    """Ürün kataloğunun parmak izi: katalog değişince mağaza sayfaları yeniden keşfedilir."""
    import hashlib
    return hashlib.sha1("|".join(sorted(f"{p.slug}:{p.game_re}:{p.unit_re}" for p in products.values())).encode()).hexdigest()[:10]
