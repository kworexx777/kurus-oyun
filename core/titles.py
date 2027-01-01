"""Farklı mağazalardaki aynı oyunu eşleştirmek için başlık normalleştirme."""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from pathlib import Path
from typing import Dict, List, Tuple

_SYMBOLS = re.compile(r"[™®©℠]")
_NOISE = re.compile(r"\b(standard edition|standar[dt] sürüm\w*|pc|steam key|steam|global|digital download|"
                    r"(?:epic games|gog|gog\.com|ea app|origin|ubisoft connect|battle\.net|windows store|microsoft store) key|cd key)\b")
_EDITION = re.compile(
    r"\b(?:(?:standard|launch|day one) edition|"
    r"(?:rockstar games|rockstar|ubisoft|ea|bethesda|2k|xbox|epic games) launcher(?: key)?|launcher key)\b")
# İçeriği ya da oyunun kendisi farklı sürümler AYRI karttır: "BioShock Infinite" fiyatı "Complete Edition" fiyatıyla yarışamaz.
# Yazım farkları tek biçime iner ("Game of the Year Edition" = "GOTY"). Standart/ilk gün sürümü ve başlatıcı adı ise oyunun kendisidir.
_EDITION_NAMES = (
    (re.compile(r"\b(?:game of the year|goty)(?: edition)?\b"), "goty"),
    (re.compile(r"\b(?:digital )?deluxe(?: digital)? edition\b|\bdigital deluxe\b"), "deluxe"),
    (re.compile(r"\bpremium(?: online)? edition\b"), "premium"),
    (re.compile(r"\bdirector s? ?cut\b"), "directors cut"),
    (re.compile(r"\b(ultimate|gold|complete|definitive|special|enhanced|anniversary|legendary|collector s|extended) edition\b"), r"\1"),
)
# Kısa adı uzun ada bağlarken de aynı kural: "Home Design 3D" ile "Home Design 3D VR" aynı oyun değildir
DISTINCT = frozenset("goty deluxe premium directors ultimate gold complete definitive special enhanced anniversary legendary collector extended "
                     "vr lite dx redux classic remaster remastered remake remix collection trilogy bundle titans legacy next".split())
_ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10",
          "xi": "11", "xii": "12", "xiii": "13", "xiv": "14", "xv": "15", "xvi": "16"}
_EXTRA = re.compile(r"\b(?:base game|full game|pc game|digital code|digital download|download|for pc|windows|"
                    r"pre ?order|early access|multilingual|worldwide|steam gift|account|activation)\b")
# Anahtar satıcısının ürün adı ("Forest Steam Key GLOBAL"). Bölge, "key", "worldwide" gibi sözcükler yalnız burada ektir;
# mağazanın kendi oyun adında adın parçasıdır ("Master Key", "Worldwide Rush").
_KEY_TITLE = re.compile(r"\b(?:steam|gog|gog com|epic games|ea app|origin|ubisoft connect|uplay|battle net|windows store|microsoft store|xbox|"
                        r"rockstar games|launcher|cd|pc)\b.*\b(?:key|code|gift|account)\b|\bkey\b.*\b(?:global|europe|eu|row|turkey)\b")
_PLAIN_TAIL = re.compile(r"\s+(?:pc|eu|for pc|early access|standard edition|standar[dt] edition)\s*$")
_KEY_TAIL = re.compile(r"\s+(?:key|code)\s*$")
_REGION_TAIL = re.compile(r"\s+(?:europe|eu|row|us|na|rest of world|region free)\s*$")


