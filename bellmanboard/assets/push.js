/* BellmanBoard Web Push (owner, 10.12).
 *
 * One friendly card on the first entry on this device, whatever the
 * person chooses, and never again.  After that only the switch in
 * Account/Profile.  A person who had already allowed the old local
 * notifications is subscribed quietly; a person who turned push off
 * by hand is never subscribed behind their back.
 *
 * On an iPhone in an ordinary Safari tab PushManager does not exist:
 * no dead button is shown, the existing Add to Home Screen tip is the
 * one hint, and the installed app gets the ordinary card.
 */
(function () {
  "use strict";
  var first = document.getElementById("bb-push-first");
  var settings = document.getElementById("bb-push-settings");
  var root = settings || first;
  if (!root) { return; }
  var account = root.getAttribute("data-account") || "";
  var ASKED = "bb-push-asked:" + account;
  var OFF = "bb-push-off:" + account;

  function t(key) { return root.getAttribute("data-t-" + key) || key; }
  function get(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
  }
  function set(key, value) {
    try {
      if (value) { window.localStorage.setItem(key, value); }
      else { window.localStorage.removeItem(key); }
    } catch (e) { /* private mode: the browser permission still rules */ }
  }
  function supported() {
    return window.isSecureContext && "serviceWorker" in navigator &&
      "PushManager" in window && "Notification" in window;
  }
  function ios() {
    return /iPhone|iPad|iPod/.test(navigator.userAgent) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  }
  function bytes(text) {
    var padded = text + "===".slice((text.length + 3) % 4);
    var raw = window.atob(padded.replace(/-/g, "+").replace(/_/g, "/"));
    var out = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i++) { out[i] = raw.charCodeAt(i); }
    return out;
  }
  function sameKey(subscription, wanted) {
    var have = subscription.options && subscription.options.applicationServerKey;
    if (!have) { return true; }
    have = new Uint8Array(have);
    if (have.length !== wanted.length) { return false; }
    for (var i = 0; i < have.length; i++) {
      if (have[i] !== wanted[i]) { return false; }
    }
    return true;
  }
  function post(path, fields) {
    fields.csrf = root.getAttribute("data-csrf") || "";
    return fetch(path, {
      method: "POST", credentials: "same-origin", cache: "no-store",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams(fields).toString()
    }).then(function (r) {
      if (!r.ok) { throw new Error("push " + r.status); }
      return r.json();
    });
  }
  function registration() {
    return navigator.serviceWorker.register("/sw.js").then(function () {
      return navigator.serviceWorker.ready;
    });
  }
  function current() {
    return registration().then(function (reg) {
      return reg.pushManager.getSubscription();
    });
  }
  function ensure() {
    return Promise.all([
      registration(),
      fetch("/push/config", { credentials: "same-origin", cache: "no-store" })
        .then(function (r) { return r.json(); })
    ]).then(function (pair) {
      var reg = pair[0], key = bytes(pair[1].publicKey || "");
      if (!key.length) { throw new Error("no push key"); }
      return reg.pushManager.getSubscription().then(function (old) {
        if (old && sameKey(old, key)) { return old; }
        var gone = old ? old.unsubscribe() : Promise.resolve(true);
        return gone.then(function () {
          return reg.pushManager.subscribe({
            userVisibleOnly: true, applicationServerKey: key
          });
        });
      });
    }).then(function (subscription) {
      var data = subscription.toJSON();
      return post("/push/subscribe", {
        endpoint: data.endpoint || "",
        p256dh: (data.keys && data.keys.p256dh) || "",
        auth: (data.keys && data.keys.auth) || ""
      }).then(function () { return subscription; });
    });
  }
  function disable() {
    return current().then(function (subscription) {
      if (!subscription) { return null; }
      return post("/push/unsubscribe", { endpoint: subscription.endpoint })
        .then(function () { return subscription.unsubscribe(); });
    });
  }

  var status = settings && settings.querySelector("[data-push-status]");
  var toggle = settings && settings.querySelector("[data-push-toggle]");
  function show(text, button, enabled) {
    if (!settings) { return; }
    status.textContent = text;
    toggle.textContent = button;
    toggle.disabled = !enabled;
  }
  function refresh() {
    if (!settings) { return Promise.resolve(); }
    if (!supported()) {
      show(ios() ? t("ios") : t("unsupported"), t("turn-on"), false);
      return Promise.resolve();
    }
    if (Notification.permission === "denied") {
      show(t("blocked"), t("turn-on"), false);
      return Promise.resolve();
    }
    return current().then(function (subscription) {
      var on = !!subscription && Notification.permission === "granted" &&
        !get(OFF);
      show(on ? t("on") : t("off"), on ? t("turn-off") : t("turn-on"), true);
      toggle.setAttribute("data-on", on ? "1" : "");
    }).catch(function () { show(t("failed"), t("turn-on"), true); });
  }
  if (toggle) {
    toggle.addEventListener("click", function () {
      var turningOff = toggle.getAttribute("data-on") === "1";
      show(t("working"), t("working"), false);
      if (turningOff) {
        set(OFF, "1"); set(ASKED, "1");
        disable().then(refresh, function () {
          show(t("failed"), t("turn-off"), true);
        });
        return;
      }
      set(ASKED, "1"); set(OFF, "");
      /* The system prompt must stay inside the person's tap, iOS
       * especially: ask first, fetch the key afterwards. */
      Notification.requestPermission().then(function (permission) {
        if (permission !== "granted") { return refresh(); }
        return ensure().then(refresh);
      }).catch(function () { show(t("failed"), t("turn-on"), true); });
    });
  }

  if (!supported()) {
    if (first) { first.hidden = true; }
    refresh();
    return;
  }
  if (Notification.permission === "granted" && !get(OFF)) {
    set(ASKED, "1");
    ensure().then(refresh, refresh);
    return;
  }
  if (Notification.permission === "denied") { set(ASKED, "1"); }
  refresh();
  if (!first || settings || get(ASKED) || get(OFF) ||
      Notification.permission !== "default") { return; }
  first.hidden = false;
  first.querySelector("[data-push-later]").addEventListener("click", function () {
    set(ASKED, "1");
    first.hidden = true;
  });
  first.querySelector("[data-push-enable]").addEventListener("click", function () {
    set(ASKED, "1"); set(OFF, "");
    first.hidden = true;
    Notification.requestPermission().then(function (permission) {
      if (permission === "granted") { return ensure(); }
    }).catch(function () { /* Account keeps the manual switch */ });
  });
})();
