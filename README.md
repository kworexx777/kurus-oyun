# Kuruş Oyun

PC oyunlarının fiyatlarını mağazalar arasında karşılaştırır, **TL olarak** gösterir ve en ucuz teklifi bulur. API anahtarı gerekmez;
yalnızca Python 3 standart kütüphanesi kullanılır (kurulum yok).

## Hızlı başlangıç (Windows)
`calistir.bat` menüsü: **1** teşhis · **2** hızlı deneme · **3** tam tarama · **4** siteyi aç · **6** canlı mod (otomatik tarama) · **7** hızlı tarama · **8** yayın klasörü.
Komut satırı: `python main.py <komut>` (`python main.py --help`).

## Günlük kullanım
| Amaç | Komut |
|---|---|
| Her şeyi tara (uzun, Ctrl+C ile güvenle durdurulur) | `python main.py scrape` |
| Sadece popüler oyunlar, birkaç dakika | `python main.py scrape --quick` |
| Belirli mağaza | `python main.py scrape --stores steam,gog` (`--force`: bekleme/hafıza yok sayılır) |
| Eski/oyun olmayan kayıtları temizle, adları birleştir | `python main.py clean` |
| Siteyi aç | `python main.py serve` |
| Siteyi aç + **2 saatte bir otomatik tara** | `python main.py canli --host 0.0.0.0 --port 8000` |
| Statik yayın klasörü (`dist/`) | `python main.py build --url https://siteadi.com` |
| Mağaza, veri tazeliği ve e-pin denetimi | `python main.py doctor` |
| E-Pin fiyatlarını güncelle | `python main.py epin` |
| Steam oyun bilgileri (açıklama, yapımcı) | `python main.py katalog` |

Taramadan sonra `clean` ve (gerekirse) tarayıcıda Ctrl+F5.

## Klasörler
| Klasör | İçerik |
|---|---|
| `providers/` | Her mağaza için bir dosya (yeni mağaza = yeni dosya, otomatik bulunur) |
| `core/` | Motor: ağ, kur, eşleştirme, filtre, veritabanı, dışa aktarma |
| `web/` | Site: `ds.css`/`ds.js` ortak tasarım; her sayfanın kendi `.html`/`.css`/`.js` dosyası (ana, `liste`, `game`, `epin`, `go`) |
| `katalog/` | `main.py katalog` ile çekilen Steam oyun bilgileri |
| `data/` | Veritabanı ve siteye yazılan JSON dosyaları |
| `tests/` | `python -m unittest discover -s tests -t .` |

## Nasıl çalışır?
1. **Çekme** (`providers/`): Steam, Epic, GOG doğrudan katalogdan; CheapShark üzerinden GreenManGaming, Fanatical vb.; Eneba, GamersGate, GameBillet,
   Voidu, WinGameStore, Allyouplay sayfa ayrıştırıcıyla; Ubisoft ve Playstore.com ürün sayfasından; Gamesplanet ve IndieGala resmi ürün akışından; Microsoft Store (yalnızca PC Game Pass listesindeki oyunlar, gerçek TL fiyatı) katalog servisinden. Mağazalar paralel çalışır; biri çökerse diğerleri sürer, yarım kalan mağazanın eski fiyatları silinmez.
2. **TL çevirisi** (`core/currency.py`): TCMB, olmazsa er-api, olmazsa önbellek/yedek kur.
3. **Eşleştirme** (`core/titles.py`): Roma rakamı, edition/key ekleri, takma adlar (GTA 5 = Grand Theft Auto V), Steam AppID. Katalogda tek eşleşmesi olan
   kısa adlar ("Witcher 3") ilgili oyunla birleşir. Kendi eşleşmelerin: `data/title_aliases.json`.
