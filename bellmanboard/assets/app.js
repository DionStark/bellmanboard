/* BellmanBoard phone app (housekeepers and room checks).
 *
 * - photos: taken with the camera, made small on the phone (about
 *   1600 px, JPEG), kept in the phone until the server confirms it saved
 *   that photo's id; a retry never makes a duplicate; refused photos
 *   stay listed with the reason; nothing is lost silently;
 * - no connection: photos wait and go by themselves; buttons warn;
 * - fresh screen: every 30 s the app asks whether something changed
 *   (urgent room, a new room while waiting) and then vibrates, beeps,
 *   shows a notification and reloads.
 * No third-party code.  Loaded only on /hk and /inspect pages.
 */
(function () {
  "use strict";
  var DB = "bb-app", STORE = "queue", MAX = 1600, QUALITY = 0.72;
  var body = document.body;

  function t(key) { return body.getAttribute("data-t-" + key) || key; }

  function banner(text, kind) {
    var el = document.getElementById("bb-banner");
    if (!el) {
      el = document.createElement("div");
      el.id = "bb-banner";
      el.setAttribute("role", "status");
      var main = document.querySelector("main") || body;
      main.insertBefore(el, main.firstChild);
    }
    el.className = "flash " + (kind || "err");
    el.textContent = text;
    el.hidden = !text;
  }

  /* ---------------------------------------------------- IndexedDB */
  function db() {
    return new Promise(function (ok, fail) {
      var r = indexedDB.open(DB, 1);
      r.onupgradeneeded = function () {
        r.result.createObjectStore(STORE, { keyPath: "cid" });
      };
      r.onsuccess = function () { ok(r.result); };
      r.onerror = function () { fail(r.error); };
    });
  }
  function tx(mode, fn) {
    return db().then(function (d) {
      return new Promise(function (ok, fail) {
        var x = d.transaction(STORE, mode), s = x.objectStore(STORE);
        var out = fn(s);
        x.oncomplete = function () { ok(out && out.result !== undefined ? out.result : out); };
        x.onerror = function () { fail(x.error); };
      });
    });
  }
  function put(item) { return tx("readwrite", function (s) { s.put(item); }); }
  function del(cid) { return tx("readwrite", function (s) { s.delete(cid); }); }
  function all() { return tx("readonly", function (s) { return s.getAll(); }); }

  function uid() {
    var a = new Uint8Array(16);
    crypto.getRandomValues(a);
    return Array.prototype.map.call(a, function (b) {
      return ("0" + b.toString(16)).slice(-2);
    }).join("");
  }

  /* ------------------------------------------------ make it small */
  function shrink(file) {
    return new Promise(function (ok) {
      if (!file.type || file.type.indexOf("image/") !== 0) { ok(file); return; }
      var url = URL.createObjectURL(file), img = new Image();
      img.onload = function () {
        var w = img.naturalWidth, h = img.naturalHeight;
        var k = Math.min(1, MAX / Math.max(w, h));
        var c = document.createElement("canvas");
        c.width = Math.round(w * k); c.height = Math.round(h * k);
        c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
        URL.revokeObjectURL(url);
        c.toBlob(function (b) { ok(b && b.size < file.size ? b : file); },
                 "image/jpeg", QUALITY);
      };
      img.onerror = function () { URL.revokeObjectURL(url); ok(file); };
      img.src = url;
    });
  }

  /* --------------------------------------------- send the queue */
  /* A photo leaves the phone only when the server answers "saved" for
   * its client id.  Other answers:
   *   retry    - no connection / server busy: try again later (backoff)
   *   login    - the session ended: keep everything, ask to sign in
   *   csrf     - this page is older than the session: reload, then send
   *   rejected - final (file not accepted, room no longer hers): keep it
   *              in the list with the reason until she removes it.
   * Each photo remembers who took it (account, hotel), the room and the
   * step, so on a shared phone another person never sends it. */
  var me = body.getAttribute("data-account") || "";
  var hotel = body.getAttribute("data-hotel") || "";
  var sending = false, lastMessage = "";

  function csrfNow() {
    var el = document.querySelector("input[name=csrf]");
    return el ? el.value : "";
  }
  function sendOne(item) {
    var fd = new FormData();
    item.fields.forEach(function (f) {
      fd.append(f[0], f[0] === "csrf" ? csrfNow() : f[1]);
    });
    fd.append("client_id", item.cid);
    fd.append(item.field, item.blob, "photo.jpg");
    return fetch(item.action, { method: "POST", body: fd,
                                credentials: "same-origin",
                                headers: { "X-BB-Queue": "1" },
                                redirect: "manual" })
      .then(function (r) {
        if (r.type === "opaqueredirect") { return { status: "login" }; }
        return r.json().then(function (j) { return j; }, function () {
          return { status: r.status >= 500 ? "retry" :
                   r.status === 413 ? "rejected" : "retry",
                   message: r.status === 413 ? t("toolarge") : "" };
        });
      }, function () { return { status: "retry" }; });
  }
  function mine(item) {
    return !item.account || (item.account === me && item.hotel === hotel);
  }
  function backoff(tries) {
    return Math.min(10 * 60000, 15000 * Math.pow(2, Math.max(0, tries - 1)));
  }
  function withLock(fn) {
    if (navigator.locks && navigator.locks.request) {
      return navigator.locks.request("bb-photo-queue", fn);
    }
    return fn();
  }
  function flush(force) {
    if (sending || !me) { return Promise.resolve(); }
    sending = true;
    var stop = null, saved = 0;
    return withLock(function () {
      return all().then(function (items) {
        items.sort(function (a, b) { return a.at - b.at; });
        var now = Date.now();
        return items.reduce(function (p, item) {
          return p.then(function () {
            if (stop || !mine(item) || item.state === "rejected") { return; }
            if (!force && item.next && item.next > now) { return; }
            item.state = "sending";
            return sendOne(item).then(function (ans) {
              if (ans.status === "saved") {
                saved += 1;
                if (ans.message) { lastMessage = ans.message; }
                return del(item.cid);
              }
              if (ans.status === "rejected") {
                item.state = "rejected";
                item.reason = ans.message || t("rejected");
                return put(item);
              }
              if (ans.status === "login" || ans.status === "csrf") {
                stop = ans.status;
              }
              item.state = "waiting";
              item.tries = (item.tries || 0) + 1;
              item.next = Date.now() + backoff(item.tries);
              if (stop) { item.next = 0; }
              return put(item);
            });
          });
        }, Promise.resolve());
      });
    }).then(function () {
      sending = false;
      return all().then(function (left) { after(left, stop, saved); });
    }, function () { sending = false; });
  }
  function after(left, stop, saved) {
    var own = left.filter(mine), others = left.length - own.length;
    var waiting = own.filter(function (i) { return i.state !== "rejected"; });
    render(own, others);
    if (stop === "csrf") {
      var n = +(sessionStorage.getItem("bb-reload") || 0);
      if (n < 2) {
        sessionStorage.setItem("bb-reload", n + 1);
        location.reload();
        return;
      }
    } else {
      sessionStorage.removeItem("bb-reload");
    }
    if (stop === "login") {
      banner(t("signin").replace("%d", waiting.length));
      return;
    }
    if (waiting.length) {
      banner(t("unsent").replace("%d", waiting.length));
      setTimeout(flush, 15000);
    } else if (saved && !own.length) {
      banner(lastMessage || t("sent"), "ok");
      setTimeout(function () { location.href = location.pathname; }, 600);
    } else if (!own.length) {
      banner("");
    } else {
      banner(t("refusedNote").replace("%d", own.length));
    }
  }

  /* the list of photos still on the phone, under the room screen */
  function render(own, others) {
    var box = document.getElementById("bb-queue");
    if (!box) {
      box = document.createElement("div");
      box.id = "bb-queue";
      var main = document.querySelector("main") || body;
      main.appendChild(box);
    }
    box.innerHTML = "";
    if (!own.length && !others) { box.hidden = true; return; }
    box.hidden = false;
    box.className = "card pad";
    var h = document.createElement("div");
    h.className = "muted small";
    h.textContent = t("onphone");
    box.appendChild(h);
    own.forEach(function (item) {
      var row = document.createElement("div");
      row.className = "qrow";
      row.setAttribute("data-cid", item.cid);
      row.setAttribute("data-state", item.state || "waiting");
      var img = document.createElement("img");
      try { img.src = URL.createObjectURL(item.blob); } catch (e) { /**/ }
      img.alt = "";
      var txt = document.createElement("div");
      txt.className = "qtxt";
      var what = (item.label || "") + (item.step ? " · " + item.step : "");
      var st = item.state === "rejected"
        ? t("rejected") + ": " + (item.reason || "")
        : item.state === "sending" ? t("sending") : t("waiting");
      txt.textContent = what + " — " + st;
      row.appendChild(img);
      row.appendChild(txt);
      if (item.state === "rejected") {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "btn sm";
        b.textContent = t("remove");
        b.addEventListener("click", function () {
          del(item.cid).then(function () { return all(); })
            .then(function (left) { after(left, null, 0); });
        });
        row.appendChild(b);
      }
      box.appendChild(row);
    });
    if (others) {
      var o = document.createElement("div");
      o.className = "muted small";
      o.textContent = t("others").replace("%d", others);
      box.appendChild(o);
    }
  }

  function hookPhotoForm(form) {
    form.addEventListener("submit", function (ev) {
      var inputs = form.querySelectorAll("input[type=file]");
      var files = [];
      inputs.forEach(function (i) {
        Array.prototype.forEach.call(i.files || [], function (f) {
          files.push([i.name, f]);
        });
      });
      if (!files.length || !window.indexedDB || !me) { return; }
      ev.preventDefault();
      var fields = [];
      Array.prototype.forEach.call(form.elements, function (el) {
        if (el.name && el.type !== "file" && el.type !== "submit") {
          fields.push([el.name, el.value]);
        }
      });
      banner(t("sending"), "ok");
      var now = Date.now();
      Promise.all(files.map(function (pair, i) {
        return shrink(pair[1]).then(function (blob) {
          return put({ cid: uid(), at: now + i, action: form.action,
                       field: pair[0], fields: fields, blob: blob,
                       account: me, hotel: hotel,
                       label: form.getAttribute("data-label") || "",
                       step: form.getAttribute("data-step") || "",
                       state: "waiting", tries: 0 });
        });
      })).then(function () {
        inputs.forEach(function (i) { i.value = ""; });
        return flush(true);
      }, function () { form.submit(); });
    });
    var input = form.querySelector("input[type=file]");
    if (input && form.hasAttribute("data-autosend")) {
      input.addEventListener("change", function () {
        if (input.files && input.files.length) {
          if (form.requestSubmit) { form.requestSubmit(); }
          else { form.dispatchEvent(new Event("submit", { cancelable: true })); }
        }
      });
    }
  }

  /* -------------------------------------------- offline buttons */
  function hookForm(form) {
    form.addEventListener("submit", function (ev) {
      if (navigator.onLine === false) {
        ev.preventDefault();
        banner(t("offline"));
      }
    });
  }

  /* ------------------------------------------------- keep fresh */
  function beep() {
    try {
      var C = window.AudioContext || window.webkitAudioContext;
      var a = new C(), o = a.createOscillator(), g = a.createGain();
      o.frequency.value = 880; o.connect(g); g.connect(a.destination);
      g.gain.value = 0.15; o.start(); o.stop(a.currentTime + 0.35);
    } catch (e) { /* no sound */ }
  }
  function notify(text) {
    if (navigator.vibrate) { navigator.vibrate([300, 150, 300]); }
    beep();
    if (window.Notification && Notification.permission === "granted" &&
        navigator.serviceWorker && navigator.serviceWorker.ready) {
      navigator.serviceWorker.ready.then(function (reg) {
        reg.showNotification("BellmanBoard", { body: text, tag: "bb",
                                               icon: "/assets/icon-192.png" });
      });
    }
  }
  function poll() {
    var sig = body.getAttribute("data-sig");
    var url = body.getAttribute("data-poll");
    if (!sig || !url) { return; }
    setInterval(function () {
      if (document.hidden && !navigator.serviceWorker) { return; }
      if (sending || (document.activeElement &&
                      document.activeElement.tagName === "INPUT")) { return; }
      fetch(url, { credentials: "same-origin", cache: "no-store" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (s) {
          if (s && s.sig && s.sig !== sig) {
            if (s.alert) { notify(s.alert); }
            setTimeout(function () { location.reload(); }, s.alert ? 900 : 0);
          }
        }, function () { /* offline: try again later */ });
    }, 30000);
  }

  /* -------------------------------------------- notifications */
  function askNotify() {
    var b = document.getElementById("bb-allow-notify");
    if (!b || !window.Notification || Notification.permission !== "default") {
      if (b) { b.hidden = true; }
      return;
    }
    b.hidden = false;
    b.addEventListener("click", function () {
      Notification.requestPermission().then(function () { b.hidden = true; });
    });
  }

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js")
      .catch(function () { /* fine without it */ });
  }
  /* -------------------------------------------- location at Start */
  function hookGeo(form) {
    form.addEventListener("submit", function (ev) {
      if (form.getAttribute("data-geo-done")) { return; }
      ev.preventDefault();
      function go(fields) {
        Object.keys(fields).forEach(function (k) {
          var i = document.createElement("input");
          i.type = "hidden"; i.name = k; i.value = fields[k];
          form.appendChild(i);
        });
        form.setAttribute("data-geo-done", "1");
        form.submit();
      }
      if (!navigator.geolocation) { go({ geo: "none" }); return; }
      banner(t("locating"), "ok");
      navigator.geolocation.getCurrentPosition(function (p) {
        go({ lat: p.coords.latitude, lng: p.coords.longitude,
             acc: Math.round(p.coords.accuracy || 0) });
      }, function (e) {
        go({ geo: e && e.code === 1 ? "denied" : "none" });
      }, { enableHighAccuracy: true, timeout: 12000, maximumAge: 0 });
    });
  }
  document.querySelectorAll("form[data-geo]").forEach(hookGeo);
  document.querySelectorAll("form[data-photos]").forEach(hookPhotoForm);
  document.querySelectorAll("form:not([data-photos]):not([data-geo])")
    .forEach(hookForm);
  window.addEventListener("online", function () { flush(true); });
  if (window.indexedDB) { flush(true); }
  poll();
  askNotify();
})();
