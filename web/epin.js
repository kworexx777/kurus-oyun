"use strict";
const CATS = {mobil: "Mobil", pc: "PC & Konsol", mmo: "MMO & Oyun Parası", kart: "Hediye Kartları"};
const S = {doc: null, hist: null, histTried: false, cat: "", sort: "amount", calc: "", m: null};
const SORTS = ["amount", "unit", "price"];
const NS = "http://www.w3.org/2000/svg";

/* ------------------------------------------------ oyun kapağı: yayıncının resmi görseli (p.img / p.hero); inmezse marka renkleri */
const ART = {
  valorant: ["#ff4655", "#0f1923"], lol: ["#c89b3c", "#091428"], roblox: ["#ff3b30", "#1d1f24"], pubg_mobile: ["#f5a623", "#20252b"],
  pubg_pc: ["#ffb400", "#1b1c1f"], free_fire: ["#ff7a18", "#3a0d0d"], mobile_legends: ["#3b82f6", "#1e1b4b"], wild_rift: ["#22d3ee", "#0b1e3f"],
  genshin: ["#8bb8ff", "#3b2a73"], fortnite: ["#8b5cf6", "#0ea5e9"], cod_mobile: ["#84cc16", "#1a2e05"], brawl_stars: ["#fbbf24", "#6d28d9"],
  clash_of_clans: ["#f59e0b", "#1e3a8a"], clash_royale: ["#60a5fa", "#1e3a8a"], honor_of_kings: ["#fbbf24", "#9a3412"], whiteout_survival: ["#7dd3fc", "#1e3a5f"],
  lords_mobile: ["#a78bfa", "#3b0764"], metin2: ["#ef4444", "#422006"], rise_online: ["#a855f7", "#1e1b4b"], black_desert: ["#f59e0b", "#111827"],
  apex: ["#e5383b", "#14161a"], ea_fc: ["#22c55e", "#052e16"], minecraft: ["#65a30d", "#422006"], delta_force: ["#8a9a5b", "#1b1e16"], delta_force_mobile: ["#8a9a5b", "#1b1e16"],
  zula: ["#f97316", "#1f2937"], wolfteam: ["#dc2626", "#1f2937"], steam_cuzdan: ["#66c0f4", "#1b2838"], google_play: ["#34a853", "#1a73e8"],
  playstation: ["#1d4ed8", "#0b1437"], xbox: ["#107c10", "#0b140b"], app_store: ["#4f8cff", "#5b3df5"], razer_gold: ["#44d62c", "#0b0f0a"],
};
function artColors(p){
  if (ART[p.slug]) return ART[p.slug];
  let h = 0; for (const ch of p.slug) h = (h * 31 + ch.charCodeAt(0)) % 360;          // bilinmeyen/özel ürün: slug'dan sabit renk
  return ["hsl(" + h + " 70% 55%)", "hsl(" + ((h + 40) % 360) + " 55% 14%)"];
}
function artBox(p, kind){
  const [c1, c2] = artColors(p), a = el("div", "pic art-" + kind);
  a.style.setProperty("--c1", c1); a.style.setProperty("--c2", c2);
  a.appendChild(el("span", "glyph", initials(p.name)));
  const src = kind === "hero" ? (p.hero || p.img) : p.img;
  if (src && prefs.gorsel) {
    const im = new Image(); im.alt = ""; im.decoding = "async"; im.loading = kind === "hero" ? "eager" : "lazy"; im.className = "ph"; im.referrerPolicy = "no-referrer";
    im.onload = () => { im.classList.add("on"); a.classList.add("has-photo"); }; im.onerror = () => im.remove();
    im.src = src; a.appendChild(im);
  }
  return a;
}
const lower = s => String(s || "").toLocaleLowerCase("tr");
const median = a => { const b = [...a].sort((x, y) => x - y), m = b.length >> 1; return b.length % 2 ? b[m] : (b[m - 1] + b[m]) / 2; };
const label = (p, amount) => nf.format(amount) + " " + p.short;
const unitOf = (price, amount) => price / amount * 100;
const okOf = offers => offers.filter(o => o.rank < EPIN.stale);          // tükenmiş ya da bayat fiyat hesaba girmez (kural: ds.js > loadEpin)
const STOCK = {[EPIN.ok]: ["Stokta", "good"], [EPIN.unknown]: ["Stok bilgisi yok", ""], [EPIN.stale]: ["Eski fiyat", "warn"], [EPIN.out]: ["Tükendi", "warn"]};
const BALANCE = ["Google Play", "App Store"];
const balanceNote = o => el("small", "age", BALANCE.includes(o.note) ? o.note + " bakiyesi gelir, paketi oyundan alırsın" : o.note);
const listNote = (p, amount) => el("small", "age", "Mağazada liste açılır, " + label(p, amount) + " paketini seç");
const stockBadge = o => el("span", "badge " + STOCK[o.rank][1], STOCK[o.rank][0]);
const keyOf = (p, amount) => p.slug + "|" + amount + "|TR";              // yalnızca TR bölgesi listelenir
const pct = x => Math.round(Math.abs(x) * 100);
const dayFmt = new Intl.DateTimeFormat("tr-TR", {day: "numeric", month: "short"});