4. **Filtre** (`core/filters.py`, `core/storage.py`): DLC, soundtrack, paket, hediye kartı vb. elenir; Steam/Epic/GOG'da olmayan gürültülü mağaza kayıtları silinir (`strict_games`).
5. **+18** (`core/adult.py`): yalnızca cinsel/pornografik içerik (Steam Hentai/NSFW etiketleri + anahtar kelimeler). Şiddet/korku +18 sayılmaz. Elle: `data/filter_overrides.json`.
6. **Site** (`web/`): ana sayfa, Keşfet/Listem, oyun sayfası (fiyat geçmişi), E-Pin, yönlendirme, Hakkında/Gizlilik. Koyu ve açık tema, `Ctrl+K` veya `/` ile arama, telefona yüklenebilir (PWA).

## Mimari
```
providers/*  ->  core/direct.py (paralel)  ->  SQLite (data/oyunfiyat.db)  ->  core/storage.export_json
                                                                               |-- vitrin.json   ana sayfa (~5 KB gzip)
                                                                               |-- arama.json    arama ve liste dizini (ilk aramada iner)
                                                                               |-- games/xx.json oyun sayfası + fiyat geçmişi
                                                                               '-- prices_N.json tam liste
epin/            ->  data/epin.json   ->  web/epin.html
```

## Mağazalara karşı davranış
Program kendini `KurusOyun/2.0` olarak tanıtır; tarayıcı taklidi, proxy veya bot korumasını aşma yoktur. Reddeden ya da korumalı mağaza kapalı kalır; yerine resmi API/ortaklık akışı ya da elle giriş kullanılır. Her mağazaya istekler `min_interval` aralığıyla gider; eşzamanlı istekler de bu sınırı paylaşır.

## Hız ve otomatik güncelleme
- **Bozuk sayfa taramayı tutmaz:** okunamayan sayfa atlanır ve mağazanın sonunda bir kez daha denenir.
- **Paralel sayfa:** GameBillet ve Voidu aynı anda 3 sayfa bekler (`workers`); istek başlatma hızı değişmez.
- **Değişmeyen dosya yazılmaz:** yalnızca fiyatı değişen oyun parçaları güncellenir.
- **429 olunca durmaz:** HTML mağazalarında (Eneba dahil) 429/5xx alınınca önce `WebHttp` yeniden dener, sonra sağlayıcı soğuma bekler (Eneba: 90/180/300 sn) ve aynı sayfayı tekrar dener; her 429'da istek aralığı 3 kata kadar açılır, sorunsuz isteklerle geri gevşer. Hâlâ okunamayan sayfa atlanır, tarama sonraki sayfayla sürer; üst üste 4 sayfa okunamazsa mağaza KISMİ bitirilir (eski fiyatlar silinmez).
- **Türkçe dil desteği:** Steam'in kendi `supportedlang=turkish` filtresiyle Türkçe destekli oyunların listesi toplanır (oyun başına istek yok; sayfa başına 100 oyun, 24 saat önbellek, `data/steam_turkish.json`). Oyunlar `prices.json` içinde `"turkish": true` alır; sitede 🇹🇷 filtresi ve TR rozeti görünür. Kapatmak için `config.json > steam_turkish: false`. Sadece Steam'den bilinir: Epic/GOG'a özgü oyunlar işaretlenmez, AppID'si olmayan kartlara dokunulmaz. Liste okunamazsa eski işaretler korunur.
- **Oyun ayrıntıları (Steam):** ekran görüntüleri, tür, kategori, yapımcı/yayıncı, hikaye/açıklama, çıkış tarihi, Metacritic ve desteklenen diller çekilir (Türkçe metin istenir; mağazada yoksa İngilizce gelir). Steam bunu oyun başına TEK istekle verdiği için en popülerlerden başlanır: tam taramada 400, hızlı taramada 120 oyun (`config.json > details_per_run`, `details_per_run_quick`); sonuçlar veritabanında (`game_details`) kalır, 30 günde bir yenilenir, kalanlar sonraki turlarda tamamlanır. Hemen doldurmak için: `python main.py detay --limit 2000` (tarama gerekmez; Steam 429 verirse nazikçe durur, tekrar çalıştırınca kaldığı yerden sürer). Ağır alanlar yalnızca oyun sayfası parçalarına (`data/games/xx.json`) yazılır; `prices.json`'a sadece `genres` girer (tür filtresi için). Kapatmak: `details_enabled: false`. Sadece Steam'de olan oyunlar için; Epic/GOG'a özgü oyunlarda ayrıntı yoktur.
- **Eneba hızı:** Eneba yaklaşık 7 sn/sayfa hızından fazlasına 429 veriyor; bu yüzden asıl kazanç gereksiz sayfaları gezmemekten gelir: gift card/software/konsol kategorileri atlanır, üst üste 6 sayfada oyun çıkmazsa liste bırakılır, Eneba en fazla 20 dk (hızlı taramada 8 dk) sürer (`config.json > time_budgets_min`, `quick_time_budgets_min`); log'ta "HIZ:" satırı sayfa/dk ve 429 sayısını gösterir.
- **Eneba kapsamı:** `/store/all` yanında `/store/pc-game-keys`, sitedeki kategori sayfaları ve sıralama varyantları gezilir (yeni ürün vermeyenler tek istekle bırakılır). Hızlı taramada Eneba sınırı 12000 (`quick_limits`).
- **Steam popüler oyunlar:** liste yorum sayısına göre sıralı gelir; `config.json > steam_min_reviews` (varsayılan 10) kadar yorumdan az oyunlar alınmaz, üst üste 3 sayfa (300 oyun) hiç uygun oyun yoksa Steam taraması biter. 0 yaparsanız filtre kapanır. Steam arama sonucunda yorum sayısı okunamazsa (biçim değişirse) filtre uygulanmaz ve uyarı yazılır.
- `canli`: her `refresh_hours` (2) saatte **hızlı tarama**, her `full_every_hours` (24) saatte **tam tarama**. Tarama sürerken site eski veriyle çalışır.
- Hız ayarı `config.json > interval_scale` (0.6). Mağaza 429 verirse o mağazaya giden istekler otomatik yavaşlar (en fazla 3x), düzelince hızlanır.
  Steam, Eneba ve CheapShark sert sınırlı olduğu için sabit hızda çalışır.
