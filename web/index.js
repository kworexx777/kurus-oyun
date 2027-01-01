"use strict";
const gameHref = g => "game.html?id=" + encodeURIComponent(g.id);
const money = g => g.price > 0 ? tl.format(g.price) : "Ücretsiz";
const offText = g => g.cut > 0 ? `%${g.cut} indirim` : "";
const titled = (name, text) => { const h = el("h2", "ico"); h.innerHTML = icon(name); h.append(text); return h; };
function section([mark, title], sub, more, ...nodes) {
  const s = el("section", "wrap"), head = el("div", "sec"), t = el("div");
  t.appendChild(titled(mark, title)); if (sub) t.appendChild(el("p", null, sub)); head.appendChild(t);
  if (more) { const a = el("a", "more-l", more[0]); a.href = more[1]; head.appendChild(a); }
  s.append(head, ...nodes); return s;
}
/* tek seçimli düğme sırası; seçileni ekran okuyucuya da bildirir */
function chips(cls, names, pick) {
  const d = el("div", cls); d.setAttribute("role", "group");
  const all = names.map((n, i) => { const b = el("button", "chip", n); b.type = "button"; b.onclick = () => go(i); d.appendChild(b); return b; });
  const go = i => { all.forEach((b, k) => b.setAttribute("aria-pressed", k === i)); pick(i); };
  return {box: d, go};
}

/* ---- büyük oyun görseli: kendiliğinden dönmez, ziyaretçi seçer. Geniş görseli olmayan oyun sıradan çıkar ---- */
function showcase(games) {
  const stage = $("show"), shade = stage.querySelector(".shade"), nav = $("pick"); let list = games.slice(0, 6), my = 0;
  stage.removeAttribute("aria-busy");
  const c = () => { const x = chips("", list.map(g => g.title), show); nav.replaceChildren(...x.box.children); return x; };
  let ctl;
  function show(i) {
    const g = list[i], no = ++my, info = el("div", "in"), left = el("div"), amt = el("div", "amt"), go = el("a", "btn", "Fiyatları karşılaştır");
    left.append(el("h2", null, g.title), el("p", null, g.count > 1 ? `${g.count} mağaza arasında en ucuz: ${g.shop}` : g.shop));
    amt.appendChild(el("span", "price", money(g))); if (g.cut > 0) amt.appendChild(el("p", null, `${offText(g)}, normali ${tl.format(g.regular)}`));
    go.href = gameHref(g); info.append(left, amt, go); stage.replaceChildren(shade, info);
    if (!prefs.gorsel) { stage.prepend(cover(g.title, "")); return; }
    const im = picture(heroOf(g.app), "", true); im.fetchPriority = "high"; im.width = 1920; im.height = 620;
    im.onerror = () => { if (no !== my) return; if (list.length > 1) { list = list.filter(x => x !== g); ctl = c(); ctl.go(Math.min(i, list.length - 1)); } else im.remove(); };
    stage.prepend(im);
  }
  if (!list.length) { stage.parentNode.remove(); return; }
  ctl = c(); ctl.go(0);
}

function dealsBlock(games) {
  const lead = games[0], a = el("a", "lead"); a.href = gameHref(lead);
  a.append(cover(lead.title, lead.app ? steamImg(lead.app) : lead.img), el("h3", null, lead.title), el("span", "price", money(lead)), el("p", null, `${offText(lead)}, normali ${tl.format(lead.regular)}. ${lead.shop}, ${lead.count} mağaza arasında en ucuz.`));
  const d = el("div", "deal"), ul = el("ul", "lines");
  ul.append(...games.slice(1, 7).map(g => { const li = el("li"), x = el("a"); x.href = gameHref(g); x.append(el("b", null, g.title), el("span", "price", money(g)), el("small", null, g.shop), el("small", null, offText(g))); li.appendChild(x); return li; }));
  d.append(a, ul); return d;
}

