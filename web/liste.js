"use strict";
const params = new URLSearchParams(location.search);

/* Hazır kategoriler: her biri süzgeçlerin bir birleşimidir, adresi paylaşılabilir. k: ana sayfadaki seçme listeler (vitrin.json) */
const CATS = [["Öne çıkanlar", [["En popüler", ""], ["Ünlü oyunlar", "k=famous"], ["Fiyatı yeni düşenler", "k=drops"], ["Büyük indirimler", "d=75"], ["Rekor düşük fiyatlar", "d=25&rekor=1"], ["Ücretsiz", "max=0"], ["50 TL altı", "min=1&max=50"], ["100 TL altı", "min=1&max=100"], ["Türkçe oyunlar", "tr=1"], ["Çok mağazada satılanlar", "cok=1"]]],
  ["Türler", [["Aksiyon"], ["Macera"], ["Rol yapma", "RYO"], ["Strateji"], ["Simülasyon"], ["Yarış"], ["Spor"], ["Basit eğlence", "Basit Eğlence"], ["Bağımsız yapım", "Bağımsız Yapımcı"], ["Erken erişim", "Erken Erişim"]].map(([t, g]) => [t, "g=" + encodeURIComponent(g || t)])]];
const HUE = {"Aksiyon": 352, "Macera": 205, "RYO": 268, "Strateji": 28, "Simülasyon": 222, "Yarış": 12, "Spor": 150, "Basit Eğlence": 322, "Bağımsız Yapımcı": 186, "Erken Erişim": 48};
const LISTS = {famous: "Ünlü oyunlar", drops: "Fiyatı yeni düşenler"};

