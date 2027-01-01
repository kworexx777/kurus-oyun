"""Config doğrulama testleri."""
import json
import tempfile
import unittest
from pathlib import Path

from core.config import Settings


class ConfigValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(self._cleanup)
        # Minimal valid config
        self.valid_config = {
            "country": "TR",
            "max_games": 150000,
            "provider_limits": {"steam": 1000},
            "steam_min_reviews": 10,
            "steam_turkish": True,
            "hide_adult": True,
            "details_enabled": True,
            "details_per_run": 400,
            "details_per_run_quick": 120,
            "details_time_budget_min": 2.5,
            "steam_hot_games": 8000,
            "steam_tail_chunk": 28000,
            "steam_list_cache_hours": 72,
            "allowed_types": ["game"],
            "fx_rate_field": "ForexSelling",
            "usd_try_fallback": None,
            "interval_scale": 0.6,
            "refresh_hours": 2,
            "full_every_hours": 24,
            "stale_hours": 96,
            "site_url": "",
            "contact_email": "",
        }

    def _cleanup(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_config(self, data: dict) -> Path:
        cfg = self.tmp / "config.json"
        cfg.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return cfg

    def test_valid_config_loads(self):
        """Mevcut config.json hatasız açılmalı."""
        cfg = self._write_config(self.valid_config)
        s = Settings.load(cfg)
        self.assertEqual(s.country, "TR")
        self.assertEqual(s.max_games, 150000)
        self.assertTrue(s.steam_turkish)

    def test_unknown_key_rejected(self):
        """Bilinmeyen anahtar reddedilmeli."""
        cfg = self._write_config({**self.valid_config, "bilinmeyen_ayar": 123})
        with self.assertRaises(ValueError) as cm:
            Settings.load(cfg)
        self.assertIn("bilinmeyen ayar", str(cm.exception))

    def test_non_object_json_rejected(self):
        """JSON nesne değilse reddedilmeli."""
        cfg = self.tmp / "config.json"
        cfg.write_text('[1,2,3]', encoding="utf-8")
        with self.assertRaises(ValueError) as cm:
            Settings.load(cfg)
        self.assertIn("nesne", str(cm.exception))

    def test_invalid_json_syntax(self):
        """Bozuk JSON sözdizimi reddedilmeli."""
        cfg = self.tmp / "config.json"
        cfg.write_text('{"a": 1,', encoding="utf-8")
        with self.assertRaises(ValueError) as cm:
            Settings.load(cfg)
        self.assertIn("geçerli JSON değil", str(cm.exception))

    # ---- Bool alanları ----
    def test_bool_fields_reject_non_bool(self):
        for field in ["steam_turkish", "hide_adult", "details_enabled"]:
            with self.subTest(field=field):
                cfg = self._write_config({**self.valid_config, field: "true"})
                with self.assertRaises(ValueError) as cm:
                    Settings.load(cfg)
                self.assertIn(f'"{field}" true/false olmalı', str(cm.exception))

    # ---- Int alanları ----
    def test_int_fields_reject_non_int(self):
        for field in ["max_games", "steam_hot_games", "steam_tail_chunk", "steam_min_reviews",
                      "details_per_run", "details_per_run_quick", "export_chunk_games"]:
            with self.subTest(field=field):
                cfg = self._write_config({**self.valid_config, field: "100"})
                with self.assertRaises(ValueError) as cm:
                    Settings.load(cfg)
                self.assertIn(f'"{field}" tam sayı olmalı', str(cm.exception))

    def test_int_fields_reject_negative(self):
        for field in ["max_games", "steam_hot_games", "steam_tail_chunk", "steam_min_reviews",
                      "details_per_run", "details_per_run_quick", "export_chunk_games"]:
            with self.subTest(field=field):
                cfg = self._write_config({**self.valid_config, field: -5})
                with self.assertRaises(ValueError) as cm:
                    Settings.load(cfg)
                self.assertIn(f'"{field}" negatif olamaz', str(cm.exception))

    def test_export_chunk_games_min(self):
        cfg = self._write_config({**self.valid_config, "export_chunk_games": 50})
        with self.assertRaises(ValueError) as cm:
            Settings.load(cfg)
        self.assertIn("export_chunk_games", str(cm.exception))

    # ---- Float alanları ----
    def test_float_fields_reject_non_number(self):
        for field in ["interval_scale", "refresh_hours", "full_every_hours",
                      "stale_hours", "fx_ttl_hours"]:
            with self.subTest(field=field):
                cfg = self._write_config({**self.valid_config, field: "1.0"})
                with self.assertRaises(ValueError) as cm:
                    Settings.load(cfg)
                self.assertIn(f'"{field}" sayı olmalı', str(cm.exception))

    def test_float_fields_reject_negative(self):
        for field in ["interval_scale", "refresh_hours", "full_every_hours",
                      "stale_hours", "fx_ttl_hours"]:
            with self.subTest(field=field):
                cfg = self._write_config({**self.valid_config, field: -1.0})
                with self.assertRaises(ValueError) as cm:
                    Settings.load(cfg)
                self.assertIn(f'"{field}" negatif olamaz', str(cm.exception))

    def test_interval_scale_positive(self):
        cfg = self._write_config({**self.valid_config, "interval_scale": 0})
        with self.assertRaises(ValueError) as cm:
            Settings.load(cfg)
        self.assertIn("interval_scale", str(cm.exception))

    # ---- String alanları ----
    def test_string_fields_reject_non_string(self):
        for field in ["country", "db_path", "json_export_path", "fx_cache_path",
                      "filter_overrides_path", "log_dir", "site_url", "contact_email"]:
            with self.subTest(field=field):
                cfg = self._write_config({**self.valid_config, field: 123})
                with self.assertRaises(ValueError) as cm:
                    Settings.load(cfg)
                self.assertIn(f'"{field}" metin olmalı', str(cm.exception))

    # ---- List alanları ----
    def test_list_fields_reject_non_list(self):
        for field in ["allowed_types", "prune_on_limit", "robots_exceptions"]:
            with self.subTest(field=field):
                cfg = self._write_config({**self.valid_config, field: "game"})
                with self.assertRaises(ValueError) as cm:
                    Settings.load(cfg)
                self.assertIn(f'"{field}" liste olmalı', str(cm.exception))

    # ---- Dict alanları ----
    def test_dict_fields_reject_non_dict(self):
        for field in ["quick_limits", "time_budgets_min", "quick_time_budgets_min", "provider_limits"]:
            with self.subTest(field=field):
                cfg = self._write_config({**self.valid_config, field: []})
                with self.assertRaises(ValueError) as cm:
                    Settings.load(cfg)
                self.assertIn(f'"{field}" nesne ({{}}) olmalı', str(cm.exception))

    # ---- Enum alanları ----
    def test_fx_rate_field_enum(self):
        for val in ["Invalid", "forexselling"]:
            with self.subTest(val=val):
                cfg = self._write_config({**self.valid_config, "fx_rate_field": val})
                with self.assertRaises(ValueError) as cm:
                    Settings.load(cfg)
                self.assertIn("fx_rate_field", str(cm.exception))

    def test_usd_try_fallback_positive(self):
        for val in [0, -1, "abc"]:
            with self.subTest(val=val):
                cfg = self._write_config({**self.valid_config, "usd_try_fallback": val})
                with self.assertRaises(ValueError) as cm:
                    Settings.load(cfg)
                self.assertIn("usd_try_fallback", str(cm.exception))

    def test_usd_try_fallback_valid(self):
        cfg = self._write_config({**self.valid_config, "usd_try_fallback": 40.5})
        s = Settings.load(cfg)
        self.assertEqual(s.usd_try_fallback, 40.5)

    def test_old_settings_are_ignored_not_fatal(self):
        """Eski sürümden kalan ayarlar config.json'da dursa da açılış bozulmamalı."""
        s = Settings.load(self._write_config({**self.valid_config, "api_key": "x", "adult_steam_tags": [1], "timeout": 5}))
        self.assertFalse(hasattr(s, "api_key"))


if __name__ == "__main__":
    unittest.main()