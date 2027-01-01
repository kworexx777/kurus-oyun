E-Pin oyun görselleri klasörü
=============================
Görsel yoksa site, oyuna özel renkli kapak sanatı gösterir. Görsel koyarsanız kartların ve oyun sayfasının üstünde otomatik kullanılır.

Dosya adları (slug = oyunun kısa adı: valorant, lol, roblox, pubg_mobile, free_fire, mobile_legends, genshin, fortnite, apex, minecraft ...):
  <slug>.jpg        kart / vitrin görseli (yatay; ~16:10 ya da Steam header 460x215)
  <slug>_hero.jpg   (isteğe bağlı) oyun sayfası için geniş banner (örn. 1920x620). Yoksa kart görseli çerçeveli gösterilir.
Uzantılar: .jpg .png .webp .avif

Elle koyduktan sonra:   python main.py epin --gorsel      (index.json'u günceller; normal `epin` ve `build` de günceller)
Otomatik indirme:        python main.py epin --gorsel
  - Steam'de satılan oyunlar (PUBG PC, Apex, Black Desert, Delta Force) Steam mağaza görselinden indirilir.
  - Diğerleri için data/epin_gorseller.json yazın:  {"valorant": "https://.../valorant.jpg", "lol": {"img": "https://...", "hero": "https://..."}}
    (yalnızca https adresleri)

Görseller ilgili yayıncılara aittir; yalnızca kullanım hakkınız olan görselleri (basın kiti vb.) koyun.
