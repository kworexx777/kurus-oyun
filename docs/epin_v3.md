# E-Pin v3 notları

- **Şüpheli teklif filtresi** (`epin/quality.py`): ürün/bölge birim fiyat medyanından çok sapan (0,4x altı, 3x üstü), aynı paketi satan ≥3 mağazanın medyanından çok sapan (0,5x altı, 2,5x üstü) ve nominalinden %30+ ucuz/%40+ pahalı hediye kartları `sus` alır. Silinmez; sitede uyarıyla sona konur, en ucuz/fırsat hesabına girmez. Eşikler quality.py başında.
- **Fiyat geçmişi** (`epin/history.py`): her çalıştırmada paket+bölge başına günlük en düşük (şüpheli olmayan) fiyat `data/epin_gecmis.json` dosyasına yazılır (120 gün). Sitede 30 günlük grafik, "30 günün en düşüğü", düşüş/artış %, ortalamaya göre fark gösterilir. İlk günlerde "geçmiş birikiyor" yazar. `--demo` gerçek geçmişi bozmaz (`epin_gecmis_demo.json`).
- **Fiyat alarmı**: tarayıcıda (localStorage) saklanır; sayfa açılınca kontrol edilir, tetiklenince üstte bildirim çıkar. Sunucu/bildirim yok.
- **Bölge**: varsayılan yalnızca TR + Global (`epin_magazalar.json > "bolgeler"`).
- GitHub Actions'ta `data/` zaten commit'lendiği için geçmiş dosyası otomatik korunur.

## v4 eklemeleri
- **Miktar hesaplayıcı** (`web/epin-calc.js`): "3000 VP lazım" yazınca en az o kadar birimi en ucuza getiren paket kombinasyonu (mağazalar karışık) ve tek mağazadan alış seçenekleri. Sonuç bağlantıya yazılır (`#valorant?h=3000`).
- **Paylaşılabilir bağlantı**: bölge, sıralama ve hesap miktarı adreste durur; "Bağlantıyı kopyala" düğmesi.
- **Mağaza fiyat endeksi**: aynı paketlerde (en az 3 mağaza satıyorsa) mağazanın medyana göre ortalama farkı. Yalnızca fiyat seviyesi; güvenilirlik göstergesi değil.
- **Veri sağlığı** (`epin/health.py`, `data/epin_saglik.json`): mağaza teklif sayısı önceki medyanın yarısının altına düşerse ya da 0 olursa ve kapatılmış (Cloudflare vb.) mağazalar sitede listelenir; bozulan ayrıştırıcı fark edilir.
