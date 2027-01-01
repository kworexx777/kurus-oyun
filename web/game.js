"use strict";
const id = new URLSearchParams(location.search).get("id") || "";
let shots = [], si = 0;

async function load() {
  if (!id) throw new Error("oyun belirtilmedi");
  const g = (await getJSON(`games/${shardOf(id)}.json`))[id];
  if (!g) {
    const doc = await loadIndex(); await doc.rest;
    const to = newId(doc.list, id);
    if (to && to !== id) { location.replace("game.html?id=" + encodeURIComponent(to)); return new Promise(() => {}); }
    throw new Error("bu kimlikte oyun yok");
  }
  return g;
}

/* ---- fiyat geçmişi (saf SVG) ---- */
const day = s => Date.parse(s + "T00:00:00Z");
const fmtDay = s => new Date(day(s)).toLocaleDateString("tr-TR", {day: "numeric", month: "long", timeZone: "UTC"});
function chart(box, history, days) {
  const from = new Date(day(history[history.length - 1][0]) - days * 864e5).toISOString().slice(0, 10);
  let pts = history.filter(p => p[0] >= from);
  const before = history.filter(p => p[0] < from).pop();
  if (before) pts = [[from, before[1], before[2]], ...pts];
  const W = Math.max(280, box.clientWidth - 32), H = 220, L = 82, R = 12, T = 12, B = 26;
  const lo = Math.min(...pts.map(p => p[1])), hi = Math.max(...pts.map(p => p[1])), pad = (hi - lo) * 0.15 || hi * 0.1 || 1;
  const y0 = Math.max(0, lo - pad), y1 = hi + pad, t0 = day(pts[0][0]), span = day(pts[pts.length - 1][0]) - t0 || 1;
  const x = s => L + (day(s) - t0) / span * (W - L - R), y = v => T + (y1 - v) / (y1 - y0) * (H - T - B);
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
  const node = (tag, attrs, text) => { const n = document.createElementNS(NS, tag); for (const k in attrs) n.setAttribute(k, attrs[k]); if (text) n.textContent = text; svg.appendChild(n); return n; };
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `Son ${days} günde en düşük ${tl.format(lo)}, en yüksek ${tl.format(hi)}`);
  for (const v of [y0, (y0 + y1) / 2, y1]) { node("line", {x1: L, x2: W - R, y1: y(v), y2: y(v), class: "gl"}); node("text", {x: L - 8, y: y(v) + 4, "text-anchor": "end"}, tl.format(v)); }
  node("text", {x: L, y: H - 6}, fmtDay(pts[0][0])); node("text", {x: W - R, y: H - 6, "text-anchor": "end"}, fmtDay(pts[pts.length - 1][0]));
  let path = `M${x(pts[0][0])} ${y(pts[0][1])}`;
  for (let i = 1; i < pts.length; i++) path += `H${x(pts[i][0])}V${y(pts[i][1])}`;
  node("path", {d: `${path}V${H - B}H${x(pts[0][0])}Z`, class: "ar"});
  node("path", {d: path, class: "ln"});
  const low = pts.reduce((m, p) => p[1] <= m[1] ? p : m, pts[0]);
  node("circle", {cx: x(low[0]), cy: y(low[1]), r: 5, class: "dot"});
  const tip = el("p", "mute", `En düşük: ${tl.format(low[1])}, ${fmtDay(low[0])}${low[2] ? ", " + low[2] : ""}`);
  svg.onpointermove = svg.onpointerdown = ev => {
    const r = svg.getBoundingClientRect(), px = (ev.clientX - r.left) / r.width * W;
    const p = pts.filter(q => x(q[0]) <= px).pop() || pts[0];
    tip.textContent = `${fmtDay(p[0])}: ${tl.format(p[1])}${p[2] ? ", " + p[2] : ""}`;
  };
  box.replaceChildren(svg, tip);
}

