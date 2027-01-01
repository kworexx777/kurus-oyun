"""Hız ve sağlamlık: devre kesici, eşzamanlı sayfa çekme, Epic ek geçişleri."""
import unittest

from core.webhttp import BudgetExceeded, WebError, WebHttp
from providers._html import HtmlStoreProvider
from providers.epic import EpicProvider


class Store(HtmlStoreProvider):
    slug, name, shop_id, base_url = "t", "T", 999, "https://x"
    max_barren_pages = 0

    def __init__(self, broken=(), pages=6, workers=1):
        super().__init__(WebHttp(sleep=self._nap))
        self.broken, self.total, self.workers, self.slept = set(broken), pages, workers, 0.0

    def _nap(self, seconds):
        self.slept += seconds

    def _cards(self, url):
        page = int(url)
        if page in self.broken:
            self._get_patient_calls = True
            raise WebError("bozuk", 500)
        if page > self.total:
            return []
        return [{"url": f"u{page}", "title": f"Oyun {page}", "price": 1.0, "regular": 1.0, "currency": "TRY"}]


class Speed(unittest.TestCase):
    def test_broken_page_is_skipped_and_retried_without_long_wait(self):
        store = Store(broken={3})
        titles = [o.title for o in store._walk_template("{page}", set())]
        self.assertEqual(titles, [f"Oyun {n}" for n in (1, 2, 4, 5, 6)])
        self.assertTrue(store.incomplete)
        self.assertEqual(store.slept, 0.0)

    def test_server_error_waits_seconds_not_minutes(self):
        store = Store()
        def boom(url):
            raise WebError("500", 500)
        store._get = boom
        with self.assertRaises(WebError):
            store._get_patient("u")
        self.assertLessEqual(store.slept, 10)

    def test_cooldown_that_does_not_fit_budget_stops_but_keeps_offers(self):
        store = Store()
        store._cards = lambda url: store.__class__._cards(store, url) if int(url) < 3 else store._get_patient(url)
        def limited(url):
            raise WebError("429", 429)
        store._get, store.http.deadline = limited, store.http._clock() + 5
        got = []
        with self.assertRaises(BudgetExceeded):
            for offer in store._walk_template("{page}", set()):
                got.append(offer.title)
        self.assertEqual(got, ["Oyun 1", "Oyun 2"])
        self.assertTrue(store.incomplete)
        self.assertEqual(store.slept, 0.0)

    def test_parallel_pages_keep_order_and_stop_at_end(self):
        offers = list(Store(pages=20, workers=3)._walk_template("{page}", set()))
        self.assertEqual([o.url for o in offers], [f"u{n}" for n in range(1, 21)])

    def test_epic_secondary_pass_stops_when_nothing_new(self):
        calls = []
        free = {"title": "Bedava", "id": "f", "price": {"totalPrice": {"originalPrice": 0, "discountPrice": 0}}}
        paid = {"title": "Ücretli", "id": "p", "price": {"totalPrice": {"originalPrice": 100, "discountPrice": 100}}}

        class Http:
            def post_json(self, url, body, headers=None):
                calls.append(1)
                return {"data": {"Catalog": {"searchStore": {"elements": [paid, free], "paging": {"total": 100000}}}}}

        epic = EpicProvider(Http())
        got = [0]
        list(epic._pass("c", "title", "ASC", 0, {"p"}, got))
        self.assertEqual(len(calls), epic.barren_pages)


if __name__ == "__main__":
    unittest.main()
