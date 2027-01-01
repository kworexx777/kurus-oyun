# Kuruş Oyun Motoru

## Tarama süresi (tam tarama ~57 dk -> hedef ~20 dk)
Tam taramanın büyük kısmı Steam'in arama sayfası hız sınırında (~30 sayfa/dk), CheapShark/Eneba 429 beklemelerinde ve her turda yeniden
toplanan Türkçe/+18 listelerinde geçiyordu. Değişiklikler:
- **Steam dönüşümlü tarama**: en popüler `steam_hot_games` (8000) oyun HER turda, uzun kuyruk `steam_tail_chunk` (28000) oyunluk dilimlerle sırayla
  taranır (kaldığı yer `data/steam_imlec.json`). Kuyruk ~2 turda döner, bu yüzden tam tarama günde en az 1 kez çalışmalı. Tüm listeyi eskisi gibi
  taramak için `python main.py scrape --steam-hepsi` (calistir.bat > 9) ya da `steam_hot_games: 0`. Dönüşümlü turda Steam'in eski fiyatları silinmez;
  `stale_hours` (96) dolan fiyatlar siteden zaten çıkar.
- **Mağaza başına süre sınırı** (`time_budgets_min`; hızlı tarama için `quick_time_budgets_min`): steam 14, cheapshark 10, eneba 8 dk. 429 beklemesi
  sınıra sığmıyorsa hiç beklenmez; mağaza yarım sayılır (eski fiyatları korunur), kalanı sonraki turda.
- Steam Türkçe-destek ve +18 listeleri 72 saat önbellekte (`steam_list_cache_hours`; eskiden 24 saat = her tam turda yeniden). Hızlı turlar bu listeleri hiç yenilemez.
- Steam istek aralığı 1.2 -> 2.0 sn: 429 + 20-60 sn bekleme yerine sabit hız.
- Oyun ayrıntıları en fazla `details_time_budget_min` (2.5) dk; kalanı sonraki turlarda çekilir.

IsThereAnyDeal (ITAD) API'sinden oyun fiyatlarını çeker, dolar (ve diğer döviz) fiyatlarını TCMB kuruyla TL'ye çevirir,
SQLite'a yazar ve web sitenizin okuyacağı `data/prices.json` dosyasını üretir.
Sadece Python 3.9+ gerekir; **kurulacak paket yok**.

## API'siz mod (anahtar gerekmez)

**Ctrl+C güvenli:** veriler her ~4000 fiyatta ve her mağaza bitince veritabanına yazılır; durdurursan o ana kadarki
veri kalır ve `data/prices.json` yine üretilir (eski fiyatlar bu durumda silinmez).

**+18 uyarısı:** `prices.json` içinde yetişkin oyunlarda `"adult": true` ve `"adult_warning": "18+ ..."` alanı bulunur
(sitende bu alana göre uyarı/rozet göster). Tespit: Steam'de Hentai / Sexual Content / NSFW etiketleri + tüm
mağazalarda başlık/bağlantı anahtar kelimeleri. Uyarı amaçlıdır, hatalı olabilir; elle düzeltmek için
`data/filter_overrides.json` içine `{"adult_ids": ["d-oyun-adi"], "not_adult_ids": ["d-baska-oyun"]}` yaz.
`config.json` içinde `"hide_adult": true` yaparsan +18 oyunlar JSON'dan tamamen çıkar. `python main.py search <ad>` ve
`stats` da +18 işaretini gösterir.

