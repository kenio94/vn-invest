// Service worker: khung ứng dụng lưu sẵn (mở được khi mất mạng), dữ liệu lấy mạng trước rồi mới dùng bản lưu.
const V = "vninvest-__VERSION__";
const SHELL = ["./", "index.html", "manifest.webmanifest", "icon-192.png", "icon-512.png", "icon-180.png"];
self.addEventListener("install", e => { e.waitUntil(caches.open(V).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())); });
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== V).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const r = e.request;
  if (r.method !== "GET" || new URL(r.url).origin !== location.origin) return;
  const isData = /\.json(\?|$)/.test(r.url);
  e.respondWith(isData
    ? fetch(r).then(x => { const cp = x.clone(); caches.open(V).then(c => c.put(r, cp)); return x; }).catch(() => caches.match(r))
    : caches.match(r).then(m => m || fetch(r)));
});
