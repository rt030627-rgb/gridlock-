/* GridLock Web demo — boot overlay, web banner and slow-pitch notice (v0.5.9).
 *
 * Loaded BEFORE app.js: sets window.__GRIDLOCK_WEB_MODE__ = true and wires the
 * first-load overlay (download size / local-only message, all 4 languages)
 * to window.__GL_WEB__.onStatus.  app.js then starts in web mode and calls
 * window.__GL_WEB__.request(...) instead of fetch().
 */
"use strict";
window.__GRIDLOCK_WEB_MODE__ = true;

(function () {
  var I18N = window.GL_I18N;
  var REPO = (window.GL_WEB_CONFIG && window.GL_WEB_CONFIG.repo) || "rt030627-rgb/gridlock-";
  function lang() {
    try {
      var saved = localStorage.getItem("gl_lang");
      if (saved && I18N.DICTS[saved]) return saved;
    } catch (e) { /* ignore */ }
    var nav = (navigator.languages && navigator.languages[0]) || navigator.language || "en";
    return I18N.detectLang(nav);
  }
  function t(key) {
    var d = I18N.DICTS[lang()] || I18N.DICTS.en;
    return d[key] !== undefined ? d[key] : (I18N.DICTS.en[key] || key);
  }
  function $(id) { return document.getElementById(id); }

  function paintStatic() {
    var title = $("web-boot-title"), size = $("web-boot-size"), hint = $("web-boot-hint");
    if (title) title.textContent = t("web.loadTitle");
    if (size) size.textContent = t("web.loadSize");
    if (hint) hint.textContent = t("web.loadHint");
    var bt = $("web-banner-text"), dl = $("web-desktop-link"), dm = $("web-banner-dismiss");
    if (bt) bt.textContent = t("web.bannerText");
    if (dl) { dl.textContent = t("web.desktopLink"); dl.href = "https://github.com/" + REPO + "/releases"; }
    if (dm) dm.textContent = t("web.bannerDismiss");
    var bb = $("web-banner");
    if (bb) {
      var dismissed = false;
      try { dismissed = sessionStorage.getItem("gl_web_banner") === "1"; } catch (e) { /* ignore */ }
      bb.hidden = dismissed;
    }
  }
  paintStatic();
  document.addEventListener("DOMContentLoaded", paintStatic);
  document.addEventListener("change", function (e) {
    if (e && e.target && e.target.id === "lang-select") paintStatic();
  });

  function setPct(pct) {
    var p = $("web-boot-pct"), b = $("web-boot-bar");
    if (p) p.textContent = Math.round(pct || 0) + "%";
    if (b) b.style.width = Math.max(0, Math.min(100, pct || 0)) + "%";
  }
  function hideBoot() {
    var el = $("web-boot");
    if (el) el.hidden = true;
  }

  window.addEventListener("DOMContentLoaded", function () {
    var dm = $("web-banner-dismiss");
    if (dm) dm.addEventListener("click", function () {
      var bb = $("web-banner");
      if (bb) bb.hidden = true;
      try { sessionStorage.setItem("gl_web_banner", "1"); } catch (e) { /* ignore */ }
    });
    var w = window.__GL_WEB__;
    if (!w) return;
    w.onStatus(function (s) {
      if (s.phase === "ready") { setPct(100); hideBoot(); return; }
      if (s.phase === "error") {
        var err = $("web-boot-err");
        if (err) { err.hidden = false; err.textContent = String(s.msg || "error"); }
        return;
      }
      setPct(s.pct || 0);
    });
  });
})();
