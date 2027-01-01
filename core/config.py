"""Ayarlar: bu dosyadaki varsayılanlar, üzerine config.json."""
from __future__ import annotations

import json
from dataclasses import MISSING, dataclass, field, fields
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
OBSOLETE = {"api_key", "api_base", "auth_mode", "timeout", "max_retries", "request_interval", "discovery_page_size", "discovery_sort",
            "include_mature", "auto_generic_stores", "price_batch_size", "use_vouchers", "store_error_limit", "adult_steam_tags",
            "katalog_dir", "katalog_min_interval", "katalog_yayinla", "katalog_refresh_days"}


@dataclass
class Settings:
    country: str = "TR"

    # --- Hız ve otomatik güncelleme ---
    interval_scale: float = 0.6        # bekleme sürelerinin çarpanı (1.0 = eski hız; 429/engel görürsen 0.8-1.0 yap)
    refresh_hours: float = 2.0         # `canli` komutu: bu kadar saatte bir hızlı tarama
    full_every_hours: float = 24.0     # ... ve bu kadar saatte bir TAM tarama (arada hızlı tarama, popüler oyunlar)
    # HIZLI tarama: popüler oyunlar, TOPLAM süre sınırı (varsayılan 5 dk). Sınır dolunca mağazalar bırakılır, o ana kadar alınanlar kaydedilir,
    # yarım kalan mağazanın eski fiyatları silinmez. 0 = sınırsız. Tam taramada sınır yoktur (time_limit_min > 0 yapılırsa uygulanır).
    quick_time_limit_min: float = 3.0
    time_limit_min: float = 0.0
    finalize_reserve_sec: float = 25.0   # süre sınırından, taramadan sonraki birleştirme/temizlik/JSON yazımına ayrılan pay
    quick_limits: Dict[str, int] = field(default_factory=lambda: {
        "steam": 6000, "epic": 1000, "gog": 1000, "cheapshark": 100, "eneba": 500, "_default": 1000})
    # Mağaza başına en fazla tarama süresi (dakika). Aşılırsa o mağaza orada bırakılır (yarım sayılır, eski fiyatlar silinmez), diğerleri etkilenmez.
    # Mağazalar paralel çalışır; toplam süre = en yavaş mağaza + tarama sonrası işler. Bu sınırlar tam taramayı ~20 dk altında tutar.
    time_budgets_min: Dict[str, float] = field(default_factory=lambda: {"steam": 14, "cheapshark": 10, "eneba": 8})
    quick_time_budgets_min: Dict[str, float] = field(default_factory=lambda: {"steam": 2.0, "cheapshark": 1.5, "eneba": 1.5})
    # Steam dönüşümlü tarama (tam tarama): en popüler N oyun her turda, kalanı (uzun kuyruk) dilim dilim sırayla (kaldığı yer data/steam_imlec.json).
    # steam_hot_games = 0: kapalı (her turda tüm liste, ~60 dk). Kuyruk ~2 turda döner; stale_hours'tan kısa kalması için tam tarama günde en az 1 kez çalışmalı.
    steam_hot_games: int = 8000
    steam_tail_chunk: int = 28000
    steam_quick_hot: int = 2000        # hızlı tarama (2 saatte bir): en popüler bu kadar oyun ...
    steam_quick_tail: int = 3000       # ... + uzun kuyruktan sıradaki bu kadar oyun (kuyruk böylece ~1 günde bir döner)
    steam_list_cache_hours: float = 72.0   # Steam Türkçe-destek ve +18 etiket listeleri bu süre önbellekte kalır (yenilenmeleri ~8 dk tutar)
    stale_hours: float = 96.0          # bundan eski fiyat siteye çıkarılmaz (0 = kapalı). Steam uzun kuyruğu ~2-3 günde bir yenilendiği için 72'den 96'ya çıkarıldı
    resume_hours: float = 6.0          # yarım kalan TAM tarama bu süre içinde yeniden başlatılırsa biten mağazalar atlanır (0 = kapalı)
    # robots.txt'i uygulanmayacak sunucu adları. Yalnızca mağazadan yazılı izniniz varsa ekleyin (örn. CheapShark: "www.cheapshark.com").
    robots_exceptions: List[str] = field(default_factory=list)
    site_url: str = ""                 # build: sitemap/canonical için, örn. https://kurusoyun.com
    contact_email: str = ""            # hakkinda.html'de gösterilir

    # --- Keşif (hangi oyunlar taranacak) ---
    max_games: int = 150000            # 0 = sınırsız
    strict_games: bool = True          # True: Eneba/CheapShark'ta sadece Steam/Epic/GOG'daki oyunlar kalır, DLC önek kuralı açık
    fuzzy_merge: bool = True           # True: katalogdaki oyunun adının başı olan kısa adlar (Witcher 3) o oyunla tek kartta birleşir
    steam_min_reviews: int = 10        # Steam: bu kadar kullanıcı yorumundan azı olan oyunlar alınmaz (0 = kapalı); popüler oyunlar önce gelir
    steam_turkish: bool = True         # Steam'den Türkçe dil destekli oyun listesi toplanır (oyun başına istek yok, ~100 oyun/sayfa, 24 saat önbellek)
    # Steam oyun ayrıntıları (kapak/ekran görüntüleri, tür, kategori, yapımcı, hikaye). Steam bunu oyun başına tek istekle verir;
    # her turda en popülerlerden başlayarak bu kadar oyun çekilir, sonuçlar saklanır ve diğerleri sonraki turlarda tamamlanır.
    details_enabled: bool = True
    details_per_run: int = 400         # tam tarama: en fazla bu kadar oyun (ya da süre sınırı dolana kadar)
    details_per_run_quick: int = 20    # hızlı tarama (ayrıca kalan süreyle sınırlı)
    details_time_budget_min: float = 2.5   # ayrıntı çekme en fazla bu kadar sürer (kalanlar sonraki turlarda); 0 = sınırsız
    details_refresh_days: int = 30
    one_cikanlar: List[str] = field(default_factory=lambda: [       # ana sayfada "Öne çıkanlar": önce bunlar (sitede fiyatı olanlar), sonra en çok yorum alanlar
        "Red Dead Redemption 2", "Grand Theft Auto V", "Elden Ring", "Cyberpunk 2077", "The Witcher 3: Wild Hunt Remastered", "Baldur's Gate 3",
        "God of War", "Hogwarts Legacy", "Forza Horizon 5", "Marvel's Spider-Man Remastered", "The Last of Us Part I", "Black Myth: Wukong",
        "Sekiro: Shadows Die Twice", "Resident Evil 4", "God of War Ragnarök", "EA SPORTS FC 27", "Hades II", "Kingdom Come: Deliverance II"])
    region_check_min: float = 4.0      # her taramadan sonra yeni anahtar tekliflerinin Türkiye'de geçerliliği en fazla bu kadar denetlenir (0 = kapalı)
    details_lang: str = "turkish"      # Steam metin dili (mağazada yoksa İngilizce döner)
    hide_adult: bool = True            # True: başlığı açıkça cinsel olan ama Steam'de kaydı bulunmayan (kesin olmayan) oyunlar siteye yazılmaz

    # Doğrudan çekmede (scrape) mağaza başına hedef; yoksa max_games kullanılır. cheapshark: HER mağaza için.
    provider_limits: Dict[str, int] = field(default_factory=lambda: {
        "steam": 120000, "epic": 30000, "gog": 30000, "cheapshark": 40000, "eneba": 60000})

    # Sınıra ulaşsa bile eski (bu çalıştırmada yenilenmeyen) fiyatları silinecek mağazalar: kasıtlı kısıtlanan Steam
    prune_on_limit: List[str] = field(default_factory=lambda: ["steam"])

    keep_history: bool = True
    history_keep_days: int = 120       # fiyat geçmişi saklama süresi (gün); her oyun/mağazanın son kaydı kalır. 0 = hepsini sakla
    export_chunk_games: int = 3000     # prices_N.json başına oyun (küçük parça: ilk açılış hızlı, CDN/25 MiB sınırına rahat sığar)
    export_price_chunks: bool = False  # True: tüm fiyatları ayrıca prices_N.json olarak yaz (~21 MB). Site bunları okumaz; başka bir araç için gerekirse açın
    slim_export: bool = True           # ön yüzün kullanmadığı / boş alanlar JSON'a yazılmaz (parçalar ~%40 küçülür)

    # --- Filtre ---
    allowed_types: List[str] = field(default_factory=lambda: ["game"])

    # --- Kur ---
    fx_ttl_hours: float = 6.0
    fx_rate_field: str = "ForexSelling"  # ForexBuying / ForexSelling / BanknoteBuying / BanknoteSelling
    usd_try_fallback: Optional[float] = None  # tüm kaynaklar çökerse kullanılacak elle kur

    # --- Dosya yolları (göreceli ise proje klasörüne göre) ---
    db_path: str = "data/oyunfiyat.db"
    json_export_path: str = "data/prices.json"
    fx_cache_path: str = "data/fx_cache.json"
    filter_overrides_path: str = "data/filter_overrides.json"
    log_dir: str = "logs"

    def path(self, name: str) -> Path:
        p = Path(getattr(self, name))
        return p if p.is_absolute() else ROOT / p

    def _validate(self) -> None:
        """Tip ve aralık doğrulama: beklenen tip alanın varsayılan değerinden bilinir (Türkçe hata mesajlarıyla)."""
        def bad(name: str, why: str) -> ValueError:
            return ValueError(f'config.json: "{name}" {why}')

        for f in fields(self):
            v = getattr(self, f.name)
            default = f.default if f.default is not MISSING else f.default_factory()      # type: ignore[misc]
            if f.name == "usd_try_fallback":
                if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0):
                    raise bad(f.name, "pozitif sayı olmalı")
            elif isinstance(default, bool):
                if not isinstance(v, bool):
                    raise bad(f.name, f"true/false olmalı, gelen: {v!r}")
            elif isinstance(default, (int, float)):
                kinds, label = ((int,), "tam sayı") if isinstance(default, int) else ((int, float), "sayı")
                if isinstance(v, bool) or not isinstance(v, kinds):
                    raise bad(f.name, f"{label} olmalı, gelen: {v!r}")
                if v < 0:
                    raise bad(f.name, f"negatif olamaz: {v}")
            elif isinstance(default, str) and not isinstance(v, str):
                raise bad(f.name, f"metin olmalı, gelen: {v!r}")
            elif isinstance(default, list) and not isinstance(v, list):
                raise bad(f.name, "liste olmalı")
            elif isinstance(default, dict) and not isinstance(v, dict):
                raise bad(f.name, "nesne ({}) olmalı")
        if self.interval_scale <= 0:
            raise bad("interval_scale", "0'dan büyük olmalı")
        if self.export_chunk_games < 100:
            raise bad("export_chunk_games", "en az 100 olmalı")
        if self.fx_rate_field not in ("ForexBuying", "ForexSelling", "BanknoteBuying", "BanknoteSelling"):
            raise bad("fx_rate_field", "ForexBuying/ForexSelling/BanknoteBuying/BanknoteSelling olmalı")

    @classmethod
    def load(cls, config_path: Optional[Path] = None) -> "Settings":
        data: Dict[str, Any] = {}
        cfg = config_path or (ROOT / "config.json")
        if cfg.is_file():
            try:
                data = json.loads(cfg.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{cfg} geçerli JSON değil: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"{cfg} nesne ({{...}}) içermeli, dizi/metin geçersiz")
        data = {k: v for k, v in data.items() if k not in OBSOLETE}      # eski sürümün ayarları: hata verme, yok say
        known = {f.name for f in fields(cls)}
        unknown = sorted(set(data) - known)
        if unknown:
            raise ValueError(f"config.json içinde bilinmeyen ayar(lar): {', '.join(unknown)}")
        settings = cls(**data)
        settings._validate()
        return settings
