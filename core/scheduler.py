"""Otomatik yenileme: sitenin verisi her `every_hours` saatte bir taranır (varsayılan 2).

- Her turda HIZLI tarama (popüler oyunlar, eski fiyat silme yok); `full_every_hours` dolunca TAM tarama.
- Veri zaten tazeyse ilk tarama için kalan süre beklenir (siteyi yeniden başlatmak gereksiz tarama yaptırmaz).
- Tarama sırasında site eski prices.json ile çalışmaya devam eder; dosya atomik yazıldığı için yarım veri görünmez.
- Bir tarama çökerse döngü durmaz, bir sonraki turda tekrar dener.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from core.status import set_next_run

log = logging.getLogger("oyunfiyat.scheduler")


class AutoRefresher(threading.Thread):
    def __init__(self, run: Callable[[bool], Any], data_dir: Path, every_hours: float = 2.0, full_every_hours: float = 24.0,
                 first_delay: Optional[float] = None, clock: Callable[[], float] = time.time) -> None:
        super().__init__(daemon=True, name="auto-refresh")
        self._run_scan, self.dir = run, Path(data_dir)
        self.every, self.full_every = max(0.05, every_hours) * 3600, max(every_hours, full_every_hours) * 3600
        self.first_delay, self.clock = first_delay, clock
        self._stop_evt = threading.Event()
        self.state_path = self.dir / "scheduler.json"

    # ---- durum -------------------------------------------------------------
    def _state(self) -> dict:
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save(self, **kw: Any) -> None:
        st = self._state()
        st.update(kw)
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(st), encoding="utf-8")
            os.replace(tmp, self.state_path)
        except OSError as exc:
            log.warning("scheduler durumu yazılamadı: %s", exc)

    def _has_data(self) -> bool:
        return any((self.dir / name).exists() for name in ("meta.json", "prices.json"))

    def choose_mode(self) -> bool:
        """True = hızlı tarama, False = tam tarama."""
        st = self._state()
        if not self._has_data() or not st.get("last_full"):
            return False
        return (self.clock() - float(st["last_full"])) < self.full_every

    def first_wait(self) -> float:
        if self.first_delay is not None:
            return max(0.0, self.first_delay)
        last = float(self._state().get("last_run", 0) or 0)
        if not last or not self._has_data():
            return 3.0
        return max(3.0, last + self.every - self.clock())

    # ---- döngü -------------------------------------------------------------
    def stop(self) -> None:
        self._stop_evt.set()

    def run_once(self) -> bool:
        quick = self.choose_mode()
        t0 = self.clock()
        log.info("Otomatik tarama başlıyor (%s)", "hızlı" if quick else "tam")
        try:
            report = self._run_scan(quick)
        except Exception:  # noqa: BLE001 - döngü ölmesin
            log.exception("Otomatik tarama çöktü; bir sonraki turda tekrar denenecek")
            report = None
        nxt = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t0 + self.every))
        if report is not None:
            set_next_run(self.dir / "status.json", nxt)
            self._save(last_run=t0, **({} if quick else {"last_full": t0}))
            log.info("Otomatik tarama bitti (%.0f dk). Sonraki: %s", (self.clock() - t0) / 60, nxt)
            return True
        return False

    def run(self) -> None:
        if self._stop_evt.wait(self.first_wait()):
            return
        while not self._stop_evt.is_set():
            started = self.clock()
            ok = self.run_once()
            if not ok:
                self._save(last_run=started)           # başarısızsa da tam aralık bekle (siteyi/sunucuyu yormasın)
            wait = max(60.0, started + self.every - self.clock())      # başlangıçtan başlangıca 2 saat; uzun sürdüyse hemen/en az 1 dk
            if self._stop_evt.wait(wait):
                return