function ageOf(iso){
  const m = (Date.now() - Date.parse(iso || "")) / 6e4;
  if (!(m >= 0)) return null;
  const text = m < 2 ? "az önce" : m < 90 ? Math.round(m) + " dk önce" : m < 2880 ? Math.round(m / 60) + " sa önce" : Math.round(m / 1440) + " gün önce";
  return {text, stale: m > 1440};
}

function parseHash(){
  const [a, q = ""] = location.hash.slice(1).split("?");
  return {slug: decodeURIComponent(a), sp: new URLSearchParams(q)};
}
function syncHash(slug){                                    // seçili sıralama/hesap miktarı bağlantıda kalsın (paylaşılabilir)
  const sp = new URLSearchParams();
  if (S.sort !== "amount") sp.set("s", S.sort);
  if (S.m) sp.set("m", S.m);
  if (S.calc) sp.set("h", S.calc);
  const qs = sp.toString();
  history.replaceState(null, "", location.pathname + location.search + "#" + encodeURIComponent(slug) + (qs ? "?" + qs : ""));
}
async function copyLink(){
  const url = location.href;
  try { await navigator.clipboard.writeText(url); toast("Bağlantı kopyalandı"); }
  catch (e) { window.prompt("Bağlantıyı kopyala:", url); }
}

function offerLink(o, cls, text){
  const a = el("a", cls, text);
  if (o.url) { a.href = goLink({shop: o.shop, url: o.url}); a.target = "_blank"; a.rel = "noopener sponsored nofollow"; }
  else a.setAttribute("aria-disabled", "true");
  return a;
}

/* ------------------------------------------------ fiyat alarmı (yalnızca bu tarayıcıda saklanır) */
const alarms = () => store.get("epinAlarm", {});
function setAlarm(key, target, meta){
  const a = alarms();
  if (target > 0) a[key] = {t: target, ...meta}; else delete a[key];
  store.set("epinAlarm", a);
}
function triggeredAlarms(doc){
  const out = [];
  for (const [key, a] of Object.entries(alarms())) {
    const [slug, amount] = key.split("|");
    const p = doc.products.find(x => x.slug === slug), d = p && p.denoms.find(x => String(x.amount) === amount);
    if (!d) continue;
    const offs = okOf(d.offers);
    if (offs.length && offs[0].price_try <= a.t) out.push({p, d, best: offs[0], target: a.t});
  }
  return out;
}

function banners(){
  const b = $("banners"); b.textContent = "";
  const d = S.doc; if (!d) return;
  if (d.demo) b.appendChild(el("div", "banner demo", "Bu sayfada ÖRNEK (uydurma) fiyatlar ve geçmiş var; gerçek veri için py main.py epin çalıştırın."));
  const note = ageNote(d.updated); if (note) b.appendChild(note);
  for (const x of triggeredAlarms(d)) {
    const row = el("div", "news");
    const a = el("a", null, "" + x.p.name + " " + label(x.p, x.d.amount) + " hedefine indi: " + tl.format(x.best.price_try));
    a.href = "#" + x.p.slug + "?m=" + x.d.amount;
    const off = el("button", "link", "Alarmı kapat"); off.type = "button"; off.onclick = () => { setAlarm(keyOf(x.p, x.d.amount), 0); row.remove(); };
    row.append(a, off); b.appendChild(row);
  }
}

/* ------------------------------------------------ grafik (SVG, harici kütüphane yok) */
function chart(points, opts){
  const W = Math.max(240, Math.round(opts.w || 320)), H = opts.h || 84, padX = 8, padY = 10;
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 " + W + " " + H); svg.setAttribute("class", "ec"); svg.setAttribute("role", "img");
  const prices = points.map(p => p[1]), lo = Math.min(...prices), hi = Math.max(...prices), span = hi - lo || 1;
  const X = i => padX + i * (W - 2 * padX) / Math.max(1, points.length - 1);
  const Y = v => H - padY - (v - lo) / span * (H - 2 * padY);
  const mk = (tag, attrs) => { const n = document.createElementNS(NS, tag); for (const k in attrs) n.setAttribute(k, attrs[k]); return n; };
  const line = points.map((p, i) => (i ? "L" : "M") + X(i).toFixed(1) + " " + Y(p[1]).toFixed(1)).join(" ");
  svg.appendChild(mk("path", {d: line + " L" + X(points.length - 1).toFixed(1) + " " + H + " L" + X(0).toFixed(1) + " " + H + " Z", class: "ar"}));
  svg.appendChild(mk("path", {d: line, class: "ln"}));
  const iLo = prices.indexOf(lo), iLast = points.length - 1;
  svg.appendChild(mk("circle", {cx: X(iLo), cy: Y(lo), r: 4, class: "lo"}));
  svg.appendChild(mk("circle", {cx: X(iLast), cy: Y(prices[iLast]), r: 4.5, class: "dt"}));
  points.forEach((p, i) => {                                   // üzerine gelince tarih + fiyat (yerel tooltip)
    const c = mk("circle", {cx: X(i), cy: Y(p[1]), r: 7, class: "hit"});
    const t = document.createElementNS(NS, "title"); t.textContent = dayFmt.format(new Date(p[0] + "T12:00:00")) + ": " + tl.format(p[1]);
    c.appendChild(t); svg.appendChild(c);
  });
  svg.setAttribute("aria-label", opts.aria || "Fiyat geçmişi grafiği");
  return svg;
}

