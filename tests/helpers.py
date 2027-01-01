import os
import shutil
import tempfile
import unittest
from pathlib import Path
import sqlite3

class TestDBHelper:
    """Geçici veritabanı ve klasör yönetimi için yardımcı."""
    def __init__(self):
        self.tmp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.tmp_dir) / "test.db"

    def cleanup(self):
        """Kilitli dosyaları serbest bırakmak için sqlite3 bağlantılarını kontrol etmeli."""
        # Not: sqlite3 bağlantılarını dışarıdan kapatılmış olması beklenir.
        # Windows'ta silme garantisi için bir döngü eklenebilir.
        try:
            shutil.rmtree(self.tmp_dir, ignore_errors=True)
        except Exception:
            pass

class TempDirTestCase(unittest.TestCase):
    """Her test için temiz bir geçici klasör ve DB sağlayan taban sınıf."""
    def setUp(self):
        self.tmp_dir_obj = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp_dir_obj.name)
        self.db_path = self.tmp_path / "t.db"
        self._storages = []

    def get_storage(self, db_path=None, keep_history=True):
        from core.storage import Storage
        db = Storage(db_path if db_path is not None else self.db_path, keep_history=keep_history)
        self._storages.append(db)
        return db

    def tearDown(self):
        # Tüm storage bağlantılarını kapat
        for db in self._storages:
            try:
                db.close()
            except Exception:
                pass

        # Windows'ta PermissionError [WinError 32] önlemek için açık sqlite3 bağlantılarını temizle
        # (Eğer uygulama kodunda başka bağlantılar açıldıysa)

        try:
            self.tmp_dir_obj.cleanup()
        except PermissionError:
            # Hala kilitliyse (Windows), ignore_errors ile rmtree dene
            shutil.rmtree(self.tmp_dir_obj.name, ignore_errors=True)
