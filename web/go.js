"use strict";
const q = new URLSearchParams(location.search), shop = (q.get("shop") || "").slice(0, 60), deal = q.get("deal"), direct = q.get("u");
const MIN_MS = 1200, started = Date.now();
const okUrl = u => { try { const x = new URL(u); return x.protocol === "https:" || x.protocol === "http:" ? x : null; } catch (e) { return null; } };
/* karşılaştırılan mağazaların adresleri; yeni mağaza eklenince buraya da yazılır */
const SHOPS = "steampowered.com epicgames.com gog.com microsoft.com gamersgate.com gamebillet.com wingamestore.com eneba.com voidu.com allyouplay.com playstore.com ubisoft.com codashop.com turkcell.com.tr cheapshark.com dijipin.com durmaplay.com epindigital.com epinsultan.com foxepin.com gamesatis.com gamermarkt.com hesap.com.tr kabasakalonline.com klasgame.com perdigital.com playsultan.com vatangame.com itemci.com itempol.com".split(" ");
let target = null, timer = 0;
if (shop) { $("h").textContent = shop + " mağazasına yönlendiriliyorsun"; document.title = shop + " – yönlendiriliyor"; }
function fail(m) { $("h").textContent = "Yönlendirilemedi"; $("msg").textContent = m; $("now").hidden = true; }
function go(url) {
  target = okUrl(url);
  if (!target) return fail("Geçersiz bağlantı.");
  const known = SHOPS.some(h => target.hostname === h || target.hostname.endsWith("." + h));
  if (known) target.protocol = "https:";
  $("host").textContent = target.host; $("now").href = target.href; $("msg").textContent = "Açılıyor…";
  if (!known) {      // bağlantı elle değiştirilmiş olabilir: kendiliğinden açma, mağaza adını da gösterme
    $("h").textContent = document.title = "Bu adresi tanımıyoruz"; $("msg").textContent = "Karşılaştırdığımız mağazalardan biri değil, o yüzden kendiliğinden açmadık."; $("now").textContent = "Yine de git"; return;
  }
  timer = setTimeout(() => location.replace(target.href), Math.max(0, MIN_MS - (Date.now() - started)));
}
$("back").onclick = () => { clearTimeout(timer); history.length > 1 ? history.back() : location.replace("index.html"); };
if (deal) {
  const fallback = "https://www.cheapshark.com/redirect?dealID=" + deal;
  const ctl = new AbortController(); setTimeout(() => ctl.abort(), 15000);
  fetch("/api/resolve?deal=" + encodeURIComponent(deal), {signal: ctl.signal}).then(r => r.json())
    .then(d => go(d && d.url ? d.url : fallback)).catch(() => go(fallback));
} else if (direct) go(direct);
else fail("Bağlantı bulunamadı.");
