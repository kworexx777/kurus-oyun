"""Vitrin, arama dizini ve fiyat geçmişi."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from core.site_data import attach_history, home_lists, is_record, write_site_files


def game(gid, price, **extra):
    offer = {"shop": "A", "price_try": price, "regular_try": 100, "cut": int(100 - price)}
    return {"id": gid, "title": gid, "offers": [offer], "best_price_try": price, "image": "https://x/a.jpg", **extra}


class SiteData(unittest.TestCase):
    def test_history_is_cheapest_known_price_per_day(self):
        c = sqlite3.connect(":memory:")
        c.execute("CREATE TABLE offers (game_id, shop_id, shop_title)")
        c.execute("CREATE TABLE price_history (id INTEGER PRIMARY KEY, game_id, shop_id, price_try, recorded_at)")
        c.executemany("INSERT INTO price_history (game_id, shop_id, price_try, recorded_at) VALUES (?,?,?,?)",
                      [("g", 1, 50, "2026-12-01"), ("g", 2, 80, "2026-12-01"), ("g", 1, 90, "2026-12-03"), ("g", 2, 30, "2026-12-05")])
        g = game("g", 30)
        attach_history(c, [g])
        self.assertEqual([p[:2] for p in g["history"]], [["2026-12-01", 50], ["2026-12-03", 80], ["2026-12-05", 30]])
        self.assertEqual(g["low"], 30)
        self.assertTrue(is_record(g))

    def test_unchanged_price_is_not_a_record(self):
        self.assertFalse(is_record(game("g", 30, history=[["a", 30, ""], ["b", 30, ""]], low=30)))

    def test_adult_games_stay_out_of_site_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_site_files(Path(tmp), [game("temiz", 50), game("gizli", 50, adult=True)], {}, generated_at="x", usd_try=1)
            for name in ("arama.json", "vitrin.json"):
                text = (Path(tmp) / name).read_text(encoding="utf-8")
                self.assertNotIn("gizli", text)
            self.assertEqual(len(json.loads((Path(tmp) / "arama.json").read_text(encoding="utf-8"))["games"]), 1)

    def test_home_lists_group_by_genre_and_price(self):
        def row(gid, price, count, genres, record=0, cut=0):
            return [gid, gid, price, 100, cut, 0, count, "1/a/header", 0, record, [0], genres]
        rows = [row("tek", 40, 1, [0], 0, 60), row("cok", 45, 3, [0], 0, 55), row("indirimsiz", 30, 2, [0]), row("pahali", 900, 2, [1], 1, 50), row("bedava", 0, 2, [0], 0, 100)]
        lists = home_lists(rows, ["Aksiyon", "RYO"])
        self.assertEqual([(g["name"], g["count"]) for g in lists["by_genre"]], [("Aksiyon", 3), ("RYO", 1)])
        self.assertEqual([r[0] for r in lists["under"]["50"]], ["cok", "tek"])        # çok mağazalı önce, bedava hiç yok
        self.assertEqual([r[0] for r in lists["record"]], ["pahali"])


if __name__ == "__main__":
    unittest.main()
