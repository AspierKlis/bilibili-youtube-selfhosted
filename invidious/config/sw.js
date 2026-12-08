// Calm passthrough Service Worker for iOS Standalone PWA stability.
// Clears any stale caches on activation without unregistering or forcing client.navigate()
// (which caused iOS WebKit cold-start black screens mid-hydration).
self.addEventListener('install', () => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.map((k) => caches.delete(k))))
      .catch(() => {})
      .then(() => self.clients.claim())
  );
});
