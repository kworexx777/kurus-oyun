import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from core.storage import Storage
from core.config import Settings as Config

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
log = logging.getLogger("bilgiler")

USER_AGENT = "KurusOyun/2.0 (oyun fiyat karsilastirma botu)"

# ---- Hız ayarları ----
WORKERS = 4            # aynı anda kaç istek yürüsün
MIN_INTERVAL = 1.6     # iki istek arası en az bekleme (sn), tüm iş parçacıkları için ortak
                       # Steam yaklaşık 5 dakikada 200 isteğe izin veriyor: 300 / 200 = 1.5 sn.
                       # 429 hâlâ alırsan 2.0 yap.
RETRY_429 = 3          # 429 gelirse kaç kez bekleyip tekrar denesin
BACKOFF_429 = 120      # ilk bekleme (sn), her denemede katlanır (120 -> 240 -> 480)
                       # Steam'in sınır penceresi 5 dk olduğu için kısa beklemeler işe yaramaz.

_rate_lock = threading.Lock()
_next_slot = 0.0
_stop = threading.Event()


def _wait_turn():
    """Tüm iş parçacıklarını MIN_INTERVAL aralığıyla sıraya dizer.
    Durdurma istenirse (Ctrl+C) bekleme hemen biter. Durduruldu ise True döner."""
    global _next_slot
    with _rate_lock:
        now = time.monotonic()
        slot = max(now, _next_slot)
        _next_slot = slot + MIN_INTERVAL
    delay = slot - now
    if delay > 0:
        _stop.wait(delay)  # time.sleep yerine: durdurulunca anında uyanır
    return _stop.is_set()


def _penalty(seconds):
    """429 sonrası bütün iş parçacıklarını birlikte bekletir."""
    global _next_slot
    with _rate_lock:
        _next_slot = max(_next_slot, time.monotonic() + seconds)


def fetch_json(url, timeout=20):
    """(durum_kodu, json_veya_None, retry_after_veya_None) döner."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8")), None
    except urllib.error.HTTPError as e:
        retry_after = None
        try:
            ra = e.headers.get("Retry-After")
            if ra:
                retry_after = int(ra)
        except Exception:
            pass
        return e.code, None, retry_after


def fetch_app(app_id):
    """Bir oyunu indirir. 429'da bekleyip tekrar dener. (app_id, durum, veri) döner."""
    url = f"https://store.steampowered.com/api/appdetails?appids={app_id}&l=turkish"
    for attempt in range(RETRY_429 + 1):
        if _stop.is_set():
            return app_id, -1, None
        if _wait_turn():  # sırada beklerken durdurulduysa istek atma
            return app_id, -1, None
        try:
            status, data, retry_after = fetch_json(url)
        except Exception as e:
            log.warning(f"AppID {app_id}: bağlantı hatası ({e})")
            return app_id, 0, None
        if status != 429:
            return app_id, status, data
        if attempt == RETRY_429:
            break
        wait = max(BACKOFF_429 * (2 ** attempt), retry_after or 0)
        log.warning(f"429 alındı, {wait} sn bekleniyor... (AppID {app_id}, deneme {attempt + 1}/{RETRY_429})")
        _penalty(wait)
    return app_id, 429, None


def refine(app_id, game_data):
    # Boyut optimizasyonu ve katalog.js / game.html uyumlu alanlar
    return {
        "steam_appid": app_id,
        "bulunamadi": False,
        "kisa_aciklama": game_data.get("short_description"),
        "aciklama": game_data.get("detailed_description"),
        "kapak": game_data.get("header_image"),
        "turler": [g.get("description") for g in game_data.get("genres", [])],
        "kategoriler": [c.get("description") for c in game_data.get("categories", [])],
        "ekran_goruntuleri": [s.get("path_thumbnail") for s in game_data.get("screenshots", [])[:4]],
        "cikis_tarihi": (game_data.get("release_date") or {}).get("date"),
        "yapimcilar": game_data.get("developers", []),
        "yayincilar": game_data.get("publishers", []),
        "metacritic": (game_data.get("metacritic") or {}).get("score"),
    }


def main():
    config = Config()
    storage = Storage(Path(config.db_path))
    count = skipped = 0

    try:
        log.info("Steam oyun detayları toplanıyor...")
        app_ids = storage.details_candidates(limit=2000, refresh_days=30)

        if not app_ids:
            log.info("Güncellenecek yeni oyun detayı bulunamadı.")
        else:
            total = len(app_ids)
            log.info(f"{total} oyun için detaylar çekilecek ({WORKERS} paralel, ~{60 / MIN_INTERVAL:.0f} istek/dk, "
                     f"tahmini ~{total * MIN_INTERVAL / 60:.0f} dk).")
            started = time.monotonic()
            done = 0

            pool = ThreadPoolExecutor(max_workers=WORKERS)
            futures = [pool.submit(fetch_app, a) for a in app_ids]
            try:
                for fut in as_completed(futures):
                    app_id, status, data = fut.result()
                    done += 1

                    if status == 429:
                        log.error("Steam sürekli 429 veriyor. Durduruluyor; 5-10 dk bekleyip tekrar çalıştır "
                                  "(gerekirse MIN_INTERVAL = 2.0 yap).")
                        break
                    if status == -1:
                        continue

                    # Veritabanı ve dosya yazımı yalnızca ana iş parçacığında
                    if status == 200 and data:
                        entry = data.get(str(app_id))
                        if entry and entry.get("success"):
                            refined = refine(app_id, entry["data"])
                            storage.save_details(app_id, refined)

                            sub_dir = f"katalog/{app_id % 100:02d}"
                            os.makedirs(sub_dir, exist_ok=True)
                            with open(f"{sub_dir}/{app_id}.json", "w", encoding="utf-8") as f:
                                json.dump(refined, f, ensure_ascii=False, separators=(",", ":"))
                            count += 1
                        else:
                            # Steam "bu oyun yok / mağaza sayfası kapalı" dedi
                            storage.save_details(app_id, None)
                            skipped += 1
                    else:
                        log.warning(f"AppID {app_id}: beklenmeyen yanıt (HTTP {status}), atlandı.")

                    if done % 50 == 0 or done == total:
                        gecen = time.monotonic() - started
                        kalan = gecen / done * (total - done)
                        log.info(f"[{done}/{total}] kaydedilen: {count}, boş: {skipped} | kalan ~{kalan / 60:.1f} dk")
            except KeyboardInterrupt:
                log.warning("Kullanıcı durdurdu.")
            finally:
                _stop.set()
                pool.shutdown(wait=False, cancel_futures=True)

        log.info(f"İşlem tamamlandı. Toplam {count} oyun detayı katalog klasörüne işlendi.")
    finally:
        storage.close()


if __name__ == "__main__":
    main()