- 429/hata yüzünden yarım kalan mağaza tabloda **KISMİ** görünür, eski fiyatları korunur, `data/status.json > uyarilar` listesine yazılır.
- CheapShark kotası dolarsa en uzun süredir taranmamış mağaza bir sonraki turda önce taranır.
- `stale_hours` (72) saatten eski fiyat siteye çıkmaz; veri 6 saatten eskiyse sayfada uyarı görünür.

## E-Pin / oyun içi bakiye (Valorant VP, Robux, PUBG UC, LoL RP ...)
Oyun fiyat hattından **bağımsız** modül (`epin/`): veritabanına dokunmaz, `data/epin.json` üretir; site sayfası `web/epin.html` (menüde **E-Pin**).
Desteklenen ürünler (30+): Valorant VP, LoL RP, Wild Rift, Roblox, PUBG Mobile UC / PC G-Coin, Free Fire, Mobile Legends, Genshin, Fortnite, CoD Mobile, Brawl Stars, Clash of Clans/Royale, Honor of Kings, Whiteout Survival, Lords Mobile, Metin2, Rise Online, Black Desert, Apex, EA FC, Minecraft, Delta Force, Zula, Wolfteam ve **hediye kartları** (Steam Cüzdan, Google Play, PlayStation, Xbox, App Store, Razer Gold; nominal değere göre indirim % gösterilir). Katalog büyüyünce (`urun_imza` değişince) otomatik mağazalar bir kez yeniden keşfedilir; mevcut sayfalar silinmez, yeni oyunlar eklenir.

**Sayfa (`epin.html`):** açılışta fırsat vitrini (mağazalar arası en büyük fiyat farkları, mağaza indirimleri, nominalin altındaki kartlar), kategori sekmeleri (Mobil / PC / MMO / Hediye Kartları), oyun arama, oyun kartları (en ucuz birim fiyatla), karşılaştırılan mağaza listesi; oyuna tıklayınca paketler, bölge filtresi ve tüm mağaza teklifleri.