function seriesFor(p, amount, current){
  const pts = ((S.hist && S.hist.series && S.hist.series[keyOf(p, amount)]) || []).slice(-30).map(x => [x[0], x[1]]);
  const today = new Date().toISOString().slice(0, 10);
  if (current != null && (!pts.length || pts[pts.length - 1][0] !== today)) pts.push([today, current]);
  return pts;
}

function fillChart(box, p, amount, current){
  box.textContent = "";
  const pts = seriesFor(p, amount, current);
  if (pts.length < 3) return;          // geçmiş birikene kadar bölüm görünmez
  const prices = pts.map(x => x[1]), lo = Math.min(...prices), hi = Math.max(...prices);
  box.appendChild(chart(pts, {w: box.clientWidth, aria: "Son " + pts.length + " günün fiyat geçmişi: en düşük " + tl.format(lo) + ", en yüksek " + tl.format(hi)}));
  const cap = el("div", "hist-cap");
  cap.appendChild(el("span", null, "Son " + pts.length + " gün"));
  cap.appendChild(el("span", "lo-t", "en düşük " + tl.format(lo)));
  cap.appendChild(el("span", null, "en yüksek " + tl.format(hi)));
  box.appendChild(cap);
}

/* ------------------------------------------------ fırsatlar & düşenler */
function packRows(doc){
  const rows = [];
  for (const p of doc.products) for (const d of p.denoms) if (d.best) rows.push({p, d, offs: okOf(d.offers), best: d.best, h: d.hist && d.hist.TR});
  return rows;
}

function computeDeals(doc){
  const all = [];
  for (const r of packRows(doc)) {
    const {p, d, offs, best} = r; let x0 = 0, why = "";
    if (best.note) continue;                               // mağaza bakiyesiyle gelen paket diğerleriyle bire bir aynı değil
    if (offs.length >= 2) {
      const x = 1 - best.price_try / median(offs.map(o => o.price_try));
      if (x >= 0.03) { x0 = x; why = "Diğer mağazalardan %" + pct(x) + " ucuz"; }
    }
    if (p.kind === "kart") {
      const x = 1 - best.price_try / d.amount;
      if (x >= 0.02 && x > x0) { x0 = x; why = "Değerinden %" + pct(x) + " ucuz"; }
    }
    if (x0 > 0 && x0 < 0.6) all.push({p, d, best, pct: x0, why, n: offs.length});   // %60+ büyük olasılıkla ayrıştırma hatası
  }
  all.sort((a, b) => b.pct - a.pct);
  const per = {}, out = []; let cards = 0;
  for (const x of all) {                                   // vitrinde çeşitlilik: oyun başına en çok 2, hediye kartı toplam en çok 3
    if (x.p.kind === "kart" && cards >= 3) continue;
    per[x.p.slug] = (per[x.p.slug] || 0) + 1;
    if (per[x.p.slug] <= 2) { out.push(x); if (x.p.kind === "kart") cards++; }
    if (out.length >= 8) break;
  }
  return out;
}

function computeDrops(doc){
  const out = [];
  for (const r of packRows(doc)) {
    const h = r.h; if (!h || !h.low) continue;
    if (h.is_low) out.push({...r, score: -1, why: "30 günün en düşüğü"});
    else if (h.chg <= -0.04 && h.chg > -0.6) out.push({...r, score: h.chg, why: "%" + pct(h.chg) + " düştü"});
  }
  out.sort((a, b) => a.score - b.score);
  const per = {}, res = [];
  for (const x of out) { per[x.p.slug] = (per[x.p.slug] || 0) + 1; if (per[x.p.slug] <= 2) res.push(x); if (res.length >= 6) break; }
  return res;
}

/* gösterilecek fiyat: güncel en ucuz; ürünün hiç güncel fiyatı yoksa son bilinen, "eski fiyat" diye işaretli. Tükenmiş olan hiç gösterilmez */
const lastOf = d => d.best || (d.offers[0].rank === EPIN.stale ? d.offers[0] : null);
const mainOf = p => p.main || p.denoms.filter(lastOf).sort((a, b) => b.offers.length - a.offers.length || a.amount - b.amount)[0] || null;
const packHref = (p, d) => "#" + p.slug + (d ? "?m=" + d.amount : "");
function packTag(p, d){
  const o = d && lastOf(d); if (!o) return el("span", "ptag eski", "Stokta yok");
  const t = priceTag({price: o.price_try}); t.prepend(el("span", "mik", label(p, d.amount)));
  if (!d.best) { t.classList.add("eski"); t.appendChild(el("small", null, "eski fiyat")); } return t;
}
function wideEpin(p, d, note, cut){
  const a = el("a", "wide"); a.href = packHref(p, d); const art = artBox(p, "card"); if (cut) art.appendChild(el("span", "cut", cut));
  a.append(art, el("b", "wt", p.name), packTag(p, d), el("small", null, note)); return a;
}
function shelfInto(host, cards){ const s = shelf(cards); s.box.classList.add("genis"); host.replaceChildren(s.box); const sec = host.parentNode.querySelector(".sec"); sec.querySelector(".arrows")?.remove(); sec.appendChild(s.arrows); }
function renderDeals(){
  const deals = computeDeals(S.doc), drops = computeDrops(S.doc);
  $("dealsBox").hidden = !deals.length; if (deals.length) shelfInto($("deals"), deals.map(x => wideEpin(x.p, x.d, x.best.shop + ", " + x.why.toLocaleLowerCase("tr"), "%" + pct(x.pct) + " ucuz")));
  $("dropsBox").hidden = !drops.length; if (drops.length) shelfInto($("drops"), drops.map(x => wideEpin(x.p, x.d, x.best.shop + ", " + x.why.toLocaleLowerCase("tr"))));
}