async function epinBlock(host) {
  let doc; try { doc = await loadEpin(); } catch (e) { host.parentNode.hidden = true; return; }
  const ps = doc.demo ? [] : doc.products.filter(p => p.main).sort((a, b) => b.main.offers.length - a.main.offers.length);     // örnek (uydurma) veri ana sayfaya çıkmaz
  const first = ["valorant", "roblox", "pubg_mobile", "mobile_legends", "lol"].map(s => ps.find(p => p.slug.startsWith(s))).filter(Boolean);
  const list = [...new Set([...first, ...ps])].slice(0, 6);
  if (!list.length) { host.parentNode.hidden = true; return; }
  const left = el("div"), right = el("div"), ul = el("ul", "packs"); ul.setAttribute("aria-live", "polite");
  const c = chips("seg", list.map(p => p.name.replace(/ (Points|RP|UC|Robux|Elmas)$/, "")), i => {
    const p = list[i], ds = p.denoms.filter(d => d.best).sort((a, b) => b.offers.length - a.offers.length).slice(0, 4).sort((a, b) => a.amount - b.amount);
    ul.replaceChildren(...ds.map(d => {
      const li = el("li"), a = el("a"), unit = d.best.price_try / d.amount; a.href = "epin.html#" + p.slug + "?m=" + d.amount;
      a.append(el("b", null, `${nf.format(d.amount)} ${p.short}`), el("span", "price", tl.format(d.best.price_try)), el("small", null, d.best.shop + (d.offers.length > 1 ? `, ${d.offers.length} teklif arasında en ucuz` : "")), el("small", null, p.kind === "bakiye" && d.amount > 1 ? `100 ${p.short} ${tl.format(unit * 100)}` : ""));
      li.appendChild(a); return li;
    }));
  });
  const all = el("a", "btn", "Tüm e-pin fiyatları"); all.href = "epin.html"; 
  left.append(titled("pin", "E-pin'de aynı paket, en düşük fiyat"), el("p", null, "Yalnızca Türkiye'de geçerli paketler."), c.box); right.append(ul, all);
  host.replaceChildren(left, right); c.go(0);
}