| Amaç | Komut |
|---|---|
| Arayüzü uydurma örnek veriyle dene (yayına alınmaz) | `python main.py epin --demo` |
| Gerçek veriyi üret (elle girilen + etkin mağazalar) | `python main.py epin` |
| Tek mağaza dene | `python main.py epin --stores vatangame -v` |
| Bir sayfada ne okunuyor? (mağaza eklemeden önce) | `python main.py epin --dene https://vatangame.com/oyunlar/valorant-vp --urun valorant` |
| Sayfası henüz bilinmeyen mağazaların ürün sayfalarını bul | `python main.py epin --kesfet` (veya `--kesfet https://site.com/`) |
| Sadece mağazalardan oku | `python main.py epin --no-manual` |

**Veri kaynakları**
1. `data/epin_manuel.json` — elle/başka araçla girilen fiyatlar (hemen çalışır). Alanlar: `product, amount, shop, price, url` (+ `currency` (TRY), `region` (TR/EU/NA/Global), `regular`, `updated` YYYY-MM-DD). 14 günden eski satırlar siteye çıkmaz.
2. `data/epin_magazalar.json` — mağaza ürün sayfalarını otomatik okur (VatanGame, Oyunfor, ByNoGame hazır; diğer 12 mağaza (GameSatış, Perdigital, Klasgame, EPİN.com.tr, Oyuneks, Foxepin, Dijipin, Kabasakal, İtemsatış, Foxngame, Playsultan, S2G) `pages` boş gelir: `python main.py epin` ilk çalışmada ana sayfalarını gezip ürün sayfalarını **kendi bulur, fiyat okunabildiğini doğrular ve `epin_magazalar.json`'a yazar**; sonraki çalışmalarda direkt okur. Adres değişirse `python main.py epin --kur`. Mağazalar paralel taranır. Üçüncü okuma yöntemi: sayfaya gömülü JSON (Next.js `__NEXT_DATA__`, JSON-LD) — JavaScript ile çizilen ama veriyi sayfaya gömen siteler için. İki okuma yöntemi: bağlantılı kartlar ve bağlantısız kart metni; aynı miktar birden çok yerde geçerse çoğunluk fiyatı alınır, sayfa medyanından 3 kattan fazla sapan birim fiyatlar atılır. 0 teklif veren sayfa için uyarı basılır. Her mağaza için ürün sayfasının adresini **tarayıcıda doğrulayıp** `enabled: true` yapın; sayfa JavaScript ile çiziliyorsa (HTML'de fiyat yoksa) okunamaz, o mağaza için manuel dosyayı kullanın. Mağazanın otomatik okumaya izin veren kullanım şartlarını kontrol edin.
3. Yeni oyun/ürün: `data/epin_urunler.json` (`slug, name, short, emoji, game_re, unit_re`), kod değiştirmeden.

**Korumalı siteler:** Cloudflare "Just a moment" gibi tarayıcı doğrulaması veren siteler otomatik okunmaz (doğrulamayı aşmaya çalışmıyoruz). Böyle bir site görülünce mağaza `enabled:false` yapılır, nedeni `engelli` alanına yazılır ve bir daha istek atılmaz; fiyatları `epin_manuel.json` ile girebilir ya da mağazanın resmi API/ortaklık programını kullanabilirsiniz. Art arda 2 sayfa okunamazsa (örn. HTTP 503) mağaza o turda atlanır ama kapatılmaz. Hiç teklif okunamazsa mevcut `epin.json` korunur.

Notlar: kodlar **bölgeye bağlıdır**, sayfa her tekliften bölge rozetini gösterir ve bölgeye göre süzme sunar. Aynı mağaza+bölge için tek (ucuz) teklif tutulur. Döviz fiyatlar oyun hattıyla aynı kur zinciriyle TL'ye çevrilir. `build`, demo veriyi yayına almaz; `epin_manuel/magazalar/urunler.json` dosyaları yayına kopyalanmaz. `python main.py canli` açıkken e-pin fiyatları **otomatik** yenilenir (açılışta bir kez ve her oyun taramasından sonra, yani varsayılan 2 saatte bir); `epin_manuel.json`'a yaptığınız değişiklik bir sonraki turda siteye yansır. GitHub Actions iş akışında `python main.py epin` adımı (hata verirse oyun güncellemesini durdurmaz) vardır.