/* büyük vitrin: solda oyunun görseli, sağda ekran görüntüleri ve fiyatı. Küçük görselin üstüne gelince solda büyür */
function renderVitrin(){
  const list = [...FIRST, "genshin", "metin2", "google_play"].map(s => S.doc.products.find(p => p.slug === s)).filter(p => p && mainOf(p));
  if (list.length < 2) return;
  $("vitrin").replaceChildren(carousel(list.map(p => p.name), "Öne çıkan e-pinler", i => {
    const p = list[i], st = gameStats(p), d = mainOf(p), b = p.bilgi || {}, a = el("a", "spot-a"), side = el("div", "spot-t"), tags = el("p", "tags"), art = artBox(p, "hero"); a.href = packHref(p, d);
    tags.append(...[b.tur, CATS[p.cat]].filter((t, k, all) => t && all.indexOf(t) === k).map(t => el("span", null, t))); side.append(el("h3", null, p.name), tags);
    const shots = prefs.gorsel ? (p.foto || []).slice(0, 4) : [];
    if (shots.length === 4) {
      const g = el("div", "kare"); g.append(...shots.map(([small, big]) => {
        const im = picture(small, "", true); im.onerror = () => im.remove();
        im.onpointerenter = e => { if (e.pointerType === "touch") return; art.querySelector(".ust")?.remove(); const n = picture(big, "ust", true); n.onerror = () => n.remove(); art.appendChild(n); };
        im.onpointerleave = () => art.querySelector(".ust")?.remove(); return im;
      })); side.appendChild(g);
    } else if (b.hakkinda) side.appendChild(el("p", "why", b.hakkinda));
    side.append(el("p", "at", st.packs + " paket, " + st.shops + " mağaza"), packTag(p, d)); a.append(art, side); return a;
  }));
}
/* ürün başına bir paket: en çok mağazada satılanlar. Sağdaki kartta mağazaların fiyatları */
function renderPacks(){
  const list = S.doc.products.map(p => ({p, d: mainOf(p)})).filter(x => x.d && x.d.offers.length > 2).sort((a, b) => b.d.offers.length - a.d.offers.length).slice(0, 10);
  $("packsBox").hidden = !list.length; if (!list.length) return;
  $("packs").replaceChildren(previewList(list.map(({p, d}) => ({href: packHref(p, d), art: artBox(p, "card"), title: p.name, sub: d.offers.length + " mağazada", price: packTag(p, d), view: () => {
    const ol = el("ol", "fiy"); ol.append(...d.offers.filter(o => o.rank !== EPIN.out).slice(0, 6).map(o => { const li = el("li"); li.append(el("span", null, o.shop), el("b", null, tl.format(o.price_try))); return li; }));
    return [el("h3", null, p.name), artBox(p, "card"), el("p", null, label(p, d.amount) + (d.best ? " için en ucuz mağazalar" : " için son bilinen fiyatlar")), ol];
  }}))));
}

/* ------------------------------------------------ ana sayfa */
function gameStats(p){
  const shops = new Set(); let n = 0, bestUnit = Infinity, bestDisc = 0;
  for (const d of p.denoms) {
    for (const o of d.offers) { shops.add(o.shop); n++; }
    const b = d.best; if (!b) continue;
    bestUnit = Math.min(bestUnit, unitOf(b.price_try, d.amount));
    bestDisc = Math.max(bestDisc, 1 - b.price_try / d.amount);
  }
  return {n, shops: shops.size, packs: p.denoms.length, bestUnit, bestDisc};
}

