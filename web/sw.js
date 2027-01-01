"use strict";
/* Kabuk: ağdan al, olmazsa önbellekten. Fiyat verisi (JSON): her zaman yenisi beklenir; eskisi yalnızca ağ yoksa ya da 6 saniyeyi aşarsa gösterilir. */
const CACHE = "kurus-v60";
self.addEventListener("install", e => { self.skipWaiting(); e.waitUntil(caches.open(CACHE).then(c => c.addAll(["cevrimdisi.html", "ds.css", "ds.js", "kis.css", "magaza.css", "kis.js", "logo.webp"]))); });
self.addEventListener("activate", e => e.waitUntil(caches.keys().then(k => Promise.all(k.filter(n => n !== CACHE).map(n => caches.delete(n)))).then(() => self.clients.claim())));
self.addEventListener("fetch", e => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api/")) return;
  e.respondWith(caches.open(CACHE).then(async cache => {
    const key = url.pathname.endsWith(".html") ? url.pathname : e.request;     // game.html?id=.. tek kopya
    const hit = await cache.match(key);
    const data = url.pathname.includes("/data/");
    const fresh = fetch(e.request, data ? {cache: "no-cache"} : {}).then(r => { if (r.ok) cache.put(key, r.clone()); return r; });
    if (hit && data) { e.waitUntil(fresh.catch(() => {})); return Promise.race([fresh.catch(() => hit), new Promise(r => setTimeout(r, 6000, hit))]); }
    return fresh.catch(async () => hit || (e.request.mode === "navigate" ? cache.match("cevrimdisi.html") : Response.error()));
  }));
});
