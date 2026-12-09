// BellmanBoard TV board: refresh every 30 s without reloading the page,
// say so when the connection is lost, full screen, night mode.
(function () {
  "use strict";
  var live = document.getElementById("tv-live");
  var state = document.getElementById("tv-state");
  var clockEl = document.getElementById("tv-clock");
  var body = document.querySelector(".tv-body");
  var tz = body.getAttribute("data-hotel-tz") || undefined;
  var lastOk = new Date();
  var manualNight = null;

  function hm(d) {
    try {
      return d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit",
                                       timeZone: tz});
    } catch (e) {
      return d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
    }
  }
  function hotelHour() {
    try {
      return parseInt(new Intl.DateTimeFormat("en-GB", {hour: "2-digit",
        hourCycle: "h23", timeZone: tz}).format(new Date()), 10);
    } catch (e) { return new Date().getHours(); }
  }
  function show(kind) {
    var text = state.getAttribute("data-" + kind) || "";
    state.textContent = text.replace("%s", hm(lastOk));
    state.className = "tv-state " + kind;
  }
  function night() {
    var on = manualNight;
    if (on === null) { var h = hotelHour(); on = h >= 22 || h < 6; }
    document.body.classList.toggle("night", on);
  }
  function tick() {
    clockEl.textContent = hm(new Date());
    night();
  }
  function refresh() {
    fetch("/rooms/tv?part=1", {credentials: "same-origin",
                               cache: "no-store", redirect: "manual"})
      .then(function (r) {
        if (r.type === "opaqueredirect" || r.status === 401 ||
            r.status === 403 || r.redirected) { show("login"); return; }
        if (!r.ok) { throw new Error(r.status); }
        return r.text().then(function (html) {
          live.innerHTML = html;
          lastOk = new Date();
          show("ok");
        });
      })
      .catch(function () { show("off"); });
  }
  try {
    var saved = window.localStorage.getItem("bb-tv-night");
    if (saved === "1") { manualNight = true; }
    if (saved === "0") { manualNight = false; }
  } catch (e) { /* storage may be off */ }

  document.getElementById("tv-full").addEventListener("click", function () {
    var el = document.documentElement;
    if (document.fullscreenElement) { document.exitFullscreen(); }
    else if (el.requestFullscreen) { el.requestFullscreen(); }
  });
  document.getElementById("tv-night").addEventListener("click", function () {
    var now = document.body.classList.contains("night");
    manualNight = !now;
    try { window.localStorage.setItem("bb-tv-night", manualNight ? "1" : "0"); }
    catch (e) { /* ignore */ }
    night();
  });
  document.addEventListener("fullscreenchange", function () {
    document.body.classList.toggle("is-full", !!document.fullscreenElement);
  });
  if (window.opener || window.name === "bellman-tv") {
    var exit = document.getElementById("tv-exit");
    exit.addEventListener("click", function (ev) {
      ev.preventDefault(); window.close();
    });
  }
  show("ok");
  tick();
  setInterval(tick, 15000);
  setInterval(refresh, 30000);
}());
