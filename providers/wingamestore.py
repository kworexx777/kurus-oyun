"""WinGameStore - doğrudan site okuma.
Fiyatlar USD.
CANLI SİTEDE DOĞRULANMADI: önce `python main.py probe wingamestore` çalıştırın; çıktı/`logs/probe` klasörü
sorunu gösterir. Adres veya ürün-bağlantı deseni değiştiyse aşağıdaki 3 ayar düzeltilir.
"""
import re

from providers._html import HtmlStoreProvider


class WinGameStoreProvider(HtmlStoreProvider):
    slug, name, shop_id = "wingamestore", "WinGameStore", 64
    base_url = "https://www.wingamestore.com"
    # {page} yerine sayfa numarası gelir; ilk işe yarayan adres kullanılır
    list_urls = (
        "https://www.wingamestore.com/browse/?page={page}",
        "https://www.wingamestore.com/browse/?p={page}",
        "https://www.wingamestore.com/",
    )
    product_re = r"wingamestore\.com/product/\d+"           # ürün sayfası bağlantısını tanıyan desen
    default_currency = "USD"
    first_page = 1
    # "New Releases" tek başına ~100 ürün: sitedeki tüm /listing/<ad>/ sayfaları da gezilir
    extra_listing_re = r"wingamestore\.com/listing/[^/?#]+/?$"

    def parse_page(self, markup):
        """Liste indirimsiz fiyatı yazmaz (yalnız yüzde) ve satışı kapalı ürünü de fiyatıyla gösterir."""
        cards = super().parse_page(markup)
        off = set(re.findall(r'add-to-cart disabled[^>]*?data-pid="(\d+)"', markup))
        cut = dict(re.findall(r'data-pid="(\d+)"[^>]*>\s*<span class="percentoff">-(\d+)', markup))
        for c in cards:
            m = re.search(r"/product/(\d+)", c["url"])
            pid = m.group(1) if m else ""
            c["skip"] = pid in off
            if 0 < int(cut.get(pid, 0)) < 100 and c["regular"] <= c["price"]:
                c["regular"] = round(c["price"] / (1 - int(cut[pid]) / 100), 2)
        return cards