function historyBlock(g) {
  if (!g.history || g.history.length < 2) return null;             // kayıt yoksa bölüm hiç görünmez
  const s = el("section"), head = el("div", "sec"), box = el("div", "chart"); head.appendChild(el("h2", null, "Fiyat geçmişi")); 
  const h = g.history, low = h.reduce((m, p) => p[1] <= m[1] ? p : m), high = h.reduce((m, p) => p[1] > m[1] ? p : m), facts = el("dl", "facts");
  for (const [k, v, note, cls] of [["Şimdi", g.offers[0].price_try, g.offers[0].shop, ""], ["Kaydımızda en düşük", low[1], fmtDay(low[0]), "lo"], ["Kaydımızda en yüksek", high[1], fmtDay(high[0]), ""]]) {
    const d = el("div", cls), dd = el("dd"); dd.append(el("b", "price", v > 0 ? tl.format(v) : "Ücretsiz"), el("small", null, note)); d.append(el("dt", null, k), dd); facts.appendChild(d);
  }
  s.append(head, facts, box);
  const span = historyDays(g), draw = n => chart(box, g.history, n); let last = Math.max(span, 1);
  if (span > 30) {                                                  // kayıt bir aydan kısaysa dönem düğmeleri aynı çizgiyi gösterirdi
    const tabs = el("div", "tabs"), btns = [30, 90, 120].filter(n => n < span + 30).map(n => { const b = el("button", "chip", n + " gün"); b.type = "button"; b.onclick = () => pick(n); tabs.appendChild(b); b.n = n; return b; });
    const pick = n => { last = n; btns.forEach(b => b.setAttribute("aria-pressed", b.n === n)); draw(n); };
    head.appendChild(tabs); requestAnimationFrame(() => pick(btns[btns.length - 1].n));
  } else requestAnimationFrame(() => draw(last));
  let w = 0; new ResizeObserver(([e]) => { if (w && Math.abs(e.contentRect.width - w) > 8) draw(last); w = e.contentRect.width; }).observe(box);
  return s;
}
const historyDays = g => g.history?.length ? Math.round((day(g.history[g.history.length - 1][0]) - day(g.history[0][0])) / 864e5) : 0;

/* "Şimdi alınır mı?": yalnızca kayıtlı fiyat ve mağazanın gösterdiği indirim. Tahmin yapılmaz, dayanağı altında yazar. */
function verdict(g) {
  const o = g.offers[0], p = o.price_try, h = g.history || [], span = historyDays(g);
  const low = h.reduce((m, x) => !m || x[1] < m[1] ? x : m, null), high = h.reduce((m, x) => !m || x[1] > m[1] ? x : m, null);
  const basis = span >= 1 ? `${fmtDay(h[0][0])} gününden beri tuttuğumuz ${span} günlük kayda göre. İleride ne olacağını bilemeyiz.` : "Bu oyunun fiyat geçmişi henüz yok, yalnızca bugünkü indirime baktık.";
  let r;
  if (!(p > 0)) return {cls: "yes", head: "Ücretsiz", text: "Beklemene gerek yok, şu an 0 TL.", basis: ""};
  if (span >= 1 && p > low[1] * 1.03) r = ["", "Acelen yoksa bekle", `${fmtDay(low[0])} günü ${tl.format(low[1])} idi. Şimdi ${tl.format(p - low[1])} daha pahalı.`];
  else if (span >= 1 && high[1] > p * 1.03) r = ["yes", "Alınabilir", `Kaydımızdaki en düşük fiyat bu. ${fmtDay(high[0])} günü ${tl.format(high[1])} idi.`];
  else if (o.cut >= 50) r = ["yes", "Alınabilir", `${o.shop} %${Math.min(o.cut, 99)} indirim gösteriyor.` + (span >= 1 ? ` Fiyat ${span} gündür aynı.` : "")];
  else if (o.cut >= 20) r = ["", "Fena değil", `${o.shop} %${o.cut} indirim gösteriyor. Daha düşüğünü istiyorsan alarm kur.`];
  else r = ["", "Acelen yoksa bekle", "Şu an kayda değer bir indirim yok. Alarm kurup düşmesini bekleyebilirsin."];
  return {cls: r[0], head: r[1], text: r[2], basis};
}
function verdictBlock(g) {
  const v = verdict(g), d = el("section", "verdict " + v.cls);
  d.append(el("h2", null, "Şimdi alınır mı?"), el("b", null, v.head), el("p", null, v.text)); if (v.basis) d.appendChild(el("small", null, v.basis));
  return d;
}

