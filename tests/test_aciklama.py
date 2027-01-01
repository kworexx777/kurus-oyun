"""Oyun açıklamaları Türkçe görünür: yabancı metin siteye çıkmaz, Türkçe olana dokunulmaz."""
import json
import unittest

from core import aciklama


class AciklamaTest(unittest.TestCase):
    def test_dili_ayirir(self):
        for t in ("Önemli yüklerinizi kamyonunuzla taşıyın.", "Botanicula bir indie macera oyunu.", "Sanat, ölümü taklit eder"):
            self.assertTrue(aciklama.is_turkish(t), t)
        for t in ("Enter Ravenwood Park and discover the secrets", "KICK SOME BRICK IN I THROUGH VI!", "让爱与勇气改变世界。", "Il s'agit d'un jeu de tir dans la ville",
                  "Spiders with laser swords! Duel to the death"):
            self.assertFalse(aciklama.is_turkish(t), t)

    def test_ceviri_yoksa_bilgiden_kurar(self):
        det = {"short": "A game about the sea", "genres": ["Bağımsız Yapımcı", "RYO", "Erken Erişim"], "developers": ["X Inc."], "released": "26 Şub 2016"}
        self.assertEqual(aciklama.turkce(5, det, {"5": "Deniz üzerine bir oyun."})["short"], "Deniz üzerine bir oyun.")
        self.assertEqual(aciklama.turkce(6, det, {})["short"], "Türler: bağımsız yapım ve rol yapma. Yapımcı: X Inc. Çıkış: 26 Şub 2016.")
        self.assertNotIn("short", aciklama.turkce(6, {"short": "A game about the sea"}, {}))
        tr = {"short": "Kısa bir oyun."}
        self.assertIs(aciklama.turkce(7, tr, {"7": "x"}), tr)

    def test_ceviri_dosyasi(self):
        doc = json.loads(aciklama.PATH.read_text(encoding="utf-8"))
        self.assertGreater(len(doc), 400)
        for k, v in doc.items():
            self.assertTrue(k.isdigit() and v.strip() and (len(v) < 40 or aciklama.is_turkish(v)), (k, v))      # çok kısa cümlede dil ayırt edilemez


if __name__ == "__main__":
    unittest.main()