# ---- Takma adlar: "GTA 5" = "Grand Theft Auto V" ----------------------------------------------
# Anahtar: başlığın BAŞINDAKİ kısaltma/takma ad (normalize edilmiş halde), değer: gerçek ad.
# Kendi eklerini kod değiştirmeden data/title_aliases.json içine yaz: {"gta sa": "grand theft auto san andreas"}
BUILTIN_ALIASES: Dict[str, str] = {
    # Rockstar / Valve / Activision / EA / Ubisoft
    "gta": "grand theft auto", "gta5": "grand theft auto 5", "gtav": "grand theft auto 5",
    "gta4": "grand theft auto 4", "gtaiv": "grand theft auto 4", "rdr": "red dead redemption", "rdr2": "red dead redemption 2",
    "csgo": "counter strike global offensive", "cs go": "counter strike global offensive", "cs2": "counter strike 2",
    "tf2": "team fortress 2", "hl": "half life", "hl2": "half life 2", "l4d": "left 4 dead", "l4d2": "left 4 dead 2",
    "cod": "call of duty", "cod bo6": "call of duty black ops 6", "cod bo7": "call of duty black ops 7", "bf1": "battlefield 1",
    "bf3": "battlefield 3", "bf4": "battlefield 4", "bf5": "battlefield 5", "bfv": "battlefield 5", "bf2042": "battlefield 2042",
    "fc 24": "ea sports fc 24", "fc 25": "ea sports fc 25", "fc 26": "ea sports fc 26", "nfs": "need for speed",
    "ac odyssey": "assassin s creed odyssey", "ac valhalla": "assassin s creed valhalla", "ac origins": "assassin s creed origins",
    "ac mirage": "assassin s creed mirage", "ac shadows": "assassin s creed shadows", "ow2": "overwatch 2",
    # RPG / aksiyon
    "tw3": "witcher 3 wild hunt", "cp2077": "cyberpunk 2077", "bg3": "baldur s gate 3", "poe": "path of exile", "poe2": "path of exile 2",
    "skyrim": "elder scrolls 5 skyrim", "tes5": "elder scrolls 5 skyrim", "oblivion": "elder scrolls 4 oblivion",
    "morrowind": "elder scrolls 3 morrowind", "fo3": "fallout 3", "fo4": "fallout 4", "fo76": "fallout 76",
    "fnv": "fallout new vegas", "fallout nv": "fallout new vegas", "kcd": "kingdom come deliverance", "kcd2": "kingdom come deliverance 2",
    "ds2": "dark souls 2", "ds3": "dark souls 3", "mhw": "monster hunter world", "mhr": "monster hunter rise",
    "mh wilds": "monster hunter wilds", "nms": "no man s sky", "bl2": "borderlands 2", "bl3": "borderlands 3",
    "dmc5": "devil may cry 5", "mgsv": "metal gear solid 5 the phantom pain", "kh3": "kingdom hearts 3", "ror2": "risk of rain 2",
    "sotr": "shadow of the tomb raider", "rotr": "rise of the tomb raider", "hzd": "horizon zero dawn", "hfw": "horizon forbidden west",
    "tlou": "last of us", "re2": "resident evil 2", "re3": "resident evil 3", "re4": "resident evil 4", "re7": "resident evil 7",
    "re village": "resident evil village", "p5": "persona 5", "p5r": "persona 5 royal", "p4g": "persona 4 golden",
    "ff7": "final fantasy 7", "ffvii": "final fantasy 7", "ff10": "final fantasy 10", "ffx": "final fantasy 10", "ff14": "final fantasy 14",
    "ffxiv": "final fantasy 14", "ff15": "final fantasy 15", "ffxv": "final fantasy 15", "ff16": "final fantasy 16", "ffxvi": "final fantasy 16",
    # dövüş / yarış / strateji
    "mk1": "mortal kombat 1", "mk11": "mortal kombat 11", "sf5": "street fighter 5", "sf6": "street fighter 6",
    "fh4": "forza horizon 4", "fh5": "forza horizon 5", "ets2": "euro truck simulator 2", "ats": "american truck simulator",
    "civ": "civilization", "hoi4": "hearts of iron 4", "eu4": "europa universalis 4", "ck2": "crusader kings 2", "ck3": "crusader kings 3",
    "vic3": "victoria 3",
}
ALIAS_FILE = Path(__file__).resolve().parent.parent / "data" / "title_aliases.json"
_aliases: List[Tuple[Tuple[str, ...], str]] = []
NEVER_MERGE: set = set()          # data/title_aliases.json > "ayir": otomatik alt başlık birleştirmesinden hariç tutulan adlar