const FIRST = ["valorant", "roblox", "pubg_mobile", "lol", "mobile_legends"];      // en çok aranan oyunlar üstte, kalanı teklif sayısına göre
function renderHome(){
  const doc = S.doc;
  const shopsN = (doc.stores || []).length, offersN = doc.offer_count || 0;
  $("stats").textContent = doc.products.length + " ürün, " + shopsN + " mağaza, " + nf.format(offersN) + " teklif." +
    (doc.updated ? " Son güncelleme " + new Date(doc.updated).toLocaleString("tr-TR", {day: "numeric", month: "long", hour: "2-digit", minute: "2-digit"}) + "." : "");
  if (!S.drawn) { S.drawn = true; renderVitrin(); renderDeals(); renderPacks(); renderIndex(); }
  const present = Object.keys(CATS).filter(c => doc.products.some(p => p.cat === c));
  if (!$("cats").children.length) for (const c of ["", ...present]) {
    const b = el("button", "chip", c ? CATS[c] : "Tümü"); b.type = "button"; b.dataset.c = c; b.onclick = () => { S.cat = c; renderHome(); }; $("cats").appendChild(b);
  }
  for (const b of $("cats").children) b.setAttribute("aria-pressed", b.dataset.c === S.cat);
  const box = $("games"), turn = p => { const i = FIRST.indexOf(p.slug); return i < 0 ? FIRST.length : i; };
  const list = doc.products.filter(p => !S.cat || p.cat === S.cat).map(p => ({p, st: gameStats(p)})).sort((a, b) => turn(a.p) - turn(b.p) || b.st.n - a.st.n);
  const grid = xs => { const g = el("div", "kgrid"); g.append(...xs.map(({p, st}) => wideEpin(p, mainOf(p), st.packs + " paket, " + st.shops + " mağaza"))); return g; };
  $("allH").textContent = S.cat ? CATS[S.cat] : "Bütün e-pinler"; box.textContent = "";
  if (S.cat) { box.appendChild(grid(list)); return; }
  for (const c of ["pc", "mobil", "kart", "mmo"]) { const xs = list.filter(x => x.p.cat === c); if (xs.length) box.append(el("h3", "grup", CATS[c]), grid(xs)); }
}

/* ------------------------------------------------ mağaza endeksi */
function computeIndex(doc){
  const groups = {};
  for (const p of doc.products) for (const d of p.denoms) {
    const offs = okOf(d.offers);
    if (offs.length >= 3) groups[p.slug + "|" + d.amount] = offs;
  }
  const acc = {};
  for (const offs of Object.values(groups)) {
    const m = median(offs.map(o => o.price_try));
    for (const o of offs) { const a = acc[o.shop] = acc[o.shop] || {sum: 0, n: 0}; a.sum += o.price_try / m - 1; a.n++; }
  }
  return Object.entries(acc).map(([shop, a]) => ({shop, n: a.n, diff: a.sum / a.n})).filter(x => x.n >= 5).sort((a, b) => a.diff - b.diff);
}

function renderIndex(){
  const rows = computeIndex(S.doc), box = $("indexList"); box.textContent = "";
  $("indexBox").hidden = rows.length < 2;
  const maxAbs = Math.max(0.02, ...rows.map(r => Math.abs(r.diff)));
  for (const r of rows) {
    const row = el("div", "ix-row");
    row.appendChild(el("span", "ix-n", r.shop));
    const bar = el("span", "ix-bar"), fill = el("i", r.diff <= 0 ? "neg" : "pos");
    fill.style.width = Math.max(3, Math.round(Math.abs(r.diff) / maxAbs * 50)) + "%";
    bar.appendChild(fill); row.appendChild(bar);
    row.appendChild(el("span", "ix-v " + (r.diff <= 0 ? "neg" : "pos"), Math.abs(r.diff) < 0.005 ? "ortalama" : "%" + (Math.abs(r.diff) * 100).toFixed(1).replace(".", ",") + (r.diff < 0 ? " ucuz" : " pahalı")));
    row.appendChild(el("span", "ix-c", r.n + " paket"));
    box.appendChild(row);
  }
}

/* ------------------------------------------------ oyun sayfası */
function packFacts(p, r){                               // seçili paket hakkında doğrulanabilir kısa bilgiler
  const out = [], age = ageOf(r.best.updated), h = r.d.hist && r.d.hist.TR;
  out.push(STOCK[r.best.rank][0] + (age ? ", " + age.text + " kontrol edildi" : "") + ". Türkiye'de geçerli, ödemeyi mağazada yaparsın.");
  if (h && h.low && r.live) {
    if (h.is_low) out.push("Son 30 günün en düşük fiyatı.");
    else if (Math.abs(h.chg) >= 0.03) out.push("Son 30 günde %" + pct(h.chg) + (h.chg < 0 ? " ucuzladı." : " pahalandı."));
  }
  if (r.live && okOf(r.offers).length === 1) out.push("Bu paketi tek mağazada bulduk.");
  return out.join(" ");
}
function alarmBox(p, r){
  const key = keyOf(p, r.amount), cur = alarms()[key];
  const box = el("div", "acts");
  const draw = () => {
    box.textContent = "";
    const a = alarms()[key];
    if (a) {
      const s = el("span", "alarm-on", "Alarm: " + tl.format(a.t));
      const x = el("button", "link", "Alarmı kaldır"); x.type = "button";
      x.onclick = () => { setAlarm(key, 0); banners(); draw(); toast("Alarm kaldırıldı"); };
      box.append(s, x); return;
    }
    const b = el("button", "link", "Fiyat alarmı kur"); b.type = "button";
    b.onclick = () => {
      const f = el("form", "alarm"), lb = el("label", null, "Kaç TL'ye düşünce haber verelim?"), row = el("div", "in"), inp = el("input", "field"), ok = el("button", "btn", "Kaydet"), err = el("p", "err"), cancel = el("button", "link", "Vazgeç"); f.noValidate = true;
      lb.htmlFor = inp.id = "hedef"; inp.type = "text"; inp.inputMode = "decimal"; inp.value = String(Math.max(1, Math.floor(r.best.price_try * 0.95))); err.setAttribute("role", "alert"); cancel.type = "button";
      row.append(inp, ok); f.append(lb, row, err, el("p", null, "Alarm bu tarayıcıda durur. Fiyat hedefine inerse bu sayfayı ya da Listem'i açtığında görürsün; site kapalıyken bildirim gelmez."), cancel);
      f.onsubmit = e => {
        e.preventDefault(); const raw = inp.value.trim(), v = +(raw.includes(",") ? raw.replace(/\./g, "").replace(",", ".") : raw);
        const bad = !(v > 0) ? "Sıfırdan büyük bir tutar yaz." : r.live && v >= r.best.price_try ? `Fiyat zaten ${tl.format(r.best.price_try)}. Daha düşük bir tutar yaz.` : "";
        if (bad) { err.textContent = bad; inp.setAttribute("aria-invalid", "true"); inp.focus(); return; }
        setAlarm(key, Math.round(v * 100) / 100, {n: p.name + " " + label(p, r.amount)}); toast("Alarm kuruldu"); draw();
      };
      cancel.onclick = draw; box.replaceChildren(f); inp.select();
    };
    box.appendChild(b);
  };
  draw();
  return box;
}