function alarmBlock(g) {
  const p = g.offers[0].price_try, link = el("button", "link"), box = el("form", "alarm"); link.type = "button"; box.hidden = true; box.noValidate = true;
  const paint = () => { const a = gameAlarms()[g.id]; link.textContent = a ? `Alarm: ${tl.format(a.t)}` : "Fiyat alarmı kur"; link.setAttribute("aria-expanded", !box.hidden); };
  link.onclick = () => {
    box.hidden = !box.hidden; paint(); if (box.hidden) return;
    const a = gameAlarms()[g.id], label = el("label", null, "Kaç TL'ye düşünce haber verelim?"), row = el("div", "in"), input = el("input", "field"), ok = el("button", "btn", "Kaydet"), err = el("p", "err"); label.htmlFor = input.id = "hedef";
    input.type = "text"; input.inputMode = "decimal"; input.value = (a ? a.t : Math.max(1, Math.floor(p * .9))).toFixed(a ? 2 : 0).replace(".", ","); err.setAttribute("role", "alert");
    row.append(input, ok); box.replaceChildren(label, row, err, el("p", null, "Alarm bu tarayıcıda durur. Fiyat hedefine inerse ana sayfayı açtığında en üstte görürsün; site kapalıyken bildirim gelmez."));
    if (a) { const off = el("button", "link", "Alarmı kaldır"); off.type = "button"; off.onclick = () => { setAlarm(g.id, 0); box.hidden = true; paint(); link.focus(); toast("Alarm kaldırıldı"); }; box.appendChild(off); }
    box.onsubmit = e => {
      e.preventDefault(); const raw = input.value.trim(), t = +(raw.includes(",") ? raw.replace(/\./g, "").replace(",", ".") : raw);
      if (!(t > 0)) { err.textContent = "Sıfırdan büyük bir tutar yaz."; input.setAttribute("aria-invalid", "true"); input.focus(); return; }
      if (t >= p) { err.textContent = `Fiyat zaten ${tl.format(p)}. Daha düşük bir tutar yaz.`; input.setAttribute("aria-invalid", "true"); input.focus(); return; }
      setAlarm(g.id, Math.round(t * 100) / 100, g.title); box.hidden = true; paint(); link.focus(); toast("Alarm kuruldu");
    };
    input.select();
  };
  paint(); return {link, box};
}

const OFFICIAL = new Set(["Steam", "Epic Game Store", "GOG", "Microsoft Store", "Ubisoft Store", "Humble Store"]);
const KEY_MARKETS = new Set(["Eneba", "Kinguin", "Gamivo"]);
const shopKind = s => OFFICIAL.has(s) ? "Resmi mağaza" : KEY_MARKETS.has(s) ? "Key pazaryeri" : "Key satıcısı";

function offerRow(o, best, many) {
  const isBest = o === best, r = el("div", "offer" + (isBest && many ? " best" : "")), l = el("div"), p = el("div", "pr");
  l.append(el("b", null, o.shop), el("small", null, shopKind(o.shop) + (o.drm?.length ? ", " + o.drm.join(", ") : "") + (many && o.cut > 0 ? `, %${Math.min(o.cut, 99)} indirim` : "")));
  if (o.label && norm(o.label) !== norm(o.shop)) l.appendChild(el("small", null, o.label));
  p.append(el("span", "price", o.price_try > 0 ? tl.format(o.price_try) : "Ücretsiz"), isBest && many ? el("small", "cheap", "En ucuz") : many && o.price_try > best.price_try ? el("small", null, `${tl.format(o.price_try - best.price_try)} daha pahalı`) : many ? el("small", null, "Aynı fiyat") : el("small", null, o.cut > 0 ? `%${Math.min(o.cut, 99)} indirim` : "İndirimsiz"));
  const a = el("a", "btn sm" + (isBest ? "" : " ghost"), "Mağazaya git"); a.innerHTML += icon("sag"); a.setAttribute("aria-label", `Mağazaya git: ${o.shop}, ${tl.format(o.price_try)}`);
  a.href = goLink(o); a.target = "_blank"; a.rel = "noopener noreferrer sponsored";
  r.append(l, p, a);
  return r;
}

