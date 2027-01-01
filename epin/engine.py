"""E-pin motoru: kaynaklardan fiyat topla -> TL'ye çevir -> ürün/miktar bazında grupla -> data/epin.json yaz."""
from __future__ import annotations

import json
import logging
import os
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from core.config import ROOT
from core.currency import CurrencyConverter, FXError

from .catalog import Product, load_products, signature
from . import health as _health
from . import history as _hist
from .quality import NOT_BUYABLE, REASONS, flag_offers, rank_of as _rank
from . import sources as _sources
from .sources import EpinOffer, HtmlSource, ManualSource, is_challenge, short_error

log = logging.getLogger("oyunfiyat.epin")

STALE_DAYS = 14            # bundan eski (elle girilmiş) fiyatlar siteye çıkmaz
MAX_PRICE_TRY = 50_000
FRESH_HOURS = 24           # bundan eski fiyat "en ucuz" seçilmez (sitede "eski fiyat" etiketiyle görünür)
CARRY_HOURS = 72           # mağaza bu turda okunamazsa son bilinen fiyatları en çok bu kadar saat gösterilir
DEFAULT_REGIONS = ["TR"]   # yalnızca Türkiye bölgesinde geçerli teklifler; data/epin_magazalar.json > "bolgeler" ile değişir
UNCERTAIN_MD = "epin_emin_olunmayan.md"


def paths(data_dir: Optional[Path] = None) -> Dict[str, Path]:
    d = Path(data_dir) if data_dir else ROOT / "data"
    return {"out": d / "epin.json", "manual": d / "epin_manuel.json", "stores": d / "epin_magazalar.json", "art": d / "epin_gorseller.json",
            "products": d / "epin_urunler.json", "history": d / "epin_gecmis.json",
            "history_demo": d / "epin_gecmis_demo.json", "health": d / "epin_saglik.json"}


def rank_of(o: Dict[str, Any], now: datetime) -> int:
    ts = _parse_ts(str(o.get("updated") or ""))
    if ts is not None and ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return _rank(o.get("stock"), (now - ts).total_seconds() / 3600 if ts else None, FRESH_HOURS)