/* ------------------------------------------------ miktar hesaplayıcı */
function calcPacks(p){
  return p.denoms.map(d => ({amount: d.amount, offers: okOf(d.offers)})).filter(x => x.offers.length);
}

function renderCalc(p){
  const box = $("calc"); box.textContent = "";
  box.hidden = p.kind === "kart" || !window.EpinCalc;
  if (box.hidden) return;
  const packs = calcPacks(p);
  const head = el("div", "calc-h");
  head.appendChild(el("h2", null, "Kaç " + p.short + " lazım?"));
  head.appendChild(el("p", "mute", "Yaz, en ucuz paket birleşimini bulalım."));
  const row = el("div", "calc-row");
  const inp = el("input", "field"); inp.type = "number"; inp.min = "1"; inp.step = "1"; inp.inputMode = "numeric";
  inp.placeholder = "örn. " + nf.format((packs[packs.length >> 1] || {amount: 1000}).amount * 3); inp.value = S.calc; inp.setAttribute("aria-label", "İstenen " + p.short + " miktarı");
  const go = el("button", "btn", "Hesapla"); go.type = "button";
  row.append(inp, go);
  const out = el("div", "calc-out"); out.setAttribute("aria-live", "polite");
  const run = () => {
    out.textContent = "";
    const target = Math.floor(parseFloat(inp.value));
    S.calc = target > 0 ? String(target) : "";
    syncHash(p.slug);
    if (!(target > 0)) return;
    const r = EpinCalc.compare(packs, target);
    if (!r.mixed) { out.appendChild(el("div", "msg", "Şu an stokta ve güncel paket yok.")); return; }
    if (r.mixed.tooBig) { out.appendChild(el("div", "msg", "Bu miktar için hesap çok büyük; daha küçük bir değer dene.")); return; }
    const m = r.mixed, card = el("div", "calc-res");
    card.appendChild(el("div", "calc-total", tl.format(m.cost)));
    card.appendChild(el("div", "calc-sub", label(p, m.total) + " alırsın" + (m.extra > 0 ? " (istediğinden " + nf.format(m.extra) + " fazla)" : " (tam istediğin kadar)")));
    const lines = el("div", "calc-lines");
    for (const c of m.counts) {
      const ln = el("div", "calc-line");
      ln.appendChild(el("span", null, c.n + " × " + label(p, c.item.amount) + ", " + c.item.shop));
      ln.appendChild(el("span", "p", tl.format(c.n * c.item.price)));
      ln.appendChild(offerLink(c.item, "", "Git"));
      lines.appendChild(ln);
    }
    card.appendChild(lines);
    out.appendChild(card);
    if (r.shops.length) {
      const w = el("div", "calc-shops"); w.appendChild(el("div", "muted", "Tek mağazadan almak istersen:"));
      for (const x of r.shops.slice(0, 3)) {
        const diff = x.res.cost / m.cost - 1;
        w.appendChild(el("div", "calc-shop", x.shop + ": " + tl.format(x.res.cost) + (diff > 0.005 ? "  (+%" + Math.round(diff * 100) + ")" : "  (en ucuz yolla aynı)")));
      }
      out.appendChild(w);
    }
  };
  go.onclick = run; inp.addEventListener("keydown", e => { if (e.key === "Enter") run(); });
  box.append(head, row, out);
  if (S.calc) run();
}

async function ensureHistory(){
  if (S.histTried) return;
  S.histTried = true;
  S.hist = await getJSON(S.doc.demo ? "epin_gecmis_demo.json" : "epin_gecmis.json").catch(() => null);
}

const perUnit = (p, price, amount) => p.kind === "kart"
  ? (1 - price / amount >= 0.005 ? "Değerinden %" + ((1 - price / amount) * 100).toFixed(1).replace(".", ",") + " ucuz" : 1 - price / amount <= -0.005 ? "Değerinden pahalı" : "Değeriyle aynı")
  : "100 " + p.short + " " + tl.format(unitOf(price, amount));

