# E-Pin v5: görsel tasarım

- **Kapak sanatı:** her oyun için marka renkli, katmanlı (gradyan + doku + büyük simge) üretilmiş kapak; görsel olmasa da kartlar canlı görünür. Bilinmeyen/özel ürünler slug'dan sabit renk alır.
- **Gerçek görseller:** `web/img/epin/<slug>.jpg` (+ isteğe bağlı `<slug>_hero.jpg`) varsa kapak sanatının üstüne yumuşak geçişle biner. Görsel 404 olursa sessizce kapak sanatına döner. Ayrıntı: web/img/epin/README.txt
- **`python main.py epin --gorsel`:** Steam'deki oyunların (PUBG PC, Apex, Black Desert, Delta Force) mağaza görsellerini ve `data/epin_gorseller.json` adreslerini indirir; yalnızca https, 4 MB üstü ve görsel olmayan dosyalar reddedilir.
- **Ana sayfa:** otomatik dönen vitrin slider'ı (fırsatlar; klavye/odak ve "hareketi azalt" ayarına duyarlı), poster kartlar, kapak şeritli fırsat kartları, mobilde yatay kaydırmalı fırsatlar.
- **Oyun sayfası:** büyük hero banner, paket kartlarında marka madalyonu (paket büyüdükçe büyür), en avantajlı paket vurgusu.