/* fiyat cetveli: her çizgi bir mağaza, soldan sağa ucuzdan pahalıya; aralıklar gerçek TL farkıyla orantılı */
function ruler(offers) {
  const ps = offers.map(o => o.price_try), lo = Math.min(...ps), hi = Math.max(...ps);
  if (!(lo > 0) || hi - lo < 1) return null;
  const at = o => (o.price_try - lo) / (hi - lo) * 100, top = offers.find(o => o.price_try === hi), box = el("div", "ruler"), bar = el("div", "bar"), ends = el("div", "ends");
  bar.setAttribute("aria-hidden", "true");
  for (const o of offers) { const i = el("i", o.price_try === lo ? "lo" : ""); i.style.left = at(o) + "%"; i.title = `${o.shop}: ${tl.format(o.price_try)}`; bar.appendChild(i); }
  const end = (o, cls) => { const d = el("div", cls); d.append(el("b", "price", tl.format(o.price_try)), el("small", null, o.shop)); return d; };
  ends.append(end(offers.find(o => o.price_try === lo), "lo"), el("p", null, `En ucuz ile en pahalı mağaza arasında ${tl.format(hi - lo)} fark var.`), end(top, "hi"));
  box.append(bar, ends); return box;
}

function offersBlock(g) {
  const s = el("section", "shops"), head = el("div", "sec"), sort = el("select", "field"), list = el("div", "offers"), best = g.offers[0], many = g.offers.length > 1;
  sort.setAttribute("aria-label", "Mağazaları sırala");
  for (const [v, t] of [["price", "Fiyata göre"], ["cut", "İndirime göre"], ["shop", "Mağaza adına göre"]]) sort.appendChild(new Option(t, v));
  const draw = () => {
    const rows = [...g.offers];
    if (sort.value === "cut") rows.sort((a, b) => b.cut - a.cut); else if (sort.value === "shop") rows.sort((a, b) => a.shop.localeCompare(b.shop, "tr"));
    list.replaceChildren(...rows.map(o => offerRow(o, best, many)));
  };
  s.id = "magazalar"; sort.onchange = draw; draw();
  head.appendChild(el("h2", null, many ? `${g.offers.length} mağazanın fiyatı` : "Tek mağazada bulundu")); if (g.offers.length > 3) head.appendChild(sort);
  const cmp = many && ruler(g.offers);
  s.append(head, ...(cmp ? [cmp] : []), list);
  return s;
}

function gallery(g) {
  shots = ((g.details || {}).screenshots || []).filter(Boolean);
  if (!shots.length || !prefs.gorsel) return null;
  const s = el("section", "under"), head = el("div", "sec"), strip = el("div", "thumbs");
  head.appendChild(el("h2", null, "Ekran görüntüleri"));
  shots.forEach((u, i) => {
    const b = el("button"); b.type = "button"; b.setAttribute("aria-label", "Ekran görüntüsü " + (i + 1)); b.appendChild(picture(u));
    b.onclick = () => { showShot(i); $("lb").showModal(); }; strip.appendChild(b);
  });
  s.append(head, strip);
  return s;
}
/* sahnenin arkası: oyunun geniş görseli; yoksa kapağın bulanık hali */
function backdrop(app, src) {
  const soft = () => { const im = picture(src, "bg soft", true); im.onerror = () => im.remove(); return im; };
  if (!prefs.gorsel || !(app || src)) return "";
  if (!app) return soft();
  const im = picture(heroOf(app), "bg", true); im.onerror = () => src ? im.replaceWith(soft()) : im.remove();
  return im;
}