/* ------------------------------------------------ Oyun bul */
function browse() {
  $("h").textContent = "Keşfet"; $("h").tabIndex = -1; $("lhead").classList.add("bant"); $("browse").hidden = false;
  const PAGE = 48, form = $("filters"), LABEL = {q: v => `"${v}"`, min: v => `En az ${v} TL`, max: v => +v ? `En çok ${v} TL` : "Ücretsiz", d: v => `%${v} ve üstü`, m: v => v, g: v => v, tr: () => "Türkçe", rekor: () => "Rekor düşük", cok: () => "Birden çok mağaza", k: v => LISTS[v] || v, ucuz: () => "Bu mağaza en ucuz"};
  let doc = null, view = [], shown = 0, lists = null;
  const cats = [];
  for (const [name, items] of CATS) {
    const genre = name === "Türler", box = el("div", genre ? "turler" : "chips"); box.setAttribute("role", "group"); box.setAttribute("aria-label", name); genre ? $("cats").prepend(box) : $("cats").appendChild(box);
    for (const [text, qs] of items) {
      const a = el("a", genre ? "cat" : "chip", genre ? null : text), want = Object.fromEntries(new URLSearchParams(qs)); a.href = "liste.html" + (qs ? "?" + qs : ""); box.appendChild(a); cats.push([a, want]);
      if (genre) { const t = el("span"); t.append(el("b", null, text), el("small")); a.style.setProperty("--h", HUE[want.g] ?? 210); a.append(t); }
      a.onclick = e => {                                    // liste indiyse sayfa yenilenmeden süzülür, inmediyse bağlantı olarak çalışır
        if (!doc || e.ctrlKey || e.metaKey || e.shiftKey) return;
        e.preventDefault();
        if (want.g) { form.elements.g.value = form.elements.g.value === want.g ? "" : want.g; return apply(); }     // tür öbür seçimlerle birleşir, ikinci basış kaldırır
        for (const k in LABEL) if (k !== "g") clear(k); form.elements.s.value = "";
        for (const k in want) { const c = form.elements[k]; if (c.type === "checkbox") c.checked = true; else c.value = want[k]; }
        apply();
      };
    }
  }
  function paintCats(f) {
    const has = Object.keys(f).filter(k => k !== "s" && k !== "g" && k !== "q").sort().join();
    for (const [a, want] of cats) {
      const on = want.g ? want.g === f.g : Object.keys(want).sort().join() === has && Object.keys(want).every(k => want[k] === f[k]);
      if (on && !a.hasAttribute("aria-current")) { const b = a.parentNode; if (a.offsetLeft < b.scrollLeft || a.offsetLeft + a.offsetWidth > b.scrollLeft + b.clientWidth) b.scrollLeft = a.offsetLeft - 24; }
      on ? a.setAttribute("aria-current", "true") : a.removeAttribute("aria-current");
    }
  }
  const openFilters = on => { form.classList.toggle("open", on); $("openf").setAttribute("aria-expanded", on); };
  $("openf").onclick = () => openFilters(!form.classList.contains("open"));
  $("closef").onclick = () => { openFilters(false); $("openf").focus(); };

  const values = () => Object.fromEntries([...new FormData(form)].filter(([, v]) => v !== ""));
  const clear = k => { const c = form.elements[k]; if (c.type === "checkbox") c.checked = false; else c.value = ""; };
  const clearAll = () => { for (const k in LABEL) clear(k); apply(); $("h").focus({preventScroll: true}); };
  function paintActive(f) {
    const keys = Object.keys(LABEL).filter(k => k in f);
    $("active").replaceChildren(...keys.map(k => { const b = el("button", "", LABEL[k](f[k])); b.type = "button"; b.append(el("span", "", "✕")); b.lastChild.setAttribute("aria-hidden", "true"); b.setAttribute("aria-label", `Filtreyi kaldır: ${LABEL[k](f[k])}`); b.onclick = () => { clear(k); apply(); }; return b; }));
    if (keys.length > 1) { const b = el("button", "clear", "Hepsini temizle"); b.type = "button"; b.onclick = clearAll; $("active").appendChild(b); }
    const n = keys.filter(k => !['q', 'k', 'g'].includes(k)).length; $("openf").textContent = n ? `Filtrele (${n})` : "Filtrele";
    $("onlyBest").hidden = !f.m;
  }
  function apply() {
    const f = values(); if (f.k && !LISTS[f.k]) { clear("k"); delete f.k; }
    if (f.g && !doc.genres.includes(f.g)) { clear("g"); delete f.g; }
    if (f.k && !lists) { getJSON("vitrin.json").then(v => { lists = v; apply(); }).catch(() => { lists = {}; apply(); }); return; }
    if (!f.m && f.ucuz) { clear("ucuz"); delete f.ucuz; }
    const shop = f.m ? doc.shops.indexOf(f.m) : -1, genre = f.g ? doc.genres.indexOf(f.g) : -1, qs = new URLSearchParams(f).toString();
    history.replaceState(null, "", qs ? "?" + qs : location.pathname);
    const order = f.k ? new Map((lists[f.k] || []).map((r, i) => [r[0], i])) : null;
    view = (f.q ? search(doc.list, f.q) : doc.list.slice()).filter(g =>
      (f.q || g.cut > 0 || f.max === "0" && g.price === 0) &&                 // indirimsiz oyun yalnızca aramada çıkar; "Ücretsiz" bütün bedavaları gösterir
      (!order || order.has(g.id)) &&
      (shop < 0 || g.shops.includes(shop)) && (!f.ucuz || g.best === shop) &&
      (genre < 0 || g.genres.includes(genre)) && (!f.min || g.price >= +f.min) && (!f.max || g.price <= +f.max) &&
      (!f.d || g.cut >= +f.d) && (!f.tr || g.tr) && (!f.rekor || g.low) && (!f.cok || g.count > 1));
    if (order && !f.s) view.sort((a, b) => order.get(a.id) - order.get(b.id));
    if (f.s === "cheap") view.sort((a, b) => a.price - b.price);
    else if (f.s === "cut") view.sort((a, b) => b.cut - a.cut || b.count - a.count);
    else if (f.s === "az") view.sort((a, b) => a.title.localeCompare(b.title, "tr"));
    $("meta").textContent = nf.format(view.length) + (f.q ? " sonuç" : f.max === "0" ? " ücretsiz oyun" : " indirimli oyun") + (doc.full ? "" : ", kalanı yükleniyor…");
    paintHead(f); paintTiles(); paintActive(f); paintCats(f); shown = 0; $("grid").replaceChildren(); more();
  }
  /* üst bant: seçilen kategorinin adı ve o kategoride en önde gelen oyun */
  let headId = null, tiles = false;
  function paintHead(f) {
    const pick = cats.find(([a, want]) => want.g ? want.g === f.g : Object.keys(want).length && Object.keys(want).every(k => want[k] === f[k])), item = CATS.flatMap(c => c[1]), genre = f.g && item.find(x => x[1] === "g=" + encodeURIComponent(f.g));
    const name = f.q ? `"${f.q}" için sonuçlar` : genre ? genre[0] : pick ? pick[0].textContent : "Keşfet"; $("h").textContent = name; document.title = (name === "Keşfet" ? "Keşfet" : name) + " – Kuruş Oyun";
    $("sub").hidden = false; $("sub").textContent = f.q ? "Aramada indirimde olmayan oyunlar da çıkar." : f.max === "0" ? "Para vermeden oynayabileceğin oyunlar." : "Burada yalnızca indirimdeki oyunlar durur. Diğerlerini yukarıdan arayabilirsin.";
    const g = view.find(x => x.app && x.cut > 0) || view.find(x => x.app), bg = $("lhbg"); if ((g ? g.id : "") === headId) return; headId = g ? g.id : "";
    bg.replaceChildren(); $("lhg").replaceChildren(); if (!g) return;
    if (prefs.gorsel) { const im = picture(heroOf(g.app), "", true); im.onerror = () => im.remove(); bg.appendChild(im); }
    const a = el("a", "lh-g"); a.href = "game.html?id=" + encodeURIComponent(g.id); a.append(el("b", null, g.title), priceTag(g)); $("lhg").appendChild(a);
  }
  /* tür kutuları: indirimli oyun sayısı ve o türün önde gelen oyununun görseli; aynı görsel iki kutuda durmaz */
  function paintTiles() {
    if (tiles && !doc.full) return; const used = new Set();
    for (const [a, want] of cats) {
      if (!want.g) continue; const no = doc.genres.indexOf(want.g), xs = doc.list.filter(g => g.cut > 0 && g.genres.includes(no)); a.hidden = !xs.length; if (!xs.length) continue;
      a.querySelector("small").textContent = nf.format(xs.length) + " oyun"; const g = xs.find(x => x.app && !used.has(x.id)) || xs[0]; used.add(g.id);
      if (!tiles) { const cv = cover(g.title, g.img || steamImg(g.app)); if (cv.firstChild?.nodeType === 3) cv.firstChild.remove(); a.prepend(cv); }
    }
    tiles = true;
  }
  function more() {
    const first = shown; $("grid").append(...view.slice(shown, shown + PAGE).map(gameCard));
    shown = Math.min(view.length, shown + PAGE);
    $("more").hidden = shown >= view.length;
    $("more").textContent = "Daha fazla göster (" + nf.format(view.length - shown) + " kaldı)";
    if (!view.length) {
      const s = state(doc.full ? "Bu aramaya uyan oyun yok" : "Tüm oyunlarda aranıyor…", doc.full ? "Adın bir kısmını yazmayı ya da filtreleri kaldırmayı dene." : "Listenin kalanı birazdan iner.");
      if (doc.full) { const b = el("button", "btn", "Aramayı ve filtreleri temizle"); b.type = "button"; b.onclick = clearAll; s.appendChild(b); }
      $("grid").replaceChildren(s);
    }
    return first;
  }
  $("grid").replaceChildren(...Array.from({length: 10}, () => { const s = el("div", "skel"); s.style.aspectRatio = "2/3.3"; return s; }));
  for (const k of ["q", "k", "min", "max", "d", "s"]) if (params.get(k)) form.elements[k].value = params.get(k);
  loadIndex().then(d => {
    doc = d;
    const note = ageNote(d.fiyat_tarihi || d.generated_at); if (note) $("age").appendChild(note);
    for (const s of d.shops) form.elements.m.appendChild(new Option(s, s));
    for (const [k, v] of params) { const c = form.elements[k]; if (!c || k === "q") continue; if (c.type === "checkbox") c.checked = true; else c.value = v; }
    let t; $("browse").addEventListener("input", () => { clearTimeout(t); t = setTimeout(apply, 120); });
    form.addEventListener("submit", e => { e.preventDefault(); openFilters(false); });
    $("more").onclick = () => { const i = more(); $("grid").children[i]?.querySelector("a").focus({preventScroll: true}); };
    apply();                                               // en popüler oyunlarla hemen açılır
    if (!d.full) d.rest.then(() => {                       // dizinin kalanı inince sonuçlar tamamlanır (kullanıcının açtığı sayfa korunur)
      const keep = shown, y = scrollY; apply(); while (shown < keep && shown < view.length) more(); scrollTo(0, y);
    }).catch(() => { $("meta").textContent += " (liste eksik indi, sayfayı yenile)"; });
  }).catch(e => { $("grid").replaceChildren(failState("Oyunlar okunamadı", e)); $("meta").textContent = ""; });
}

