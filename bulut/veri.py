"""Bulut taramasının taşınan verisi: veritabanı + çekicilerin hatırladıkları tek dosyada (GitHub sürüm dosyası) saklanır.

  python bulut/veri.py paketle veri.tar.gz     data/ -> dosya (tarama bozuk bittiyse paketlemez, hata verir)
  python bulut/veri.py ac veri.tar.gz          dosya -> data/
"""
import json
import sqlite3
import sys
import tarfile
import tempfile
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
URETILEN = ("arama", "prices", "vitrin")                    # her taramada yeniden yazılır, taşınmaz
EN_AZ_ORAN = 0.85


def oyun_sayisi() -> int:
    return int(json.loads((DATA / "meta.json").read_text(encoding="utf-8"))["game_count"])


def paketle(hedef: Path) -> None:
    onceki = DATA / "bulut_onceki.json"
    simdi = oyun_sayisi()
    eski = json.loads(onceki.read_text(encoding="utf-8"))["oyun"] if onceki.exists() else simdi
    if simdi < eski * EN_AZ_ORAN:
        sys.exit(f"DURDURULDU: sitedeki oyun sayısı {eski} -> {simdi} düştü. Veri kaydedilmedi, site eski hâlinde kalıyor.")
    onceki.write_text(json.dumps({"oyun": simdi}), encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        kopya = Path(tmp) / "oyunfiyat.db"
        a, b = sqlite3.connect(DATA / "oyunfiyat.db"), sqlite3.connect(kopya)
        a.backup(b)
        if b.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            sys.exit("DURDURULDU: veritabanı bozuk, veri kaydedilmedi.")
        b.execute("PRAGMA journal_mode=DELETE")
        a.close()
        b.close()
        with tarfile.open(hedef, "w:gz", compresslevel=6) as t:
            t.add(kopya, "oyunfiyat.db")
            for f in sorted(DATA.glob("*.json")):
                if not f.name.startswith(URETILEN):
                    t.add(f, f.name)
    print(f"{hedef}: {simdi} oyun, {hedef.stat().st_size / 1e6:.1f} MB")


def ac(kaynak: Path) -> None:
    DATA.mkdir(exist_ok=True)
    with tarfile.open(kaynak) as t:
        for m in t.getmembers():
            if not m.isfile() or "/" in m.name or "\\" in m.name or m.name.startswith("."):
                sys.exit(f"Beklenmeyen dosya adı: {m.name}")
        for m in t.getmembers():
            (DATA / m.name).write_bytes(t.extractfile(m).read())
    print(f"{kaynak} açıldı")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("paketle", "ac"):
        sys.exit(__doc__)
    {"paketle": paketle, "ac": ac}[sys.argv[1]](Path(sys.argv[2]))
