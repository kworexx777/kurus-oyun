"""web/epin-calc.js (miktar hesaplayıcı) testleri: Node yoksa atlanır."""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

CALC = Path(__file__).resolve().parent.parent / "web" / "epin-calc.js"

SCRIPT = r"""
const C = require(process.argv[1]);
const out = {};
const items = [{amount: 475, price: 190}, {amount: 1000, price: 395}, {amount: 2050, price: 790}, {amount: 3650, price: 1390}];
// 1) kaba kuvvetle doğrula: rastgele küçük örnekler
let bad = 0, rnd = 12345;
const rand = () => (rnd = (rnd * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff;
for (let t = 0; t < 200; t++) {
  const its = []; const n = 2 + Math.floor(rand() * 3);
  for (let i = 0; i < n; i++) its.push({amount: (1 + Math.floor(rand() * 8)) * 5, price: 1 + Math.floor(rand() * 60)});
  const target = 1 + Math.floor(rand() * 60);
  let best = Infinity;
  const rec = (i, got, cost) => { if (got >= target) { best = Math.min(best, cost); return; } if (cost >= best) return;
    for (const it of its) rec(i, got + it.amount, cost + it.price); };
  rec(0, 0, 0);
  const r = C.minCover(its, target);
  if (!r || Math.abs(r.cost - best) > 1e-6 || r.total < target) bad++;
}
out.bad = bad;
const r = C.minCover(items, 3000);
out.r3000 = {cost: r.cost, total: r.total, extra: r.extra, counts: r.counts.map(c => [c.item.amount, c.n])};
out.exact = C.minCover(items, 1000).cost;
out.none = C.minCover([], 100);
out.big = C.minCover([{amount: 1, price: 1}], 10000000).tooBig;
const packs = [{amount: 475, offers: [{shop: "A", price_try: 190}, {shop: "B", price_try: 200}]},
               {amount: 1000, offers: [{shop: "A", price_try: 410}, {shop: "B", price_try: 380}]}];
const cmp = C.compare(packs, 1475);
out.mixed = cmp.mixed.cost; out.shops = cmp.shops.map(s => [s.shop, s.res.cost]);
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "node yok")
class TestCalc(unittest.TestCase):
    def test_calc(self):
        p = subprocess.run(["node", "-e", SCRIPT, str(CALC)], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual(out["bad"], 0)                                    # 200 rastgele örnekte kaba kuvvetle aynı sonuç
        self.assertEqual(out["exact"], 395)
        self.assertGreaterEqual(out["r3000"]["total"], 3000)
        self.assertEqual(out["r3000"]["extra"], out["r3000"]["total"] - 3000)
        self.assertIsNone(out["none"])
        self.assertTrue(out["big"])
        self.assertEqual(out["mixed"], 190 + 380)                          # her paketin en ucuz mağazası
        self.assertEqual(out["shops"], [["B", 580], ["A", 600]])


if __name__ == "__main__":
    unittest.main()
