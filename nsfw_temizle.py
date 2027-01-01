#!/usr/bin/env python3
"""Pornografik / +18 oyunları veritabanından siler."""
from __future__ import annotations

import argparse
import re
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

KESIN_KOKLER = [
    r"hentai", r"milf", r"porn", r"futanari", r"nsfw", r"bdsm",
    r"ecchi", r"boobs", r"tits", r"slut", r"whore", r"orgy",
    r"onlyfans", r"playboy", r"erotic", r"lewd", r"fetish",
    r"waifu.*sex", r"sex.*waifu"
]

TAM_KELIMELER = [
    r"xxx", r"sex", r"sexual", r"nudes?", r"nudity", r"naked", r"nudist",
    r"stripper", r"strip\s*poker", r"uncensored", r"busty", r"undress\w*",
    r"pantsu", r"hooker", r"escort", r"fuck\w*", r"cum", r"horny", r"kinky",
    r"18\+", r"adult\s*only", r"incest", r"sensual", r"seduc\w*", r"naughty",
    r"harem\s*(?:sex|hentai)"
]

BEYAZ_LISTE = [
    "sexy brutale", "sex education", "sussex", "essex",
    "middlesex", "sextant", "cucumber", "milford heaven",
]

_RE_KOK = re.compile(r"(?:" + "|".join(KESIN_KOKLER) + r")", re.IGNORECASE)
_RE_TAM = re.compile(r"(?<![a-z0-9])(?:" + "|".join(TAM_KELIMELER) + r")(?![a-z0-9])", re.IGNORECASE)


def porno_mu(baslik: str) -> bool:
    t = (baslik or "").lower()
    if any(b in t for b in BEYAZ_LISTE):
        return False
    return bool(_RE_KOK.search(t) or _RE_TAM.search(t))


def _kolonlar(conn: sqlite3.Connection, tablo: str) -> list[str]:
    return [r[1] for r in conn.execute(f'PRAGMA table_info("{tablo}")')]


def _bul(conn: sqlite3.Connection):
    kol = _kolonlar(conn, "games")
    pk = [r[1] for r in conn.execute('PRAGMA table_info("games")') if r[5]]
    idk = pk[0] if pk else ("id" if "id" in kol else kol[0])
    baslik = "title" if "title" in kol else next((c for c in kol if "title" in c or "name" in c), None)
    adult = "adult" if "adult" in kol else None
    if not baslik:
        raise RuntimeError("games tablosunda başlık kolonu bulunamadı: " + ", ".join(kol))
    return idk, baslik, adult


def hedefler(conn: sqlite3.Connection):
    idk, baslik, adult = _bul(conn)
    sorgu = f'SELECT "{idk}", "{baslik}"' + (f', "{adult}"' if adult else "") + " FROM games"
    bulunan = []
    for satir in conn.execute(sorgu):
        gid, ad = satir[0], satir[1]
        isaretli = bool(satir[2]) if adult else False
        if isaretli or porno_mu(ad):
            bulunan.append((gid, ad, "+18 işaretli" if isaretli else "anahtar kelime"))
    return idk, bulunan


def temizle_conn(conn: sqlite3.Connection, uygula: bool = True, ekrana_yaz: bool = False) -> int:
    idk, bulunan = hedefler(conn)
    if ekrana_yaz:
        for gid, ad, neden in bulunan[:200]:
            print(f"  [{neden}] {ad}")
        if len(bulunan) > 200:
            print(f"  ... ve {len(bulunan) - 200} tane daha")
    if not bulunan or not uygula:
        return len(bulunan)

    ids = [b[0] for b in bulunan]
    tablolar = [
        r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    ]
    for i in range(0, len(ids), 500):
        parca = ids[i:i + 500]
        ph = ",".join("?" * len(parca))
        for t in tablolar:
            if t == "games":
                continue
            kol = _kolonlar(conn, t)
            for k in ("game_id", "gid"):
                if k in kol:
                    try:
                        conn.execute(f'DELETE FROM "{t}" WHERE "{k}" IN ({ph})', parca)
                    except sqlite3.Error:
                        pass
                    break
        conn.execute(f'DELETE FROM games WHERE "{idk}" IN ({ph})', parca)
    conn.commit()
    return len(bulunan)


def _db_bul() -> Path | None:
    """data/ içindeki veya ana dizindeki .db/.sqlite dosyasını otomatik bulur."""
    varsayilan = Path("data/oyunfiyat.db")
    if varsayilan.exists():
        return varsayilan
    for klasor in (Path("data"), Path(".")):
        if klasor.exists():
            dosyalar = sorted(klasor.glob("*.db")) + sorted(klasor.glob("*.sqlite*"))
            if dosyalar:
                return dosyalar[0]
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=None, help="veritabanı yolu")
    ap.add_argument("--uygula", action="store_true", help="gerçekten sil")
    ap.add_argument("--yedeksiz", action="store_true", help="yedek almadan sil")
    a = ap.parse_args()

    db = Path(a.db) if a.db else _db_bul()
    if not db or not db.exists():
        print("Veritabanı dosyası bulunamadı!", file=sys.stderr)
        return 2

    print("Kullanılan veritabanı:", db)

    if a.uygula and not a.yedeksiz:
        yedek = db.with_name(f"{db.stem}_yedek_{datetime.now():%Y%m%d_%H%M%S}{db.suffix}")
        shutil.copy2(db, yedek)
        print("Yedek alındı:", yedek)

    conn = sqlite3.connect(db)
    try:
        n = temizle_conn(conn, uygula=a.uygula, ekrana_yaz=True)
    finally:
        conn.close()

    print(f"\nToplam {n} oyun {'silindi' if a.uygula else 'silinecek (önizleme)'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
