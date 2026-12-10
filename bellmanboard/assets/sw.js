/* BellmanBoard service worker: an offline page for the phone app and
 * notification clicks.  Pages are never cached (they hold live data). */
var CACHE = "bb-v5";
var OFFLINE = "/hk/offline";
self.addEventListener("install", function (e) {
  e.waitUntil(caches.open(CACHE).then(function (c) {
    return c.addAll([OFFLINE, "/assets/app.js", "/assets/icon-192.png"]);
  }));
  self.skipWaiting();
});
self.addEventListener("activate", function (e) {
  e.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (k) { return k !== CACHE; })
      .map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});
self.addEventListener("fetch", function (e) {
  var r = e.request;
  if (r.method !== "GET" || r.mode !== "navigate") { return; }
  var path = new URL(r.url).pathname;
  if (path.indexOf("/hk") !== 0 && path.indexOf("/inspect") !== 0 &&
      path.indexOf("/fix") !== 0 && path !== "/m" &&
      path.indexOf("/m/") !== 0) { return; }
  e.respondWith(fetch(r).catch(function () {
    return caches.match(OFFLINE);
  }));
});
self.addEventListener("notificationclick", function (e) {
  e.notification.close();
  e.waitUntil(self.clients.matchAll({ type: "window" }).then(function (list) {
    for (var i = 0; i < list.length; i++) {
      if ("focus" in list[i]) { return list[i].focus(); }
    }
    return self.clients.openWindow("/");
  }));
});
