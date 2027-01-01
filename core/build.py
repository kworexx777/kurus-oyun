"""Statik yayın klasörü: web/ + data/*.json + robots.txt + sitemap.xml (+ hosting için _headers)."""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from typing import Optional
from xml.sax.saxutils import escape

from core.config import ROOT, Settings

PRIVATE = {"filter_overrides.json", "title_aliases.json", "scheduler.json", "status.json",
           "epin_manuel.json", "epin_magazalar.json", "epin_urunler.json", "epin_gorseller.json", "epin_gecmis_demo.json", "epin_saglik.json", "tarama_durumu.json",
           "epin_emin_olunmayan.json", "yetiskin_engel.json", "aciklama_tr.json", "bulut_onceki.json"}     # sitede gerekmeyen dosyalar
PRIVATE_ENDS = ("_durum.json", "_adult.json", "_imlec.json", "_turkish.json", "_cache.json")
MAX_SITEMAP_URLS = 45000                                                       # sitemap sınırı 50.000


PROTECTED = ("web", "data", "core", "providers", "tests", "logs", "docs", ".github", "epin", "katalog", "bulut")


# Paylaşım zip'ine ve GitHub'a girenler (izin listesi: yeni bir önbellek dosyası yanlışlıkla paylaşılmasın)
SHARE_DIRS = ("core", "providers", "epin", "web", "tests", "docs", ".github", "bulut")
SHARE_FILES = ("main.py", "README.md", "calistir.bat", "config.json", "requirements.txt", ".gitignore")
SHARE_DATA = ("epin_magazalar.json", "epin_urunler.json", "epin_gorseller.json", "title_aliases.json", "filter_overrides.json", "yetiskin_engel.json")
SKIP_ENDS = (".pyc", ".log", ".tmp", ".lock", ".db", ".db-wal", ".db-shm", ".zip", ".bak")


def make_package(out: Path, root: Path = ROOT, site_data: bool = False) -> tuple:
    """Paylaşım zip'i. Döner: (dosya sayısı, sıkıştırılmamış bayt, zip baytı). site_data=True: hazır site verisi de girer (veritabanı asla)."""
    import zipfile
    files = [root / f for f in SHARE_FILES] + [root / "data" / f for f in SHARE_DATA]
    for d in SHARE_DIRS:
        files += sorted((root / d).rglob("*"))
    if site_data:
        files += [f for f in sorted((root / "data").rglob("*.json")) if f.name not in PRIVATE
                  and not f.name.endswith(PRIVATE_ENDS) and not f.name.startswith("prices")]
    files = [f for f in files if f.is_file() and "__pycache__" not in f.parts and not f.name.endswith(SKIP_ENDS)]
    tmp = out.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in files:
            z.write(f, "KurusOyun/" + f.relative_to(root).as_posix())
    tmp.replace(out)
    return len(files), sum(f.stat().st_size for f in files), out.stat().st_size


def _check_out_dir(out: Path, root: Path) -> None:
    """`build --out` klasörü silinip yeniden oluşturulur; yanlışlıkla proje klasörünü (veritabanı dahil) silmesin."""
    o, r = out.resolve(), Path(root).resolve()
    if o == r or o in r.parents:
        raise ValueError(f"--out proje klasörünü ({r}) veya onu içeren bir klasörü gösteriyor; silinirdi. Örn. --out dist kullanın.")
    if r in o.parents and o.relative_to(r).parts[0] in PROTECTED:
        raise ValueError(f"--out proje içinde korunan bir klasörü ({o.relative_to(r).parts[0]}) gösteriyor. Örn. --out dist kullanın.")
    if o.exists() and not o.is_dir():
        raise ValueError(f"--out bir klasör değil: {o}")
    if o.exists() and any(o.iterdir()) and not (o / "web").is_dir() and not (o / "index.html").exists():
        raise ValueError(f"--out ({o}) dolu ve daha önce `build` ile üretilmiş gibi görünmüyor; silinmedi. Boş/yeni bir klasör verin.")


def build_site(settings: Settings, out: Path, site_url: str = "", root: Path = ROOT) -> int:
    out = Path(out)
    _check_out_dir(out, root)
    if out.exists():
        shutil.rmtree(out)
    n = 0
    shutil.copytree(root / "web", out / "web")
    page = out / "web" / "hakkinda.html"
    mail = settings.contact_email.strip()
    contact = f'<a href="mailto:{escape(mail)}">{escape(mail)}</a>' if mail else "İletişim e-postası henüz eklenmedi (config.json &gt; contact_email)."
    page.write_text(page.read_text(encoding="utf-8").replace("[[ILETISIM]]", contact), encoding="utf-8")
    (out / "data").mkdir(parents=True)
    data = root / "data"
    for f in data.rglob("*.json"):
        if f.name in PRIVATE or f.name.endswith(PRIVATE_ENDS) or f.name.startswith("prices"):      # prices_N.json: site okumaz
            continue
        if f.name == "epin.json":                              # DEMO (uydurma) e-pin verisi yayına çıkmasın
            try:
                if json.loads(f.read_text(encoding="utf-8")).get("demo"):
                    continue
            except (OSError, ValueError):
                continue
        dest = out / "data" / f.relative_to(data)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, dest)
    base = (site_url or "").rstrip("/")
    lost = out / "web" / "404.html"                          # barındırma kök 404.html arar; yollar mutlak olmalı
    if lost.exists():
        prefix = urlparse(base).path.rstrip("/") + "/web/"
        (out / "404.html").write_text(re.sub(r'(href|src)="(?!https?:|#|mailto:|/)', rf'\1="{prefix}', lost.read_text(encoding="utf-8")), encoding="utf-8")
    (out / "index.html").write_text('<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=web/index.html">'
                                    '<link rel="canonical" href="%s/web/index.html"><a href="web/index.html">Kuruş Oyun</a>' % base, encoding="utf-8")
    (out / "robots.txt").write_text("User-agent: *\nAllow: /\nDisallow: /web/go.html\n"
                                    + (f"Sitemap: {base}/sitemap.xml\n" if base else ""), encoding="utf-8")
    (out / "_headers").write_text(
        "/*\n  X-Content-Type-Options: nosniff\n  Referrer-Policy: strict-origin-when-cross-origin\n  X-Frame-Options: SAMEORIGIN\n"
        "/data/*\n  Cache-Control: public, max-age=300\n/web/*\n  Cache-Control: public, max-age=600\n", encoding="utf-8")
    if base:
        urls = [f"{base}/web/index.html", f"{base}/web/epin.html", f"{base}/web/hakkinda.html", f"{base}/web/gizlilik.html", f"{base}/web/cerez.html"]
        try:
            rows = []                                          # arama dizini popülerlik sıralı (sınır aşılırsa az bilinenler kırpılır)
            for cf in sorted((out / "data").glob("arama*.json"), key=lambda p: int(p.stem[6:] or 0)):
                rows += json.loads(cf.read_text(encoding="utf-8")).get("games", [])
            urls += [f"{base}/web/game.html?id={escape(r[0])}" for r in rows[:MAX_SITEMAP_URLS]]
        except (OSError, ValueError, KeyError):
            pass
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        body = "".join(f"<url><loc>{u}</loc><lastmod>{today}</lastmod></url>" for u in urls)
        (out / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                         + body + "</urlset>", encoding="utf-8")
    for _ in out.rglob("*"):
        n += 1
    return n
