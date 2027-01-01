"""hide_adult: +18 oyunlar prices.json, oyun sayfası parçaları ve ayrıntı çekmeden dışarıda kalır."""
import json
import tempfile
import unittest
from pathlib import Path

from core.config import Settings
from core.models import Game, Offer
from core.storage import Storage, shard_of


from tests.helpers import TempDirTestCase


class HideAdult(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.db = self.get_storage()
        for gid, app, mature in (("d-safe", 1, False), ("d-adult", 2, True)):
            self.db.upsert_games([Game(id=gid, title=gid, slug=gid, type="game", steam_app_id=app, mature=mature, rank=app)])
            self.db.replace_offers(gid, [Offer(game_id=gid, shop_id=61, shop_title="Steam", store_slug="steam", price_try=10, regular_try=10,
                                                cut=0, orig_price=10, orig_regular=10, currency="TRY", fx_rate=1, url="u")], None)

    def _export(self, hide):
        out = self.tmp_path / "prices.json"
        self.db.export_json(out, country="TR", usd_try=50.0, hide_adult=hide)
        return {g["id"]: g for g in json.loads(out.with_name("prices_0.json").read_text(encoding="utf-8"))["games"]}

    def test_default_is_hidden(self):
        self.assertTrue(Settings().hide_adult)
        self.assertTrue(json.loads(Path("config.json").read_text(encoding="utf-8"))["hide_adult"])

    def test_hidden_from_prices_and_shards(self):
        self.assertEqual(set(self._export(True)), {"d-safe"})
        shard = json.loads((self.tmp_path / "games" / f"{shard_of('d-adult')}.json").read_text(encoding="utf-8"))
        self.assertNotIn("d-adult", shard)

    def test_shown_when_not_hidden(self):
        games = self._export(False)
        self.assertTrue(games["d-adult"]["adult"])

    def test_old_shard_entry_is_removed_on_next_export(self):
        self._export(False)                                  # eskiden +18 dahil yazılmıştı
        self._export(True)                                   # şimdi gizli: eski parça dosyası da temizlenmeli
        shard = json.loads((self.tmp_path / "games" / f"{shard_of('d-adult')}.json").read_text(encoding="utf-8"))
        self.assertNotIn("d-adult", shard)

    def test_details_skip_adult(self):
        self.assertEqual(self.db.details_candidates(10, include_adult=False), [1])
        self.assertEqual(self.db.details_candidates(10), [1, 2])


if __name__ == "__main__":
    unittest.main()
