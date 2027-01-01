"""Pornografik oyunlar silinir ve geri gelmez; şiddet/korku oyunları kalır (ağ yok)."""
from __future__ import annotations

import unittest

from core.adult import AdultList, classify, purge, write_report
from core.models import Game
from tests.helpers import TempDirTestCase


class TestYetiskin(TempDirTestCase):
    def test_classify_is_full_minus_visible_and_horror_is_unsure(self):
        full = {1: "Porno", 2: "Gorunen VN", 3: "Korku", 4: "Porno Korku Hentai"}
        lists = {"9130": ({1: "Porno", 2: "Gorunen VN", 4: "Porno Korku Hentai"}, {2: "Gorunen VN"}), "12095": (full, {2: "Gorunen VN"}),
                 "6650": (full, {2: "Gorunen VN"})}

        def walk(tags, everything, pages):
            return {3: "Korku", 4: "Porno Korku Hentai"} if "," in tags else lists[tags][0 if everything else 1]
        sure, unsure = classify(walk)
        self.assertEqual((set(sure), set(unsure)), ({1, 4}, {3}))

    def test_classify_refuses_empty_answers(self):
        with self.assertRaises(RuntimeError):            # boş yanıt "her şey pornografik" diye yorumlanmamalı
            classify(lambda tags, everything, pages: {1: "Witcher"} if everything else {})

    def test_purge(self):
        db = self.get_storage()
        db.upsert_games([Game(id=i, title=t, slug=i, type="game", steam_app_id=a, mature=m) for i, t, a, m in (
            ("d-porno", "Porno", 1, False), ("d-porno-2", "Porno 2", None, False), ("d-witcher", "The Witcher 3", 5, True),
            ("d-korku", "Korku", 3, True), ("d-hentai-x", "Hentai X", None, False), ("d-izinli", "Hentai Izinli", None, True))])
        lst = AdultList(self.tmp_path / "engel.json")
        lst.add({1: "Porno", 9: "Porno 2"}, {3: "Korku"})
        lst.save()
        res = purge(db.conn, AdultList(lst.path), allowed=["d-izinli"])
        self.assertEqual({g for g, _ in res["silinen"]}, {"d-porno"})
        left = dict(db.conn.execute("SELECT id, mature FROM games").fetchall())
        self.assertEqual(left, {"d-witcher": 0, "d-korku": 0, "d-hentai-x": 1, "d-izinli": 0, "d-porno-2": 1})
        text = write_report(self.tmp_path, lst, res, db.conn).read_text(encoding="utf-8")
        self.assertIn("Korku (sitede)", text)
        self.assertIn("Hentai X", text)

    def test_no_list_changes_nothing_but_title_hiding(self):
        db = self.get_storage()
        db.upsert_games([Game(id="d-a", title="A", slug="a", type="game", steam_app_id=7, mature=True)])
        self.assertEqual(purge(db.conn, AdultList())["silinen"], [])
        self.assertEqual(db.conn.execute("SELECT mature FROM games").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
