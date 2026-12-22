/* Pipsphere phone page service worker: only for Android's share sheet (manifest share_target). A shared file is parked
   in a cache and the page uploads it with the phone's key - the worker never sees the key. */
const SHELL = "pip-shell-v2";
const FILES = ["/phone/", "/phone/phone.js", "/phone/manifest.webmanifest", "/phone/icon.svg", "/phone/figtree.woff2"];
self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(FILES)).catch(() => undefined).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method === "GET" && url.origin === location.origin && FILES.includes(url.pathname)) {
    // the page itself: fresh when the PC answers, the saved copy when it moved (the page then finds it by name)
    e.respondWith(fetch(e.request).then((r) => {
      const copy = r.clone();
      caches.open(SHELL).then((c) => c.put(e.request, copy));
      return r;
    }).catch(() => caches.match(e.request)));
    return;
  }
  if (e.request.method !== "POST" || url.pathname !== "/phone/share") return;
  e.respondWith((async () => {
    const form = await e.request.formData();
    const file = form.get("audio");
    if (file && typeof file !== "string") {
      const cache = await caches.open("pip-share");
      await cache.put("/phone/shared-file", new Response(file, { headers: { "content-type": file.type || "application/octet-stream",
                                                                         "x-name": file.name || "shared.m4a" } }));
    }
    return Response.redirect("/phone/?shared=1", 303);
  })());
});
