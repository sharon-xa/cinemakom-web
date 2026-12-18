// Keeps the site's own files on the device, so it opens at once. The list and
// version come from `node tools/stamp.mjs`: run it before every upload.
const VERSION = '0cbdf1a60b96';
const FILES = ["./","index.html","manifest.webmanifest","css/app.css","js/api.js","js/app.js","js/i18n.js","js/old.js","js/pages.js","js/parse.js","js/player.js","js/store.js","js/ui.js","icons/apple-touch-icon.png","icons/down.svg","icons/icon-192.png","icons/icon-512.png","icons/mark-full.svg","icons/mark-small.svg","fonts/kufi.woff2","fonts/plex-ar-400.woff2","fonts/plex-ar-600.woff2","fonts/plex.woff2","fonts/shoulders.woff2"];

self.addEventListener('install', e => {
  e.waitUntil(caches.open('cinemakom-' + VERSION)
    .then(c => c.addAll(FILES.map(f => new Request(f, { cache: 'reload' }))))
    .then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k.indexOf('cinemakom-') === 0 && k !== 'cinemakom-' + VERSION).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  // Cinemana's answers, pictures and videos are the browser's own business.
  if (e.request.method !== 'GET' || url.origin !== location.origin) return;
  // Deep links use the same cached app shell as the home page.
  const request = e.request.mode === 'navigate' && !FILES.includes(url.pathname.slice(1)) ? '/' : e.request;
  e.respondWith(caches.match(request, { ignoreSearch: true }).then(hit => hit || fetch(e.request)));
});