/* ---- uzun mağaza akışı: öne çıkanlar, kategoriler, bütçe, tür rafları, sekmeli liste ---- */
const GENRE = {RYO: "Rol yapma", "Bağımsız Yapımcı": "Bağımsız yapım", "Basit Eğlence": "Basit eğlence"};
const genreName = n => GENRE[n] || n, genreHref = n => "liste.html?g=" + encodeURIComponent(n);
const wideImg = g => g.app && !g.img ? steamImg(g.app) : g.img;
function wideCard(g) {
  const a = el("a", "wide"); a.href = gameHref(g);
  a.append(cover(g.title, wideImg(g)), el("b", "wt", g.title), priceTag(g), el("small", null, g.shop + (g.count > 1 ? `, ${g.count} mağaza` : ""))); return a;
}
/* başlık + oklar + yana kayan sıra */
function shelfSection(mark, title, more, cards, cls) {
  const s = shelf(cards), sec = section([mark, title], "", null, s.box), side = el("div", "side");
  if (cls) s.box.classList.add(cls);
  if (more) { const a = el("a", "more-l", more[0]); a.href = more[1]; side.appendChild(a); }
  side.appendChild(s.arrows); sec.querySelector(".sec").appendChild(side); return sec;
}
/* Öne çıkanlar: solda büyük görsel, sağda bilgiler. Kendiliğinden dönmez; okla, noktayla ya da klavyeyle gezilir */
function spotlight(list, genres) {
  return carousel(list.map(g => g.title), "Öne çıkan oyunlar", at => {
    const g = list[at], a = el("a", "spot-a"), side = el("div", "spot-t"), tags = el("p", "tags"); a.href = gameHref(g);
    tags.append(...g.genres.slice(0, 3).map(n => el("span", null, genreName(genres[n])))); if (g.tr) tags.appendChild(el("span", null, "Türkçe"));
    side.append(el("h3", null, g.title)); if (tags.childNodes.length) side.appendChild(tags);
    side.append(el("p", "why", g.low ? "Kayıtlarımızdaki en düşük fiyatında." : g.count > 1 ? `${g.count} mağazada satılıyor.` : "Tek mağazada satılıyor."), el("p", "at", "En ucuz: " + g.shop), priceTag(g));
    a.append(cover(g.title, g.app ? heroOf(g.app) : g.img), side); const im = a.querySelector("img"); if (im && g.app) im.onerror = () => { im.onerror = () => im.remove(); im.src = wideImg(g); };
    return a;
  });
}
function genreTiles(list, games) {
  const box = el("div", "cats-g"), used = new Set();
  box.append(...list.map((c, i) => {
    const all = games(c.games), g = all.find(x => x.app && !used.has(x.id)) || all[0], a = el("a", "cat"), t = el("span"); used.add(g.id);
    a.href = genreHref(c.name); a.style.setProperty("--h", [352, 205, 268, 28, 222, 12, 322, 186][i % 8]);
    t.append(el("b", null, genreName(c.name)), el("small", null, nf.format(c.count) + " oyun")); const cv = cover(g.title, wideImg(g)); if (cv.firstChild?.nodeType === 3) cv.firstChild.remove();
    a.append(cv, t); return a;
  }));
  return box;
}
/* üstte sekmeler; seçilen sekme `draw` ile çizilir, "Tümü" bağlantısı sekmeyle değişir */
function tabbed(mark, title, sets, draw) {
  const slot = el("div"), all = el("a", "more-l", "Tümünü gör"), c = chips("tabs2", sets.map(x => x[0]), i => { slot.replaceChildren(draw(sets[i][1])); all.href = sets[i][2]; });
  const sec = section([mark, title], "", null, c.box, slot); sec.querySelector(".sec").appendChild(all); c.go(0); return sec;
}
function listWithPreview(list, genres) {
  const names = (g, n) => g.genres.slice(0, n).map(x => genreName(genres[x]));
  return previewList(list.map(g => ({href: gameHref(g), art: cover(g.title, wideImg(g)), title: g.title, sub: g.genres.length ? names(g, 3).join(", ") : g.shop, price: priceTag(g), view: () => {
    const tags = el("p", "tags"), out = [el("h3", null, g.title), cover(g.title, wideImg(g)), el("p", null, g.count > 1 ? `${g.count} mağaza arasında en ucuz: ${g.shop}` : `Yalnız ${g.shop} satıyor`), tags];
    tags.append(...names(g, 4).map(t => el("span", null, t))); if (g.tr) tags.appendChild(el("span", null, "Türkçe"));
    if (g.cut > 0) out.push(el("p", "save", `Normal fiyatından ${tl.format(g.regular - g.price)} ucuz`));
    return out;
  }})));
}