```bash
python main.py scrape --max-games 200            # küçük deneme
python main.py scrape --stores steam,gog -v      # tek tek dene, ayrıntılı log
python main.py scrape                            # tam tarama; hedefler config.json > provider_limits
                                                 # (steam 60000, epic 20000, gog 20000, cheapshark HER mağaza 20000)
```
`providers/` altındaki çekiciler mağazalardan doğrudan okur: **steam, epic, gog** gerçek TL fiyat verir;
**cheapshark** GamersGate, GreenManGaming, Humble, Fanatical, WinGameStore, GamesPlanet vb. için USD fiyat verir
(TCMB kuruyla TL'ye çevrilir). Aynı oyun mağazalar arasında başlık normalleştirme ve Steam AppID ile eşlenir.
CheapShark mağazaları öncelik sırasıyla (Humble, GreenManGaming, Fanatical, ...) taranır; tamamlanan mağaza `data/cheapshark_durum.json` dosyasına yazılır ve 12 saat içinde tekrar taranmaz. Yarıda kalırsa (429) aynı komutu birkaç dk sonra tekrar çalıştırın, kaldığı yerden devam eder (`--force` hepsini yeniden tarar).
CheapShark hız sınırına (429) takılırsa 30-120 sn bekler, olmazsa o ana kadarki fiyatları koruyup durur; 10-15 dk sonra tekrar çalıştırın.
Bir mağaza çökerse (site değişti / bot engeli) sadece o atlanır, eski fiyatları silinmez.
**Mağaza yanıt biçimleri canlı sitede henüz doğrulanmadı**; hata alırsanız `-v` çıktısını ve `logs/` dosyasını inceleyin.
Yeni mağaza: `providers/` altına `BaseProvider`'dan türeyen bir dosya ekleyin.

### Mağaza dosyaları (providers/)
Her mağaza kendi dosyası: `humble.py` (JSON), `gamersgate.py`, `greenmangaming.py`, `ubisoft.py` (TL), `fanatical.py`,
`wingamestore.py`, `gamebillet.py`, `voidu.py`, `gamesplanet.py`, `indiegala.py` (HTML okur) + `steam/epic/gog`.
HTML mağazalarda dosyadaki 3 ayar yeterlidir: `list_urls` (sayfa adresleri), `product_re` (ürün bağlantısı deseni),
`default_currency`. Sayfalama çalışmazsa motor sayfadaki sayfa bağlantılarından ve liste/kategori sayfalarından kendisi bulmaya çalışır.
Humble ve Gamesplanet Cloudflare ile engelli: sadece onlar için CheapShark yedeği çalışır (`providers/cheapshark.py` > TR_STORES).
**Bu 10 mağaza canlı sitede doğrulanmadı.** Önce teşhis:
```bash
python main.py probe              # tüm mağazalar; ham sayfalar logs/probe/ altına kaydedilir
python main.py probe humble ubisoft
```
Özet "kaç kart okundu, JS ile mi çiziliyor, bot engeli var mı" söyler. Çalışmayanlar için `logs\probe` klasörünü zip'leyip gönderin.

## Hızlı başlangıç (ITAD API'li mod)

```bash
python main.py check              # 0) API anahtarı çalışıyor mu? (403 alırsanız anahtarı yenileyin)
python main.py shops              # 1) Türkiye'de desteklenen ITAD mağazaları ve modül eşleşmesi
python main.py rate               # 2) USD/TL kuru geliyor mu?
python main.py run --max-games 50 # 3) küçük bir deneme
python main.py run                # 4) tam tarama (varsayılan mağaza başına en fazla 60000; config.json'da max_games)
python main.py search elden       # veritabanında ara
python main.py stats              # özet
```

API anahtarı `.env` dosyasında (`ITAD_API_KEY=...`). `.env` git'e girmez (`.gitignore`).

## Klasör yapısı

```
main.py              komut satırı
config.json          ayarlar (ülke, oyun sayısı, filtre türleri, elle yedek kur ...)
.env                 API anahtarı
core/
  engine.py          ana akış: mağaza eşle -> oyun keşfet -> filtrele -> fiyat çek -> TL'ye çevir -> kaydet
  itad.py            ITAD uç noktaları (yollar en üstte PATHS içinde)
  http.py            istek hızı sınırı, yeniden deneme, 429 Retry-After
  currency.py        TCMB -> er-api -> önbellek -> config yedek kuru
  filters.py         DLC / ses paketi / geliştirici aracı filtresi
  storage.py         SQLite + prices.json
stores/              HER MAĞAZA AYRI DOSYA (steam.py, epic.py, gog.py ...)
  _sablon.py         yeni mağaza şablonu
data/filter_overrides.json   filtre düzeltmeleri (kod değiştirmeden)
logs/oyunfiyat.log   ayrıntılı log
tests/               python -m unittest discover -s tests -t .
```

## Hata olunca nereye bakılır

| Belirti | Bakılacak yer |
|---|---|
| Bir mağazanın fiyatı gelmiyor / "ITAD'de eşleşmeyen modül" uyarısı | `python main.py shops` çıktısına bakın, `stores/<magaza>.py` içindeki `match_titles` listesine ITAD'deki gerçek adı ekleyin |
| Bir mağaza hata veriyor | Özet tablosunda "hatalı/DEVRE DIŞI" yazar ve düzeltilecek dosyayı söyler. Diğer mağazalar çalışmaya devam eder |
| Bir mağazaya özel kural lazım (ör. paket linklerini atla) | O mağazanın dosyasında `accept()` / `transform()` yazın (örnek `_sablon.py` içinde) |
| DLC/soundtrack sızıyor | `data/filter_overrides.json` -> `exclude_title_regex` veya `exclude_ids` |
| Gerçek bir oyun yanlışlıkla elendi | aynı dosyada `include_ids` (oyun UUID'si) |
| API yolu değişti / 404 | `core/itad.py` en üstteki `PATHS` |
| 401 hatası | anahtar yanlış; ya da `config.json`'a `"auth_mode": "query"` yazıp deneyin |
| Kur alınamıyor | `config.json` -> `"usd_try_fallback": 42.0` (sadece yedek) |

Bozuk bir mağaza dosyası (söz dizimi hatası) bile sadece kendisini atlatır; `python main.py shops` yüklenemeyen dosyayı gösterir.

## Yeni mağaza eklemek

`stores/_sablon.py` dosyasını `stores/yenimagaza.py` olarak kopyalayın, `slug`, `name`, `match_titles` alanlarını doldurun. Başka yere kayıt gerekmez.

## Filtre kuralları

1. ITAD `type` alanı: varsayılan sadece `game` (`config.json` -> `allowed_types`).
2. Başlık desenleri: soundtrack/OST, ses/ses paketi, artbook, season pass, DLC/add-on, kozmetik paketler, upgrade, geliştirici araçları (REDkit, Creation Kit, SDK, dedicated server, level editor ...), demo/beta/playtest.

Elenen oyunların nedenleri her çalıştırmanın özetinde sayılarıyla yazılır; filtreyi buna bakarak ayarlayın.

## Kur

Para birimi TRY ise olduğu gibi kalır, USD (veya TCMB'nin listesindeki başka döviz) ise güncel kurla TL'ye çevrilir.
Varsayılan TCMB `ForexSelling`; `config.json` -> `fx_rate_field` ile değişir. Kur 6 saat önbelleğe alınır.
Hiçbir kaynaktan kur alınamazsa ve yedek kur de yoksa çalıştırma durur; kursuz fiyat yazılmaz.

## Çıktı (`data/prices.json`)

Her oyun için fiyata göre sıralı `offers` listesi, `best_price_try`, `best_store`; her fiyatta `price_try`, `regular_try`, `cut`,
orijinal tutar/para birimi/kur, link, drm, platform bulunur. Dosya atomik yazılır (yarım dosya kalmaz).
Fiyat değişimleri `price_history` tablosunda tutulur.

## Zamanlama

Linux/Mac: `0 */6 * * * cd /yol/oyunfiyat && python3 main.py run`
Windows: Görev Zamanlayıcı ile `python main.py run`.


## Mağaza kapsamı (sadece Türkiye destekli)

Kullanılan mağaza listesi **ITAD'nin `country=TR` için döndürdüğü mağazalardır**; başka hiçbir mağaza taranmaz.
- `stores/` altında modülü olan mağaza modülünü kullanır (özel kural/ad düzeltmesi için).
- Modülü olmayan TR mağazaları için otomatik *genel modül* oluşturulur (`auto_generic_stores`, varsayılan açık),
  böylece fiyatlar atlanmaz. Kapatmak için `config.json` içine `"auto_generic_stores": false`.
- ITAD'nin TR listesinde olmayan modüller (ör. eski amazon/itchio/voidu) kaldırıldı / kullanılmaz.

## API anahtarı 403 verirse

`python main.py check` "Invalid or expired api key" diyorsa anahtar ITAD tarafında geçersizdir
(`shops` komutu anahtar istemediği için çalışır görünür). https://isthereanydeal.com/apps/ adresinden
anahtarı yenileyip `.env` içine `ITAD_API_KEY=...` olarak yazın (tırnaksız).

## Kapsamı artıran geçişler (son sürüm)
Steam (5 sıralama), Epic (7 geçiş), GOG (7 sıralama) ve HTML mağazalar (kategori + 11 sıralama varyantı) aynı kataloğu
farklı sıralamalarla yeniden tarar; tekrarlar elenir, desteklenmeyen sıralama 1 istekle geçilir. CheapShark yedek
mağaza listesine dlgamer, nuuvem, gamesload, dreamgame, allyouplay eklendi (Türkiye satışı doğrulanmadı;
istemezsen `providers/cheapshark.py` > TR_STORES'tan sil). Log'da "sıralama ... +N yeni" satırları hangi geçişin işe yaradığını gösterir.

## Hız (v15)
Steam fiyatı arama sonucunun içinden okunur (ilk sayfada appdetails ile doğrulanır; uyuşmazsa eski yola döner) -> ~3 kat hızlı.
Bozuk tek sayfa artık tüm geçişi öldürmez (3 deneme, sonra atlanır). Yeni oyun çıkmayan geçişler 12 sayfada biter.

## Steam kısıtlaması + yeni mağazalar (v16)
Steam artık sadece en çok yorumlanan 25.000 oyunla sınırlı (`config.json > provider_limits > steam`); diğer mağazalara
yer açıldı. Eski veritabanında kalan fazla Steam fiyatları ilk çalıştırmada silinir (`prune_on_limit`).
Deneysel yeni mağaza dosyaları: 2game, kinguin, gamivo, eneba (providers/). Siteler JS/bot koruması kullanıyorsa
log'da hata görürsün ve sadece o mağaza atlanır; `python main.py probe kinguin` ile teşhis edilir.

## Site, teşhis, kolay kullanım (v19)
- `calistir.bat` (Windows): menüden teşhis / deneme / tam tarama / siteyi aç.
- `python main.py doctor`: Python, yazma izni, kur ve her mağazanın erişilebilirliği (engelli / hız sınırı / ulaşılamaz).
- `python main.py serve`: `web/index.html` sitesini http://localhost:8000 adresinde açar (arama, mağaza filtresi, indirim
  filtresi, sıralama, en ucuz mağaza vurgusu). +18 oyunlar varsayılan gizlidir; "+18 içerikleri göster" 18 yaş onayı ister.
  Sunucu yalnızca `web/` ve `data/*.json` dosyalarını verir (veritabanı, config ve loglar kapalı). Ağdan erişim: `--host 0.0.0.0`.
- Siteyi kendi sunucuna koyacaksan `web/index.html` ve `data/prices.json` dosyalarını aynı düzende (`web/` ve `data/`) yükle.

## Sürümlerin tek kartta birleşmesi (v21)
"Grand Theft Auto V", "... Enhanced", "... Premium Online Edition ... Rockstar Games Launcher Key GLOBAL" gibi başlıklar tek
oyun kartında toplanır (edition/launcher/key/bölge ekleri atılır). Her mağazada en ucuz sürüm gösterilir, mağaza satırının
altında ham ürün adı (`label`) görünür. Kart başlığı en temiz mağaza başlığıdır (Steam/Epic/GOG öncelikli).
Siteyi güncellemek için `python main.py scrape` (eski bölünmüş kayıtlar ilk tam taramada temizlenir) ya da hızlıca
`python main.py export` çalıştır. Kartlarda Steam kapak görseli (Steam AppID'si bilinen oyunlarda), mağaza sayısı,
tasarruf, maksimum fiyat filtresi ve açık/koyu tema düğmesi var.

## Görseller ve daha fazla birleşme (v22)
Kapak görseli: Steam (AppID'den), Epic (keyImages), GOG (coverHorizontal), CheapShark (thumb) ve HTML mağazalarda kartın
içindeki `<img>` / JSON-LD `image`. Oyun başına en iyi kaynak seçilir (Steam > Epic > GOG > diğer). `prices.json` içinde
oyunun `image` alanı vardır. Başlık eşleştirmede Roma rakamları rakama çevrilir (GTA V = GTA 5, Civilization VI = 6),
"Sid Meier's / Tom Clancy's" önekleri ve "Digital Download / Base Game / Pre-order" gibi ekler yok sayılır.
Site: Steam/Epic tarzı görsel kartlar; karta tıklayınca tüm mağaza fiyatları, sürüm adı ve "Mağazaya git" düğmeleri açılır.

## Oyun sayfası, yönlendirme ekranı, CheapShark direkt bağlantı (v23)
- Ana sayfada bir karta tıklayınca oyun **yeni sekmede** `web/game.html` açılır (büyük görsel, tüm mağaza fiyatları).
  Sayfa tüm `prices.json` yerine sadece kendi küçük parçasını (`data/games/xx.json`) okur, hızlı açılır.
- "Mağazaya git" önce **kendi yükleniyor ekranımız** (`web/go.html`) açılır, sonra mağazaya geçer.
- **CheapShark ekranı açılmaz:** CheapShark kaynaklı fiyatlarda (IndieGala, Fanatical, GreenManGaming, Gamesplanet...)
  mağazanın gerçek adresi `python main.py serve` sunucusu üzerinden çözülür (önbelleğe alınır) ve doğrudan mağazaya gidilir.
  Hepsini önceden çözmek için: `python main.py resolve --limit 2000` (yaklaşık 1,2 sn/adres; Ctrl+C güvenli) —
  sonra siteler hemen direkt bağlantı verir. Çözülemezse eski CheapShark bağlantısına düşer.
- Siteyi kendi sunucuna koyacaksan `web/`, `data/prices.json`, `data/games/` yüklenir. Çözümleme için bir arka uç (`/api/resolve`)
  gerekir; yoksa önce `resolve` komutunu çalıştır, çözülmüş adresler JSON'a yazılır.

## Sadece oyunlar (v24)
DLC, paket ("... Car Pack", "Triple Pack"), bundle, genişleme (Expansion), season/battle pass, hediye kartı, soundtrack,
artbook, demo ve geliştirici araçları elenir; filtre her mağazanın **ham başlığına** uygulanır. Eski veritabanını temizlemek için:
`python main.py clean` (ya da `export` zaten önce temizler). Yanlış eleneni geri almak için `data/filter_overrides.json` >
`include_ids`, kaçanı atmak için `exclude_ids` / `exclude_title_regex`.

## Oyun içi para ve DLC alt başlıkları (v25)
Elenenler: "PUBG Mobile 10 UC", "6480 Genesis Crystals", "Free Fire Diamonds" gibi oyun içi para; ayrıca
"Oyun Adı - Alt Başlık" biçimindeki ve Steam/Epic/GOG'da bulunmayan kayıtlar (öneki bu mağazalarda gerçek oyunsa), örn.
"Sniper Ghost Warrior 3 - Compound Bow". Bu ikinci kural tarama sonunda ve `clean` / `export` komutlarında çalışır;
Steam/Epic/GOG listesi yeterince dolu değilse (kısa deneme) karar vermez.

## Katı "sadece oyun" modu (v26, `strict_games: true` varsayılan)
Tek tek örnekleri elemek yerine güvenilir katalogla doğrulama: Steam (sadece oyun kategorisi), Epic (temel oyun) ve GOG listesi
"gerçek oyun" sayılır.
1. **Eneba ve CheapShark kaynaklı mağazalar** (gürültülü: top-up, DLC, bundle, hediye kartı, oyun içi para satarlar): sadece
   güvenilir katalogdaki bir oyunla eşleşen fiyatlar kalır. Eşleşmeyen her şey silinir (PUBG Mobile UC, Compound Bow vb. hepsi).
2. **Diğer mağazalar** (GamersGate, GameBillet, Voidu, WinGameStore, Ubisoft): adı güvenilir bir oyunla başlayıp devamında
   ek kelime olanlar DLC sayılır ("Sniper Ghost Warrior 3 Compound Bow"). Devam oyunları (sadece sayı) ve "Remastered/Collection" kalır.
Kural tarama sonunda, `clean` ve `export` komutlarında uygulanır. Kapatmak için `config.json` > `"strict_games": false`.
Bedeli: yalnızca Eneba/CheapShark'ta satılan ve Steam/Epic/GOG'da bulunmayan gerçek oyunlar (ör. sadece Battle.net/EA oyunları) bu mağazalardan gelmez.

## Takma adlar: farklı adlar tek kartta (v28)
"GTA 5", "GTA V" ve "Grand Theft Auto V" aynı kartta görünür; "RDR2", "CoD ...", "TW3" gibi kısaltmalar da gerçek adlarına bağlanır
(`core/titles.py` > `BUILTIN_ALIASES`). Kendi eşleşmelerini `data/title_aliases.json` içine yaz (`"kısaltma": "gerçek ad"`; başlığın
başındaki ifadeye bakar). Değişiklikten sonra `python main.py clean` çalıştır: eski veritabanındaki ayrı kartlar da birleşir
(aynı mağazadan iki fiyat varsa ucuzu kalır). Tarama sonunda bu birleştirme otomatik yapılır.

## Otomatik ad birleştirme (v29)
Aynı oyunun iki kartta görünmemesi için üç katman çalışır:
1. **Başlık kuralları** (her oyunda): Roma rakamı (VI = 6), edition/key/bölge ekleri, "The/Sid Meier's" önekleri, Steam AppID.
2. **Takma adlar** (`core/titles.py` > `BUILTIN_ALIASES`, ~100 yaygın kısaltma; kendi eklerin `data/title_aliases.json`): GTA 5, RDR2, BG3, FF7, CoD BO6, Skyrim...
3. **Otomatik alt başlık birleştirme** (`config.json` > `"fuzzy_merge": true`): Steam/Epic/GOG'da OLMAYAN kısa bir ad, katalogdaki TEK bir oyunun adının
   başıysa o oyunla birleşir ("Witcher 3" -> "The Witcher 3: Wild Hunt"). Birleşmeyenler: devam oyunları (sonraki kelime sayı: Hades / Hades II),
   fiyatı 5 kattan fazla farklı olanlar, birden fazla adayı olanlar.
Birleşenlerin listesi tarama sonunda `data/birlesenler.txt` dosyasına yazılır. Yanlış birleşen olursa adını `data/title_aliases.json` >
`"ayir"` listesine ekle. Eski veritabanı için `python main.py clean` çalıştır.

## Canlı yayın ve otomatik güncelleme (v30)
**Sunucuda (önerilen):** `python main.py canli --host 0.0.0.0 --port 8000`
Siteyi açar ve arka planda **2 saatte bir** otomatik tarar (`config.json > refresh_hours`). Her turda *hızlı tarama* (popüler oyunlar, birkaç
dakika), 24 saatte bir *tam tarama* yapılır (`full_every_hours`). Tarama sürerken site eski veriyle çalışır; dosya atomik yazılır. Tarayıcıdaki
sayfa `data/meta.json`'u 10 dakikada bir yoklar ve yeni veri varsa kendini yeniler. Sunucu yeniden başlarsa veri tazeyse gereksiz tarama yapılmaz.
Windows'ta `calistir.bat` > 6. Sürekli çalışması için Nginx/Caddy (HTTPS) arkasına koyun ve servis olarak başlatın (systemd / NSSM / pm2).

**Statik hosting:** `python main.py build --url https://siteadi.com` -> `dist/` (web + data + robots.txt + sitemap.xml + `_headers`).
`.github/workflows/guncelle.yml` bunu her 2 saatte bir GitHub Pages'e yayınlar (bazı mağazalar GitHub IP'lerini engelleyebilir; olursa `canli`).
`/api/resolve` statik yayında yoktur; CheapShark bağlantıları otomatik olarak CheapShark yönlendirmesine düşer.

**Hız:** gzip, `interval_scale` (varsayılan 0.6 = bekleme süreleri %40 kısa; 429/engel çoğalırsa 0.8-1.0 yapın), hızlı tarama modu
(`python main.py scrape --quick`), CheapShark mağazaları 2 saatlik döngüde yenilenir.
**İzleme:** her taramadan sonra `data/status.json` (mağaza başına alınan fiyat, hata, `uyarilar`: bozulan çekiciler).
**Eski veri:** `stale_hours` (72) saatten eski fiyat siteye çıkmaz; 6 saatten eski veride sayfada uyarı görünür.
**Yasal:** `web/hakkinda.html` (hakkında, fiyat uyarısı, ortaklık, gizlilik); `config.json > contact_email` yazın. Scraping izinleri ve
affiliate programları sizin kararınızdır: yayına almadan önce mağaza kullanım şartlarını kontrol edin.

## +18 işareti (v33)
+18 yalnızca **cinsel/pornografik** içerik içindir; şiddet, gore veya korku hiçbir zaman +18 sayılmaz. Kaynaklar: Steam'in Hentai ve NSFW etiketleri
(`config.json > adult_steam_tags`, varsayılan `[9130, 24904]`; geniş "Sexual Content" etiketi 12095 sıradan oyunları da kapsadığı için kapalı),
başlık/bağlantı anahtar kelimeleri (hentai, eroge, nsfw, porn, xxx...) ve elle `data/filter_overrides.json > adult_ids / not_adult_ids`.
Eski veritabanındaki işaretleri yenilemek için: `python main.py clean --adult-reset`, sonra bir tarama.