def _parse_ts(s: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        try:
            return datetime.strptime(s[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            return None


def build_document(offers: Iterable[EpinOffer], products: Dict[str, Product], converter: Optional[CurrencyConverter],
                   *, demo: bool = False, now: Optional[datetime] = None, stale_days: int = STALE_DAYS,
                   history: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Saf fonksiyon (testlenebilir): teklif listesi -> site JSON'u."""
    now = now or datetime.now(timezone.utc)
    rejected: Counter = Counter()
    best: Dict[tuple, Dict[str, Any]] = {}
    usd_try = None
    for o in offers:
        ts = _parse_ts(o.updated) if o.updated else None
        if ts is not None:
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            if now - ts > timedelta(days=stale_days):
                rejected["eski"] += 1
                continue
        try:
            if o.currency in ("TRY", "TL"):
                price = round(o.price, 2)
                regular = round(o.regular, 2) if o.regular else price
            else:
                if converter is None:
                    raise FXError("kur yok")
                price, _ = converter.to_try(o.price, o.currency)
                regular = converter.to_try(o.regular, o.currency)[0] if o.regular else price
        except FXError:
            rejected["kursuz"] += 1
            continue
        if not (0 < price <= MAX_PRICE_TRY):
            rejected["saçma_fiyat"] += 1
            continue
        regular = max(regular, price)
        key = (o.product, o.amount, o.shop_slug, o.region, bool(o.unsure))     # emin olunmayan ucuz kod, kesin olanın yerine geçmesin
        cur = best.get(key)
        if cur and cur["price_try"] <= price:
            continue                                    # aynı mağaza + aynı bölge çift kayıt: ucuzu tut
        best[key] = {"product": o.product, "amount": o.amount, "shop": o.shop, "shop_slug": o.shop_slug,
                     "price_try": price, "regular_try": regular, "url": o.url, "region": o.region,
                     "updated": o.updated, "stock": o.stock, "note": o.note, **({"sus": o.unsure} if o.unsure else {})}
    flagged = flag_offers(best.values(), products)               # başka bölge/para birimi ya da okuma hatası gibi duranları işaretle
    shared: Dict[tuple, set] = defaultdict(set)                  # aynı adresi kullanan paketler: mağaza paket listesi açıyor
    for v in best.values():
        shared[(v["shop_slug"], v["url"])].add((v["product"], v["amount"]))
    uncertain = [{k: v[k] for k in ("product", "amount", "shop", "price_try", "url", "sus")} for v in best.values() if v.get("sus")]
    grouped: Dict[str, Dict[int, List[Dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for v in best.values():
        if v.get("sus"):
            continue                                             # fiyat listesine girmez, ayrı listelenir
        row = {k: v[k] for k in ("shop", "shop_slug", "price_try", "regular_try", "url", "region", "updated", "stock")}
        if v["note"]:
            row["note"] = v["note"]
        if len(shared[(v["shop_slug"], v["url"])]) > 1:
            row["liste"] = 1
        grouped[v["product"]].setdefault(v["amount"], []).append(row)
    out_products = []
    for slug, prod in products.items():
        if slug not in grouped:
            continue
        denoms = []
        for amount in sorted(grouped[slug]):
            offs = sorted(grouped[slug][amount], key=lambda x: (rank_of(x, now), x["price_try"]))   # alınabilir en ucuz ilk sırada
            d = {"amount": amount, "offers": offs}
            if history:
                today = now.strftime("%Y-%m-%d")
                hs = {}
                for reg in {o.get("region", "") for o in offs}:
                    ok = [o["price_try"] for o in offs if o.get("region", "") == reg and rank_of(o, now) < NOT_BUYABLE]
                    st = _hist.stats(history, _hist.key_of(slug, amount, reg), min(ok), today) if ok else None
                    if st:
                        hs[reg] = st
                if hs:
                    d["hist"] = hs
            denoms.append(d)
        out_products.append({"slug": slug, "name": prod.name, "short": prod.short, "emoji": prod.emoji, "cat": prod.cat,
                             "kind": prod.kind, "denoms": denoms})
    try:
        usd_try = converter.usd_try if converter is not None else None
    except Exception:  # noqa: BLE001
        usd_try = None
    shop_counts = Counter(v["shop"] for v in best.values())
    return {"updated": now.strftime("%Y-%m-%dT%H:%M:%S+00:00"), "demo": demo, "usd_try": usd_try,
            "stores": [{"shop": k, "offers": n} for k, n in shop_counts.most_common()],
            "offer_count": sum(len(d["offers"]) for p in out_products for d in p["denoms"]),
            "rejected": dict(rejected), "suspicious": flagged, "fresh_hours": FRESH_HOURS, "uncertain": uncertain, "products": out_products}


def previous_offers(path: Path, slugs: set, now: Optional[datetime] = None) -> List[EpinOffer]:
    """Bu turda okunamayan mağazaların son bilinen teklifleri (kendi eski güncelleme zamanlarıyla; "en ucuz" seçilmezler)."""
    now = now or datetime.now(timezone.utc)
    out: List[EpinOffer] = []
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("demo"):
            return out
        for p in doc["products"]:
            for d in p["denoms"]:
                for o in d["offers"]:
                    ts = _parse_ts(str(o.get("updated") or ""))
                    if o.get("shop_slug") in slugs and "stock" in o and ts and now - ts <= timedelta(hours=CARRY_HOURS):
                        out.append(EpinOffer(p["slug"], d["amount"], o["shop_slug"], o["shop"], o["price_try"], "TRY", o["url"],
                                             o.get("region", ""), o.get("regular_try"), o["updated"], o["stock"], o.get("note", "")))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return out


def load_art(path: Path) -> Dict[str, Dict[str, str]]:
    """Ürün kapak/banner adresleri (yayıncının kendi sunucusu; görsel indirilmez). https adresi ya da sitedeki img/ dosyası kabul edilir."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {slug: {k: a[k] for k in ("img", "hero") if str(a.get(k) or "").startswith(("https://", "img/"))} for slug, a in raw.items() if isinstance(a, dict)}
    for slug, art in out.items():                     # ürün tanıtımı ve ekran görüntüleri
        if isinstance(raw[slug].get("bilgi"), dict):
            art["bilgi"] = raw[slug]["bilgi"]
        foto = [f for f in raw[slug].get("foto") or [] if isinstance(f, list) and all(str(u).startswith("https://") for u in f)]
        if foto:
            art["foto"] = foto
    return out


def write_uncertain(path: Path, doc: Dict[str, Any], products: Dict[str, Product]) -> None:
    rows = sorted(doc["uncertain"], key=lambda r: (r["product"], r["shop"], r["amount"]))
    lines = ["# E-pin: emin olunmayan teklifler", "", f"{doc['updated']} - {len(rows)} teklif. Fiyat karşılaştırmasına ve \"en ucuz\" seçimine girmezler.", "",
             "| Ürün | Miktar | Mağaza | Fiyat | Neden | Link |", "|---|---:|---|---:|---|---|"]
    lines += [f"| {products[r['product']].name} | {r['amount']} | {r['shop']} | {r['price_try']:.2f} TL | {REASONS.get(r['sus'], r['sus'])} | {r['url']} |" for r in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_atomic(path: Path, doc: Dict[str, Any], indent: Optional[int] = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=indent, separators=None if indent else (",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def demo_offers() -> List[EpinOffer]:
    """Arayüzü denemek için UYDURMA fiyatlar. Çıktı `demo: true` işaretlenir ve `build` tarafından yayına alınmaz."""
    now = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
    shops = [("demo-a", "Demo Mağaza A", 1.00), ("demo-b", "Demo Mağaza B", 0.96), ("demo-c", "Demo Mağaza C", 1.04)]
    base = {"valorant": ([475, 1000, 2050, 3650, 5350], 0.42, "TR"), "roblox": ([400, 800, 1700, 4500], 0.36, "TR"),
            "pubg_mobile": ([60, 325, 660, 1800, 3850], 0.52, "TR"), "lol": ([575, 1380, 2800, 6500], 0.33, "TR"),
            "free_fire": ([100, 310, 520, 1060], 0.38, "TR"), "metin2": ([100, 500, 1000], 0.9, "TR"),
            "brawl_stars": ([30, 80, 170, 360], 1.9, "TR"), "mobile_legends": ([86, 172, 257, 706], 0.2, "TR")}
    out: List[EpinOffer] = []
    for prod, (amounts, per_unit, region) in base.items():
        for i, amount in enumerate(amounts):
            for slug, name, k in shops:
                bulk = 1 - 0.015 * i
                out.append(EpinOffer(prod, amount, slug, name, round(amount * per_unit * k * bulk, 2), "TRY",
                                     "https://example.com/", region, None, now, True))
    for prod, face in (("steam_cuzdan", [50, 100, 250, 500]), ("google_play", [25, 50, 100, 250]), ("playstation", [100, 250, 500])):
        for amount in face:
            for i, (slug, name, k) in enumerate(shops):
                out.append(EpinOffer(prod, amount, slug, name, round(amount * (0.93 + 0.03 * i), 2), "TRY",
                                     "https://example.com/", "TR", None, now, True))
    return out


def _load_cfg(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"stores": data}
    except (OSError, ValueError) as exc:
        log.warning("epin_magazalar.json okunamadı: %s", exc)
        return {"stores": []}


def _needs_autoconf(cfg: Dict[str, Any], force: bool, sig: str = "") -> bool:
    if not cfg.get("enabled") or not cfg.get("ana_sayfa") or cfg.get("otomatik") is False or cfg.get("sabit"):
        return False
    return bool(force or not cfg.get("pages") or (sig and cfg.get("urun_imza") != sig))   # katalog büyüdüyse yeni oyunlar için yeniden keşfet


def _scrape_store(cfg: Dict[str, Any], products: Dict[str, Product], http: Any, force: bool, allowed: Optional[List[str]] = None):
    """Tek mağaza: gerekirse sayfaları keşfet, sonra oku. (teklifler, rapor, yeni_sayfalar|None)"""
    slug = str(cfg.get("slug", "?"))
    offers: List[EpinOffer] = []
    err, src, new_pages, blocked, attempted = "", None, None, "", False
    try:
        every = list(cfg.get("pages") or [])
        if allowed and every:                             # daha önce bulunmuş EU/NA sayfalarını okuma
            cfg = {**cfg, "pages": [pg for pg in cfg["pages"] if not pg.get("region") or pg["region"] in allowed]}
        src = HtmlSource(cfg, products, http=http)
        src.tr_only = allowed == ["TR"]
        if _needs_autoconf(cfg, force, signature(products)):
            from .autoconf import discover_pages
            found = discover_pages(cfg, products, src.http, allowed)
            attempted = True
            old = [pg for pg in every if not force or {"kesin", "supheli"} & set(pg) or pg.get("region") not in (None, "", "TR")]      # --kur: liste baştan kurulur, elle konan işaretler kalır
            known = {pg["url"] for pg in old}
            new_pages = old + [pg for pg in found if pg["url"] not in known] if found else None
            if new_pages:
                cfg = {**cfg, "pages": [pg for pg in new_pages if not allowed or not pg.get("region") or pg["region"] in allowed]}
                src = HtmlSource(cfg, products, http=http)
                src.tr_only = allowed == ["TR"]
                log.info("[epin:%s] %d sayfa otomatik bulundu", slug, len(new_pages))
            else:
                err = "ürün sayfası bulunamadı (ana sayfa JavaScript ile çiziliyor ya da robot erişimini engelliyor olabilir)"
        for o in src.fetch():
            if allowed and o.region and o.region not in allowed:
                continue                                   # sayfadan okunan teklif başka bölgeye ait (örn. "Yalnızca Avrupa için")
            offers.append(o)
    except Exception as exc:  # noqa: BLE001 - bir mağaza çökerse diğerleri sürsün
        err = short_error(exc) if is_challenge(exc) or hasattr(exc, "status") else f"{type(exc).__name__}: {exc}"
        if is_challenge(exc):
            blocked = err
        log.error("[epin:%s] durdu: %s (o ana kadar %d teklif)", slug, err, len(offers))
    pages = getattr(src, "page_counts", []) if src else []
    rep = {"offers": len(offers), "error": err or getattr(src, "error", ""),
           "empty_pages": [u for u, c in pages if c == 0], "discovered": len(new_pages or []),
           "blocked": blocked or getattr(src, "blocked", ""), "attempted": attempted and not (blocked or err.startswith("ürün sayfası"))}
    return offers, rep, new_pages


def run(settings: Any, *, only: Optional[List[str]] = None, demo: bool = False, use_manual: bool = True,
        data_dir: Optional[Path] = None, http: Any = None, rediscover: bool = False, workers: int = 6) -> Dict[str, Any]:
    p = paths(data_dir)
    products = load_products(p["products"])
    offers: List[EpinOffer] = []
    report: Dict[str, Any] = {"stores": {}, "manual": 0, "manual_skipped": 0}
    health_rows: List[Dict[str, Any]] = []
    if demo:
        offers = demo_offers()
    else:
        if use_manual:
            ms = ManualSource(p["manual"], products)
            offers += ms.load()
            report["manual"], report["manual_skipped"] = len(offers), ms.skipped
        doc_cfg = _load_cfg(p["stores"]) if p["stores"].is_file() else {"stores": []}
        allowed = doc_cfg.get("bolgeler", DEFAULT_REGIONS) or None
        todo = [c for c in doc_cfg.get("stores", []) if c.get("enabled") and (not only or str(c.get("slug")) in only)]
        results: Dict[str, Any] = {}
        if todo:
            import threading
            _sources.STOP.clear()
            gate = threading.Semaphore(max(1, min(workers, len(todo))))

            save_lock = threading.Lock()
            sig_now = signature(products)

            def apply_result(c: Dict[str, Any], rep: Dict[str, Any], new_pages: Any) -> bool:
                """Mağaza sonucunu ayar dosyasına işler (bulunan sayfalar, engel). Değişiklik varsa True."""
                ch = False
                if new_pages:
                    c["pages"] = new_pages
                    c["kesfet"] = time.strftime("%Y-%m-%d", time.gmtime())
                    ch = True
                if rep.get("attempted") and c.get("urun_imza") != sig_now:
                    c["urun_imza"] = sig_now
                    ch = True
                if rep.get("blocked"):                    # korumalı siteye her çalıştırmada istek atma: kapat, nedenini yaz
                    c["enabled"] = False
                    c["engelli"] = f"{rep['blocked']} ({time.strftime('%Y-%m-%d', time.gmtime())}). Açmak için enabled:true yapın."
                    ch = True
                return ch

            def work(c: Dict[str, Any]) -> None:
                slug = str(c.get("slug", "?"))
                with gate:
                    try:
                        results[slug] = _scrape_store(c, products, http, rediscover, allowed)
                    except Exception as exc:  # noqa: BLE001
                        results[slug] = ([], {"offers": 0, "error": short_error(exc), "empty_pages": [], "discovered": 0, "blocked": "", "attempted": False}, None)
                    o, rep, new_pages = results[slug]
                    print(f"  [{len(results)}/{len(todo)}] {slug}: {len(o)} teklif"
                          + (f", {rep['discovered']} sayfa bulundu" if rep.get("discovered") else "")
                          + (f"  ({rep['blocked'] or rep['error']})" if (rep.get("blocked") or rep.get("error")) else ""), flush=True)
                    with save_lock:                       # Ctrl+C olsa bile bulunan sayfalar/engeller kaybolmasın
                        try:
                            if apply_result(c, rep, new_pages):
                                write_atomic(p["stores"], doc_cfg, indent=2)
                        except OSError as exc:
                            log.warning("epin_magazalar.json yazılamadı: %s", exc)

            threads = [threading.Thread(target=work, args=(c,), daemon=True, name="epin-" + str(c.get("slug"))) for c in todo]
            for t in threads:
                t.start()
            try:
                while any(t.is_alive() for t in threads):
                    time.sleep(0.2)                       # kısa aralıklı bekleme: Ctrl+C anında yakalanır
            except KeyboardInterrupt:
                _sources.STOP.set()                       # iş parçacıkları (daemon) bir sonraki sayfada durur; program hemen kapanır
                raise
        changed = False
        for c in doc_cfg.get("stores", []):
            slug = str(c.get("slug", "?"))
            if slug not in results:
                continue
            o, rep, new_pages = results[slug]
            offers += o
            report["stores"][slug] = rep
            changed = apply_result(c, rep, new_pages) or changed if todo else changed
        if changed:                                   # bulunan sayfalar bir sonraki çalıştırmada hazır olsun
            write_atomic(p["stores"], doc_cfg, indent=2)
        try:                                          # mağaza sağlığı: ayrıştırıcısı bozulan / engelli mağaza sitede görünsün
            reps = {slug: r[1] for slug, r in results.items()}
            h_hist = _health.load(p["health"])
            health_rows = _health.rows(doc_cfg.get("stores", []), reps, h_hist)
            if reps:
                _health.update(h_hist, reps, time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()))
                write_atomic(p["health"], h_hist)
        except OSError as exc:
            log.warning("mağaza sağlık kaydı yazılamadı: %s", exc)
        failed = {slug for slug, rep in report["stores"].items() if not rep.get("offers")}
        if only:
            failed |= {str(c.get("slug")) for c in doc_cfg.get("stores", []) if c.get("enabled") and str(c.get("slug")) not in only}
        offers += previous_offers(p["out"], failed)
    converter = None
    if any(o.currency not in ("TRY", "TL") for o in offers):
        converter = CurrencyConverter(            # kur ayarları oyun hattıyla aynı (main.build_converter)
            settings.path("fx_cache_path"), ttl_hours=settings.fx_ttl_hours,
            rate_field=settings.fx_rate_field, fallback_usd_try=settings.usd_try_fallback)
        try:
            converter.refresh()
        except FXError as exc:
            log.warning("Kur alınamadı; döviz cinsi e-pin fiyatları atlanacak: %s", exc)
    today = _hist.today_utc()
    if demo:                                          # uydurma geçmiş: gerçek geçmiş dosyasına dokunulmaz
        pre = build_document(offers, products, converter, demo=True)
        hist = _hist.demo_history(_hist.best_prices(pre), today)
    else:
        hist = _hist.load(p["history"])
    doc = build_document(offers, products, converter, demo=demo, history=hist)
    art = load_art(p["art"])
    for prod in doc["products"]:
        prod.update(art.get(prod["slug"], {}))
    doc["store_health"] = health_rows
    kept_old = False
    if not demo and doc["offer_count"] == 0 and p["out"].is_file():
        kept_old = True                    # hiç teklif okunamadı (ağ/engel): sitedeki eski fiyatları boşla ezme
        try:
            if json.loads(p["out"].read_text(encoding="utf-8")).get("demo"):
                kept_old = False           # eski dosya demo ise zaten değersiz
        except (OSError, ValueError):
            kept_old = False
    if not kept_old:
        write_atomic(p["out"], doc)
        try:
            if not demo:
                write_uncertain(p["out"].with_name(UNCERTAIN_MD), doc, products)
            if demo:
                write_atomic(p["history_demo"], hist)
            elif doc["offer_count"]:
                _hist.update(hist, doc, today)
                write_atomic(p["history"], hist)
        except OSError as exc:
            log.warning("fiyat geçmişi yazılamadı: %s", exc)
    report.update(kept_old=kept_old, offers=len(offers), saved=doc["offer_count"], products=len(doc["products"]),
                  rejected=doc["rejected"], uncertain=len(doc["uncertain"]), out=str(p["out"]), demo=demo)
    return report