/* büyük görsel + altında küçükler; resim izni yoksa ya da başka görsel yoksa yalnız büyük alan */
function gallery(p){
  const box = el("section", "galeri"), stage = el("div", "sahne"), list = prefs.gorsel ? (p.foto || []) : [], strip = el("div", "serit"); stage.appendChild(artBox(p, "hero")); box.appendChild(stage);
  if (!list.length) return box;
  const pick = i => {
    stage.querySelectorAll(".ust").forEach(n => n.remove()); [...strip.children].forEach((b, k) => b.setAttribute("aria-pressed", k === i)); if (!i) return;
    const im = picture(list[i - 1][1], "ust", true); im.alt = p.name + " ekran görüntüsü " + i; im.onerror = () => im.remove(); stage.appendChild(im);
  };
  strip.setAttribute("role", "group"); strip.setAttribute("aria-label", "Görseller");
  strip.append(...[p.img, ...list.map(f => f[0])].map((src, i) => {
    const b = el("button"), im = picture(src, "", true); b.type = "button"; b.setAttribute("aria-label", i ? "Ekran görüntüsü " + i : "Kapak görseli"); im.onerror = () => { b.hidden = true; }; b.onclick = () => pick(i); b.appendChild(im); return b;
  }));
  box.appendChild(strip); pick(0); return box;
}
function renderAbout(p, st){
  const b = p.bilgi || {}, box = $("tanit"), dl = el("dl"), row = (k, v) => { if (v) dl.append(el("dt", null, k), el("dd", null, v)); };
  row("Tür", b.tur); row("Yayıncı", b.yayinci); row("Platform", b.platform); row("Fiyatlar", st.packs + " paket, " + st.shops + " mağaza");
  box.replaceChildren(el("h2", null, p.kind === "kart" ? "Kart hakkında" : "Oyun hakkında")); if (b.hakkinda) box.appendChild(el("p", null, b.hakkinda)); if (b.kullanim) box.appendChild(el("p", "mute", b.kullanim)); box.appendChild(dl);
}
function renderGame(p){
  const st = gameStats(p), rows = p.denoms.map(d => ({d, amount: d.amount, offers: d.offers, live: !!d.best, best: d.best || d.offers[0]}));
  document.title = p.name + " Fiyatları – Kuruş Oyun";
  let cur = rows.find(r => String(r.amount) === String(S.m)) || rows.find(r => r.d === mainOf(p)) || rows[0];
  const buy = el("section", "buy kutu"); $("ad").textContent = p.name; $("top").replaceChildren(gallery(p), buy); renderAbout(p, st);

  /* miktar seçimi: en çok satılan paketler düğme, tamamı açılır listede */
  const pick = el("div", "choose"), sel = el("select", "field"), lb = el("label", "lbl2", "Kaç " + (p.kind === "kart" ? "TL'lik kart" : p.short) + "?"); lb.htmlFor = sel.id = "miktar";
  for (const r of rows) sel.appendChild(new Option(label(p, r.amount) + (r.live ? ", " + tl.format(r.best.price_try) : ", " + STOCK[r.best.rank][0].toLocaleLowerCase("tr")), r.amount));
  const quick = el("div", "seg"), common = rows.filter(r => r.live).sort((a, b) => b.offers.length - a.offers.length || a.amount - b.amount).slice(0, 5).sort((a, b) => a.amount - b.amount);
  const btns = common.map(r => { const b = el("button", "chip", nf.format(r.amount)); b.type = "button"; b.setAttribute("aria-label", label(p, r.amount)); b.onclick = () => choose(r); b.r = r; quick.appendChild(b); return b; });
  sel.onchange = () => choose(rows.find(r => String(r.amount) === sel.value));
  pick.append(lb, rows.length > common.length ? sel : "", btns.length > 1 ? quick : ""); const deal = el("div", "deal2"); deal.setAttribute("aria-live", "polite"); buy.append(pick, deal);

  function choose(r, quiet) {
    cur = r; S.m = r.amount; syncHash(p.slug); sel.value = r.amount; btns.forEach(b => b.setAttribute("aria-pressed", b.r === r)); paintList();
    const many = r.offers.length > 1, lbl = el("p", "lbl", r.live ? (many ? "En ucuz: " : "") + r.best.shop : r.best.shop + ", " + STOCK[r.best.rank][0].toLocaleLowerCase("tr")), now = el("div", "now"), go = offerLink(r.best, "btn go", "Mağazaya git"); go.setAttribute("aria-label", "Mağazaya git: " + r.best.shop);
    if (many) { const c = el("button", "link", r.offers.length + " teklifi karşılaştır"); c.type = "button"; c.onclick = () => $("magazalar").scrollIntoView(); lbl.appendChild(c); }
    now.append(el("span", "price", tl.format(r.best.price_try)), el("span", "off", perUnit(p, r.best.price_try, r.amount)));
    deal.replaceChildren(lbl, now, go, el("p", "trust", packFacts(p, r)));
    if (r.best.note) deal.appendChild(balanceNote(r.best)); if (r.best.liste) deal.appendChild(listNote(p, r.amount));
    deal.appendChild(alarmBox(p, r));
    /* mağaza karşılaştırması + geçmiş */
    const head = el("div", "sec"), offs = el("div", "offers"), hbox = el("div", "hist"), live = okOf(r.offers).length > 1;
    head.appendChild(el("h2", null, label(p, r.amount) + (many ? " için " + r.offers.length + " teklif" : " tek mağazada")));
    offs.append(...r.offers.map(o => {
      const isBest = live && o === r.best, row = el("div", "offer" + (isBest ? " best" : "") + (o.rank < EPIN.stale ? "" : " sus")), l = el("div"), pr = el("div", "pr"), age = ageOf(o.updated), a = offerLink(o, "btn sm" + (isBest || !many ? "" : " ghost"), "Mağazaya git");
      a.innerHTML += icon("sag"); a.setAttribute("aria-label", "Mağazaya git: " + o.shop + ", " + tl.format(o.price_try));
      l.append(el("b", null, o.shop), el("small", null, STOCK[o.rank][0] + (age ? ", " + age.text : ""))); if (o.note) l.appendChild(balanceNote(o)); if (o.liste) l.appendChild(listNote(p, r.amount));
      pr.append(el("span", "price", tl.format(o.price_try)), isBest ? el("small", "cheap", "En ucuz") : el("small", null, perUnit(p, o.price_try, r.amount))); row.append(l, pr, a); return row;
    }));
    $("magazalar").replaceChildren(head, offs, hbox);
    const draw = () => { if (S.hist && cur === r && !$("game").hidden) fillChart(hbox, p, r.amount, r.live ? r.best.price_try : null); };
    S.histTried ? draw() : ensureHistory().then(draw);
    if (!quiet) buy.scrollIntoView({block: "nearest"});
  }

  /* bütün paketler: birim fiyatla karşılaştır, basınca yukarıda seçilir */
  const minUnit = Math.min(...rows.filter(r => r.live).map(r => unitOf(r.best.price_try, r.amount)));
  function paintList() {
    const list = [...rows], u = r => unitOf(r.best.price_try, r.amount);
    if (S.sort === "unit") list.sort((a, b) => b.live - a.live || u(a) - u(b)); else if (S.sort === "price") list.sort((a, b) => b.live - a.live || a.best.price_try - b.best.price_try); else list.sort((a, b) => a.amount - b.amount);
    $("sorts").replaceChildren(...[["amount", "Miktar"], ["unit", p.kind === "kart" ? "İndirim" : "Birim fiyat"], ["price", "Fiyat"]].map(([k, t]) => { const b = el("button", "chip", t); b.type = "button"; b.setAttribute("aria-pressed", S.sort === k); b.onclick = () => { S.sort = k; syncHash(p.slug); paintList(); [...$("sorts").children].find(x => x.textContent === t).focus(); }; return b; }));
    $("list").replaceChildren(...list.map(r => {
      const b = el("button", "prow" + (r.live ? "" : " sus")); b.type = "button"; b.setAttribute("aria-pressed", r === cur);
      const top = r.live && rows.length > 1 && u(r) === minUnit;
      b.append(el("b", null, label(p, r.amount)), el("span", "ps", r.live ? r.best.shop : STOCK[r.best.rank][0]), el("span", "pu" + (top ? " cheap" : ""), perUnit(p, r.best.price_try, r.amount) + (top ? ", en avantajlısı" : "")), el("span", "price", tl.format(r.best.price_try)));
      b.onclick = () => { choose(r, true); scrollTo({top: 0}); sel.isConnected ? sel.focus({preventScroll: true}) : btns.find(x => x.r === r)?.focus({preventScroll: true}); }; return b;
    }));
  }
  choose(cur, true); renderCalc(p);
}

