/* Offline cache for the café menu.
   Bump VERSION whenever you change prices or files so phones fetch the new copy. */
const VERSION = "menu-v1";
const FILES = [
  "./",
  "index.html",
  "manifest.webmanifest",
  "img/iced-layered.webp",
  "img/iced-light.webp",
  "img/iced-trio.webp",
  "img/icon-192.png",
  "img/icon-512.png",
  "img/mug-latte.webp",
  "fonts/ArefRuqaa-400-arabic.woff2",
  "fonts/ArefRuqaa-400-latin.woff2",
  "fonts/ArefRuqaa-700-arabic.woff2",
  "fonts/ArefRuqaa-700-latin.woff2",
  "fonts/NotoNaskhArabic-500-arabic.woff2",
  "fonts/NotoNaskhArabic-500-latin.woff2",
  "fonts/ReemKufi-500-arabic.woff2",
  "fonts/ReemKufi-500-latin.woff2",
  "fonts/fonts.css",
];
self.addEventListener("install", e => {
  e.waitUntil(caches.open(VERSION).then(c => c.addAll(FILES)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== VERSION).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
/* network first (so price updates show up), cache when offline */
self.addEventListener("fetch", e => {
  if(e.request.method !== "GET") return;
  e.respondWith(
    fetch(e.request).then(r => {
      if(r.ok && new URL(e.request.url).origin === location.origin){
        const copy = r.clone(); caches.open(VERSION).then(c => c.put(e.request, copy));
      }
      return r;
    }).catch(() => caches.match(e.request, {ignoreSearch:true}).then(r => r || caches.match("index.html")))
  );
});
