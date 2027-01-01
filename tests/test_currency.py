import json
import tempfile
import unittest
from pathlib import Path

from core.currency import CurrencyConverter, FXError, parse_erapi, parse_tcmb_xml

TCMB_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Tarih_Date Tarih="01.12.2026" Date="12/01/2026" Bulten_No="2026/228">
  <Currency CrossOrder="0" Kod="USD" CurrencyCode="USD">
    <Unit>1</Unit><Isim>ABD DOLARI</Isim><CurrencyName>US DOLLAR</CurrencyName>
    <ForexBuying>42.1000</ForexBuying><ForexSelling>42.2000</ForexSelling>
    <BanknoteBuying>42.0000</BanknoteBuying><BanknoteSelling>42.3000</BanknoteSelling>
  </Currency>
  <Currency CrossOrder="9" Kod="EUR" CurrencyCode="EUR">
    <Unit>1</Unit><ForexBuying>49.0000</ForexBuying><ForexSelling>49.1000</ForexSelling>
    <BanknoteBuying>48.9</BanknoteBuying><BanknoteSelling>49.2</BanknoteSelling>
  </Currency>
  <Currency CrossOrder="11" Kod="JPY" CurrencyCode="JPY">
    <Unit>100</Unit><ForexBuying>27.0</ForexBuying><ForexSelling>27.1</ForexSelling>
    <BanknoteBuying>26.9</BanknoteBuying><BanknoteSelling>27.2</BanknoteSelling>
  </Currency>
  <Currency CrossOrder="12" Kod="XDR" CurrencyCode="XDR">
    <Unit>1</Unit><ForexBuying>55.0</ForexBuying><ForexSelling></ForexSelling>
    <BanknoteBuying></BanknoteBuying><BanknoteSelling></BanknoteSelling>
  </Currency>
</Tarih_Date>"""

ERAPI = json.dumps({"result": "success", "rates": {"USD": 1, "TRY": 42.0, "EUR": 0.86}})


class ParseTests(unittest.TestCase):
    def test_tcmb(self):
        r = parse_tcmb_xml(TCMB_XML)
        self.assertAlmostEqual(r["USD"], 42.2)
        self.assertAlmostEqual(r["EUR"], 49.1)
        self.assertAlmostEqual(r["JPY"], 0.271)        # 100 birim -> 1 birim
        self.assertAlmostEqual(r["XDR"], 55.0)         # ForexSelling boşsa ForexBuying'e düşer
        self.assertEqual(r["TRY"], 1.0)

    def test_tcmb_field(self):
        self.assertAlmostEqual(parse_tcmb_xml(TCMB_XML, "BanknoteSelling")["USD"], 42.3)

    def test_tcmb_bad(self):
        with self.assertRaises(FXError):
            parse_tcmb_xml("<html>bakım</html>")
        with self.assertRaises(FXError):
            parse_tcmb_xml("bu xml değil")

    def test_erapi(self):
        r = parse_erapi(ERAPI)
        self.assertAlmostEqual(r["USD"], 42.0)
        self.assertAlmostEqual(r["EUR"], 42.0 / 0.86)
        with self.assertRaises(FXError):
            parse_erapi(json.dumps({"result": "error"}))


class ConverterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self.tmp.name) / "fx.json"
        self.now = 1_000_000.0

    def tearDown(self):
        self.tmp.cleanup()

    def conv(self, sources, **kw):
        return CurrencyConverter(self.cache, sources=sources, clock=lambda: self.now, **kw)

    def test_usd_to_try_and_try_passthrough(self):
        c = self.conv([("t", lambda: parse_tcmb_xml(TCMB_XML))])
        c.refresh()
        self.assertEqual(c.to_try(10.0, "USD"), (422.0, 42.2))
        self.assertEqual(c.to_try(99.99, "TRY"), (99.99, 1.0))
        self.assertEqual(c.to_try(99.99, "tl"), (99.99, 1.0))
        self.assertEqual(c.to_try(10.0, "EUR")[0], 491.0)
        with self.assertRaises(FXError):
            c.to_try(1, "ZZZ")

    def test_falls_back_to_second_source(self):
        def boom():
            raise OSError("ağ yok")
        c = self.conv([("tcmb", boom), ("er", lambda: parse_erapi(ERAPI))])
        c.refresh()
        self.assertEqual(c.source, "er")
        self.assertAlmostEqual(c.usd_try, 42.0)

    def test_cache_ttl(self):
        calls = []

        def src():
            calls.append(1)
            return {"USD": 40.0, "TRY": 1.0}
        c = self.conv([("s", src)], ttl_hours=1)
        c.refresh()
        self.now += 1800            # 30 dk sonra: önbellek geçerli
        self.conv([("s", src)], ttl_hours=1).refresh()
        self.assertEqual(len(calls), 1)
        self.now += 4000            # TTL doldu
        self.conv([("s", src)], ttl_hours=1).refresh()
        self.assertEqual(len(calls), 2)

    def test_stale_cache_when_all_sources_fail(self):
        self.conv([("s", lambda: {"USD": 40.0, "TRY": 1.0})]).refresh()
        self.now += 10 * 3600

        def boom():
            raise OSError("x")
        c = self.conv([("s", boom)])
        c.refresh()
        self.assertEqual(c.usd_try, 40.0)
        self.assertIn("ESKİ", c.source)

    def test_manual_fallback_and_total_failure(self):
        def boom():
            raise OSError("x")
        c = self.conv([("s", boom)], fallback_usd_try=33.0)
        c.refresh()
        self.assertEqual(c.usd_try, 33.0)
        self.cache.unlink(missing_ok=True)
        with self.assertRaises(FXError):
            self.conv([("s", boom)]).refresh()


if __name__ == "__main__":
    unittest.main()