/* ------------------------------------------------ yönlendirme */
function route(){
  banners();
  const doc = S.doc, empty = !doc || !doc.products.length;
  $("loading").hidden = true;
  $("empty").hidden = !empty; if (empty) $("empty").replaceChildren(state("Henüz e-pin fiyatı yok", "Fiyatlar toplandığında burada görünür.")); $("home").hidden = true; $("game").hidden = true;
  if (empty) return;
  const {slug, sp} = parseHash(), p = doc.products.find(x => x.slug === slug);
  if (p) $("main").prepend($("banners")); else $("home").querySelector(".ehead").after($("banners"));      // listede en üstte arama durur
  if (p) {
    S.sort = SORTS.includes(sp.get("s")) ? sp.get("s") : "amount"; S.m = sp.get("m"); S.calc = /^\d{1,7}$/.test(sp.get("h") || "") ? sp.get("h") : "";
    $("game").hidden = false; renderGame(p); window.scrollTo(0, 0);
  }
  else { $("home").hidden = false; document.title = "E-Pin Fiyatları – Kuruş Oyun"; renderHome(); }
}

$("back").onclick = () => { S.calc = ""; S.m = null; location.hash = ""; history.replaceState(null, "", location.pathname + location.search); route(); };
window.addEventListener("hashchange", () => { if (S.doc) route(); });
(async () => {
  try { S.doc = await loadEpin(); } catch (e) { $("loading").hidden = true; $("empty").hidden = false; $("empty").replaceChildren(failState("E-pin fiyatları okunamadı", e)); return; }
  route();
})();
