"""Bulut taraması: yurt dışından okunan fiyat Türkiye fiyatı sanılmasın."""
import unittest

from core.kalkan import koru
from providers.base import RawOffer


def teklif(i, fiyat, para="USD"):
    return RawOffer(title=f"Oyun {i}", store_slug="x", shop_id=5, shop_title="X", price=fiyat / 2, regular=fiyat, currency=para, url=f"u{i}")


class Cekici:
    slug, incomplete, note = "x", False, ""

    def __init__(self, teklifler):
        self.teklifler, self.verdicts = teklifler, {}

    def fetch(self, limit):
        for t in self.teklifler:
            self.verdicts[t.url] = (False, True)
            yield t


class Kalkan(unittest.TestCase):
    KAYIT = {5: ("USD", {f"u{i}": 10.0 + i for i in range(100)})}

    def tara(self, teklifler):
        c = Cekici(teklifler)
        koru(c, self.KAYIT)
        return c, list(c.fetch(0))

    def test_turkiye_fiyati_gecer(self):
        c, out = self.tara([teklif(i, 10.0 + i) for i in range(100)] + [teklif(500, 7)])
        self.assertEqual(len(out), 101)
        self.assertFalse(c.incomplete)
        self.assertEqual(dict(c.verdicts), {})              # ülkeye göre değişen bilgi kaydedilmez

    def test_baska_ulkenin_fiyati_alinmaz(self):
        c, out = self.tara([teklif(i, (10.0 + i) * 1.6) for i in range(100)])
        self.assertEqual(out, [])
        self.assertTrue(c.incomplete)

    def test_baska_para_birimi_alinmaz(self):
        c, out = self.tara([teklif(i, 10.0 + i, "EUR") for i in range(100)])
        self.assertEqual(out, [])
        self.assertTrue(c.incomplete)

    def test_karsilastirilamayan_magaza_alinmaz(self):
        c, out = self.tara([teklif(1000 + i, 5) for i in range(60)])
        self.assertEqual(out, [])
        self.assertTrue(c.incomplete)


if __name__ == "__main__":
    unittest.main()
