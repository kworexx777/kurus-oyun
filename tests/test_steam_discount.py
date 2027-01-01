"""Steam arama satırındaki paket indirimi, oyunun kendi indirimi sanılmamalı."""
import unittest

from providers.steam import parse_search_rows

ROW = ('<a href="https://store.steampowered.com/app/{id}/x/" data-ds-appid="{id}"><span class="title">{t}</span>'
       '<div class="search_price_discount_combined" data-price-final="{combined}">'
       '<div class="discount_block search_discount_block {cls}" data-price-final="{inner}" data-discount="{d}"></div></div></a>')


class SteamDiscountTest(unittest.TestCase):
    def test_bundle_discount_is_not_a_game_discount(self):
        row = ROW.format(id=10, t="Paketli", combined=19900, inner=5970, cls="no_discount", d=90)
        self.assertEqual(parse_search_rows(row), [(10, "Paketli", 19900, 0)])

    def test_real_discount_is_kept(self):
        row = ROW.format(id=11, t="Indirimli", combined=499, inner=499, cls="", d=75)
        self.assertEqual(parse_search_rows(row), [(11, "Indirimli", 499, 75)])


if __name__ == "__main__":
    unittest.main()
