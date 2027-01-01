"use strict";
/* Kuruş Oyun ortak katman: tema, çerez/depolama tercihleri, üst/alt bölüm, kart, takip listesi, e-pin en ucuz kuralı, arama paleti. */
(() => {
  let t = null;
  try { t = localStorage.getItem("theme"); } catch (e) {}
  document.documentElement.dataset.theme = t === "light" ? "light" : "dark";
})();

const $ = id => document.getElementById(id);
const tl = new Intl.NumberFormat("tr-TR", {style: "currency", currency: "TRY", maximumFractionDigits: 2});
const nf = new Intl.NumberFormat("tr-TR");
const ICONS = {yildiz: '<path d="m12 3.5 2.600 5.400 5.900.800-4.300 4.100 1.100 5.900L12 16.900l-5.300 2.800 1.100-5.900L3.500 9.700l5.900-.800z"/>', cuzdan: '<path d="M4 7.500A2.500 2.500 0 0 1 6.500 5H18v3M4 7.500V17a2 2 0 0 0 2 2h14V8H6.500"/><path d="M16 13.500h.010"/>', dusen: '<path d="M3 7l6 6 4-4 8 8"/><path d="M21 11v6h-6"/>', ara: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>', ev: '<path d="M4 11 12 4l8 7v9h-5v-6H9v6H4z"/>', kesfet: '<rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.5"/>',
  kalp: '<path d="M12 20S4 15 4 9.2A4.2 4.2 0 0 1 12 7a4.2 4.2 0 0 1 8 2.2C20 15 12 20 12 20z"/>', pin: '<path d="M4 7h16v3.5a1.5 1.5 0 0 0 0 3V17H4v-3.5a1.5 1.5 0 0 0 0-3z"/><path d="M14 7v10" stroke-dasharray="2 2.6"/>',
  ay: '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z"/>', gunes: '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
  etiket: '<path d="M4 4h8l8.5 8.5-8 8L4 12z"/><circle cx="8.5" cy="8.5" r="1.3"/>', liste: '<path d="M9 6h11M9 12h11M9 18h11"/><path d="M4 6h1M4 12h1M4 18h1"/>',
  sol: '<path d="m15 5-7 7 7 7"/>', sag: '<path d="m9 5 7 7-7 7"/>', dur: '<path d="M9 6v12M15 6v12"/>', oynat: '<path d="M8 5.5v13l10-6.5z"/>', saat: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4.5l3 1.8"/>'};
const icon = n => `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n]}</svg>`;      // yalnızca sabit çizimler
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const norm = s => (s || "").toLocaleLowerCase("tr").normalize("NFKD").replace(/[̀-ͯ]/g, "").replace(/ı/g, "i").replace(/['’]/g, "").replace(/[^a-z0-9]+/g, " ").trim();
const store = {
  get(k, d) { try { const v = JSON.parse(localStorage.getItem(k)); return v ?? d; } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }
};
/* ---- tercihler: zorunlu olmayan kayıtlar açık rıza (true) olmadan tutulmaz; seçim footer'daki "Çerez tercihleri"nden değişir ---- */
const saved = store.get("tercih", null) || {}, asked = saved.v === 2;      // v 2: kapak görselleri de açık rızaya bağlandı, eski kayıtta görsel izni sorulmamıştı
const prefs = {gecmis: saved.gecmis === true, gorsel: asked && saved.gorsel === true};
function savePrefs(change) {
  Object.assign(prefs, change);
  store.set("tercih", {v: 2, gecmis: prefs.gecmis, gorsel: prefs.gorsel, tarih: new Date().toISOString().slice(0, 10)});
  dropHistory();
}
function dropHistory() { if (!prefs.gecmis) try { localStorage.removeItem("aramalar"); } catch (e) {} }
dropHistory();
const steamImg = id => `https://cdn.cloudflare.steamstatic.com/steam/apps/${id}/header.jpg`;
const steamAsset = p => `https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/${p}.jpg`;
const portraitOf = app => `https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/${app}/library_600x900.jpg`;
const heroOf = app => `https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/${app}/library_hero.jpg`;
const appOf = u => +((/\/apps\/(\d+)\//.exec(u || "") || [])[1] || 0);
const imgOf = g => g.image || (g.steam_app_id ? steamImg(g.steam_app_id) : "");
const hue = t => { let h = 0; for (const c of t) h = (h * 31 + c.charCodeAt(0)) % 360; return h; };
const initials = t => t.split(/\s+/).filter(w => /[A-Za-z0-9]/.test(w)).slice(0, 2).map(w => w[0].toUpperCase()).join("") || "?";

/* Mağaza sunucusunun kendi küçük boyu: 2560 piksellik kapak (0,5-1,7 MB) yerine ~20 KB iner */
const thumb = u => /^https:\/\/cdn1\.epicgames\.com\/[^?]+$/.test(u) ? u + "?w=480&h=270&resize=1&quality=medium"
  : u.replace(/^(https:\/\/images\.gog-statics\.com\/[0-9a-f]{64})\.\w+$/, "$1_product_tile_256_2x.webp");

function plate(cls, title) {                      // görsel inene kadar (ya da hiç yoksa) oyuna özgü renkli zemin
  const d = el("div", cls, initials(title)), h = 195 + hue(title) % 40;
  d.style.setProperty("--c1", `hsl(${h} 45% 34%)`);
  d.style.setProperty("--c2", `hsl(${h + 20} 40% 12%)`);
  return d;
}
function picture(src, cls, eager) {
  const im = new Image(); im.alt = ""; im.referrerPolicy = "no-referrer"; im.decoding = "async"; im.loading = eager ? "eager" : "lazy";
  if (cls) im.className = cls;
  im.src = src; return im;
}
/* Dikey afiş: Steam'in resmî afişi; yoksa yatay görsel, kendi bulanık halinin üstüne oturur. */
function poster(title, app, src, eager) {
  const d = plate("poster", title);
  if (!prefs.gorsel) return d;
  const wide = () => {
    if (!src) return;
    const back = picture(thumb(src), "blur", eager), im = picture(thumb(src), "fit", eager);
    im.onerror = () => { back.remove(); im.remove(); };
    d.append(back, im);
  };
  if (!app) { wide(); return d; }
  const im = picture(portraitOf(app), "", eager);
  im.onerror = () => { im.remove(); wide(); };
  d.appendChild(im); return d;
}
function cover(title, src, eager) {
  const d = plate("cover", title);
  if (src && prefs.gorsel) {
    const im = new Image();
    im.alt = ""; im.width = 460; im.height = 215; im.referrerPolicy = "no-referrer"; im.decoding = "async";
    im.loading = eager ? "eager" : "lazy"; const alt = (/\/steam\/apps\/(\d+)\/header\.jpg/.exec(src) || [])[1];
    im.onerror = () => { im.onerror = () => im.remove(); if (alt) im.src = steamAsset(alt + "/library_hero"); else im.remove(); };   // eski adres 404 ise
    im.src = eager ? src : thumb(src);
    d.appendChild(im);
  }
  return d;
}
function shardOf(s) { let h = 0x811c9dc5; for (const b of new TextEncoder().encode(s)) h = Math.imul(h ^ b, 0x01000193) >>> 0; return (h % 256).toString(16).padStart(2, "0"); }
function goLink(o) {
  const p = new URLSearchParams({shop: o.shop});
  if (o.deal && /cheapshark\.com\/redirect/.test(o.url || "")) p.set("deal", o.deal); else p.set("u", o.url || "");
  return "go.html?" + p.toString();
}
async function getJSON(name) {
  const r = await fetch("../data/" + name);
  if (!r.ok) throw new Error(name + " okunamadı (" + r.status + ")");
  return r.json();
}

/* ---- kompakt satır -> oyun (bkz. core/site_data.py) ---- */
function unpack(doc, r) {
  return {id: r[0], title: r[1], price: r[2], regular: r[3], cut: r[2] > 0 ? Math.min(r[4], 99) : r[4], shop: doc.shops[r[5]], best: r[5], count: r[6],
          img: typeof r[7] === "number" ? steamImg(r[7]) : /^\d+\//.test(r[7]) ? steamAsset(r[7]) : r[7], app: r[12] || (typeof r[7] === "number" ? r[7] : parseInt((/^(\d+)\//.exec(r[7]) || [])[1]) || 0), tr: !!r[8], low: !!r[9], shops: r[10], genres: r[11]};
}

/* ---- e-pin: "en ucuz" kuralı TEK yerde (sunucudaki karşılığı: epin/quality.py > rank_of). Ana sayfa ve e-pin sayfası bunu kullanır. ---- */
const EPIN = {ok: 0, unknown: 1, stale: 2, out: 3};
function epinRank(o, freshHours) {
  if (o.stock === false) return EPIN.out;
  if (!((Date.now() - Date.parse(o.updated || "")) / 36e5 <= freshHours)) return EPIN.stale;
  return o.stock === true ? EPIN.ok : EPIN.unknown;
}
function loadEpin() {
  return getJSON("epin.json").then(doc => {
    for (const p of doc.products || []) {
      for (const d of p.denoms) {
        for (const o of d.offers) o.rank = epinRank(o, doc.fresh_hours || 24);
        d.offers.sort((a, b) => a.rank - b.rank || a.price_try - b.price_try);
        d.best = d.offers[0].rank < EPIN.stale ? d.offers[0] : null;      // tükenmiş ya da bayat fiyat "en ucuz" olamaz
      }
      if (p.denoms.some(d => d.best)) p.denoms = p.denoms.filter(d => d.best);      // şu an hiçbir mağazada alınamayan paket seçenek diye gösterilmez
      p.main = p.denoms.filter(d => d.best).sort((a, b) => b.offers.length - a.offers.length || a.amount - b.amount)[0] || null;   // en çok mağazanın sattığı paket
    }
    return doc;
  });
}

/* ---- takip listesi: {kimlik: eklendiğindeki fiyat} ---- */
const favs = store.get("takip", null) || Object.fromEntries(store.get("favs", []).map(id => [id, null]));
function favButton(g) {
  const b = el("button", "fav"); b.type = "button"; b.dataset.id = g.id; b.innerHTML = icon("kalp");
  const paint = x => {
    const on = g.id in favs;
        x.setAttribute("aria-pressed", on);
    x.setAttribute("aria-label", (on ? "Listemden çıkar: " : "Listeme ekle: ") + g.title);
  };
  paint(b);
  b.onclick = () => {
    if (g.id in favs) delete favs[g.id]; else favs[g.id] = g.price;
    store.set("takip", favs);
    document.querySelectorAll(".fav").forEach(x => { if (x.dataset.id === g.id) paint(x); });
    toast(g.id in favs ? "Listene eklendi" : "Listenden çıkarıldı");
    document.dispatchEvent(new Event("favs"));
  };
  return b;
}
function priceBlock(g) {
  const p = el("div", "pr");
  if (g.cut > 0) p.appendChild(el("span", "was", tl.format(g.regular)));
  p.appendChild(el("span", "price", g.price > 0 ? tl.format(g.price) : "Ücretsiz"));
  return p;
}
function gameCard(g) {
  const c = el("article", "game"), a = el("a"), cv = poster(g.title, g.app, g.img), marks = el("div", "marks");
  a.href = "game.html?id=" + encodeURIComponent(g.id);
  if (g.cut > 0) cv.appendChild(el("span", "cut", "-%" + g.cut));
  const was = favs[g.id];
  if (was > 0 && g.price < was - 0.5) marks.appendChild(el("span", "badge off", tl.format(was - g.price) + " düştü"));
  if (g.low) marks.appendChild(el("span", "badge low", "Rekor düşük"));
  if (g.tr) marks.appendChild(el("span", "badge", "Türkçe"));
  const h = el("h3", null, g.title); h.title = g.title;
  a.append(cv, h, priceBlock(g), el("div", "shop", g.shop + (g.cut > 0 || !(g.price > 0) ? g.count > 1 ? `, ${g.count} mağaza` : "" : ", indirim yok")), marks);
  c.append(a, favButton(g));
  return c;
}
/* Yana kayan raf + (bilgisayarda) ok düğmeleri */
function shelf(items) {
  const box = el("div", "shelf"), arrows = el("div", "arrows"); box.append(...items);
  const btn = (n, label, dir) => { const b = el("button", "iconbtn"); b.type = "button"; b.innerHTML = icon(n); b.setAttribute("aria-label", label); b.onclick = () => box.scrollBy({left: dir * box.clientWidth * .8, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth"}); arrows.appendChild(b); return b; };
  const l = btn("sol", "Geri kaydır", -1), r = btn("sag", "İleri kaydır", 1);
  const paint = () => { l.disabled = box.scrollLeft < 8; r.disabled = box.scrollLeft + box.clientWidth > box.scrollWidth - 8; };
  box.addEventListener("scroll", paint, {passive: true}); new ResizeObserver(paint).observe(box);
  return {box, arrows};
}
/* ---- mağaza parçaları: ana sayfa ve e-pin sayfası kullanır ---- */
function priceTag(g) {                                              // indirim yüzdesi + eski ve yeni fiyat, tek kutu
  const d = el("span", "ptag"); if (g.cut > 0) d.append(el("b", "pct", "-%" + g.cut), el("s", null, tl.format(g.regular)));
  d.appendChild(el("span", "price", g.price > 0 ? tl.format(g.price) : "Ücretsiz")); return d;
}
/* tek tek gezilen büyük kart; `draw(i)` kartı verir. Kendiliğinden dönmez */
function carousel(names, label, draw) {
  const box = el("div", "spot"), slot = el("div", "spot-in"), dots = el("div", "dots"); let at = 0;
  box.setAttribute("role", "group"); box.setAttribute("aria-label", label); slot.setAttribute("aria-live", "polite");
  const go = i => { at = (i + names.length) % names.length; slot.replaceChildren(draw(at)); [...dots.children].forEach((d, k) => d.setAttribute("aria-pressed", k === at)); };
  dots.append(...names.map((n, i) => { const d = el("button"); d.type = "button"; d.setAttribute("aria-label", n); d.onclick = () => go(i); return d; }));
  const arrow = (n, text, dir) => { const b = el("button", "iconbtn " + n); b.type = "button"; b.innerHTML = icon(n); b.setAttribute("aria-label", text); b.onclick = () => go(at + dir); return b; };
  box.append(arrow("sol", "Önceki", -1), slot, arrow("sag", "Sonraki", 1), dots);
  box.onkeydown = e => { if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); go(at + (e.key === "ArrowLeft" ? -1 : 1)); } };
  let x0 = 0, y0 = 0; slot.addEventListener("touchstart", e => { x0 = e.touches[0].clientX; y0 = e.touches[0].clientY; }, {passive: true});
  slot.addEventListener("touchend", e => { const d = e.changedTouches[0].clientX - x0, y = e.changedTouches[0].clientY - y0; if (Math.abs(d) > 50 && Math.abs(d) > Math.abs(y)) go(at + (d < 0 ? 1 : -1)); }, {passive: true});
  go(0); return box;
}
/* solda satırlar, sağda üstüne gelinen satırın büyük kartı (dar ekranda yalnız satırlar). items: {href, art, title, sub, price, view()} */
function previewList(items) {
  const box = el("div", "tablo2"), rows = el("div", "trs"), view = el("aside", "tview"); view.setAttribute("aria-hidden", "true"); let on = null;
  const show = (x, a) => { if (on === a) return; on?.classList.remove("on"); on = a; a.classList.add("on"); view.replaceChildren(...x.view()); };
  rows.append(...items.map(x => {
    const a = el("a", "tr"), t = el("span", "tt"); a.href = x.href; t.append(el("b", null, x.title), el("small", null, x.sub)); a.append(x.art, t, x.price);
    a.onpointerenter = a.onfocus = () => show(x, a); return a;
  }));
  box.append(rows, view); show(items[0], rows.firstChild); return box;
}
function gameRow(g) {
  const a = el("a", "row"); a.href = "game.html?id=" + encodeURIComponent(g.id);
  const mid = el("div"); mid.style.minWidth = 0;
  const sub = el("div", "sub");
  if (g.cut > 0) sub.appendChild(el("span", "badge off", "-%" + g.cut));
  if (g.low) sub.appendChild(el("span", "badge low", "Rekor düşük"));
  sub.appendChild(el("span", null, g.shop + (g.count > 1 ? `, ${g.count} mağaza` : "")));
  mid.append(el("h3", null, g.title), sub);
  a.append(cover(g.title, g.img), mid, priceBlock(g));
  return a;
}
function toast(msg) {
  document.querySelector(".toast")?.remove();
  const t = el("div", "toast", msg); t.setAttribute("role", "status");
  document.body.appendChild(t);
  const end = () => t.matches(":hover,:focus-within") ? setTimeout(end, 1500) : t.remove(); setTimeout(end, 2600);      // içinde düğme odaktayken kapanmaz
}
/* okunamadı: bağlantı mı yok, veri mi? Her iki durumda da ne yapılacağı ve "Yeniden dene" gösterilir */
function failState(title, e) {
  const off = navigator.onLine === false || e instanceof TypeError;       // fetch ağa ulaşamazsa TypeError verir
  const d = state(off ? "Siteye ulaşılamıyor" : title, off ? "İnternet bağlantın kesilmiş ya da sitenin sunucusu kapanmış olabilir." : "Sayfayı yeniden yüklemek çoğu zaman yeter. Ayrıntı: " + e.message);
  const b = el("button", "btn", "Yeniden dene"); b.type = "button"; b.onclick = () => location.reload();
  d.appendChild(b); d.setAttribute("role", "alert");
  return d;
}

/* ---- oyun fiyat alarmı {kimlik: {t: hedef, ad}}: yalnızca bu cihazda durur, site açılınca denetlenir ---- */
const gameAlarms = () => store.get("oyunAlarm", {});
function setAlarm(id, target, title) { const a = gameAlarms(); if (target > 0) a[id] = {t: target, ad: title}; else delete a[id]; store.set("oyunAlarm", a); }
const loadGame = async id => (await getJSON(`games/${shardOf(id)}.json`))[id];
async function alarmNews(host) {
  for (const [id, a] of Object.entries(gameAlarms()).slice(0, 40)) {
    let g; try { g = await loadGame(id); } catch (e) { continue; }
    if (!g || g.offers[0].price_try > a.t) continue;
    const row = el("div", "news"), link = el("a", null, `${g.title} hedefine indi: ${tl.format(g.offers[0].price_try)}`), x = el("button", "link", "Alarmı kapat");
    link.href = "game.html?id=" + encodeURIComponent(id); x.type = "button"; x.onclick = () => { setAlarm(id, 0); row.remove(); };
    row.append(link, x); host.appendChild(row);
  }
}
function state(title, text) { const d = el("div", "state"); d.append(el("b", null, title), el("span", null, text)); return d; }
function ageNote(iso) {
  const h = (Date.now() - Date.parse(iso || "")) / 36e5;
  if (!(h >= 6)) return null;
  return el("div", "banner", "Fiyatlar " + (h >= 48 ? Math.round(h / 24) + " gündür" : Math.round(h) + " saattir") + " güncellenmedi; satın almadan önce mağazada doğrula.");
}

/* ---- arama ---- */
let indexPromise = null;
function loadIndex() {
  /* İlk parça (en popüler oyunlar) hemen kullanılır; doc.rest kalan parçalar inip listeye eklenince çözülür. */
  return indexPromise ||= getJSON("arama.json").then(doc => {
    const open = rows => rows.map(r => { const g = unpack(doc, r); g.n = " " + norm(g.title); g.z = g.n.replace(/ /g, ""); return g; });
    doc.list = open(doc.games); doc.games = null;
    doc.full = !doc.parts;
    doc.rest = Promise.all(Array.from({length: doc.parts || 0}, (_, i) => getJSON(`arama_${i + 1}.json`)))
      .then(parts => { for (const p of parts) for (const g of open(p.games)) doc.list.push(g); doc.full = true; });
    doc.rest.catch(() => { indexPromise = null; });
    return doc;
  }).catch(e => { indexPromise = null; throw e; });
}
/* Sürümler ayrı karttır ("d-mafia-definitive"). Eski ortak kimlik ("d-mafia") kalktıysa o oyunun sürümünü bulur. */
const EDITION = /-(goty|deluxe|premium|directors-cut|ultimate|gold|complete|definitive|special|enhanced|anniversary|legendary|collector-s|extended)(?=-|$)/g;
const baseId = id => id.replace(EDITION, "");
const newId = (list, id) => list.some(g => g.id === id) ? id : (list.filter(g => baseId(g.id) === id || g.id === "d-the-" + id.slice(2)).sort((a, b) => b.count - a.count)[0] || {}).id;
async function moveFavs() {                      // takip listesi yeni kimliklere taşınır
  const doc = await loadIndex(); await doc.rest;
  let n = 0;
  for (const id of Object.keys(favs)) { const to = newId(doc.list, id); if (to && to !== id) { favs[to] ??= favs[id]; delete favs[id]; n++; } }
  if (n) { store.set("takip", favs); document.dispatchEvent(new Event("favs")); }
}
const ALIASES = {gta: "grand theft auto", rdr: "red dead redemption", cs: "counter strike", nfs: "need for speed", ac: "assassins creed",
                 cod: "call of duty", tlou: "the last of us", gow: "god of war", bg: "baldurs gate", tw: "total war"};
const ROMAN = ["", "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"];
function variants(q) {
  const base = norm(q).replace(/([a-z])(\d)/g, "$1 $2").split(" ").filter(Boolean);
  if (!base.length) return [];
  const alias = base.map(t => ALIASES[t] || t).join(" ").split(" ");
  const all = [base, alias, alias.map(t => ROMAN[+t] || t)];
  return [...new Map(all.map(v => [v.join(" "), v])).values()];
}
function oneEdit(a, b) {                       // en çok bir harf hatası (ekleme, silme, değişme, yer değiştirme)
  if (Math.abs(a.length - b.length) > 1) return false;
  let i = 0; while (i < a.length && a[i] === b[i]) i++;
  if (a.length === b.length) return a.slice(i + 1) === b.slice(i + 1) || (a[i] === b[i + 1] && a[i + 1] === b[i] && a.slice(i + 2) === b.slice(i + 2));
  return a.length > b.length ? a.slice(i + 1) === b.slice(i) : a.slice(i) === b.slice(i + 1);
}
function search(list, q) {
  const vs = variants(q);
  if (!vs.length) return [];
  const found = [];
  for (const g of list) {
    let score = 0;
    const padded = g.n + " ";                      // kısa sayı/roma rakamı tam kelime olmalı: "v", "vice" sayılmaz
    for (const v of vs) {
      const last = v[v.length - 1], whole = ROMAN.includes(last) || /^\d$/.test(last);
      const phrase = " " + v.join(" ") + (whole ? " " : "");
      const has = t => padded.includes(" " + t + (ROMAN.includes(t) || /^\d$/.test(t) ? " " : ""));
      let s = 0;
      if (g.n === phrase.trimEnd()) s = 100;
      else if (padded.startsWith(phrase)) s = 80;
      else if (v.every(has)) s = 60;
      else if ((!whole && g.z.includes(v.join(""))) || v.every(t => t.length > 2 && g.n.includes(t))) s = 40;
      if (s > score) score = s;
    }
    if (score) found.push([score + Math.min(g.count, 9) * 4 - g.n.length / 100, g]);
  }
  if (!found.length) {
    const words = norm(q).split(" ").filter(Boolean);
    for (const g of list) {
      const have = g.n.split(" ");
      if (words.every(t => t.length < 4 ? g.n.includes(t) : have.some(w => w[0] === t[0] && (oneEdit(t, w) || oneEdit(t, w.slice(0, t.length))))))
        found.push([g.count, g]);
    }
  }
  return found.sort((a, b) => b[0] - a[0]).map(x => x[1]);
}

/* Yazarken sonuç: üst menüdeki arama kutusu kullanır */
let searchNo = 0, pinNames = null;
/* e-pin ürünleri de aramada çıksın; okunamazsa oyun araması yine çalışır. Gösterilen fiyat, ürünün en ucuz güncel paketinindir */
const epinNames = () => pinNames ||= loadEpin().then(doc => doc.products.map(p => {                                       // güncel fiyatı yoksa son bilinen fiyat, "eski fiyat" notuyla
  const all = p.denoms.map(x => ({a: x.amount, o: x.best || x.offers.find(o => o.rank === EPIN.stale), old: !x.best})).filter(x => x.o).sort((a, b) => a.o.price_try - b.o.price_try);
  return all.length && {slug: p.slug, name: p.name, unit: p.short, all, key: " " + (p.name + " " + p.short + " " + p.slug.replace(/_/g, " ")).toLocaleLowerCase("tr"), img: p.img};
}).filter(Boolean)).catch(() => { pinNames = null; return []; });
function wireSearch(input, ul, {max = 12, idle = true} = {}) {
  const uid = "ar" + (++searchNo); ul.id ||= uid;
  for (const [k, v] of [["role", "combobox"], ["aria-controls", ul.id], ["aria-expanded", "false"], ["aria-autocomplete", "list"]]) input.setAttribute(k, v);
  ul.setAttribute("role", "listbox"); ul.setAttribute("aria-label", "Arama sonuçları");
  let sel = 0, seq = 0;
  const items = () => ul.querySelectorAll("a,button");
  const mark = () => {
    const all = items(); input.setAttribute("aria-expanded", all.length > 0); input.removeAttribute("aria-activedescendant");
    all.forEach((x, i) => { x.id = `${uid}-${i}`; x.setAttribute("role", "option"); x.parentNode.setAttribute("role", "presentation"); x.tabIndex = -1; x.setAttribute("aria-selected", i === sel); if (i === sel) { input.setAttribute("aria-activedescendant", x.id); if (sel) x.scrollIntoView({block: "nearest"}); } });
  };
  const note = t => ul.replaceChildren(el("li", "hint", t));
  async function render() {
    const q = input.value, my = ++seq; sel = 0;
    if (!q.trim()) {
      const recent = idle ? store.get("aramalar", []) : [];
      ul.replaceChildren(...recent.map(r => {
        const li = el("li"), b = el("button"); b.type = "button"; b.innerHTML = icon("saat"); b.append(r);
        b.onclick = () => { input.value = r; render(); input.focus(); };
        li.appendChild(b); return li;
      }));
      mark(); return;
    }
    let doc, pins;
    try { if (!ul.querySelector("a")) note("Aranıyor…"); [doc, pins] = await Promise.all([loadIndex(), epinNames()]); }
    catch (e) { if (my === seq) { note("Arama listesi yüklenemedi. Bağlantını denetleyip yeniden yaz."); mark(); } return; }
    if (my !== seq) return;
    const t0 = performance.now(), hits = search(doc.list, q);
    ul.dataset.ms = (performance.now() - t0).toFixed(1);
    const words = q.toLocaleLowerCase("tr").split(/\s+/).filter(w => w && !/^[\d.]+$/.test(w));
    const num = (q.match(/\d[\d.]*/) || [""])[0].replace(/\./g, "");          // "valorant 825": paketin kendisi açılır
    const pin = words.length ? pins.filter(p => words.every(w => p.key.includes(" " + w))).slice(0, 3) : [];
    ul.replaceChildren(...pin.map(p => {
      const li = el("li"), a = el("a"), hit = num && (p.all.find(x => String(x.a) === num) || p.all.find(x => String(x.a).startsWith(num))), x = hit || p.all[0], t = el("span", "t", p.name + (hit ? `, ${nf.format(x.a)} ${p.unit}` : "")); a.href = "epin.html#" + p.slug + (hit ? "?m=" + x.a : "");
      t.appendChild(el("small", null, "E-pin, " + (x.old ? "eski fiyat: " : "en ucuz: ") + x.o.shop)); a.append(cover(p.name, p.img), t, el("span", "price", tl.format(x.o.price_try))); li.appendChild(a); return li;
    }), ...hits.slice(0, max).map(g => {
      const li = el("li"), a = el("a"), t = el("span", "t", g.title); a.href = "game.html?id=" + encodeURIComponent(g.id);
      t.appendChild(el("small", null, g.shop + (g.count > 1 ? `, ${g.count} mağaza` : "") + (g.cut > 0 ? `, %${g.cut} indirim` : g.price > 0 ? ", indirim yok" : "")));
      a.append(cover(g.title, g.img), t, el("span", "price", g.price > 0 ? tl.format(g.price) : "Ücretsiz"));
      a.onclick = () => { if (prefs.gecmis) store.set("aramalar", [q.trim(), ...store.get("aramalar", []).filter(x => x !== q.trim())].slice(0, 5)); };     // değer dönmemeli: false dönerse bağlantı açılmaz
      li.appendChild(a); return li;
    }));
    if (hits.length > max) {
      const li = el("li"), a = el("a", "all", "Tüm " + nf.format(hits.length) + " sonucu gör"); a.href = "liste.html?q=" + encodeURIComponent(q);
      li.appendChild(a); ul.appendChild(li);
    }
    if (!hits.length && !pin.length) note(doc.full ? `"${q.trim()}" için oyun bulunamadı. Adın bir kısmını yazmayı dene.` : "Tüm oyunlarda aranıyor…");
    mark();
    if (!doc.full) doc.rest.then(() => { if (my === seq) render(); }).catch(() => { if (my === seq && !hits.length && !pin.length) note("Listenin kalanı indirilemedi. Sayfayı yenile."); });
  }
  input.addEventListener("input", render);
  input.addEventListener("keydown", e => {
    const all = items();
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (all.length) sel = (sel + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length;
      mark();
    } else if (e.key === "Enter" && all[sel]) { e.preventDefault(); all[sel].click(); }
  });
  return {render, clear() { seq++; ul.replaceChildren(); input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); }};
}

/* Üst menüdeki arama: ayrı pencere açmaz, sonuçlar yazdıkça kutunun altında sıralanır */
function headerSearch(form) {
  const input = form.querySelector("input"), pop = form.querySelector(".hs-pop"), box = wireSearch(input, pop.querySelector("ul"));
  const show = on => { pop.hidden = !on; if (!on) input.setAttribute("aria-expanded", "false"); };
  const open = () => { if (input.value.trim() || store.get("aramalar", []).length) { show(true); box.render(); } };
  input.addEventListener("focus", () => { loadIndex().catch(() => {}); open(); });
  input.addEventListener("input", () => show(!!input.value.trim() || store.get("aramalar", []).length > 0));
  input.addEventListener("keydown", e => { if (e.key === "Escape" && !pop.hidden) { e.preventDefault(); show(false); } else if (e.key === "ArrowDown" && pop.hidden) open(); });
  document.addEventListener("pointerdown", e => { if (!form.contains(e.target)) show(false); });
  form.addEventListener("focusout", e => { if (e.relatedTarget && !form.contains(e.relatedTarget)) show(false); });
  form.addEventListener("submit", e => e.preventDefault());
  return () => { input.focus(); input.select(); };
}

/* ---- çerez/depolama tercihleri penceresi: footer'dan ya da ilk girişteki sorudan (askConsent) açılır ---- */
function openPrefs(detail) {
  document.querySelector(".prefs")?.remove();
  const d = el("dialog", "prefs"); d.setAttribute("aria-labelledby", "prefs-h");
  d.innerHTML = '<h2 id="prefs-h">Çerez ve kayıt tercihleri</h2>'
    + '<p>Reklam ya da izleme çerezi kullanmıyoruz. "Kabul Et" dersen oyun kapakları yüklenir ve son 5 araman bu cihazda hatırlanır. "Reddet" dersen ikisi de kapanır, site yine çalışır. <a href="cerez.html">Çerez politikası</a>, <a href="gizlilik.html">Aydınlatma metni</a></p>'
    + '<div class="choice"><button type="button" class="btn" data-a="ok">Kabul Et</button><button type="button" class="btn" data-a="no">Reddet</button><button type="button" class="btn" data-a="more" aria-expanded="false">Tercihler</button></div>'
    + '<form hidden><label><input type="checkbox" checked disabled><span><b>Zorunlu kayıtlar</b>Takip listen, fiyat alarmların, tema ve bu tercih. Sen kullanınca oluşur, cihazından çıkmaz.</span></label>'
    + '<label><input type="checkbox" name="gecmis"><span><b>Son aramalarım</b>Arama kutusunda son 5 aramanı gösterir.</span></label>'
    + '<label><input type="checkbox" name="gorsel"><span><b>Oyun görselleri</b>Kapaklar mağazaların kendi sunucularından yüklenir; bu sunucular IP adresini görür. İzin vermezsen renkli kapak gösterilir.</span></label>'
    + '<button class="btn">Seçimi kaydet</button></form><button type="button" class="x" aria-label="Kapat">✕</button>';
  document.body.appendChild(d);
  const f = d.querySelector("form"), done = change => { const redraw = "gorsel" in change && change.gorsel !== prefs.gorsel; savePrefs(change); d.close(); document.querySelector(".consent")?.remove(); toast("Tercihin kaydedildi"); if (redraw) setTimeout(() => location.reload(), 600); };
  f.gecmis.checked = prefs.gecmis; f.gorsel.checked = prefs.gorsel;
  d.querySelector('[data-a="ok"]').onclick = () => done({gecmis: true, gorsel: true});
  d.querySelector('[data-a="no"]').onclick = () => done({gecmis: false, gorsel: false});
  d.querySelector('[data-a="more"]').onclick = e => { f.hidden = !f.hidden; e.target.setAttribute("aria-expanded", !f.hidden); };
  f.onsubmit = e => { e.preventDefault(); done({gecmis: f.gecmis.checked, gorsel: f.gorsel.checked}); };
  d.querySelector(".x").onclick = () => d.close();
  d.addEventListener("click", e => { if (e.target === d) d.close(); });
  if (detail) d.querySelector('[data-a="more"]').click();
  d.showModal();
}
/* İlk girişte bir kez sorulur; seçim yapılana kadar görsel yüklenmez, son arama tutulmaz. Sayfayı kilitlemez */
function askConsent(after) {
  const b = el("section", "consent"); b.setAttribute("aria-label", "Çerez ve görsel izni");
  b.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="8.5" cy="9.5" r="1.6"/><path d="m4 18 5.5-5.5 3.5 3.5 3-3 4.500 4.500"/></svg><p><b>Oyun kapakları görünsün mü?</b><span>Şu an kapaklar kapalı. Görseller Steam ve Epic gibi mağazaların, bir bölümü yurt dışındaki sunucularından gelir; bu sunucular IP adresini görür. Kabul edersen son 5 aramanı da bu cihazda hatırlarız. <a href="cerez.html">Çerez politikası</a>, <a href="gizlilik.html">Aydınlatma metni</a></span></p>'
    + '<div><button type="button" class="btn" data-a="ok">Kabul Et</button><button type="button" class="btn" data-a="no">Reddet</button><button type="button" class="btn" data-a="more">Tercihler</button></div>';
  const pick = on => { savePrefs({gecmis: on, gorsel: on}); b.remove(); if (on) location.reload(); else toast("Tercihin kaydedildi"); };
  b.querySelector('[data-a="ok"]').onclick = () => pick(true);
  b.querySelector('[data-a="no"]').onclick = () => pick(false);
  b.querySelector('[data-a="more"]').onclick = () => openPrefs(true);
  after.after(b);
}

function buildShell() {
  const page = document.body.dataset.page || "";
  const skip = el("a", "skip", "İçeriğe geç"); skip.href = "#main";
  const brand = '<a class="brand" href="index.html"><img src="logo.webp" alt="" width="42" height="42"><span>Kuruş Oyun</span></a>';
  const hdr = el("header", "hdr");
  hdr.innerHTML = '<div class="wrap">' + brand
    + '<nav aria-label="Ana menü"><a href="liste.html" data-p="liste">Keşfet</a><a href="epin.html" data-p="epin">E-pin</a><a href="liste.html?liste=1" data-p="listem">Listem</a><a href="hakkinda.html" data-p="hakkinda">Hakkında</a></nav>'
    + `<form class="hsearch" role="search">${icon("ara")}<input type="search" placeholder="Oyun ya da e-pin ara" autocomplete="off" spellcheck="false" aria-label="Oyun ya da e-pin ara"><div class="hs-pop" hidden><ul id="pl"></ul></div></form>`
    + '<button type="button" class="iconbtn" id="theme"></button></div>';
  const tabs = el("nav", "tabbar"); tabs.setAttribute("aria-label", "Alt menü");
  tabs.innerHTML = `<a href="index.html" data-p="ana">${icon("ev")}Ana sayfa</a><a href="liste.html" data-p="liste">${icon("kesfet")}Keşfet</a><button type="button" class="mid" data-search>${icon("ara")}Ara</button>`
    + `<a href="epin.html" data-p="epin">${icon("pin")}E-pin</a><a href="liste.html?liste=1" data-p="listem">${icon("kalp")}Listem</a>`;
  document.body.prepend(skip, hdr);
  const ftr = el("footer", "ftr");
  ftr.innerHTML = '<div class="wrap"><div>' + brand + '<p>Biz satıcı değiliz, sadece fiyat karşılaştırıyoruz. Fiyatlar bilgilendirme amaçlıdır; satın almadan önce mağazada doğrula.</p></div><nav aria-label="Site bilgileri"><a href="hakkinda.html">Hakkında</a><a href="gizlilik.html">Aydınlatma metni</a><a href="cerez.html">Çerez politikası</a><button type="button" data-prefs>Çerez tercihleri</button></nav></div>';
  document.body.append(ftr, tabs);
  if (!asked && !document.querySelector(".go")) askConsent(hdr);
  document.querySelectorAll(`[data-p="${page}"]`).forEach(x => x.setAttribute("aria-current", "page"));
  document.addEventListener("click", e => { if (e.target.closest?.("[data-prefs]")) openPrefs(); });
  const tb = hdr.querySelector("#theme");
  const paint = () => {
    const light = document.documentElement.dataset.theme === "light";
    tb.innerHTML = icon(light ? "gunes" : "ay");
    tb.setAttribute("aria-label", light ? "Koyu temaya geç" : "Açık temaya geç");
  };
  tb.onclick = () => {
    const t = document.documentElement.dataset.theme === "light" ? "dark" : "light";
    document.documentElement.dataset.theme = t;
    try { localStorage.setItem("theme", t); } catch (e) {}
    paint();
  };
  paint();
  const open = headerSearch(hdr.querySelector(".hsearch"));
  window.openSearch = open;
  document.querySelectorAll("[data-search]").forEach(b => { b.onclick = open; });
  document.addEventListener("keydown", e => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName);
    if ((e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey)) || (e.key === "/" && !typing)) { e.preventDefault(); open(); }
  });
  if ("serviceWorker" in navigator && /^https?:$/.test(location.protocol)) {
    if (navigator.serviceWorker.controller) navigator.serviceWorker.addEventListener("controllerchange", () => location.reload(), {once: true});   // yeni sürüm gelince açık sayfa eski fiyatla kalmasın
    navigator.serviceWorker.register("sw.js").catch(() => {});
  }
}
/* ---- kaydırdıkça gelen öğeler: ekranın altında hafif sönük ve aşağıda bekler (.rv), biraz yukarı gelince yerine yükselir.
   Tamamen gizlenmez: boş yer "yükleniyor" gibi hissettiriyordu. Hareketi azaltma ayarında bu kod çalışmaz ---- */
function reveal() {
  const main = document.querySelector("main");
  if (!main || !("IntersectionObserver" in window) || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const WHAT = "h2,.lead,.spot,.cat,.tr,.wide,.game,.lines li,.pk,.packs li,.track li,.offer,.row,.prow,.thumbs button,.ruler,.facts,.chart svg,.info dl", SKIP = ".show *,.verdict *,.state *,dialog *";
  const CARD = ".lead,.game,.thumbs button", ease = "cubic-bezier(.22,1,.36,1)", seen = new WeakSet();
  const go = (n, from, duration, delay = 0) => n.animate([from, {}], {duration, delay, easing: ease, fill: "backwards"});
  const draw = (p, duration) => {                                    // çizgi kalemle çizilir gibi gelir
    if (p.hasAttribute("stroke-dasharray")) return;
    p.setAttribute("pathLength", 1);
    p.animate([{strokeDasharray: "1 1", strokeDashoffset: 1}, {strokeDasharray: "1 1", strokeDashoffset: 0}], {duration, easing: "ease-out"});
  };
  const play = (e, i) => {
    const s = getComputedStyle(e), from = {transform: s.transform, opacity: s.opacity}; e.classList.remove("rv");
    if (e.matches(".chart svg")) { const ln = e.querySelector(".ln"); if (ln) draw(ln, 1000); return; }
    if (e.matches(".ruler")) { e.querySelectorAll("i").forEach(n => go(n, {left: 0}, 850)); return; }
    go(e, from, e.matches(CARD) ? 750 : 600, Math.min(i, 5) * 70);
    if (e.matches("h2")) e.querySelectorAll("svg.ic :is(path,circle,rect)").forEach(p => draw(p, 900));
  };
  const io = new IntersectionObserver(list => {
    let i = 0;
    for (const {target: e, isIntersecting: on, boundingClientRect: r} of list) {
      if (on) { io.unobserve(e); if (e.classList.contains("rv")) play(e, i++); }
      else if (r.width && r.top >= innerHeight) e.classList.add("rv");
    }
  }, {rootMargin: "0px 0px -10% 0px"});
  const add = n => { if (!seen.has(n) && !n.matches(SKIP)) { seen.add(n); io.observe(n); } };
  const scan = n => { if (n.matches(WHAT)) add(n); n.querySelectorAll(WHAT).forEach(add); };
  scan(main);
  new MutationObserver(ms => { for (const m of ms) for (const n of m.addedNodes) if (n.nodeType === 1) scan(n); }).observe(main, {childList: true, subtree: true});
  main.addEventListener("focusin", e => { for (let n = e.target; n && n !== main; n = n.parentElement) n.classList.remove("rv"); });   // klavyeyle gelinen öğe sönük kalmaz
}
buildShell();
reveal();