def _base_normalize(title: str) -> str:
    t = unicodedata.normalize("NFKC", _SYMBOLS.sub("", title))   # NFKC ™ -> "TM" yapar, önce sil
    t = re.sub(r"\bsürümü\b", "edition", t.lower().replace("&", " and "))      # Epic ve Microsoft Türkçe yazıyor: "Legacy Sürümü"
    t = re.sub(r"\(.*?\)", lambda m: " " if _NOISE.fullmatch(m.group(0)[1:-1].strip()) else m.group(0), t)
    t = re.sub(r"[^\w]+", " ", t.replace("_", " "))
    key_title = _KEY_TITLE.search(t)
    if key_title:
        t = _NOISE.sub(" ", t)
    else:
        t = re.sub(r"\bstandar[dt] (?:edition|sürüm\w*)\b", " ", _PLAIN_TAIL.sub("", t))
    t = _EDITION.sub(" ", t)
    for pat, name in _EDITION_NAMES:
        t = pat.sub(name, t)
    t = re.sub(r"\s+", " ", t).strip()
    if key_title:
        t = _KEY_TAIL.sub("", _REGION_TAIL.sub("", t))
        t = re.sub(r"\s+", " ", _EXTRA.sub(" ", t)).strip()
    words = t.split(" ")
    # Roma rakamı -> rakam ("Grand Theft Auto V" = "... 5"); ilk kelime hariç ve en az bir kelimeden sonra
    words = [(_ROMAN.get(w, w) if i > 0 else w) for i, w in enumerate(words)]
    t = " ".join(words)
    # Tek sözcük kalacaksa "The" adın parçasıdır: "The Citadel" ile "CITADEL" ayrı oyunlar
    t = re.sub(r"^(?:the(?=\s+\S+\s+\S)|sid meier s|tom clancy s|marvel s|dc s)\s+", "", t.strip())
    return re.sub(r"\s+", " ", t).strip()


def _light(text: str) -> str:
    """Takma ad listesi için hafif normalleştirme (bölge eki kırpma yok: \"last of us\" -> \"last of\" olmasın)."""
    t = re.sub(r"[^\w]+", " ", unicodedata.normalize("NFKC", _SYMBOLS.sub("", text)).lower().replace("_", " ")).strip()
    words = [(_ROMAN.get(w, w) if i > 0 else w) for i, w in enumerate(t.split(" "))]
    return re.sub(r"^(?:the|sid meier s|tom clancy s|marvel s|dc s)\s+", "", " ".join(words))


def reload_aliases(path: Path = ALIAS_FILE) -> int:
    """Yerleşik + dosyadaki takma adları (yeniden) yükler; kayıtlı takma ad sayısını döndürür."""
    merged = dict(BUILTIN_ALIASES)
    NEVER_MERGE.clear()
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(data, dict):
            merged.update({str(k): str(v) for k, v in data.items() if isinstance(v, str) and not str(k).startswith("_")})
            for t in data.get("ayir", []) or []:
                NEVER_MERGE.add(re.sub(r"\s", "-", _light(str(t))))
    except (OSError, ValueError):
        pass
    items = []
    for k, v in merged.items():
        nk, nv = _light(k), _light(v)
        if nk and nv and nk != nv:
            items.append((tuple(nk.split(" ")), nv))
    items.sort(key=lambda kv: -len(kv[0]))          # en uzun takma ad önce
    _aliases[:] = items
    return len(items)


def _apply_aliases(t: str) -> str:
    words = t.split(" ")
    for key, canon in _aliases:
        if tuple(words[:len(key)]) == key:
            if t == canon or t.startswith(canon + " "):
                return t                              # zaten gerçek ad
            return (canon + " " + " ".join(words[len(key):])).strip()
    return t


def normalize_title(title: str) -> str:
    return _apply_aliases(_base_normalize(title))


def edition_of(title: str) -> frozenset:
    """Başlıktaki, oyunu farklı bir ürün yapan sözcükler ("Dishonored - Definitive Edition" -> {"definitive"})."""
    return frozenset(normalize_title(title).split(" ")) & DISTINCT


_ANY_EDITION = re.compile(r"-(?:goty|deluxe|premium|directors-cut|ultimate|gold|complete|definitive|special|enhanced|anniversary|legendary|collector-s|extended)(?=-|$)")


# Aynı adı taşıyan BAŞKA oyunun kartı: Steam'de ikinci oyun "d-calico-app123", başka mağazada "d-calico-baska"
OTHER_GAME = re.compile(r"-(?:app\d+|baska)$")


def base_id(game_id: str) -> str:
    """Sürüm sözcükleri atılmış kimlik (pornografik oyun listesi bütün sürümleri kapsasın)."""
    return _ANY_EDITION.sub("", OTHER_GAME.sub("", game_id))


def game_id_for(title: str) -> str:
    key = normalize_title(title)
    return "d-" + (re.sub(r"\s", "-", key)[:90] or "bos")


reload_aliases()
