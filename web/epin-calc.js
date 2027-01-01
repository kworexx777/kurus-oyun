"use strict";
/* E-Pin miktar hesaplayıcı: "N birim lazım" için en ucuz paket kombinasyonu (sınırsız sırt çantası, en az N birim).
   Saf fonksiyonlar; tarayıcıda window.EpinCalc, Node'da module.exports (testler için). */
(function (root) {
  const gcd = (a, b) => { while (b) { [a, b] = [b, a % b]; } return a; };
  const round2 = x => Math.round(x * 100) / 100;
  const MAX_STATES = 400000;

  /** items: [{amount, price, ...}] -> {cost, total, extra, counts:[{item, n}]} | {tooBig:true} | null */
  function minCover(items, target) {
    items = (items || []).filter(i => i.amount > 0 && i.price > 0);
    target = Math.ceil(target);
    if (!items.length || !(target > 0)) return null;
    const g = items.reduce((x, i) => gcd(x, i.amount), 0);
    const A = items.map(i => i.amount / g);
    const T = Math.ceil(target / g), limit = T + Math.max(...A);
    if (limit > MAX_STATES) return {tooBig: true};
    const dp = new Float64Array(limit + 1).fill(Infinity), pick = new Int32Array(limit + 1).fill(-1);
    dp[0] = 0;
    for (let s = 1; s <= limit; s++) {
      for (let k = 0; k < A.length; k++) {
        const a = A[k];
        if (a <= s) { const v = dp[s - a] + items[k].price; if (v < dp[s]) { dp[s] = v; pick[s] = k; } }
      }
    }
    let best = -1;
    for (let s = T; s <= limit; s++) if (dp[s] < Infinity && (best < 0 || dp[s] < dp[best] - 1e-9)) best = s;
    if (best < 0) return null;
    const cnt = new Map();
    for (let s = best; s > 0; s -= A[pick[s]]) cnt.set(pick[s], (cnt.get(pick[s]) || 0) + 1);
    const counts = [...cnt].map(([k, n]) => ({item: items[k], n})).sort((a, b) => b.item.amount - a.item.amount);
    const cost = round2(counts.reduce((x, c) => x + c.n * c.item.price, 0));
    return {cost, total: best * g, extra: best * g - target, counts};
  }

  /** packs: [{amount, offers:[{shop, price_try, url, region}]}] (şüpheli teklifler önceden elenmiş olmalı)
      -> {mixed, shops:[{shop, res}]}  mixed: her paketin en ucuz mağazası; shops: tek mağazadan alış, ucuzdan pahalıya. */
  function compare(packs, target) {
    const mixedItems = [], byShop = new Map();
    for (const pk of packs) {
      let best = null;
      for (const o of pk.offers) {
        const it = {amount: pk.amount, price: o.price_try, shop: o.shop, url: o.url, region: o.region};
        if (!best || it.price < best.price) best = it;
        if (!byShop.has(o.shop)) byShop.set(o.shop, []);
        const arr = byShop.get(o.shop), prev = arr.find(x => x.amount === pk.amount);
        if (!prev) arr.push(it); else if (it.price < prev.price) Object.assign(prev, it);
      }
      if (best) mixedItems.push(best);
    }
    const mixed = minCover(mixedItems, target);
    const shops = [];
    for (const [shop, items] of byShop) {
      const res = minCover(items, target);
      if (res && !res.tooBig) shops.push({shop, res});
    }
    shops.sort((a, b) => a.res.cost - b.res.cost);
    return {mixed, shops};
  }

  const api = {minCover, compare};
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.EpinCalc = api;
})(typeof window !== "undefined" ? window : globalThis);
