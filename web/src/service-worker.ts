import { version } from '$service-worker';

/* Fact Spreader app shell. API and check traffic is never cached. */
// SvelteKit generates a fresh version for every build. Including it in the cache name
// makes the next build install a new worker, and the activate hook then drops every old
// shell entry. A fixed cache name kept serving pre-rebuild modules and their stale import
// graph (the fs-shell-v1 incident).
const CACHE = `fs-shell-${version}`;
const SHELL = ['/', '/manifest.webmanifest', '/icons/icon-192.png'];
const worker = self as unknown as ServiceWorkerGlobalScope;

worker.addEventListener('install', (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.addAll(SHELL))
      .then(() => worker.skipWaiting()),
  );
});

worker.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
      .then(() => worker.clients.claim()),
  );
});

worker.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== worker.location.origin) return;
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/v1/')) return;
  // The handbook is a separate static site; never answer it with the cached app shell.
  if (url.pathname === '/handbook' || url.pathname.startsWith('/handbook/')) return;

  if (request.mode === 'navigate') {
    event.respondWith(
      fetch(request).catch(async () => {
        const cache = await caches.open(CACHE);
        return (await cache.match('/')) ?? Response.error();
      }),
    );
    return;
  }

  if (!['script', 'style', 'image', 'font', 'manifest'].includes(request.destination)) return;
  // Network-first: after a deploy an open page or its cached import graph may still name
  // chunks from the previous build. Cache-first served the old module forever; fetching
  // first gets the current build, while the cache remains only an offline fallback.
  event.respondWith(
    caches.open(CACHE).then(async (cache) => {
      try {
        const response = await fetch(request);
        if (response.ok) await cache.put(request, response.clone());
        return response;
      } catch {
        return (await cache.match(request)) ?? Response.error();
      }
    }),
  );
});