function about(g) {
  const d = g.details || {};
  if (!(d.genres?.length || d.developers?.length || d.released)) return null;
  const s = el("section"), head = el("div", "sec"), c = el("div", "info"), dl = el("dl");
  head.appendChild(el("h2", null, "Oyun hakkında"));
  const add = (k, v) => { if (v) dl.append(el("dt", null, k), el("dd", null, v)); };
  add("Tür", (d.genres || []).join(", ")); add("Yapımcı", (d.developers || []).join(", ")); add("Yayıncı", (d.publishers || []).join(", "));
  add("Çıkış tarihi", d.released); add("Metacritic", d.metacritic ? String(d.metacritic) : ""); add("Diller", (d.languages || "").replace(/\*.*$/, "").trim());
  if (g.turkish) add("Türkçe", "Dil desteği var");
  c.append(dl, el("p", "mute small", "Oyun bilgileri Steam'den alınmıştır."));
  s.append(head, c);
  return s;
}

async function similar(g, host) {
  let doc; try { doc = await loadIndex(); } catch (e) { return; }
  await doc.rest.catch(() => {});
  const add = (title, list) => {
    if (!list.length) return;
    const s = el("section", "under"), head = el("div", "sec"), side = shelf(list.map(gameCard));
    head.append(el("h2", null, title), side.arrows); s.append(head, side.box); host.appendChild(s);
  };
  const base = baseId(g.id), eds = doc.list.filter(x => x.id !== g.id && baseId(x.id) === base);
  add("Diğer sürümleri", eds);
  const words = norm(g.title).split(" ").filter(w => w.length > 2 && !["the", "and", "of"].includes(w));
  if (!words.length) return;
  const stem = " " + words.slice(0, words.length > 2 ? 2 : 1).join(" ") + " ";
  const list = doc.list.filter(x => x.id !== g.id && !eds.includes(x) && (x.n + " ").includes(stem)).sort((a, b) => b.count - a.count).slice(0, 12);
  add("Benzer adlı oyunlar", list);
}

