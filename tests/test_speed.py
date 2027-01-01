"""Tarama hızı: süre sınırı (429 beklemeleri dahil), Steam dönüşümlü tarama + imleç, ayrıntı çekme süre sınırı.
Mağaza yanıtları elle yazılmış taklitlerdir (canlı Steam yanıtı değildir)."""
import json
import queue
import tempfile
import threading
import types
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from core import details as details_mod
from core.direct import DirectEngine
from core.webhttp import BudgetExceeded, WebError, WebHttp
from providers.base import BaseProvider, RawOffer
from providers.steam import SteamProvider


class FakeClock:
    def __init__(self):
        self.t = 1000.0
        self.slept = []

    def now(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


class HttpBudget(unittest.TestCase):
    def _http(self, clock, **kw):
        return WebHttp(min_interval=0.0, max_retries=4, rate_limit_wait=30.0, sleep=clock.sleep, clock=clock.now, **kw)

    def _429(self, *a, **k):
        raise urllib.error.HTTPError("https://x.test/a", 429, "Too Many Requests", {}, None)

    def test_429_wait_that_does_not_fit_budget_raises_without_sleeping(self):
        clock = FakeClock()
        h = self._http(clock)
        h.set_budget(40)                                     # 429 beklemesi 30 -> 60 sn; ikincisi sığmaz
        with mock.patch("urllib.request.urlopen", side_effect=self._429):
            with self.assertRaises(BudgetExceeded):
                h.get_text("https://x.test/a")
        self.assertEqual(clock.slept, [30.0])                # 60 sn'lik ikinci beklemeye girişilmedi
        self.assertIsInstance(BudgetExceeded("x"), WebError)

    def test_no_budget_keeps_old_behavior(self):
        clock = FakeClock()
        h = self._http(clock)
        with mock.patch("urllib.request.urlopen", side_effect=self._429):
            with self.assertRaises(WebError) as cm:
                h.get_text("https://x.test/a")
        self.assertNotIsInstance(cm.exception, BudgetExceeded)
        self.assertEqual(clock.slept, [30.0, 60.0, 90.0, 120.0])     # eski 429 bekleme düzeni aynen

    def test_expired_budget_blocks_next_request(self):
        clock = FakeClock()
        h = self._http(clock)
        h.set_budget(10)
        clock.t += 11
        with mock.patch("urllib.request.urlopen") as op:
            with self.assertRaises(BudgetExceeded):
                h.get_text("https://x.test/a")
        op.assert_not_called()


def _row(i, cents=1000):
    return (f'<a href="x" data-ds-appid="{i}" class="r"><span class="title">Game {i}</span>'
            f'<div class="discount_block" data-price-final="{cents}" data-discount="0"></div></a>')


class RotHttp:
    """Sayfa başına PS oyun, toplam TOTAL oyun; appdetails fiyatı arama fiyatıyla aynı (hızlı mod açılsın)."""
    PS, TOTAL = 10, 80

    def __init__(self, fail_from_page=None):
        self.starts, self.fail_from_page, self.tripped = [], fail_from_page, False
        self._sleep = lambda s: None

    def over_budget(self, extra=0.0):                          # gerçek WebHttp'de süre dolunca True döner
        return self.tripped

    def set_budget(self, seconds):
        pass

    def get_json(self, url, params=None, headers=None):
        if "appdetails" in url:
            out = {}
            for a in params["appids"].split(","):
                out[a] = {"success": True, "data": {"price_overview": {"final": 1000, "initial": 1000, "currency": "TRY"}}}
            return out
        if params.get("tags") or params.get("supportedlang"):
            return {"results_html": "", "total_count": 0}
        start = params["start"]
        self.starts.append(start)
        if self.fail_from_page is not None and start // self.PS >= self.fail_from_page:
            self.tripped = True
            raise BudgetExceeded("süre sınırı doldu")
        rows = "".join(_row(i + 1) for i in range(start, min(start + self.PS, self.TOTAL)))
        return {"results_html": rows, "total_count": self.TOTAL}


class SteamRotation(unittest.TestCase):
    def _steam(self, http, cursor, hot=20, tail=30):
        s = SteamProvider(http)
        s.SORTS = ("Reviews_DESC",)
        s.page_size, s.min_reviews, s.collect_turkish = RotHttp.PS, 0, False
        s.hot_limit, s.tail_chunk, s.cursor_path = hot, tail, cursor
        return s

    def test_hot_part_every_run_tail_in_slices_and_wraps(self):
        with tempfile.TemporaryDirectory() as d:
            cur = Path(d) / "imlec.json"
            # tur 1: sayfa 0-1 (popüler) + 2-4 (kuyruk dilimi); imleç 1 sayfa geriden: 40
            h1 = RotHttp()
            s1 = self._steam(h1, cur)
            o1 = list(s1.fetch(0))
            self.assertEqual(h1.starts, [0, 10, 20, 30, 40])
            self.assertEqual(sorted(o.steam_app_id for o in o1), list(range(1, 51)))
            self.assertEqual(json.loads(cur.read_text())["next"], 40)
            self.assertTrue(s1.incomplete)                      # kuyruğun tamamı taranmadı -> eski Steam fiyatları silinmez
            self.assertIn("dönüşümlü", s1.note)
            self.assertEqual(max(o.rank for o in o1), 50)       # mutlak sıra
            # tur 2: popüler kısım yine taranır, kuyruk 40'tan devam eder
            h2 = RotHttp()
            o2 = list(self._steam(h2, cur).fetch(0))
            self.assertEqual(h2.starts, [0, 10, 40, 50, 60])
            self.assertEqual(sorted(o.steam_app_id for o in o2), list(range(1, 21)) + list(range(41, 71)))
            self.assertEqual(json.loads(cur.read_text())["next"], 60)
            # tur 3: 60'tan devam, listenin sonunda (80) başa sarar: kuyruk başından kalan hakla devam
            h3 = RotHttp()
            o3 = list(self._steam(h3, cur).fetch(0))
            self.assertEqual(h3.starts[:2], [0, 10])
            self.assertIn(60, h3.starts)
            self.assertIn(70, h3.starts)
            self.assertIn(20, h3.starts)                        # sarıldı
            ids = {o.steam_app_id for o in o3}
            self.assertTrue(set(range(61, 81)) <= ids and set(range(21, 31)) <= ids)

    def test_rotation_off_scans_everything_and_is_complete(self):
        h = RotHttp()
        s = self._steam(h, None, hot=0, tail=0)
        offers = list(s.fetch(0))
        self.assertEqual(len(offers), 80)
        self.assertFalse(s.incomplete)
        self.assertEqual(s.note, "")

    def test_small_limit_disables_rotation(self):                # --max-games / hızlı tarama: dönüşüm yok
        h = RotHttp()
        s = self._steam(h, None, hot=20, tail=30)
        offers = list(s.fetch(15))
        self.assertEqual(len(offers), 15)
        self.assertEqual(s.note, "")

    def test_budget_stop_in_tail_keeps_progress_and_cursor(self):
        with tempfile.TemporaryDirectory() as d:
            cur = Path(d) / "imlec.json"
            h = RotHttp(fail_from_page=3)                       # sayfa 3'te süre doldu
            s = self._steam(h, cur)
            offers = list(s.fetch(0))
            self.assertEqual(sorted(o.steam_app_id for o in offers), list(range(1, 31)))
            self.assertTrue(s.incomplete)
            self.assertEqual(json.loads(cur.read_text())["next"], 20)     # 30'a kadar bitti; 1 sayfa geri

    def test_budget_stop_in_hot_part_leaves_cursor_alone(self):
        with tempfile.TemporaryDirectory() as d:
            cur = Path(d) / "imlec.json"
            cur.write_text(json.dumps({"next": 50}))
            s = self._steam(RotHttp(fail_from_page=1), cur)
            offers = list(s.fetch(0))
            self.assertEqual(len(offers), 10)
            self.assertTrue(s.incomplete)
            self.assertEqual(json.loads(cur.read_text())["next"], 50)     # kuyruk imleci bozulmadı


class WorkerBudget(unittest.TestCase):
    class Prov(BaseProvider):
        slug, name, shop_id = "x", "X", 1
        http_deadline = True
        time_budget = 90.0

        def fetch(self, limit):
            yield RawOffer("A", "x", 1, "X", 1.0, 1.0, "TRY", "u")
            raise BudgetExceeded("süre sınırı doldu")

    def test_budget_exceeded_is_not_an_error_and_marks_incomplete(self):
        p = self.Prov(http=mock.Mock())
        q: "queue.Queue" = queue.Queue()
        DirectEngine._worker(p, 0, q, threading.Event())
        kind, slug, raw = q.get_nowait()
        self.assertEqual(kind, "offer")
        kind, slug, res = q.get_nowait()
        self.assertEqual((kind, res.error, res.complete), ("done", "", False))
        p.http.set_budget.assert_called_once_with(90.0)


class DetailsBudget(unittest.TestCase):
    def test_stops_when_time_is_up(self):
        class Db:
            saved = []
            def details_candidates(self, *a, **k): return list(range(1, 101))
            def save_details(self, app, data): self.saved.append(app)
            def commit(self): pass

        db = Db()
        f = details_mod.DetailsFetcher(db, http=types.SimpleNamespace(min_interval=1.6))
        f._one = lambda app: {"short": "x"}
        clock = FakeClock()
        def one(app):
            clock.t += 2.0
            return {"short": "x"}
        f._one = one
        with mock.patch.object(details_mod.time, "monotonic", clock.now):
            n = f.run(100, 30, budget_seconds=10)
        self.assertEqual(n, 5)                                   # 2 sn x 5 = 10 sn
        self.assertEqual(db.saved, [1, 2, 3, 4, 5])

    def test_no_budget_runs_all(self):
        class Db:
            saved = []
            def details_candidates(self, *a, **k): return [1, 2, 3]
            def save_details(self, app, data): self.saved.append(app)
            def commit(self): pass

        f = details_mod.DetailsFetcher(Db(), http=types.SimpleNamespace(min_interval=1.6))
        f._one = lambda app: {"short": "x"}
        self.assertEqual(f.run(3, 30), 3)


if __name__ == "__main__":
    unittest.main()
