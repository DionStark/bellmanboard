/* BellmanBoard service worker: an offline page for the phone app,
 * empty Web Push and notification clicks.  Pages are never cached
 * (they hold live data).  A push carries no text at all: this worker
 * wakes and asks BellmanBoard, over the signed-in connection, what
 * the person's newest unread notification says. */
var CACHE = "bb-v6";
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
self.addEventListener("push", function (e) {
  var generic = (navigator.language || "").toLowerCase().indexOf("fr") === 0 ?
    "Vous avez une nouvelle notification." :
    "You have a new notification.";
  e.waitUntil(fetch("/push/alert", {
    credentials: "include", cache: "no-store"
  }).then(function (r) {
    return r.ok ? r.json() : null;
  }).catch(function () { return null; }).then(function (data) {
    var note = data && data.notification;
    /* userVisibleOnly means every push must show something, even if
     * the line was read on another device a second ago.  The tag is
     * the poller's own "bb", so push and an open app replace one
     * notification instead of stacking two. */
    return self.registration.showNotification("BellmanBoard", {
      body: note ? note.text : ((data && data.generic) || generic),
      tag: "bb",
      icon: "/assets/icon-192.png",
      badge: "/assets/icon-192.png",
      data: { link: note ? note.link : "/", id: note ? note.id : null }
    });
  }));
});
self.addEventListener("pushsubscriptionchange", function () {
  /* The browser may rotate a subscription.  Saving the new one needs
   * the page's CSRF token, so push.js reconciles it on the next entry;
   * a dead endpoint is also deleted by the server on 404/410. */
});
self.addEventListener("notificationclick", function (e) {
  e.notification.close();
  var link = (e.notification.data && e.notification.data.link) || "/";
  if (link.charAt(0) !== "/" || link.charAt(1) === "/") { link = "/"; }
  e.waitUntil(self.clients.matchAll({
    type: "window", includeUncontrolled: true
  }).then(function (list) {
    for (var i = 0; i < list.length; i++) {
      if ("focus" in list[i]) {
        if ("navigate" in list[i]) {
          return list[i].navigate(link).then(function (client) {
            return (client || list[i]).focus();
          }).catch(function () { return list[i].focus(); });
        }
        return list[i].focus();
      }
    }
    return self.clients.openWindow(link);
  }));
});