## Yayın
- **Sunucu:** `canli` komutunu Caddy/Nginx (HTTPS) arkasında servis olarak çalıştırın (systemd / NSSM).
- **Bilgisayar kapalıyken (GitHub):** `.github/workflows/guncelle.yml` 2 saatte bir `scrape --bulut` ile tarar ve siteyi GitHub Pages'te yayınlar. Veritabanı depoya girmez, `veri` adlı sürümde saklanır (`bulut/veri.py`). Sunucu yurt dışında olduğu için `core/kalkan.py` her mağazanın fiyatını kayıtlı Türkiye fiyatlarıyla karşılaştırır; uyuşmayan mağaza o turda atlanır. Eneba ve "Türkiye'de çalışır" sayfa denetimi yalnızca Türkiye'den çalışır.
- `config.json > site_url, contact_email` doldurun; `web/hakkinda.html` yasal metni içerir. Mağaza kullanım şartları ve affiliate kararı size aittir.

## Önemli ayarlar (`config.json`)
`provider_limits` (mağaza başına en fazla oyun; Steam 120000), `quick_limits` (hızlı tarama), `interval_scale`, `refresh_hours`, `full_every_hours`,
`stale_hours`, `strict_games`, `fuzzy_merge`, `adult_steam_tags`, `hide_adult`, `site_url`, `contact_email`.

## Dosya yapısı
```
main.py            komutlar (scrape, canli, build, clean ...)
core/              direct.py (tarama motoru) · storage.py (SQLite + dışa aktarma) · titles.py · filters.py · adult.py
                   webhttp.py · currency.py · scheduler.py · status.py · build.py · tools.py (yerel sunucu)
providers/         mağaza çekicileri (base.py, _html.py ortak ayrıştırıcı)
web/               index · liste · game · epin · go · hakkinda · 404 · ds.css · ds.js · sw.js
data/              oyunfiyat.db · prices_0.json · prices_1.json · ... · meta.json · status.json
                   · title_aliases.json · filter_overrides.json · birlesenler.txt
                   · *.lock (işlem kilidi) · *_durum.json · *_adult.json · *_imlec.json · *_turkish.json
tests/             python -m unittest discover -s tests -t .
core/engine.py, core/itad.py, stores/   eski ITAD API'li mod (`run`); kullanmıyorsanız silinebilir
docs/surum_notlari.md                    eski sürüm notları
```

Not: `export_json` artık oyunları 15.000'erli parçalara böler (`prices_N.json`), `meta.json` ile boyut/sayfa sayısı gönderir; eski tek dosya `prices.json` yazılmaz (Cloudflare 25 MiB sınırı). `.tarama.lock` eşzamanlı tarama engeller. `config.example.json` minimal örnek yapılandırmadır.
## Sorun giderme
| Belirti | Çözüm |
|---|---|
| Sayfa "Fiyat verisi okunamadı" diyor | `python main.py scrape` ya da eldeki veritabanından `python main.py export` |
| Eski tasarım/eski fiyat görünüyor | Sayfayı bir kez daha yenile (service worker arkada tazeler) ya da Ctrl+F5 |
| Bir mağaza KISMİ / engelli | `python main.py doctor`; 429 ise bekle, 403 ise mağazayı kapalı bırak |
| "Başka bir tarama çalışıyor" | Açık tarama penceresini kapat; çalışan yoksa `data/.tarama.lock` dosyasını sil |

## İpuçları
- Yeni sürümü **eski klasörün üstüne** açın (veritabanı `data/oyunfiyat.db` korunur). Yeni klasöre açarsanız `data/` içeriğini kopyalayın.
- `title_aliases.json` ve `filter_overrides.json` dosyalarının üzerine yazmayın.
- CheapShark kotası dolduysa 15 dk sonra `--force` OLMADAN tekrar çalıştırın (biten mağazalar hatırlanır).