function render(g) {
  const best = g.offers[0], low = best.price_try, hi = Math.max(...g.offers.map(o => o.price_try));
  document.title = `${g.title} fiyatı (${tl.format(low)}) – Kuruş Oyun`;
  document.querySelector("meta[name=description]").content = `${g.title} için ${g.offers.length} mağazadaki fiyatları karşılaştır. En düşük ${tl.format(low)}.`;
  {                                                                // veri bloğu: çalıştırılmaz, CSP'ye takılmaz
    const ld = document.createElement("script"); ld.type = "application/ld+json";
    ld.textContent = JSON.stringify({"@context": "https://schema.org", "@type": "Product", name: g.title, image: imgOf(g) || undefined,
      offers: {"@type": "AggregateOffer", priceCurrency: "TRY", lowPrice: low, highPrice: hi, offerCount: g.offers.length}});
    document.head.appendChild(ld);
  }
  const root = $("game"); root.replaceChildren(); root.removeAttribute("aria-busy");
  const src = imgOf(g), app = g.steam_app_id || appOf(src), many = g.offers.length > 1, topBox = el("div", "wrap top"), art = el("section", "art"), cap = el("div"), buy = el("section", "buy");
  cap.appendChild(el("h1", g.title.length > 26 ? "long" : "", g.title)); if (g.details?.short) cap.appendChild(el("p", "say", g.details.short));
  art.append(backdrop(app, src), cap);
  const amount = el("div", "now"), off = el("span", "off"); amount.appendChild(el("span", "price", low > 0 ? tl.format(low) : "Ücretsiz"));
  if (best.cut > 0) { off.append(el("s", null, tl.format(best.regular_try)), `%${Math.min(best.cut, 99)} indirim`); amount.appendChild(off); }
  else if (low > 0) amount.appendChild(el("span", "yok", g.offers.some(o => o.cut > 0) ? "En ucuz mağazada indirim yok" : "Bu oyunda şu an indirim yok"));
  const go = el("a", "btn go", "Mağazaya git"); go.href = goLink(best); go.target = "_blank"; go.rel = "noopener noreferrer sponsored"; go.setAttribute("aria-label", `Mağazaya git: ${best.shop}`);
  const trust = el("p", "trust", "Türkiye'de geçerli fiyat. Biz satıcı değiliz, ödemeyi mağazada yaparsın."), acts = el("div", "acts"), alarm = alarmBlock(g);
  getJSON("meta.json").then(m => { trust.textContent = `Türkiye'de geçerli fiyat, son güncelleme ${new Date(g.okundu || m.fiyat_tarihi || m.generated_at).toLocaleString("tr-TR", {day: "numeric", month: "long", hour: "2-digit", minute: "2-digit"})}. Biz satıcı değiliz, ödemeyi mağazada yaparsın.`; const n = ageNote(m.generated_at); if (n) trust.after(n); }).catch(() => {});
  const fav = favButton({id: g.id, title: g.title, price: low}), favText = el("span"), paintFav = () => { favText.textContent = g.id in favs ? "Listende" : "Listeme ekle"; };
  paintFav(); fav.appendChild(favText); document.addEventListener("favs", paintFav);
  const share = el("button", "link", "Bağlantıyı kopyala"); share.type = "button";
  share.onclick = () => navigator.clipboard?.writeText(location.href).then(() => toast("Bağlantı kopyalandı"), () => toast("Kopyalanamadı, adres çubuğundan al"));
  acts.append(alarm.link, fav, share);
  const lbl = el("p", "lbl", many ? `En ucuz: ${best.shop}` : best.shop);
  if (many) { const cmp = el("a", "link", `${g.offers.length} mağazayı karşılaştır`); cmp.href = "#magazalar"; lbl.appendChild(cmp); }
  buy.append(lbl, amount, go, trust, verdictBlock(g), acts, alarm.box);
  topBox.append(art, buy);
  const body = el("div", "wrap"), cols = el("div", "cols"), left = el("div");
  for (const block of [offersBlock(g), historyBlock(g)]) if (block) left.appendChild(block);
  cols.appendChild(left); const info = about(g); if (info) cols.appendChild(info);
  body.appendChild(cols); const shotsBox = gallery(g); if (shotsBox) body.appendChild(shotsBox);
  root.append(topBox, body);
  const end = el("div"); root.appendChild(end);                      // bütün oyun listesi (~2,7 MB) ancak sayfanın sonuna yaklaşınca iner
  new IntersectionObserver(([e], o) => { if (e.isIntersecting) { o.disconnect(); end.remove(); similar(g, body); } }, {rootMargin: "900px"}).observe(end);

  const bar = el("div", "sticky"), bt = el("div");
  bt.append(el("small", null, "En ucuz: " + best.shop), el("b", "price", low > 0 ? tl.format(low) : "Ücretsiz"));
  bar.append(bt, go.cloneNode(true)); document.body.appendChild(bar);
  new IntersectionObserver(([e]) => bar.classList.toggle("on", !e.isIntersecting && e.boundingClientRect.top < 0)).observe(go);
}
function showShot(i) {
  si = (i + shots.length) % shots.length; $("lbimg").src = shots[si]; $("lbimg").alt = `Ekran görüntüsü ${si + 1}`; $("lbn").textContent = `${si + 1} / ${shots.length}`;
}
$("lbprev").innerHTML = icon("sol"); $("lbnext").innerHTML = icon("sag");
$("lbprev").onclick = () => showShot(si - 1); $("lbnext").onclick = () => showShot(si + 1); $("lbx").onclick = () => $("lb").close();
$("lb").addEventListener("click", e => { if (e.target === $("lb")) $("lb").close(); });
$("lb").addEventListener("keydown", e => { if (e.key === "ArrowRight") showShot(si + 1); else if (e.key === "ArrowLeft") showShot(si - 1); });

const missing = e => /belirtilmedi|oyun yok/.test(e.message);
load().then(render).catch(e => {
  const w = el("div", "wrap"); let b;
  if (missing(e)) { b = state("Bu oyunu bulamadık", "Kaldırılmış ya da adresi değişmiş olabilir."); const s = el("button", "btn", "Oyun ara"); s.type = "button"; s.onclick = () => openSearch(); b.appendChild(s); }
  else b = failState("Oyun açılamadı", e);
  w.appendChild(b); $("game").replaceChildren(w); $("game").removeAttribute("aria-busy");
});
