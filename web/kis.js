"use strict";
/* Kış ve yılbaşı teması: ışıklar, yeni yıl selamı, yağan kar. Kar düğmeyle kapanır; tercih "kar" adıyla bu cihazda durur. */
(() => {
  const isik = el("div", "kis-isik"); isik.setAttribute("aria-hidden", "true"); document.body.append(isik);
  const now = new Date(), intro = document.querySelector("body[data-page=ana] .intro");
  if (intro && (now.getMonth() === 11 && now.getDate() >= 25 || now.getMonth() === 0 && now.getDate() <= 7)) intro.prepend(el("p", "kis-selam", "Mutlu yıllar! Yeni yılın ilk oyununu seç."));

  const still = matchMedia("(prefers-reduced-motion: reduce)"), cv = el("canvas", "kis-kar"), cx = cv.getContext("2d");
  cv.setAttribute("aria-hidden", "true");
  let on = true, raf = 0, W = 0, H = 0, flakes = [], last = 0;
  try { on = localStorage.getItem("kar") !== "0"; } catch (e) {}
  /* üç derinlik: uzakta ince kar, ortada yumuşak taneler ve birkaç kristal, önde netlik dışı iri taneler. Taneler bir kez çizilir, sonra yalnızca yapıştırılır */
  let tane = [];
  const cizim = f => { const c = document.createElement("canvas"); c.width = c.height = 64; const x = c.getContext("2d"); x.translate(32, 32); f(x); return c; };
  const color = () => {
    const halo = getComputedStyle(document.documentElement).getPropertyValue("--halo").trim(), acik = halo[0] !== "2";
    const top = (ic, dis) => cizim(x => { const g = x.createRadialGradient(0, 0, 0, 0, 0, 30); g.addColorStop(0, "rgba(255,255,255,1)"); g.addColorStop(ic, acik ? "rgba(255,255,255,.95)" : "rgba(255,255,255,.85)"); g.addColorStop(dis, `rgba(${halo},${acik ? .5 : .28})`); g.addColorStop(1, `rgba(${halo},0)`); x.fillStyle = g; x.fillRect(-32, -32, 64, 64); });
    const kristal = cizim(x => { x.lineWidth = 3; x.lineCap = "round"; x.beginPath(); for (let i = 0; i < 6; i++) { x.moveTo(0, 0); x.lineTo(0, -28); x.moveTo(0, -17); x.lineTo(7, -24); x.moveTo(0, -17); x.lineTo(-7, -24); x.moveTo(0, -9); x.lineTo(5, -14); x.moveTo(0, -9); x.lineTo(-5, -14); x.rotate(Math.PI / 3); } if (acik) { x.lineWidth = 6; x.strokeStyle = `rgba(${halo},.8)`; x.stroke(); x.lineWidth = 3; } x.strokeStyle = "#fff"; x.stroke(); });
    tane = [top(.35, .6), top(.25, .5), top(.05, .45), kristal];
  };
  const flake = y => {
    const q = Math.random(), t = q < .58 ? 0 : q < .88 ? 1 : q < .94 ? 2 : 3, z = Math.random();
    const [r, v, a] = [[1.2 + z * 1.2, 16 + z * 12, .55], [2.4 + z * 2, 32 + z * 20, .85], [9 + z * 9, 58 + z * 26, .3], [5 + z * 3, 26 + z * 12, .75]][t];
    return {x: Math.random() * (W + 80) - 40, y, t, r, v, a, s: Math.random() * 6.3, d: (Math.random() - .5) * .8};
  };
  const size = () => {
    const d = Math.min(devicePixelRatio || 1, 2), w = innerWidth, h = innerHeight; if (w === W && h === H) return;
    W = w; H = h; cv.width = W * d; cv.height = H * d; cx.setTransform(d, 0, 0, d, 0, 0);
    const n = Math.min(130, Math.round(W * H / 10500)); flakes = flakes.slice(0, n); while (flakes.length < n) flakes.push(flake(Math.random() * H));
  };
  const draw = t => {
    const dt = Math.min(.05, (t - last) / 1000), ruzgar = 9 + Math.sin(t / 7000) * 14; last = t; cx.clearRect(0, 0, W, H);
    flakes.forEach((f, i) => {
      f.y += f.v * dt; f.x += (ruzgar * f.v / 34 + Math.sin(t / 1500 + f.s) * 10) * dt; if (f.y > H + 24 || f.x > W + 44 || f.x < -44) f = flakes[i] = flake(-24);
      cx.globalAlpha = f.a; const r = f.r * 1.5;
      if (f.t === 3) { cx.save(); cx.translate(f.x, f.y); cx.rotate(f.s + t / 1000 * f.d); cx.drawImage(tane[3], -r, -r, r * 2, r * 2); cx.restore(); } else cx.drawImage(tane[f.t], f.x - r, f.y - r, r * 2, r * 2);
    });
    raf = requestAnimationFrame(draw);
  };
  const btns = [el("button", "iconbtn"), el("button")];
  const run = () => {
    cancelAnimationFrame(raf); const go = on && !still.matches;
    if (go) { if (!cv.isConnected) document.body.append(cv); size(); color(); if (!document.hidden) { last = performance.now(); raf = requestAnimationFrame(draw); } } else cv.remove();
    const label = on ? "Kar yağışını durdur" : "Kar yağdır"; btns[0].setAttribute("aria-label", label); btns[0].title = label; btns[1].textContent = label;
    btns.forEach(b => { b.hidden = still.matches; });                 // cihazda hareket azaltılmışsa kar hiç yağmaz, düğmeye de gerek yok
  };
  btns[0].id = "kis-ust"; btns[0].innerHTML = '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2v20M3.300 7l17.400 10M20.700 7 3.300 17M9.500 3.500 12 6l2.500-2.500M9.500 20.500 12 18l2.500 2.500M3 10.500l3.400-.900-.900-3.400M21 13.500l-3.400.900.900 3.400M21 10.500l-3.400-.900.900-3.400M3 13.500l3.400.900-.900 3.400"/></svg>';
  btns.forEach(b => { b.type = "button"; b.onclick = () => { on = !on; try { localStorage.setItem("kar", on ? "1" : "0"); } catch (e) {} run(); }; });
  document.querySelector("#theme")?.before(btns[0]); document.querySelector(".ftr nav")?.append(btns[1]);
  addEventListener("resize", () => { if (cv.isConnected) size(); }); document.addEventListener("visibilitychange", run); still.addEventListener("change", run);
  new MutationObserver(color).observe(document.documentElement, {attributes: true, attributeFilter: ["data-theme"]});
  run();
})();

/* Derinlik: kapak fareyle hafifçe kayar, afişler imlece doğru eğilir. Dokunmatikte ve hareket azaltılmışken kapalıdır */
if (matchMedia("(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference)").matches) {
  document.documentElement.classList.add("kis-3b"); let son = null;
  const yer = (n, e) => { const r = n.getBoundingClientRect(); n.style.setProperty("--px", ((e.clientX - r.left) / r.width - .5).toFixed(3)); n.style.setProperty("--py", ((e.clientY - r.top) / r.height - .5).toFixed(3)); };
  const birak = n => { n?.style.removeProperty("--px"); n?.style.removeProperty("--py"); };
  document.addEventListener("pointermove", e => {
    const n = e.target.closest?.(".show") || e.target.closest?.(".game")?.querySelector(".poster") || null;
    if (son !== n) birak(son); son = n; if (n) yer(n, e);
  }, {passive: true});
  document.documentElement.addEventListener("pointerleave", () => { birak(son); son = null; });
}