/* ------------------------------------------------ Listem: takip edilenler, fiyatı düşenler, alarmlar */
async function myList() {
  $("browse").remove(); $("h").textContent = "Listem"; document.title = "Listem – Kuruş Oyun"; $("mine").hidden = false; $("sub").hidden = false;
  document.querySelectorAll('[data-p="liste"]').forEach(x => x.removeAttribute("aria-current"));
  document.querySelectorAll('[data-p="listem"]').forEach(x => x.setAttribute("aria-current", "page"));
  const box = $("mine"), games = new Map(); let broken = null;
  const load = ids => Promise.all(ids.filter(id => !games.has(id)).map(id => loadGame(id).then(g => { if (g) games.set(id, g); }).catch(e => { broken = e; })));
  const head = (t, cls) => { const s = el("section", "group"); s.appendChild(el("h2", null, t)); const ul = el("ul", cls || "track"); s.appendChild(ul); box.appendChild(s); return ul; };
  const button = (text, label, fn) => { const b = el("button", "link", text); b.type = "button"; b.setAttribute("aria-label", label); b.onclick = fn; return b; };
  const titleOf = (href, text) => { const h = el("h3"), a = el("a", null, text); a.href = href; h.appendChild(a); return h; };
  const price = (p, note, cls) => { const d = el("div", "pr"); d.append(el("span", "price", p > 0 ? tl.format(p) : "Ücretsiz"), el("small", cls || "", note)); return d; };
  const href = id => "game.html?id=" + encodeURIComponent(id);

  function row(id) {
    const g = games.get(id), o = g.offers[0], was = favs[id], diff = was > 0 ? was - o.price_try : 0, li = el("li"), mid = el("div"), a = gameAlarms()[id];
    mid.append(titleOf(href(id), g.title), el("p", null, (g.offers.length > 1 ? `En ucuz: ${o.shop}` : o.shop) + (a ? `. Alarm: ${tl.format(a.t)}` : "")));
    li.append(cover(g.title, imgOf(g)), mid, price(o.price_try, diff > .5 ? `${tl.format(diff)} düştü` : diff < -.5 ? `${tl.format(-diff)} arttı` : was > 0 ? "Eklediğinden beri aynı" : o.cut > 0 ? `%${Math.min(o.cut, 99)} indirim` : "", diff > .5 ? "drop" : ""),
      button("Çıkar", "Listemden çıkar: " + g.title, () => { const old = favs[id]; delete favs[id]; store.set("takip", favs); draw(); undo(g.title, () => { favs[id] = old; store.set("takip", favs); draw(); }); }));
    return li;
  }
  function undo(name, back) {
    toast(name + " çıkarıldı"); const t = document.querySelector(".toast"), b = el("button", "undo", "Geri al"); b.type = "button"; b.onclick = () => { back(); t.remove(); }; t.appendChild(b); $("h").tabIndex = -1; $("h").focus({preventScroll: true});
  }
  function draw(epin = draw.epin) {
    draw.epin = epin; box.replaceChildren();
    const ids = Object.keys(favs), here = ids.filter(id => games.has(id)), lost = ids.length - here.length, d = id => favs[id] > 0 ? favs[id] - games.get(id).offers[0].price_try : 0;
    const down = here.filter(id => d(id) > .5).sort((a, b) => d(b) - d(a)), rest = here.filter(id => d(id) <= .5).sort((a, b) => games.get(a).title.localeCompare(games.get(b).title, "tr")), al = Object.entries(gameAlarms()), ep = Object.entries(store.get("epinAlarm", {}));
    $("sub").textContent = here.length ? `${here.length} oyun takiptesin.` + (down.length ? ` ${down.length} tanesinin fiyatı, eklediğin günden düşük.` : " Şu an eklediğin günden ucuz olan yok.") : "";
    if (broken && !here.length && ids.length) { box.appendChild(failState("Listen açılamadı", broken)); return; }
    if (!ids.length && !al.length && !ep.length) {
      const s = state("Listen boş", "Bir oyunun kalp düğmesine bas. Fiyatı düşünce burada en üstte görürsün."), a = el("a", "btn", "Oyun bul"); a.href = "liste.html"; s.appendChild(a); box.appendChild(s); return;
    }
    if (down.length) head("Fiyatı düşenler").append(...down.map(row));
    if (rest.length) head(down.length ? "Diğer takip ettiklerin" : "Takip ettiklerin").append(...rest.map(row));
    if (al.length || ep.length) {
      const ul = head("Fiyat alarmların", "track plain");
      for (const [id, a] of al) {
        const g = games.get(id), now = g?.offers[0].price_try, li = el("li"), mid = el("div"); mid.append(titleOf(href(id), g?.title || a.ad), el("p", null, "Hedefin " + tl.format(a.t)));
        li.append(mid, g ? price(now, now <= a.t ? "Hedefine indi" : "Şu anki fiyat", now <= a.t ? "drop" : "") : el("small", null, "Fiyat bilgisi yok"), button("Alarmı kapat", "Alarmı kapat: " + (g?.title || a.ad), () => { setAlarm(id, 0); draw(); })); ul.appendChild(li);
      }
      for (const [key, a] of ep) {
        const [slug, amount] = key.split("|"), now = epin?.products.find(p => p.slug === slug)?.denoms.find(x => String(x.amount) === amount)?.best?.price_try, li = el("li"), mid = el("div"); mid.append(titleOf(`epin.html#${slug}?m=${amount}`, a.n || slug), el("p", null, "Hedefin " + tl.format(a.t)));
        li.append(mid, now ? price(now, now <= a.t ? "Hedefine indi" : "Şu anki fiyat", now <= a.t ? "drop" : "") : el("small", null, "Güncel fiyat yok"), button("Alarmı kapat", "Alarmı kapat: " + (a.n || slug), () => { const all = store.get("epinAlarm", {}); delete all[key]; store.set("epinAlarm", all); draw(); })); ul.appendChild(li);
      }
    }
    if (lost && !broken) box.appendChild(el("p", "mute", `${lost} oyunun şu an Türkiye'de geçerli fiyatı yok, bu yüzden görünmüyor. Fiyatı gelince listende yeniden çıkar.`));
  }
  $("sub").textContent = "Fiyatlar kontrol ediliyor…";
  box.replaceChildren(...[1, 2, 3].map(() => { const s = el("div", "skel"); s.style.cssText = "height:86px;margin:14px 0"; return s; }));
  if (!Object.keys(favs).length && !Object.keys(gameAlarms()).length && !Object.keys(store.get("epinAlarm", {})).length) return draw();
  await load([...new Set([...Object.keys(favs), ...Object.keys(gameAlarms())])]);
  if (!broken && Object.keys(favs).some(id => !games.has(id))) { await moveFavs().catch(() => {}); await load(Object.keys(favs)); }     // eski kimlikteki oyunlar yeni karta taşınır
  draw(Object.keys(store.get("epinAlarm", {})).length ? await loadEpin().catch(() => null) : null);
  getJSON("meta.json").then(m => { const n = ageNote(m.fiyat_tarihi || m.generated_at); if (n) $("age").appendChild(n); }).catch(() => {});
}

params.has("liste") ? myList() : browse();
