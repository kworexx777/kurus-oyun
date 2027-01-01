"""SQLite depolama + web sitesinin okuyacağı JSON çıktısı."""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set

from . import bolge
from . import aciklama
from .details import normalize as normalize_details
from .site_data import attach_history, write_site_files
from .models import Game, Offer
from .titles import DISTINCT, NEVER_MERGE, OTHER_GAME, base_id, edition_of, game_id_for

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    id TEXT PRIMARY KEY,
    slug TEXT,
    title TEXT NOT NULL,
    type TEXT,
    mature INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT,
    steam_app_id INTEGER,
    image TEXT,
    turkish INTEGER NOT NULL DEFAULT 0,
    steam_rank INTEGER,
    reviews INTEGER
);
CREATE INDEX IF NOT EXISTS idx_games_title ON games(title COLLATE NOCASE);

CREATE TABLE IF NOT EXISTS offers (
    game_id TEXT NOT NULL,
    shop_id INTEGER NOT NULL,
    store_slug TEXT NOT NULL,
    shop_title TEXT,
    price_try REAL NOT NULL,
    regular_try REAL,
    cut INTEGER,
    url TEXT,
    voucher TEXT,
    orig_price REAL,
    currency TEXT,
    fx_rate REAL,
    drm TEXT,
    platforms TEXT,
    expiry TEXT,
    label TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (game_id, shop_id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_offers_price ON offers(game_id, price_try);
CREATE INDEX IF NOT EXISTS idx_offers_shop ON offers(shop_id, updated_at);

CREATE TABLE IF NOT EXISTS price_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id TEXT NOT NULL,
    shop_id INTEGER NOT NULL,
    price_try REAL NOT NULL,
    regular_try REAL,
    recorded_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_history ON price_history(game_id, shop_id, recorded_at);

CREATE TABLE IF NOT EXISTS deal_urls (
    deal_id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    resolved_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS game_details (
    steam_app_id INTEGER PRIMARY KEY,
    fetched_at TEXT NOT NULL,
    data TEXT                              -- JSON; NULL = Steam'de bulunamadı (refresh_days boyunca tekrar denenmez)
);

CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT,
    finished_at TEXT,
    summary TEXT
);
"""


_SEQUEL_WORDS = {"ii", "iii", "iv", "vi", "vii", "viii", "ix", "x", "remake", "remastered", "reborn", "origins", "primal"}
_DASH = re.compile(r"\s[-\u2013\u2014]\s")
_DEAL = re.compile(r"dealID=([^&#]+)")


def shard_of(game_id: str) -> str:
    """Oyun kimliğinden 00-ff arası sabit parça adı (FNV-1a; web/game.html aynı hesabı yapar)."""
    h = 0x811c9dc5
    for b in game_id.encode("utf-8"):
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return f"{h % 256:02x}"

log = logging.getLogger("oyunfiyat.storage")


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Storage:
    WAL = True
    CHUNK_GAMES = 15000          # main.py: config.json > export_chunk_games
    PRICE_CHUNKS = True          # main.py: config.json > export_price_chunks (prices_N.json; site bunları okumaz)
    FEATURED: tuple = ()         # main.py: config.json > one_cikanlar (vitrinde önce gösterilecek oyunların kimlikleri)
    REGION_CHECK = False         # main.py: açık; Türkiye'de çalıştığı doğrulanmayan anahtarlar siteye yazılmaz
    SLIM_EXPORT = False          # main.py: config.json > slim_export
    HISTORY_KEEP_DAYS = 120      # main.py: config.json > history_keep_days

    def __init__(self, db_path: Path, keep_history: bool = True) -> None:
        self.db_path = Path(db_path)
        self.keep_history = keep_history
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._closed = False
        self.conn = sqlite3.connect(str(self.db_path), timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self._add_columns("games", {"steam_app_id": "INTEGER", "image": "TEXT",
                                    "turkish": "INTEGER NOT NULL DEFAULT 0", "steam_rank": "INTEGER", "reviews": "INTEGER"})
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_games_turkish ON games(turkish) WHERE turkish = 1")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_games_app ON games(steam_app_id) WHERE steam_app_id IS NOT NULL")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_games_rank ON games(steam_rank) WHERE steam_rank IS NOT NULL")
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        # Eski DB'lerden migrate: offers tablosuna eksik kolonları ekle
        try:
            offer_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(offers)")}
            # Yeni şemada olmalı ama eksik olan kolonlar
            required_cols = {
                "orig_price": "REAL",
                "currency": "TEXT",
                "fx_rate": "REAL",
                "drm": "TEXT",
                "platforms": "TEXT",
                "expiry": "TEXT",
                "label": "TEXT",
            }
            missing = [c for c in required_cols if c not in offer_cols]
            if missing:
                # SQLite ALTER TABLE ADD COLUMN ile eksik kolonları ekle
                for col in missing:
                    self.conn.execute(f"ALTER TABLE offers ADD COLUMN {col} {required_cols[col]}")
                # Eski veriler için varsayılan değerler
                self.conn.execute("UPDATE offers SET drm = '[]' WHERE drm IS NULL")
                self.conn.execute("UPDATE offers SET platforms = '[]' WHERE platforms IS NULL")
        except sqlite3.Error:
            pass  # migration başarısazsa eski tablo kalır, upsert'te hata vermez
        self.conn.commit()

    def _add_columns(self, table: str, columns: Dict[str, str]) -> None:
        have = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
        for name, kind in columns.items():
            if name not in have:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")

    def __enter__(self) -> Storage:
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def close(self) -> None:
        if self._closed:
            return
        try:
            self.conn.commit()
            try:                                    # WAL dosyası büyüyüp kalmasın, sorgu planı istatistikleri tazelensin
                self.conn.execute("PRAGMA optimize")
                self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.OperationalError:
                pass                                # başka süreç okuyor: sonraki kapanışta yapılır
            self.conn.close()
        except sqlite3.Error:
            pass
        finally:
            self._closed = True

    def commit(self) -> None:
        if not self._closed:
            self.conn.commit()

    # ------------------------------------------------------------------
    def upsert_games(self, games: Iterable[Game]) -> None:
        now = utcnow()
        # REPLACE yerine UPSERT: Türkçe işareti gibi bu akışta bilinmeyen sütunlar her yazışta sıfırlanmasın
        self.conn.executemany(
            "INSERT INTO games (id, slug, title, type, mature, updated_at, steam_app_id, image, steam_rank, reviews) VALUES (?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET slug=excluded.slug, title=excluded.title, type=excluded.type, mature=excluded.mature, "
            "updated_at=excluded.updated_at, steam_app_id=COALESCE(excluded.steam_app_id, games.steam_app_id), image=COALESCE(excluded.image, games.image), "
            "steam_rank=COALESCE(excluded.steam_rank, games.steam_rank), reviews=COALESCE(excluded.reviews, games.reviews)",
            [(g.id, g.slug, g.title, g.type, int(g.mature), now, g.steam_app_id, g.image, g.rank, g.reviews) for g in games],
        )
        self.conn.commit()

    # ---- Steam oyun ayrıntıları ---------------------------------------------------
    def details_candidates(self, limit: int, refresh_days: int = 30, include_adult: bool = True) -> List[int]:
        """Ayrıntısı olmayan/eskimiş Steam oyunlarının AppID'leri; en popüler (yorum sırası) önce."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=refresh_days)).replace(microsecond=0).isoformat()
        rows = self.conn.execute(
            """SELECT g.steam_app_id app FROM games g
               LEFT JOIN game_details d ON d.steam_app_id = g.steam_app_id
               WHERE g.steam_app_id IS NOT NULL AND EXISTS (SELECT 1 FROM offers o WHERE o.game_id = g.id)
                 AND (d.steam_app_id IS NULL OR d.fetched_at < ?) AND (? = 1 OR g.mature = 0)
               GROUP BY g.steam_app_id
               ORDER BY MIN(g.steam_rank IS NULL), MIN(g.steam_rank), g.steam_app_id LIMIT ?""", (cutoff, int(include_adult), int(limit))).fetchall()
        return [int(r["app"]) for r in rows]

    def save_details(self, steam_app_id: int, data: Optional[Dict[str, Any]]) -> None:
        self.conn.execute("INSERT OR REPLACE INTO game_details (steam_app_id, fetched_at, data) VALUES (?,?,?)",
                          (int(steam_app_id), utcnow(), json.dumps(data, ensure_ascii=False, separators=(",", ":")) if data else None))

    def apply_turkish(self, steam_app_ids: Iterable[int]) -> int:
        """Steam'in Türkçe destekli listesine göre işaretler: listedeki AppID'li oyunlar 1, AppID'li diğerleri 0 olur.
        AppID'si olmayan (yalnız Epic/GOG) kartlara dokunulmaz. Eksiksiz toplanmış liste gerekir."""
        ids = sorted({int(i) for i in steam_app_ids})
        if not ids:
            return 0
        self.conn.execute("UPDATE games SET turkish = 0 WHERE steam_app_id IS NOT NULL AND turkish != 0")
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            self.conn.execute(f"UPDATE games SET turkish = 1 WHERE steam_app_id IN ({','.join('?' * len(chunk))})", chunk)
        self.conn.commit()
        return self.conn.execute("SELECT COUNT(*) FROM games WHERE turkish = 1").fetchone()[0]

    # ---- CheapShark yönlendirme adresleri (mağazanın gerçek adresi) -------------
    def get_deal_url(self, deal_id: str) -> Optional[str]:
        r = self.conn.execute("SELECT url FROM deal_urls WHERE deal_id=?", (deal_id,)).fetchone()
        return r["url"] if r else None

    def set_deal_url(self, deal_id: str, url: str) -> None:
        self.conn.execute("INSERT OR REPLACE INTO deal_urls (deal_id, url, resolved_at) VALUES (?,?,?)",
                          (deal_id, url, utcnow()))
        self.conn.commit()

    def unresolved_deals(self, limit: int) -> List[str]:
        """Çözülmemiş CheapShark fırsatları; ucuz/önde olanlar önce (oyunun en ucuz teklifi)."""
        rows = self.conn.execute(
            """SELECT o.url FROM offers o WHERE o.url LIKE '%cheapshark.com/redirect?dealID=%'
               ORDER BY o.price_try""").fetchall()
        out: List[str] = []
        for r in rows:
            m = _DEAL.search(r["url"])
            if m and not self.get_deal_url(m.group(1)):
                out.append(m.group(1))
                if len(out) >= limit:
                    break
        return out

    def _merge_card(self, old: str, new: str) -> None:
        """old kimlikli kartı new kimlikli kartın içine taşır (fiyatlar, geçmiş, görsel/AppID)."""
        target = self.conn.execute("SELECT 1 FROM games WHERE id=?", (new,)).fetchone()
        if target:
            self.conn.execute(
                "UPDATE games SET steam_app_id = COALESCE(steam_app_id, (SELECT steam_app_id FROM games WHERE id=?)), "
                "image = COALESCE(image, (SELECT image FROM games WHERE id=?)), "
                "steam_rank = MIN(COALESCE(steam_rank, 1000000000), COALESCE((SELECT steam_rank FROM games WHERE id=?), 1000000000)), "
                "reviews = MAX(COALESCE(reviews, 0), COALESCE((SELECT reviews FROM games WHERE id=?), 0)), "
                "mature = MAX(mature, COALESCE((SELECT mature FROM games WHERE id=?), 0)), "
                "turkish = MAX(turkish, COALESCE((SELECT turkish FROM games WHERE id=?), 0)) WHERE id=?", (old, old, old, old, old, old, new))
            self.conn.execute("DELETE FROM games WHERE id=?", (old,))
        else:
            self.conn.execute("UPDATE games SET id=? WHERE id=?", (new, old))
        for o in self.conn.execute("SELECT shop_id, price_try FROM offers WHERE game_id=?", (old,)).fetchall():
            ex = self.conn.execute("SELECT price_try FROM offers WHERE game_id=? AND shop_id=?", (new, o["shop_id"])).fetchone()
            if ex is None:
                self.conn.execute("UPDATE offers SET game_id=? WHERE game_id=? AND shop_id=?", (new, old, o["shop_id"]))
            elif o["price_try"] < ex["price_try"]:
                self.conn.execute("DELETE FROM offers WHERE game_id=? AND shop_id=?", (new, o["shop_id"]))
                self.conn.execute("UPDATE offers SET game_id=? WHERE game_id=? AND shop_id=?", (new, old, o["shop_id"]))
            else:
                self.conn.execute("DELETE FROM offers WHERE game_id=? AND shop_id=?", (old, o["shop_id"]))
        self.conn.execute("UPDATE price_history SET game_id=? WHERE game_id=?", (new, old))

    def regroup(self, trusted_shop_ids: Iterable[int] = (), fuzzy: bool = True) -> int:
        """Aynı oyunun farklı adlarla ayrı kartlara bölünmüş kayıtlarını tek kartta birleştirir. Birleştirilen sayı döner.

        1) Başlık kuralları: takma adlar (GTA 5 = Grand Theft Auto V), Roma rakamı, edition ekleri...
        2) fuzzy=True ve güvenilir katalog (Steam/Epic/GOG) verilmişse: katalogda OLMAYAN bir kartın adı, katalogdaki TEK bir oyunun
           adının başıysa ("Witcher 3" -> "The Witcher 3: Wild Hunt") ona katılır. Devam oyunları (sonraki kelime sayı), fiyatı çok
           farklı olanlar ve data/title_aliases.json > "ayir" listesindekiler birleştirilmez. Liste `self.last_merges` içinde."""
        self.last_merges: List[tuple] = []
        self.fix_titles()                        # önce kartın adı resmî mağazadan gelsin; hangi teklifin farklı sürüm olduğu ona göre belli olur
        split = self.split_editions()
        rows = self.conn.execute("SELECT id, title FROM games").fetchall()
        moves = [(r["id"], game_id_for(r["title"] or "")) for r in rows]
        moves = [(old, new) for old, new in moves if new != old and new != "d-bos" and not OTHER_GAME.search(old)]
        for old, new in moves:
            self._merge_card(old, new)
        n = len(moves) + split
        ids = sorted({int(i) for i in trusted_shop_ids})
        if fuzzy and ids:
            n += self._merge_subtitles(ids)
        n += self.split_same_name()
        self.fix_titles()
        self.conn.commit()
        return n

    SAME_NAME_FILE = Path(__file__).resolve().parent.parent / "data" / "farkli_oyunlar.json"

    def steam_owners(self) -> Dict[str, int]:
        """Kısmi taramada aynı adlı ikinci oyun, asıl oyunun kartını almasın diye kartların Steam numaraları.
        Bu ayrım ilk kez yapılıyorsa boş döner: eski kayıtlarda kart ucuz olanın eline geçmiş olabilir."""
        rows = self.conn.execute("SELECT game_id, url FROM offers WHERE shop_id = 61").fetchall()
        if not any(re.search(r"-app\d+$", r["game_id"]) for r in rows):
            return {}
        out = {}
        for r in rows:
            m = re.search(r"/app/(\d+)", r["url"] or "")
            if m:
                out[r["game_id"]] = int(m.group(1))
        return out

    def split_same_name(self) -> int:
        """Aynı adı taşıyan ama başka olan oyunun tekliflerini "...-baska" kartına ayırır.

        1) data/farkli_oyunlar.json: yapımcısı karşılaştırılıp başka oyun olduğu görülen bağlantılar.
        2) Tek sözcüklük ad ("Calico", "Metamorphosis") ve indirimsiz fiyatı Steam'dekinin 5 katından fazla: aynı oyun sayılmaz."""
        try:
            known = set(json.loads(self.SAME_NAME_FILE.read_text(encoding="utf-8"))["baglantilar"])
        except (OSError, ValueError, KeyError, TypeError):
            known = set()
        rows = self.conn.execute(
            "SELECT o.game_id, o.shop_id, o.url, o.label, o.regular_try, s.regular_try AS steam, g.title, g.mature FROM offers o "
            "JOIN offers s ON s.game_id = o.game_id AND s.shop_id = 61 JOIN games g ON g.id = o.game_id WHERE o.shop_id <> 61").fetchall()
        n = 0
        for r in rows:
            name = r["game_id"][2:]
            one_word = "-" not in name or (name.startswith("the-") and name.count("-") == 1)
            if r["url"] not in known and not (one_word and r["steam"] and r["regular_try"] > 5 * r["steam"]):
                continue
            new = r["game_id"] + "-baska"
            self.conn.execute("INSERT OR IGNORE INTO games (id, slug, title, type, mature, updated_at) VALUES (?,?,?,'game',?,?)",
                              (new, new[2:], r["label"] or r["title"], r["mature"], utcnow()))
            self.conn.execute("DELETE FROM offers WHERE game_id=? AND shop_id=?", (new, r["shop_id"]))
            self.conn.execute("UPDATE offers SET game_id=? WHERE game_id=? AND shop_id=?", (new, r["game_id"], r["shop_id"]))
            n += 1
        return n

    def split_editions(self) -> int:
        """Başka sürümü satan teklifi kendi kartına taşır (eski kurallar "Deluxe Edition" ile temel oyunu tek kartta topluyordu)."""
        rows = self.conn.execute("SELECT o.game_id, o.shop_id, o.label, g.title, g.image, g.mature FROM offers o JOIN games g ON g.id = o.game_id "
                                 "WHERE o.label IS NOT NULL AND o.label <> '' AND o.label <> IFNULL(o.shop_title, '') AND o.label <> g.title").fetchall()
        n, moved = 0, {}
        for r in [dict(r) for r in rows]:
            new = game_id_for(r["label"])
            if new == "d-bos" or edition_of(r["label"]) == edition_of(r["title"]):
                continue
            card = r["game_id"]
            if card not in moved:                                 # kart önce kendi sürümünün kimliğini alır ("bioshock-infinite" -> "...-complete")
                moved[card] = game_id_for(r["title"])
                if moved[card] != card:
                    self._merge_card(card, moved[card])
            r["game_id"] = moved[card]
            if new == r["game_id"]:
                continue
            self.conn.execute("INSERT OR IGNORE INTO games (id, slug, title, type, mature, updated_at, image) VALUES (?,?,?,'game',?,?,?)",
                              (new, new[2:], r["label"], r["mature"], utcnow(), r["image"]))
            old = self.conn.execute("SELECT price_try FROM offers WHERE game_id=? AND shop_id=?", (new, r["shop_id"])).fetchone()
            if old is None:
                self.conn.execute("UPDATE offers SET game_id=? WHERE game_id=? AND shop_id=?", (new, r["game_id"], r["shop_id"]))
            else:
                self.conn.execute("DELETE FROM offers WHERE game_id=? AND shop_id=?", (r["game_id"], r["shop_id"]))
            self.conn.execute("UPDATE price_history SET game_id=? WHERE game_id=? AND shop_id=?", (new, r["game_id"], r["shop_id"]))
            n += 1
        return n

    def fix_titles(self) -> int:
        """Kartın adı resmî mağazadaki addır. Yoksa son taranan anahtar mağazası adı kendi sattığı sürüme çeviriyordu
        ("Hogwarts Legacy" -> "Hogwarts Legacy Deluxe Edition")."""
        best: Dict[str, tuple] = {}
        for r in self.conn.execute("SELECT o.game_id, o.shop_id, o.label, g.title FROM offers o JOIN games g ON g.id = o.game_id "
                                   "WHERE o.shop_id IN (61, 16, 35, 48, 62) AND o.label IS NOT NULL AND o.label <> ''"):
            rank = (61, 16, 35, 48, 62).index(r["shop_id"])
            if (r["game_id"] not in best or rank < best[r["game_id"]][0]) and base_id(game_id_for(r["label"])) == base_id(r["game_id"]):
                best[r["game_id"]] = (rank, r["label"], r["title"])
        moves = [(label, gid) for gid, (_, label, title) in best.items() if label != title]
        self.conn.executemany("UPDATE games SET title = ? WHERE id = ?", moves)
        return len(moves)

    def _merge_subtitles(self, trusted_ids: List[int]) -> int:
        marks = ",".join("?" * len(trusted_ids))
        trusted = {r[0] for r in self.conn.execute(f"SELECT DISTINCT game_id FROM offers WHERE shop_id IN ({marks})", trusted_ids)}
        if not trusted:
            return 0
        index: Dict[tuple, Set[str]] = {}
        for tid in trusted:
            if not tid.startswith("d-"):
                continue
            w = tuple(tid[2:].split("-"))
            for k in range(2, len(w)):
                if len(w) - k <= 3:                                  # en fazla 3 kelimelik alt başlık
                    index.setdefault(w[:k], set()).add(tid)
        reg = {r[0]: r[1] or 0.0 for r in self.conn.execute("SELECT game_id, MAX(regular_try) FROM offers GROUP BY game_id")}
        titles = {r["id"]: r["title"] or "" for r in self.conn.execute("SELECT id, title FROM games")}
        merged = 0
        for sid in [r[0] for r in self.conn.execute("SELECT DISTINCT game_id FROM offers")]:
            if sid in trusted or not sid.startswith("d-"):
                continue
            w = tuple(sid[2:].split("-"))
            cand = index.get(w)
            if not cand or len(cand) != 1 or len(" ".join(w)) < 8:
                continue
            tid = next(iter(cand))
            rest = tid[2:].split("-")[len(w):]
            if not rest or any(x.isdigit() and x != "1" for x in rest) or rest[0].isdigit() or rest[0] in _SEQUEL_WORDS:     # "Hades" != "Hades II", "Far Cry" != "Far Cry 3"
                continue
            if DISTINCT & set(rest) or DISTINCT & set(w) != DISTINCT & set(tid[2:].split("-")):      # başka sürüm: VR, Definitive, Collection ...
                continue
            if sid[2:] in NEVER_MERGE or tid[2:] in NEVER_MERGE:
                continue
            a, b = reg.get(sid, 0.0), reg.get(tid, 0.0)
            if a > 0 and b > 0 and not (0.2 <= a / b <= 5):                      # fiyatı alakasızsa farklı üründür
                continue
            self._merge_card(sid, tid)
            self.last_merges.append((titles.get(sid, sid), titles.get(tid, tid)))
            merged += 1
        return merged

    def purge_games(self, game_filter) -> int:
        """Filtreden geçemeyen (DLC, paket, soundtrack...) oyunları fiyatlarıyla birlikte siler. Silinen sayı döner."""
        drop = [r["id"] for r in self.conn.execute("SELECT id, title, type FROM games")
                if game_filter.check(Game(id=r["id"], title=r["title"], type=r["type"] or "game"))]
        for i in range(0, len(drop), 500):
            chunk = drop[i:i + 500]
            marks = ",".join("?" * len(chunk))
            for table, col in (("offers", "game_id"), ("price_history", "game_id"), ("games", "id")):
                self.conn.execute(f"DELETE FROM {table} WHERE {col} IN ({marks})", chunk)
        self.conn.commit()
        return len(drop)

    _OK_EXTRA = {"remastered", "remake", "remaster", "collection", "trilogy", "reloaded", "hd", "anniversary", "reborn",
                 "deluxe", "ultimate", "gold", "premium", "special", "legendary", "extended", "collector", "s", "legacy", "redux", "definitive", "enhanced", "directors", "cut", "goty", "complete", "classic", "reimagined"}

    _EDITION_WORDS = {"edition", "remastered", "remake", "collection", "trilogy", "reloaded", "anniversary", "goty", "definitive",
                      "enhanced", "complete", "directors", "cut", "classic", "reimagined", "redux"}

    def purge_untrusted(self, trusted_shop_ids: Iterable[int], noisy_min_shop_id: int = 1000) -> Dict[str, int]:
        """Oyun olmayanları (DLC, ek içerik, oyun içi para, anahtar/hediye kartı) güvenilir katalogla eleyerek siler.

        Güvenilir katalog: Steam (sadece oyun kategorisi), Epic (temel oyun), GOG. Kurallar:
          1) Gürültülü mağazalar (Eneba, CheapShark kaynaklı, shop_id >= 1000): sadece güvenilir katalogdaki bir oyunla
             eşleşen fiyatlar kalır; eşleşmeyenler (top-up, DLC, bundle...) silinir.
          2) Diğer mağazalardaki, güvenilir katalogda olmayan kayıtlar: adı güvenilir bir oyunla BAŞLIYOR ve devamında
             sayı/yeniden yayın kelimesi dışında ek kelimeler varsa ("Sniper Ghost Warrior 3 Compound Bow") DLC sayılır.
        Güvenilir liste 1000 oyundan azsa (kısa deneme) yalnızca temel oyunu bilinen kayıtlar elenir ("Oyun - Ek içerik"
        ve "Oyun Ek içerik" biçimleri); gürültülü mağaza temizliği ve bilinmeyen kayıtların elenmesi tam katalog ister."""
        ids = sorted({int(i) for i in trusted_shop_ids})
        out = {"gurultulu_fiyat": 0, "dlc_oneki": 0}
        self.last_dropped: List[str] = []
        self.last_trusted = 0
        if not ids:
            return out
        marks = ",".join("?" * len(ids))
        trusted = {r[0] for r in self.conn.execute(f"SELECT DISTINCT game_id FROM offers WHERE shop_id IN ({marks})", ids)}
        self.last_trusted = len(trusted)
        if not trusted:
            return out
        small = len(trusted) < 1000        # katalog eksik: yalnızca temel oyunu bilinen ek içerikleri ele
        # 1) gürültülü mağaza fiyatları
        noisy = [] if small else [r[0] for r in self.conn.execute("SELECT DISTINCT game_id FROM offers WHERE shop_id >= ?", (noisy_min_shop_id,))
                                  if r[0] not in trusted]
        for i in range(0, len(noisy), 500):
            chunk = noisy[i:i + 500]
            q = ",".join("?" * len(chunk))
            cur = self.conn.execute(f"DELETE FROM offers WHERE shop_id >= ? AND game_id IN ({q})", [noisy_min_shop_id, *chunk])
            out["gurultulu_fiyat"] += cur.rowcount
        # 2) önek kuralı + 3) "Ad - Alt başlık" kuralı
        base_words = {tuple(g[2:].split("-")) for g in trusted if g.startswith("d-")}
        base_ids = trusted
        drop: List[str] = []
        have = {r[0] for r in self.conn.execute("SELECT DISTINCT game_id FROM offers")}
        titles = {r["id"]: r["title"] or "" for r in self.conn.execute("SELECT id, title FROM games")}
        for gid in have:
            if OTHER_GAME.search(gid):
                continue
            title = titles.get(gid, "")
            dash = _DASH.split(title, maxsplit=1)
            if len(dash) == 2 and dash[1].strip():
                suffix = {w for w in re.sub(r"[^a-z0-9 ]", " ", dash[1].lower()).split()}
                if not (suffix & self._EDITION_WORDS):
                    base = game_id_for(dash[0].strip())
                    if base != gid and ((base in base_ids and (gid not in trusted or not small)) or (not small and gid not in trusted)):
                        drop.append(gid)           # temel oyun biliniyorsa VEYA güvenilir olmayan kayıtsa: ek içerik
                        continue
            if gid in trusted:
                continue
            words = tuple(gid[2:].split("-")) if gid.startswith("d-") else ()
            if any(words[:k] in base_words and all(w.isdigit() or w in self._OK_EXTRA for w in words[k:]) for k in range(1, len(words))):
                continue                           # bilinen oyunun başka sürümü ("Elden Ring Nightreign Deluxe Edition")
            for k in range(1, len(words)):
                if len(" ".join(words[:k])) >= 8 and words[:k] in base_words:
                    extra = words[k:]
                    if all(w.isdigit() or w in self._OK_EXTRA for w in extra):
                        continue
                    drop.append(gid)
                    break
        for i in range(0, len(drop), 500):
            chunk = drop[i:i + 500]
            q = ",".join("?" * len(chunk))
            self.conn.execute(f"DELETE FROM offers WHERE game_id IN ({q})", chunk)
        out["dlc_oneki"] = len(drop)
        self.last_dropped = [titles.get(g, g) for g in drop]
        # fiyatı kalmayan oyun kayıtları
        self.conn.execute("DELETE FROM games WHERE id NOT IN (SELECT DISTINCT game_id FROM offers)")
        self.conn.commit()
        return out

    def delete_stale(self, shop_ids: Set[int], before: str) -> int:
        """Eksiksiz bitmiş mağazaların bu çalıştırmada yenilenmeyen eski fiyatlarını siler."""
        if not shop_ids:
            return 0
        marks = ",".join("?" * len(shop_ids))
        cur = self.conn.execute(f"DELETE FROM offers WHERE shop_id IN ({marks}) AND updated_at < ?",
                                [*sorted(shop_ids), before])
        self.conn.commit()
        return cur.rowcount

    _OFFER_FIELDS = ("store_slug", "shop_title", "price_try", "regular_try", "cut", "url", "voucher", "orig_price", "currency",
                     "fx_rate", "drm", "platforms", "expiry", "label")

    def replace_offers(self, game_id: str, offers: List[Offer], scope_shop_ids: Optional[Set[int]]) -> None:
        """Bir oyunun fiyatlarını günceller.

        scope_shop_ids içindeki mağazalardan artık gelmeyen eski fiyatlar silinir.
        Kapsam dışı mağazaların (hata veren / devre dışı) eski kayıtları korunur.
        """
        cur = self.conn.cursor()
        fresh = {o.shop_id for o in offers}
        if scope_shop_ids:
            cur.executemany(
                "DELETE FROM offers WHERE game_id=? AND shop_id=?",
                [(game_id, sid) for sid in scope_shop_ids if sid not in fresh],
            )
        now = utcnow()
        old = {r["shop_id"]: r for r in cur.execute("SELECT * FROM offers WHERE game_id=?", (game_id,)).fetchall()}
        for o in offers:
            prev = old.get(o.shop_id)
            if prev is not None and all(prev[c] == getattr(o, c) for c in self._OFFER_FIELDS):    # değişmemiş: yalnızca saat tazelenir
                if prev["updated_at"] != now:
                    cur.execute("UPDATE offers SET updated_at=? WHERE game_id=? AND shop_id=?", (now, game_id, o.shop_id))
                continue
            cur.execute(
                """INSERT OR REPLACE INTO offers
                   (game_id, shop_id, store_slug, shop_title, price_try, regular_try, cut, url, voucher, orig_price, currency, fx_rate, drm, platforms, expiry, label, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (o.game_id, o.shop_id, o.store_slug, o.shop_title, o.price_try, o.regular_try, o.cut,
                 o.url, o.voucher, o.orig_price, o.currency, o.fx_rate, o.drm, o.platforms, o.expiry, o.label, now),
            )
            if self.keep_history and (prev is None or abs(prev["price_try"] - o.price_try) > 0.004):
                cur.execute(
                    "INSERT INTO price_history (game_id, shop_id, price_try, regular_try, recorded_at) "
                    "VALUES (?,?,?,?,?)",
                    (o.game_id, o.shop_id, o.price_try, o.regular_try, now),
                )

    # ------------------------------------------------------------------
    def search(self, term: str, limit: int = 20) -> List[Dict[str, Any]]:
        like = "%" + term.replace("%", r"\%").replace("_", r"\_") + "%"
        games = self.conn.execute(
            "SELECT id, title, mature FROM games WHERE title LIKE ? ESCAPE '\\' COLLATE NOCASE "
            "ORDER BY title COLLATE NOCASE LIMIT ?", (like, limit)).fetchall()
        out = []
        for g in games:
            offers = self.conn.execute(
                "SELECT store_slug, shop_title, price_try, regular_try, cut, url, updated_at "
                "FROM offers WHERE game_id=? ORDER BY price_try", (g["id"],)).fetchall()
            out.append({"id": g["id"], "title": g["title"], "adult": bool(g["mature"]), "offers": [dict(o) for o in offers]})
        return out

    def stats(self) -> Dict[str, Any]:
        q = self.conn.execute
        per_store = {r["store_slug"]: r["n"] for r in
                     q("SELECT store_slug, COUNT(*) n FROM offers GROUP BY store_slug ORDER BY n DESC")}
        last = q("SELECT started_at, finished_at, summary FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        return {
            "games": q("SELECT COUNT(*) FROM games").fetchone()[0],
            "adult_games": q("SELECT COUNT(*) FROM games WHERE mature=1").fetchone()[0],
            "offers": q("SELECT COUNT(*) FROM offers").fetchone()[0],
            "history_rows": q("SELECT COUNT(*) FROM price_history").fetchone()[0],
            "offers_per_store": per_store,
            "last_run": dict(last) if last else None,
        }

    def compact(self) -> Dict[str, float]:
        """Eski fiyat geçmişini siler (her oyun/mağazanın son kaydı kalır) ve dosyayı küçültür."""
        size = lambda: self.db_path.stat().st_size / 1_048_576          # noqa: E731
        self.conn.commit()
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before, pruned = size(), 0
        if self.HISTORY_KEEP_DAYS > 0:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=self.HISTORY_KEEP_DAYS)).replace(microsecond=0).isoformat()
            pruned = self.conn.execute(
                "DELETE FROM price_history WHERE recorded_at < ? AND id NOT IN "
                "(SELECT MAX(id) FROM price_history GROUP BY game_id, shop_id)", (cutoff,)).rowcount
        columns = self.conn.execute("UPDATE offers SET voucher = NULL WHERE voucher = ''").rowcount
        self.conn.commit()
        self.conn.execute("VACUUM")
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return {"before_mb": before, "after_mb": size(), "columns": columns, "history_pruned": pruned}

    def record_run(self, started: str, finished: str, summary: Dict[str, Any]) -> None:
        self.conn.execute("INSERT INTO runs (started_at, finished_at, summary) VALUES (?,?,?)",
                          (started, finished, json.dumps(summary, ensure_ascii=False)))
        self.conn.commit()

    # ------------------------------------------------------------------
    @staticmethod
    def _write_shards(folder: Path, games: List[Dict[str, Any]]) -> None:
        """Her oyun sayfası (web/game.html) tüm prices.json yerine sadece kendi küçük parçasını okur."""
        folder.mkdir(parents=True, exist_ok=True)
        buckets: Dict[str, Dict[str, Any]] = {f"{i:02x}": {} for i in range(256)}
        for g in games:
            buckets[shard_of(g["id"])][g["id"]] = g
        for name, content in buckets.items():
            target, text = folder / f"{name}.json", json.dumps(content, ensure_ascii=False, separators=(",", ":"))
            try:
                if target.read_text(encoding="utf-8") == text:          # değişmeyen parça yeniden yazılmaz
                    continue
            except OSError:
                pass
            tmp = folder / f"{name}.json.tmp"
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, target)

    def export_json(self, path: Path, *, country: str, usd_try: Optional[float], hide_adult: bool = False, stale_hours: float = 0.0) -> int:
        deal_cache = {r["deal_id"]: r["url"] for r in self.conn.execute("SELECT deal_id, url FROM deal_urls")}
        cutoff = ""
        if stale_hours and stale_hours > 0:         # çok eski (güncellenemeyen) fiyat siteye çıkmasın
            cutoff = (datetime.now(timezone.utc) - timedelta(hours=stale_hours)).replace(microsecond=0).isoformat()
        rows = self.conn.execute(
            """SELECT g.id gid, g.slug, g.title, g.mature, g.turkish, g.steam_app_id, g.image, o.*
               FROM games g JOIN offers o ON o.game_id = g.id
               WHERE (? = 0 OR g.mature = 0) AND (? = '' OR o.updated_at >= ?)
               ORDER BY g.title COLLATE NOCASE, g.id, o.price_try""", (int(hide_adult), cutoff, cutoff)).fetchall()
        if self.REGION_CHECK:                       # anahtar mağazası: yalnızca Türkiye'de çalıştığı doğrulanan ve stokta olan teklif
            valid = bolge.valid_urls(self.conn)
            rows = [r for r in rows if r["shop_id"] in bolge.OFFICIAL_SHOPS or (r["url"] in valid and r["shop_id"] not in bolge.WRONG_PRICE_SHOPS)]
        shown = {(r["gid"], r["shop_id"]) for r in rows}
        details = {r["steam_app_id"]: r["data"] for r in self.conn.execute(
            "SELECT steam_app_id, data FROM game_details WHERE data IS NOT NULL")}
        ceviri = aciklama.load()
        full: Dict[str, Dict[str, Any]] = {}          # yalnızca oyun sayfası parçalarına giren ağır ayrıntılar (prices.json şişmesin)
        games: List[Dict[str, Any]] = []
        current: Optional[Dict[str, Any]] = None
        for r in rows:
            if current is None or current["id"] != r["gid"]:
                current = {"id": r["gid"], "slug": r["slug"], "title": r["title"], "offers": []}
                if r["image"]:
                    current["image"] = r["image"]
                if r["steam_app_id"]:
                    current["steam_app_id"] = r["steam_app_id"]
                det = None
                if r["steam_app_id"] and details.get(r["steam_app_id"]):
                    try:
                        raw = json.loads(details[r["steam_app_id"]])
                        cover = raw.get("header") or raw.get("kapak") or ""
                        if "steamstatic.com" in cover and "steamstatic.com" in (r["image"] or "steamstatic.com"):
                            current["image"] = cover.split("?")[0]      # Steam'in bildirdiği tam boy kapak
                        det = aciklama.turkce(r["steam_app_id"], normalize_details(raw), ceviri)
                    except ValueError:
                        det = None
                if det:
                    full[r["gid"]] = det
                    if det.get("genres"):
                        current["genres"] = det["genres"][:3]          # filtre/rozet için hafif alan
                if r["turkish"] or (det and det.get("turkish")):
                    current["turkish"] = True
                if r["mature"]:
                    current["adult"] = True
                games.append(current)
            url = r["url"]
            deal = None
            m = _DEAL.search(url or "")
            if m:                                   # CheapShark: mağazanın gerçek adresi biliniyorsa onu ver
                deal = m.group(1)
                url = deal_cache.get(deal, url)
            current["offers"].append({
                "store": r["store_slug"], "shop": r["shop_title"],
                "price_try": r["price_try"], "regular_try": r["regular_try"], "cut": r["cut"],
                "orig_price": r["orig_price"], "currency": r["currency"], "fx_rate": r["fx_rate"],
                "url": url, "voucher": r["voucher"], "label": r["label"] or r["shop_title"],
                **({"deal": deal} if deal else {}),
                "drm": json.loads(r["drm"] or "[]"), "platforms": json.loads(r["platforms"] or "[]"),
                "expiry": r["expiry"], "updated_at": r["updated_at"],
            })
        read_at = {g["id"]: g["offers"][0]["updated_at"] for g in games}      # en ucuz fiyatın gerçekten okunduğu an
        if self.SLIM_EXPORT:                    # sitenin okumadığı ve boş alanlar çıkarılır
            for g in games:
                for o in g["offers"]:
                    for key in ("orig_price", "currency", "fx_rate", "updated_at", "expiry", "voucher", "drm", "platforms"):
                        o.pop(key, None)
                    if o["label"] in (o["shop"], g["title"]):
                        del o["label"]
        for g in games:
            best = g["offers"][0]  # fiyata göre sıralı geldi
            g["best_price_try"], g["best_store"] = best["price_try"], best["store"]
            if read_at.get(g["id"]):
                g["okundu"] = read_at[g["id"]]

        path = Path(path)
        first_chunk = path.with_name("prices_0.json")
        if not games and (path.exists() or first_chunk.exists() or path.with_name("meta.json").exists()):          # boş/eski veritabanı sağlam veriyi silmesin
            log.warning("Dışa aktarılacak oyun yok; mevcut veriler korundu (veritabanı boş mu, klasör doğru mu?)")
            return 0

        path.parent.mkdir(parents=True, exist_ok=True)
        attach_history(self.conn, games, shown if self.REGION_CHECK else None)
        self._write_shards(path.parent / "games", [{**g, "details": full[g["id"]]} if g["id"] in full else g for g in games])

        now_str = max((r["updated_at"] for r in rows if r["updated_at"]), default=None) or utcnow()      # sitede yazan saat: fiyatların okunduğu an, dosyanın üretildiği an değil
        # Birkaç mağaza taranınca bütün fiyatlar yeni sanılmasın: sitede yazan tarih, fiyatların en az yarısının o tarihte ya da sonra okunduğu an
        times = sorted(t for t in read_at.values() if t)
        prices_at = times[len(times) // 2] if times else now_str
        chunk_size = getattr(Storage, "CHUNK_GAMES", 15000)
        chunks = ([games[i:i + chunk_size] for i in range(0, len(games), chunk_size)] or [[]]) if self.PRICE_CHUNKS else []

        light = lambda g: {k: v for k, v in g.items() if k not in ("history", "low")}   # noqa: E731
        for idx, chunk in enumerate(chunks):
            cpath = path.with_name(f"prices_{idx}.json")
            ctmp = cpath.with_suffix(".json.tmp")
            payload = {"generated_at": now_str, "country": country, "usd_try": usd_try,
                       "game_count": len(games), "games": [light(g) for g in chunk]}
            ctmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            os.replace(ctmp, cpath)

        # Önceki çalışmalardan kalma fazla parça dosyalarını temizle
        for old_c in path.parent.glob("prices_*.json"):
            try:
                if self.PRICE_CHUNKS and int(old_c.stem.split("_")[1]) >= len(chunks):
                    old_c.unlink()
            except Exception:
                pass

        ranks = {r["id"]: r["steam_rank"] for r in self.conn.execute("SELECT id, steam_rank FROM games WHERE steam_rank IS NOT NULL")}
        write_site_files(path.parent, games, ranks, generated_at=now_str, prices_at=prices_at, usd_try=usd_try,
                         reviews={r[0]: r[1] for r in self.conn.execute("SELECT id, reviews FROM games WHERE reviews > 0")}, pinned=self.FEATURED)
        for g in games:                          # geçmiş yalnızca oyun sayfası parçalarında dursun
            g.pop("history", None)

        meta = path.with_name("meta.json")      # tarayıcı bunu yoklar; değiştiyse parçaları yeniden çeker
        mtmp = meta.with_suffix(".tmp")
        mtmp.write_text(json.dumps({
            "generated_at": now_str,
            "fiyat_tarihi": prices_at,
            "country": country,
            "usd_try": usd_try,
            "game_count": len(games),
            "chunks": len(chunks),
        }, ensure_ascii=False), encoding="utf-8")
        os.replace(mtmp, meta)
        return len(games)