getJSON("vitrin.json").then(v => {
  const games = rows => (rows || []).filter(r => r[4] > 0).map(r => unpack(v, r)), home = $("home");
  const note = ageNote(v.fiyat_tarihi || v.generated_at); if (note) $("age").prepend(note);
  $("when").textContent = `${nf.format(v.game_count)} oyun, ${v.shops.length} mağaza. Son güncelleme ${new Date(v.fiyat_tarihi || v.generated_at).toLocaleString("tr-TR", {day: "numeric", month: "long", hour: "2-digit", minute: "2-digit"})}.`;
  showcase(games(v.featured?.length ? v.featured : v.deals).filter(g => g.app));
  home.replaceChildren(); home.removeAttribute("aria-busy");
  const cuts = games(v.cuts?.length ? v.cuts : v.deals);
  if (cuts.length) home.appendChild(section(["etiket", "Bugünün en iyi indirimleri"], "", ["Tüm indirimler", "liste.html?s=cut"], dealsBlock(cuts)));
  const wrap = el("section", "wrap"), pins = el("div", "epin"); wrap.appendChild(pins);
  /* aynı oyun rafların hepsinde çıkmasın: önce henüz görünmeyenler alınır */
  const used = new Set(), fresh = (rows, n) => { const all = games(rows), out = [...all.filter(g => !used.has(g.id)), ...all.filter(g => used.has(g.id))].slice(0, n); out.forEach(g => used.add(g.id)); return out; };
  const genre = v.by_genre || [], add = s => home.appendChild(s), first = home.firstChild;
  const star = fresh([...(v.popular || []), ...(v.featured || []).slice(6)].filter(r => r[11].length && r[6] > 1), 8);
  if (star.length > 2) home.insertBefore(section(["yildiz", "Öne çıkan ve popüler"], "", null, spotlight(star, v.genres)), first);
  if (cuts.length > 9) add(shelfSection("etiket", "İndirimler sürüyor", ["Tüm indirimler", "liste.html?d=75"], cuts.slice(7).map(wideCard), "genis"));
  if (genre.length) add(section(["kesfet", "Kategoriye göre göz at"], "", ["Tüm oyunlar", "liste.html"], genreTiles(genre, games)));
  add(wrap);
  new IntersectionObserver(([e], o) => { if (e.isIntersecting) { o.disconnect(); epinBlock(pins); } }, {rootMargin: "700px"}).observe(pins);
  const under = Object.entries(v.under || {}).filter(x => x[1].length);
  if (under.length) add(tabbed("cuzdan", "Bütçene göre", under.map(([t, r]) => [t + " TL altı", fresh(r, 12), "liste.html?min=1&max=" + t]), l => shelf(l.map(gameCard)).box));
  const row = c => add(shelfSection("liste", genreName(c.name), ["Tümünü gör", genreHref(c.name)], fresh(c.games, 10).map(wideCard), "genis"));
  const by = n => genre.find(c => c.name === n); ["Aksiyon", "RYO"].map(by).filter(Boolean).forEach(row);
  const sets = [["Şu an popüler", v.popular, "liste.html"], ["Fiyatı yeni düşenler", v.drops, "liste.html?k=drops"], ["Türkçe destekli", v.turkish, "liste.html?tr=1"], ["Şu an bedava", v.free, "liste.html?max=0&d=25"]].filter(x => x[1]?.length).map(([t, r, h]) => [t, games(r).slice(0, 10), h]);
  if (sets.length) add(tabbed("liste", "Listelere göz at", sets, l => listWithPreview(l, v.genres)));
  ["Simülasyon", "Yarış", "Strateji"].map(by).filter(Boolean).forEach(row);
  if (v.record?.length) add(shelfSection("dusen", "Rekor düşük fiyatlar", ["Tümünü gör", "liste.html?d=25&rekor=1"], fresh(v.record, 12).map(gameCard)));
  if (v.famous?.length) add(shelfSection("yildiz", "Herkesin bildiği oyunlar", ["Tümünü gör", "liste.html?k=famous"], games(v.famous).map(gameCard)));
  const pool = games(v.surprise), dlg = $("roll"); let prev = null;
  if (pool.length) {
    const b = el("button", "btn", "Bana bir oyun seç"), t = el("div"), d = el("div", "luck"), s = el("section", "wrap"); b.type = "button";
    t.append(el("h2", null, "Ne oynayacağına karar veremedin mi?"), el("p", null, `En az %50 indirimli ${pool.length} oyundan birini rastgele gösterelim.`)); d.append(t, b); s.appendChild(d); add(s);
    const roll = () => { let g; do g = pool[Math.floor(Math.random() * pool.length)]; while (pool.length > 1 && g.id === prev); prev = g.id; $("rollbox").replaceChildren(gameCard(g)); };
    b.onclick = () => { roll(); dlg.showModal(); }; $("again").onclick = roll; $("close").onclick = () => dlg.close();
  }
  alarmNews($("age"));
}).catch(e => {
  $("when").textContent = ""; $("show").parentNode.remove(); homeFail(e);
});
function homeFail(e) { const w = el("div", "wrap"); w.appendChild(failState("Fiyatlar okunamadı", e)); $("home").replaceChildren(w); $("home").removeAttribute("aria-busy"); }
