/* GridLock Studio — vanilla JS, no framework, no external resources. */
(function () {
  "use strict";

  const state = {
    pid: null,
    revision: 1,
    mode: "snap",
    view: "split",
    splitRatio: 0.5,
    zoom: 1,
    panX: 0,
    panY: 0,
    checker: "light",
    draggingPan: false,
    draggingSplit: false,
    result: null,        // last payload from server
    idx: null,           // Uint8Array rows*cols
    cols: 0, rows: 0,
    palette: [],         // hex list (index 0 = transparent, palette[i] maps idx i+1)
    paletteEdited: false,
    atlasPaletteMode: "shared",   // v2.0 Step 2: sheet ZIP palette mode
    mixelDismissed: false,        // v0.6.5: mixed pixel size banner dismissed
    // v2.0 Step 4: Parts Split (Beta) — a proposal lives beside the 1x result
    parts: null,            // last payload from /frames/{fid}/parts
    partsPartMap: null,     // Uint8Array rows*cols (0 = transparent)
    partsFid: null,
    partsHidden: new Set(),
    partsSelected: new Set(),
    partsActive: 1,
    partsHover: 0,           // v0.6.5: part under the cursor (no selection -> hover tint)
    partsNewTarget: false,
    partsBrushOn: false,
    partsBrushSize: 2,
    partsOverlay: null,     // cached overlay canvas
    partsStroke: null,
    partsHoverCell: null,    // v0.6.5: cell under the brush cursor (hover probe)
    partsStrokeCanvas: null, // v0.6.5: live preview of the brush stroke
    partsLineOn: false,      // v0.6.5: draw-a-line split tool
    partsLinePts: null,      // [[c,r], ...] while dragging
    partsLineCanvas: null,   // live preview of the drawn line
    partsBusy: false,        // v0.6.5: proposal request in flight
    partsBusyMsg: "",
    paletteLockApplied: false,     // v2.0 Step 2: palette lock was applied to this sheet
    before: null,        // HTMLImageElement of source
    beforeURL: null,
    imgW: 0, imgH: 0,
    candidates: [],
    selectedCandidate: 0,
    ambiguous: false,
    bannerDismissed: false,
    // v0.5.5: A0 HITL suggestions of the active frame
    a0Suggestions: [],
    hitlUndo: 0,
    hitlApplied: [],
    manual: null,          // v0.3.0: {kind:"grid",cols,rows} | {kind:"pitch",pitch_x,pitch_y}
    phaseDx: 0, phaseDy: 0,
    orphanDe: 0.15,
    targetSize: 64,
    dither: false,
    outline: "none",
    paletteSize: "auto",
    maskOn: false,
    bgRemove: "auto",     // v0.5.7: "auto" = remove background, "off" = keep opaque
    wandOn: false,        // v0.5.7: one-click background eraser mode
    pickedIdx: null,      // v0.5.8: palette index picked on the After canvas (0 = transparent)
    pickCanvas: null,     // v0.5.8: offscreen clean copy of the After result for pixel sampling
    mask: new Set(),
    maskTimer: null,
    undo: [],
    redo: [],
    busy: false,
    previewTimer: null,
    previewAbort: null,
    pendingPreview: false,
    uploading: false,
    loadingCount: 0,
    // v0.3.0 Step 3: multi-frame sheet
    sheetFrames: [],
    activeFid: "0",
    lockJobId: null,
    lockTimer: null,
    lockBusy: false,
    // v0.4.0: loading overlay + frame-switch sequence guard
    loadJob: null,
    loadPoll: null,
    frameSeq: 0,
    // v0.4.1: per-frame UI state (undo/redo, palette, manual grid, phase, mode...)
    frameStates: {},
    previewSeq: 0,
    // v0.4.2: held File for the one-click "Pixelize로 바로 열기" retry (null otherwise)
    pendingFile: null,
    pendingName: null,
    pendingToast: null,
    // v0.4.5: held files for the "+ Add frame" E_HIGH_RES_SNAP → Pixelize retry
    pendingAddFiles: null,
    pendingAddNames: null,
    // v0.5.6: high-res Snap upload auto-switched to Pixelize — banner + retry
    autoPz: null,
    lang: "en",
  };

  function newJobId() {
    return "c" + Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);
  }

  const $ = function (id) { return document.getElementById(id); };
  // read-only view of the studio state for headless E2E checks
  window.__gl = state;

  // ---- v0.5.9: transport adapter (desktop HTTP vs web/Pyodide worker) ------
  // Desktop / local server: plain window.fetch, byte-identical to v0.5.8.
  // Web mode (window.__GRIDLOCK_WEB_MODE__ = true): every /api/... call goes
  // to the Pyodide Web Worker (window.__GL_WEB__) and comes back as a
  // fetch-Response-like object (ok, status, json(), blob(), headers.get).
  function webFetch(path, opts) {
    const w = window.__GL_WEB__;
    if (!w) return Promise.reject(new Error("web worker not ready"));
    return w.request(path, opts || {});
  }
  function apiFetch(path, opts) {
    if (window.__GRIDLOCK_WEB_MODE__) return webFetch(path, opts);
    return fetch(path, opts);
  }
  // v0.5.9 hotfix: in the web demo, normalize any non-PNG image the browser
  // can decode (JPEG / WebP / AVIF / GIF frame ...) to lossless PNG bytes via
  // createImageBitmap before it reaches Pyodide.  Pillow's WebAssembly codecs
  // are a subset of the browser's, so this makes every browser-supported
  // image upload reliably.  Returns the original blob when it is already PNG
  // or when the browser cannot decode it (the worker then reports the error).
  async function toPngBlobIfNeeded(blob) {
    if (!blob) return blob;
    const t = (blob.type || "").toLowerCase();
    const nm = (blob.name || "").toLowerCase();
    if (t === "image/png" || (!t && /\.png$/.test(nm))) return blob;
    try {
      if (typeof createImageBitmap !== "function") return blob;
      const bmp = await createImageBitmap(blob);
      const w = bmp.width, h = bmp.height;
      let outBlob = null;
      if (typeof OffscreenCanvas === "function") {
        const oc = new OffscreenCanvas(w, h);
        const ctx = oc.getContext("2d");
        if (!ctx) return blob;
        ctx.drawImage(bmp, 0, 0);
        if (bmp.close) bmp.close();
        outBlob = await oc.convertToBlob({ type: "image/png" });
      } else {
        const cv = document.createElement("canvas");
        cv.width = w; cv.height = h;
        const ctx = cv.getContext("2d");
        if (!ctx) return blob;
        ctx.drawImage(bmp, 0, 0);
        if (bmp.close) bmp.close();
        outBlob = await new Promise(function (res) { cv.toBlob(res, "image/png"); });
      }
      if (outBlob && outBlob.size > 0) return outBlob;
    } catch (e) { /* fall through: let the worker try the original bytes */ }
    return blob;
  }
  async function uploadFileToWorker(url, blob, filename) {
    // asked in web mode: hand the File to the worker (it lives in the page,
    // not in the worker) so the body is a plain Uint8Array over postMessage.
    const src = await toPngBlobIfNeeded(blob);
    const buf = await src.arrayBuffer();
    return apiFetch(url, { method: "POST", body: buf, webFileName: filename || blob.name || "upload.png" });
  }

  // ---- v0.4.5: i18n (EN / KO / JA / ZH, see js/i18n.js) -------------------
  const I18N = window.GL_I18N;
  const LANG_KEY = "gl_lang";
  function initialLang() {
    let saved = null;
    try { saved = localStorage.getItem(LANG_KEY); } catch (e) { /* ignore */ }
    if (saved && I18N.DICTS[saved]) return saved;
    const nav = (navigator.languages && navigator.languages[0]) || navigator.language || "en";
    return I18N.detectLang(nav);
  }
  state.lang = initialLang();
  function t(key, params) {
    const d = I18N.DICTS[state.lang] || I18N.DICTS.en;
    let str = d[key];
    if (str === undefined) str = I18N.DICTS.en[key];
    if (str === undefined) return key;
    return I18N.format(str, params);
  }
  function errText(j, status) {
    const code = (j && j.error_code) || "";
    if (code && I18N.DICTS.en["err." + code] !== undefined) return t("err." + code);
    return (j && j.message) || (status !== undefined && status !== null ? String(status) : "error");
  }
  function stepLabel(step) {
    return I18N.DICTS.en["step." + step] !== undefined ? t("step." + step) : step;
  }
  function applyStaticI18n() {
    document.documentElement.lang = state.lang;
    document.querySelectorAll("[data-i18n]").forEach(function (el) {
      el.textContent = t(el.getAttribute("data-i18n"));
    });
    document.querySelectorAll("[data-i18n-title]").forEach(function (el) {
      el.title = t(el.getAttribute("data-i18n-title"));
      if (el.classList.contains("hint") && !el.dataset.helpBound) {
        // v2.5 round 15: the visible hint is one line; the full text is in the
        // tooltip (title) and a click shows it as a toast.
        el.dataset.helpBound = "1";
        el.addEventListener("click", function () { toast(el.title, false, {sticky: true}); });
      }
    });
    document.querySelectorAll("[data-i18n-aria]").forEach(function (el) {
      el.setAttribute("aria-label", t(el.getAttribute("data-i18n-aria")));
    });
    const sel = $("lang-select");
    if (sel) sel.value = state.lang;
    const stg = $("stage");
    if (stg) stg.setAttribute("data-dropmsg", t("drop.replace"));
  }
  // v0.4.5: the overlay stores its step key so a language switch re-labels it
  let loadStepSpec = null;
  function setLang(lang) {
    if (!I18N.DICTS[lang]) return;
    state.lang = lang;
    try { localStorage.setItem(LANG_KEY, lang); } catch (e) { /* ignore */ }
    applyStaticI18n();
    if (loadStepSpec) {
      const el = $("load-step");
      if (el) el.textContent = stepLabel(loadStepSpec);
    }
    if (state.result) { updateStatusBadge(); renderCandidates(); renderPalette(); renderInfo(); renderHitlBanner(); }
    else setBadge(t("badge.idle"), "muted");
    renderAutoPzBanner();
    renderBgRemoveToggle();
    updateManualUi();
    updateTargetSizeMax();
    renderFilmstrip();
    renderAtlasHint();
    renderPartsList();
    renderFaceSlots();
  }

  let toastTimer = null;
  // v0.4.2: release the held File as soon as the toast goes away
  function clearPendingFile() {
    state.pendingFile = null;
    state.pendingName = null;
    state.pendingAddFiles = null;
    state.pendingAddNames = null;
  }
  function hideToast() {
    const el = $("toast");
    if (el) { el.className = "toast hidden"; el.textContent = ""; }
    if (state.pendingToast) { clearPendingFile(); state.pendingToast = null; }
  }
  function toast(msg, isErr, opts) {
    const el = $("toast");
    if (!el) return;
    opts = opts || {};
    clearTimeout(toastTimer);
    el.className = "toast" + (isErr ? " err" : "");
    el.textContent = "";
    const span = document.createElement("span");
    span.textContent = msg;
    el.appendChild(span);
    if (opts.actionLabel && typeof opts.onAction === "function") {
      const btn = document.createElement("button");
      btn.id = "toast-action";
      btn.className = "mini primary toast-action";
      btn.textContent = opts.actionLabel;
      btn.addEventListener("click", function (ev) {
        ev.stopPropagation();
        const fn = opts.onAction;
        clearTimeout(toastTimer);
        // the action consumes the held File itself — hideToast must not drop it first
        state.pendingToast = null;
        hideToast();
        fn();
      });
      el.appendChild(btn);
    }
    state.pendingToast = !!(opts.onAction || opts.holdsFile);
    const life = opts.sticky ? 12000 : 2600;
    toastTimer = setTimeout(function () { hideToast(); }, life);
  }

  function setLoading(on) {
    const el = $("loading");
    if (!el) return;
    state.loadingCount = Math.max(0, state.loadingCount + (on ? 1 : -1));
    el.classList.toggle("show", state.loadingCount > 0);
  }

  // ---- v0.4.0: top-level % loading overlay (direct child of #stage) -------
  function showLoadOverlay(labelKey) {
    const el = $("load-overlay");
    if (!el) return;
    el.hidden = false;
    updateLoadOverlay(labelKey || "load.preparing", 0);
  }
  function updateLoadOverlay(stepKey, pct) {
    const st = $("load-step"), pc = $("load-pct"), bar = $("load-bar-fill");
    loadStepSpec = stepKey || null;
    if (st && stepKey) st.textContent = stepLabel(stepKey);
    if (pc) pc.textContent = Math.round(pct || 0) + "%";
    if (bar) bar.style.width = Math.max(0, Math.min(100, pct || 0)) + "%";
  }
  function hideLoadOverlay() {
    const el = $("load-overlay");
    if (el) el.hidden = true;
    if (state.loadPoll) { clearInterval(state.loadPoll); state.loadPoll = null; }
    state.loadJob = null;
  }
  function startLoadPoll() {
    if (state.loadPoll) clearInterval(state.loadPoll);
    if (window.__GRIDLOCK_WEB_MODE__) {
      // v0.5.9: the Pyodide worker is single-threaded — progress arrives by
      // postMessage (window.__GL_WEB_PROGRESS__) instead of polling /progress.
      state.loadPoll = setInterval(function () {
        const p = window.__GL_WEB_PROGRESS__;
        if (!state.loadJob || !p) return;
        updateLoadOverlay(stepLabel(p.step) === p.step ? "load.preparing" : p.step, p.pct || 0);
      }, 140);
      return;
    }
    state.loadPoll = setInterval(async function () {
      if (!state.pid || !state.loadJob) return;
      try {
        const r = await apiFetch("/api/projects/" + state.pid + "/progress", { credentials: "same-origin" });
        if (!r.ok) return;
        const j = await r.json();
        if (!state.loadJob) return;
        if (j.active || j.step === "done") {
          updateLoadOverlay(stepLabel(j.step) === j.step ? "load.preparing" : j.step, j.pct || 0);
        }
      } catch (e) { /* ignore */ }
    }, 140);
  }
  // one overlay job at a time; cancel aborts the HTTP request AND tells the
  // server to stop the compute job (v0.4.1 cooperative cancellation)
  function beginLoadJob(kind) {
    const ctrl = new AbortController();
    state.loadJob = { kind: kind, ctrl: ctrl, cancelled: false, jobId: newJobId() };
    showLoadOverlay("load.preparing");
    startLoadPoll();
    return state.loadJob;
  }
  async function cancelServerJob(jobId) {
    if (!jobId || !state.pid) return;
    if (window.__GRIDLOCK_WEB_MODE__) return;   // v0.5.9: sync worker cannot be preempted
    try {
      await api("/api/projects/" + state.pid + "/jobs/" + encodeURIComponent(jobId) + "/cancel",
        { method: "POST" });
    } catch (e) { /* the abort still ends the HTTP side */ }
  }
  function cancelLoadJob() {
    const j = state.loadJob;
    if (!j) return;
    j.cancelled = true;
    try { j.ctrl.abort(); } catch (e) { /* ignore */ }
    cancelServerJob(j.jobId);
    hideLoadOverlay();
    toast(t("toast.cancelled"));
    setBadge(t("badge.cancelled"), "muted");
  }

  function setBadge(text, cls) {
    const el = $("status-badge");
    if (!el) return;
    el.textContent = text;
    el.className = "badge" + (cls ? " " + cls : "");
  }

  // ---- session ---------------------------------------------------------
  async function exchange() {
    if (window.__GRIDLOCK_WEB_MODE__) return true;   // v0.5.9: no session in the web demo
    const m = location.hash.match(/token=([^&]+)/);
    if (!m) return false;
    const token = decodeURIComponent(m[1]);
    history.replaceState(null, "", location.pathname);
    const r = await apiFetch("/api/session/exchange", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ token }),
    });
    return r.ok;
  }

  async function api(path, opts) {
    const o = Object.assign({ credentials: "same-origin" }, opts || {});
    const r = await apiFetch(path, o);
    return r;
  }

  function parseRevision(r) {
    const et = r.headers.get("etag");
    if (et) { const n = parseInt(et.replace(/"/g, ""), 10); if (!isNaN(n)) state.revision = n; }
  }

  async function ensureProject() {
    let pid = sessionStorage.getItem("gl_pid");
    if (!pid) {
      pid = "s-" + Math.random().toString(36).slice(2, 10);
      const r = await api("/api/projects", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ id: pid }),
      });
      if (!r.ok) { pid = "s-" + Date.now().toString(36); return null; }
      sessionStorage.setItem("gl_pid", pid);
      parseRevision(r);
    }
    state.pid = pid;
    const g = await api("/api/projects/" + pid);
    if (g.ok) { parseRevision(g); return pid; }
    // v0.5.9: web mode has no server-side persistence between reloads —
    // recreate the project when the remembered id is gone (404).
    const r2 = await api("/api/projects", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ id: pid }),
    });
    if (!r2.ok) return null;
    parseRevision(r2);
    return pid;
  }

  // ---- payload handling ------------------------------------------------
  function b64ToBytes(b64) {
    const bin = atob(b64);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  function applyResult(payload) {
    if (!payload || !payload.size) return;
    state.result = payload;
    state.revision = payload.revision || state.revision;
    state.cols = payload.size[0];
    state.rows = payload.size[1];
    state.idx = b64ToBytes(payload.idx_b64);
    state.palette = (payload.palette_hex || []).slice();
    state.paletteEdited = false;
    if (typeof payload.ambiguous === "boolean") state.ambiguous = payload.ambiguous;
    if (payload.candidates) state.candidates = payload.candidates;
    if (payload.params) {
      state.selectedCandidate = payload.params.candidate_index || 0;
      state.outline = payload.params.outline || "none";
      if (payload.params.bg_remove) state.bgRemove = payload.params.bg_remove === "off" ? "off" : "auto";
    }
    renderBgRemoveToggle();
    if ("manual" in payload) state.manual = payload.manual || null;
    // v0.5.5: A0 HITL suggestions travel with the payload
    state.mixelDismissed = false;   // v0.6.5: a new result may warn again
    if (Array.isArray(payload.a0_suggestions)) state.a0Suggestions = payload.a0_suggestions;
    if (typeof payload.hitl_undo === "number") state.hitlUndo = payload.hitl_undo;
    if (Array.isArray(payload.hitl_applied)) state.hitlApplied = payload.hitl_applied;
    renderHitlBanner();
    updateManualUi();
    if ($("manual-kind")) syncManualInputs();
    updateTargetSizeMax();
    updateBanner();
    if (typeof refreshView3d === "function") refreshView3d();
    if (Array.isArray(payload.protected_keys)) {
      state.mask = new Set(payload.protected_keys);
    }
    renderPalette();
    renderCandidates();
    renderInfo();
    updateStatusBadge();
    enableExport(true);
    // v2.0 Step 4: a new frame/result reloads its parts proposal
    if (state.partsFid !== state.activeFid || !state.parts) {
      resetPartsUi();
      loadParts();
    } else {
      invalidatePartsOverlay();
      draw();
    }
    draw();
    warnSlowWebPitch(payload);
  }

  // v0.5.9: WASM is ~2-4x slower than native — warn on fine pitch (<= 2.5 px)
  function warnSlowWebPitch(payload) {
    if (!window.__GRIDLOCK_WEB_MODE__ || !payload || !payload.grid) return;
    const g = payload.grid;
    const p = Math.min(Number(g.pitch_x) || 99, Number(g.pitch_y) || 99);
    if (p > 0 && p <= 2.5) {
      toast(t("toast.webSlow", {pitch: p.toFixed(2)}), false, {sticky: true});
    }
  }

  function updateStatusBadge() {
    if (!state.result) return;
    const g = state.result.grid;
    let txt = t("badge.statusFmt", {cols: state.cols, rows: state.rows,
      pitch: Number(g.pitch_x).toFixed(2),
      pct: Math.round((state.result.idx0_ratio || 0) * 100)});
    if (state.ambiguous) {
      txt += t("badge.ambiguousTag");
      setBadge(txt, "warn");
    } else {
      setBadge(txt, "ok");
    }
  }

  // ---- v0.3.0 manual grid + ambiguous banner ----------------------------
  function updateManualUi() {
    const st = $("manual-status"), auto = $("manual-auto");
    if (!st) return;
    if (state.manual && state.manual.kind === "grid") {
      st.textContent = t("manual.statusGrid", {cols: state.manual.cols, rows: state.manual.rows});
      if (auto) auto.disabled = false;
    } else if (state.manual && state.manual.kind === "pitch") {
      st.textContent = t("manual.statusPitch", {px: state.manual.pitch_x, py: state.manual.pitch_y});
      if (auto) auto.disabled = false;
    } else {
      st.textContent = t("manual.statusAuto");
      if (auto) auto.disabled = true;
    }
  }
  // ---- v0.5.6: auto-Pixelize banner (high-res Snap → Pixelize at once) ----
  function hideAutoPzBanner() {
    state.autoPz = null;
    const b = $("auto-pixelize-banner");
    if (b) b.hidden = true;
  }
  function renderAutoPzBanner() {
    const b = $("auto-pixelize-banner"), txt = $("auto-pixelize-text");
    if (!b || !txt) return;
    const a = state.autoPz;
    if (!a) { b.hidden = true; return; }
    txt.textContent = t("autoPz.text", {w: a.w, h: a.h});
    const rb = $("auto-pixelize-retry");
    if (rb) rb.hidden = (a.kind === "frame");
    b.hidden = false;
  }
  function showAutoPzBanner(kind, info, payload) {
    state.autoPz = {kind: kind, w: info.w, h: info.h,
                    targetSize: info.target_size || state.targetSize,
                    payload: payload};
    if (kind !== "frame") {
      // the result is pixelize output: switch the toolbar + size slider to match
      state.targetSize = state.autoPz.targetSize;
      const ts = $("target-size");
      if (ts) ts.value = String(state.targetSize);
      setModeUi("pixelize");
    }
    renderAutoPzBanner();
  }
  function retryAutoPzWithSnap() {
    const a = state.autoPz;
    if (!a || a.kind === "frame") return;
    hideAutoPzBanner();
    setModeUi("snap");
    if (a.kind === "add") addSheetFiles(Array.prototype.slice.call(a.payload || []), false, true);
    else if (a.payload && a.payload.blob) uploadBlob(a.payload.blob, a.payload.name || "upload.png", true);
  }

  // ---- v0.6.5: mixed-pixel-size (mixel) warning banner --------------------
  function renderMixelBanner() {
    const b = $("mixel-banner"), txt = $("mixel-text");
    if (!b || !txt) return;
    const m = state.result && state.result.mixel_warning;
    if (!m || !m.warn || state.mixelDismissed) { b.hidden = true; return; }
    const pct = Math.round((Number(m.ratio) || 0) * 100);
    txt.textContent = t("mixel.text", {mixed: m.mixed_cells, fg: m.fg_cells, pct: pct});
    b.hidden = false;
  }
  function updateBanner() {
    renderMixelBanner();
    const b = $("ambiguous-banner");
    if (!b) return;
    const show = !!state.result && state.ambiguous && !state.manual && !state.bannerDismissed;
    b.hidden = !show;
  }

  // ---- v0.5.5: A0 HITL suggestion banner (apply / ignore / undo) ----------
  function hitlLabel(s) {
    if (s.kind === "corner_watermark") return t("hitl.cornerWatermark");
    if (s.kind === "double_background") return t("hitl.doubleBackground");
    if (s.kind === "floor_reflection") return t("hitl.floorReflection");
    if (s.kind === "enclosed_bg_holes") return t("hitl.enclosedBgHoles");
    return s.kind || "";
  }
  function renderHitlBanner() {
    const b = $("hitl-banner"), list = $("hitl-list"), undo = $("hitl-undo");
    if (!b || !list) return;
    const items = state.a0Suggestions || [];
    const show = !!state.result && (items.length > 0 || state.hitlUndo > 0);
    b.hidden = !show;
    if (undo) undo.hidden = !(state.hitlUndo > 0);
    list.innerHTML = "";
    items.forEach(function (s) {
      const row = document.createElement("div");
      row.className = "hitl-row";
      row.dataset.kind = s.kind;
      const txt = document.createElement("span");
      txt.textContent = hitlLabel(s);
      const meta = document.createElement("span");
      meta.className = "hitl-meta";
      meta.textContent = t("hitl.detailFmt", {pixels: s.pixels || 0,
        ratio: Math.round((s.ratio || 0) * 100)});
      const acts = document.createElement("span");
      acts.className = "hitl-actions";
      // v0.6.5: corner-watermark scope — how far the mask grows before apply.
      // Each choice shows the exact pixel count that will be removed.
      let scopeSel = null;
      if (s.kind === "corner_watermark" && Array.isArray(s.scope_options) && s.scope_options.length > 1) {
        scopeSel = document.createElement("select");
        scopeSel.className = "mini hitl-scope";
        scopeSel.title = t("hitl.scopeTitle");
        s.scope_options.forEach(function (o) {
          const opt = document.createElement("option");
          opt.value = String(o.scope);
          opt.textContent = t("hitl.scopeOpt", {scope: o.scope, pixels: o.pixels});
          scopeSel.appendChild(opt);
        });
        // default to the first growth step that covers the halo (scope 4 if present)
        const def = s.scope_options.find(function (o) { return o.scope === 4; });
        scopeSel.value = String(def ? def.scope : s.scope_options[0].scope);
        scopeSel.addEventListener("change", function () {
          const o = s.scope_options.find(function (x) { return String(x.scope) === scopeSel.value; });
          if (o) meta.textContent = t("hitl.detailFmt", {pixels: o.pixels,
            ratio: Math.round((o.ratio || 0) * 100)});
        });
        const o0 = s.scope_options.find(function (x) { return String(x.scope) === scopeSel.value; });
        if (o0) meta.textContent = t("hitl.detailFmt", {pixels: o0.pixels,
          ratio: Math.round((o0.ratio || 0) * 100)});
        acts.appendChild(scopeSel);
      }
      const bA = document.createElement("button");
      bA.className = "mini primary hitl-apply";
      bA.textContent = t("hitl.apply");
      bA.addEventListener("click", function () {
        applyHitl(s.kind, scopeSel ? parseInt(scopeSel.value, 10) || 0 : 0);
      });
      const bI = document.createElement("button");
      bI.className = "mini hitl-ignore";
      bI.textContent = t("hitl.ignore");
      bI.addEventListener("click", function () { ignoreHitl(s.kind); });
      acts.appendChild(bA); acts.appendChild(bI);
      row.appendChild(txt); row.appendChild(meta); row.appendChild(acts);
      list.appendChild(row);
    });
  }

  function hitlUrl(verb) {
    return "/api/projects/" + state.pid + "/frames/" + encodeURIComponent(state.activeFid) +
      "/a0-suggestions/" + verb;
  }

  async function applyHitl(kind, scope) {
    if (!state.pid || !state.result) return;
    try {
      const payload = { kind: kind };
      if (scope) payload.scope = scope;
      const r = await api(hitlUrl("apply"), {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(payload),
      });
      const j = await r.json().catch(function () { return {}; });
      if (!r.ok) { toast(t("hitl.failed", {msg: errText(j, r.status)}), true); return; }
      state.hitlUndo = (typeof j.hitl_undo === "number") ? j.hitl_undo : state.hitlUndo + 1;
      state.hitlApplied = j.hitl_applied || state.hitlApplied;
      if (j.size) applyResult(j);
      toast(t("hitl.applied"));
    } catch (e) { toast(t("hitl.failed", {msg: e.message}), true); }
  }

  async function ignoreHitl(kind) {
    if (!state.pid) return;
    state.a0Suggestions = (state.a0Suggestions || []).filter(function (s) { return s.kind !== kind; });
    renderHitlBanner();
    try {
      await api(hitlUrl("ignore"), {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ kind: kind }),
      });
    } catch (e) { /* local only */ }
  }

  async function undoHitl() {
    if (!state.pid || state.hitlUndo <= 0) return;
    try {
      const r = await api(hitlUrl("undo"), { method: "POST",
        headers: { "content-type": "application/json" }, body: "{}" });
      const j = await r.json().catch(function () { return {}; });
      if (!r.ok) { toast(t("hitl.failed", {msg: errText(j, r.status)}), true); return; }
      if (j.size) applyResult(j);
      toast(t("hitl.undone"));
    } catch (e) { toast(t("hitl.failed", {msg: e.message}), true); }
  }

  // ---- v0.5.7: background removal toggle + magic wand --------------------
  function renderBgRemoveToggle() {
    const b = $("bg-remove-toggle");
    if (!b) return;
    b.textContent = t(state.bgRemove === "off" ? "tools.bgRemoveOff" : "tools.bgRemoveOn");
    b.classList.toggle("primary", state.bgRemove !== "off");
  }
  function toggleBgRemove() {
    state.bgRemove = state.bgRemove === "off" ? "auto" : "off";
    renderBgRemoveToggle();
    toast(t(state.bgRemove === "off" ? "toast.bgRemoveOff" : "toast.bgRemoveOn"));
    if (state.result) requestPreview();
  }
  function renderWandToggle() {
    const b = $("wand-toggle");
    if (b) b.classList.toggle("primary", !!state.wandOn);
  }
  function toggleWand() {
    state.wandOn = !state.wandOn;
    if (state.wandOn) { state.maskOn = false; const mt = $("mask-toggle"); if (mt) mt.classList.remove("primary"); }
    renderWandToggle();
    toast(t(state.wandOn ? "toast.wandOn" : "toast.wandOff"));
  }
  function wandClick(e) {
    if (!state.pid || !state.result) return;
    const vp = $("viewport").getBoundingClientRect();
    const x = Math.floor((e.clientX - vp.left - state.panX) / state.zoom);
    const y = Math.floor((e.clientY - vp.top - state.panY) / state.zoom);
    if (x < 0 || y < 0 || x >= state.imgW || y >= state.imgH) return;
    wandAt(x, y);
  }
  async function wandAt(x, y) {
    try {
      const r = await api("/api/projects/" + state.pid + "/frames/" +
        encodeURIComponent(state.activeFid) + "/a0-wand", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ x: x, y: y }),
      });
      const j = await r.json().catch(function () { return {}; });
      if (!r.ok) { toast(t("toast.wandFail", {msg: errText(j, r.status)}), true); return; }
      if (j.size) applyResult(j);
      toast(t("toast.wandDone"));
    } catch (err) { toast(t("toast.wandFail", {msg: err.message}), true); }
  }

  // ---- drawing ----------------------------------------------------------
  function checkerCanvas(w, h) {
    const c = document.createElement("canvas");
    c.width = w; c.height = h;
    const ctx = c.getContext("2d");
    const sz = 8;
    const c1 = state.checker === "dark" ? "#3a3f4a" : "#c8cdd4";
    const c2 = state.checker === "dark" ? "#2a2e36" : "#eef1f5";
    if (state.checker === "none") {
      ctx.fillStyle = "#20242c";
      ctx.fillRect(0, 0, w, h);
      return c;
    }
    for (let y = 0; y < h; y += sz) {
      for (let x = 0; x < w; x += sz) {
        ctx.fillStyle = ((x / sz + y / sz) % 2 === 0) ? c1 : c2;
        ctx.fillRect(x, y, sz, sz);
      }
    }
    return c;
  }

  function edgesFromGrid(g, n, length) {
    const e = [];
    for (let i = 0; i <= n; i++) {
      e.push(Math.max(0, Math.min(length, Math.round(g.phase_x + i * g.pitch_x))));
    }
    return e;
  }
  function edgesYFromGrid(g, n, length) {
    const e = [];
    for (let i = 0; i <= n; i++) {
      e.push(Math.max(0, Math.min(length, Math.round(g.phase_y + i * g.pitch_y))));
    }
    return e;
  }

  function draw() {
    const canvas = $("canvas");
    if (!canvas || !state.result) return;
    if (state.partsPartMap && !state.partsOverlay) buildPartsOverlay();
    const W = state.imgW, H = state.imgH;
    canvas.width = W; canvas.height = H;
    const ctx = canvas.getContext("2d");
    ctx.imageSmoothingEnabled = false;
    ctx.clearRect(0, 0, W, H);

    const splitX = Math.round(W * state.splitRatio);
    const chk = checkerCanvas(W, H);
    // after cells (alpha only -> the checker base shows through transparent cells)
    const g = state.result.grid;
    const ex = edgesFromGrid(g, state.cols, W);
    const ey = edgesYFromGrid(g, state.rows, H);
    const after = document.createElement("canvas");
    after.width = W; after.height = H;
    const actx = after.getContext("2d");
    // v0.6.5: a hidden part disappears from the canvas (only that part — its
    // cells fall through to the checker base so the layer stack shows through)
    const hiddenParts = (state.partsPartMap && state.partsHidden && state.partsHidden.size) ? state.partsHidden : null;
    for (let r = 0; r < state.rows; r++) {
      for (let c = 0; c < state.cols; c++) {
        const v = state.idx[r * state.cols + c];
        if (v === 0) continue;
        if (hiddenParts) {
          const hid = state.partsPartMap[r * state.cols + c];
          if (hid && hiddenParts.has(hid)) continue;
        }
        const hex = state.palette[v - 1] || "#888";
        actx.fillStyle = hex;
        actx.fillRect(ex[c], ey[r], ex[c + 1] - ex[c], ey[r + 1] - ey[r]);
      }
    }
    // v0.5.8: clean copy for canvas -> palette picking (no grid lines, no mask markers)
    {
      const pick = document.createElement("canvas");
      pick.width = W; pick.height = H;
      pick.getContext("2d").drawImage(after, 0, 0);
      state.pickCanvas = pick;
    }
    // grid overlay
    if (state.view === "overlay") {
      actx.strokeStyle = "rgba(91,157,217,0.55)";
      actx.lineWidth = 1;
      for (let c = 0; c <= state.cols; c++) { actx.beginPath(); actx.moveTo(ex[c] + .5, 0); actx.lineTo(ex[c] + .5, H); actx.stroke(); }
      for (let r = 0; r <= state.rows; r++) { actx.beginPath(); actx.moveTo(0, ey[r] + .5); actx.lineTo(W, ey[r] + .5); actx.stroke(); }
    }
    // mask overlay markers
    if (state.mask.size) {
      actx.fillStyle = "rgba(217,99,91,0.45)";
      state.mask.forEach(function (k) {
        const p = k.split(":"); const r = +p[0], c = +p[1];
        if (r < state.rows && c < state.cols) actx.fillRect(ex[c], ey[r], ex[c + 1] - ex[c], ey[r + 1] - ey[r]);
      });
    }

    // checker base is drawn only where the after/result is visible (never
    // under the "before" half of split, and under the opaque original in after
    // cells it is hidden by the cell fills)
    function drawAfterClip(x0, x1) {
      ctx.save();
      ctx.beginPath(); ctx.rect(x0, 0, x1 - x0, H); ctx.clip();
      ctx.drawImage(chk, 0, 0);
      ctx.drawImage(after, 0, 0);
      if (state.partsPartMap && state.partsOverlay) ctx.drawImage(state.partsOverlay, 0, 0);
      if (state.partsStrokeCanvas) ctx.drawImage(state.partsStrokeCanvas, 0, 0);
      if (state.partsLineCanvas) ctx.drawImage(state.partsLineCanvas, 0, 0);
      ctx.restore();
    }
    function drawBeforeClip(x0, x1) {
      if (!state.before) return;
      ctx.save();
      ctx.beginPath(); ctx.rect(x0, 0, x1 - x0, H); ctx.clip();
      ctx.drawImage(state.before, 0, 0, W, H);
      ctx.restore();
    }

    if (state.view === "split") {
      drawBeforeClip(0, splitX);
      drawAfterClip(splitX, W);
    } else if (state.view === "after" || state.view === "overlay") {
      drawAfterClip(0, W);
    } else { // "before"
      drawBeforeClip(0, W);
    }

    // transform for zoom/pan
    applyTransform();
    updateSplitHandle();
  }

  function applyTransform() {
    const canvas = $("canvas");
    if (!canvas) return;
    canvas.style.transform = "translate(" + state.panX + "px," + state.panY + "px) scale(" + state.zoom + ")";
    const zl = $("zoom-label");
    if (zl) zl.textContent = (state.zoom < 10 ? state.zoom.toFixed(1) : Math.round(state.zoom)) + "×";
  }

  function updateSplitHandle() {
    const h = $("split-handle");
    if (!h) return;
    if (state.view !== "split" || !state.result) { h.classList.remove("show"); return; }
    const vp = $("viewport").getBoundingClientRect();
    const x = state.panX + state.imgW * state.zoom * state.splitRatio;
    const y0 = Math.max(0, state.panY);
    const y1 = Math.max(0, vp.height - Math.max(0, state.panY));
    h.style.left = x + "px";
    h.style.top = y0 + "px";
    h.style.height = Math.max(0, Math.min(vp.height, state.imgH * state.zoom + state.panY) - y0) + "px";
    h.classList.add("show");
  }

  function fitZoom() {
    const vp = $("viewport").getBoundingClientRect();
    if (!vp.width || !state.imgW) return;
    const pad = 24;
    const z = Math.min((vp.width - pad) / state.imgW, (vp.height - pad) / state.imgH);
    state.zoom = Math.max(0.05, z);
    state.panX = Math.round((vp.width - state.imgW * state.zoom) / 2);
    state.panY = Math.round((vp.height - state.imgH * state.zoom) / 2);
    applyTransform();
    updateSplitHandle();
  }

  // ---- v0.5.8: click a result dot → highlight its palette swatch ----------
  function hexRgb(hex) {
    const h = String(hex || "").replace("#", "");
    if (h.length < 6) return null;
    return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
  }
  function nearestPaletteIndex(r, g, b) {
    let best = -1, bestD = Infinity;
    for (let i = 0; i < state.palette.length; i++) {
      const c = hexRgb(state.palette[i]);
      if (!c) continue;
      const d = (c[0] - r) * (c[0] - r) + (c[1] - g) * (c[1] - g) + (c[2] - b) * (c[2] - b);
      if (d === 0) return i;
      if (d < bestD) { bestD = d; best = i; }
    }
    return best;
  }
  function applyPickAt(x, y) {
    const pc = state.pickCanvas;
    if (!pc) return;
    const d = pc.getContext("2d").getImageData(x, y, 1, 1).data;
    let idx;
    if (d[3] === 0) {
      idx = 0;
    } else {
      const i = nearestPaletteIndex(d[0], d[1], d[2]);
      if (i < 0) return;
      idx = i + 1;
    }
    state.pickedIdx = idx;
    renderPalette();
  }
  function pickClick(e) {
    if (!state.pid || !state.result || state.wandOn || state.maskOn) return;
    if (state.view === "before") return;
    const vp = $("viewport").getBoundingClientRect();
    const fx = (e.clientX - vp.left - state.panX) / state.zoom;
    const fy = (e.clientY - vp.top - state.panY) / state.zoom;
    const x = Math.floor(fx), y = Math.floor(fy);
    if (x < 0 || y < 0 || x >= state.imgW || y >= state.imgH) return;
    if (state.view === "split") {
      const splitX = Math.round(state.imgW * state.splitRatio);
      if (fx < splitX) return;
    }
    applyPickAt(x, y);
  }
  function clearPick() {
    if (state.pickedIdx === null) return;
    state.pickedIdx = null;
    renderPalette();
  }

  // ---- palette ----------------------------------------------------------
  function renderPalette() {
    const el = $("palette");
    if (!el) return;
    el.innerHTML = "";
    const total = state.palette.length + 1;
    const pc = $("pal-count");
    if (pc) pc.textContent = t("palette.count", {n: total});
    // index 0 = transparent
    const tsw = document.createElement("div");
    tsw.className = "swatch transparent" + (state.pickedIdx === 0 ? " picked" : "");
    tsw.title = t("palette.transparent");
    tsw.dataset.idx = "0";
    el.appendChild(tsw);
    state.palette.forEach(function (hex, i) {
      const d = document.createElement("div");
      d.className = "swatch" + (state.pickedIdx === i + 1 ? " picked" : "");
      d.style.background = hex;
      d.dataset.idx = String(i + 1);
      d.title = t("palette.swatchTitle", {n: i + 1, hex: hex});
      d.addEventListener("click", function () { pickColour(i, hex); });
      el.appendChild(d);
    });
    renderPaletteSelected();
    const pk = el.querySelector(".swatch.picked");
    if (pk && pk.scrollIntoView) pk.scrollIntoView({block: "nearest"});
  }

  function renderPaletteSelected() {
    const el = $("palette-selected");
    if (!el) return;
    if (state.pickedIdx === null || state.pickedIdx === undefined) {
      el.hidden = true; el.textContent = ""; return;
    }
    if (state.pickedIdx === 0) {
      el.textContent = t("palette.selectedTransparent", {idx: 0});
    } else {
      el.textContent = t("palette.selectedHex", {idx: state.pickedIdx, hex: state.palette[state.pickedIdx - 1] || ""});
    }
    el.hidden = false;
  }

  function pickColour(index, cur) {
    const inp = $("color-input");
    inp.value = cur.toLowerCase().slice(0, 7);
    inp.onchange = async function () {
      const hex = inp.value.toUpperCase();
      await setPaletteHex(index, hex);
    };
    inp.click();
  }

  async function setPaletteHex(index, hex) {
    const before = state.palette.slice();
    state.palette[index] = hex;
    state.undo.push(before);
    if (state.undo.length > 50) state.undo.shift();
    state.redo = [];
    renderPalette();
    draw();
    await pushPalette();
  }

  async function pushPalette() {
    if (!state.pid) return;
    try {
      const r = await api("/api/projects/" + state.pid + "/palette", {
        method: "PATCH",
        headers: { "content-type": "application/json", "if-match": '"' + state.revision + '"' },
        body: JSON.stringify({ palette_hex: state.palette, frame_id: state.activeFid }),
      });
      if (r.ok) {
        parseRevision(r);
        state.paletteEdited = true;
        // weekend check 6: a palette edit (or its undo/redo) changes the 3D
        // preview colours too — its server render reads the edited palette
        if (typeof refreshView3d === "function") refreshView3d();
      }
      else if (r.status === 409) { const j = await r.json(); state.revision = j.revision; toast(t("toast.revisionConflict"), true); }
    } catch (e) { /* offline is fine for local edits */ }
  }

  // ---- candidates -------------------------------------------------------
  function renderCandidates() {
    const el = $("candidates");
    if (!el) return;
    el.innerHTML = "";
    if (!state.candidates.length) {
      const hp = document.createElement("p");
      hp.className = "hint";
      hp.textContent = t("cand.hintShort");
      hp.title = t("cand.hint");
      el.appendChild(hp);
      return;
    }
    state.candidates.forEach(function (c, i) {
      const isPending = !!c.pending && !c.thumb_b64 && !c.failed;
      const d = document.createElement("div");
      d.className = "cand" + (i === state.selectedCandidate ? " active" : "") +
        (c.failed ? " failed" : "") + (isPending ? " pending" : "");
      if (c.thumb_b64) {
        const img = document.createElement("img");
        img.width = 54; img.height = 54;
        img.className = "cand-thumb";
        img.alt = t("cand.alt", {n: i + 1});
        img.src = "data:image/png;base64," + c.thumb_b64;
        img.style.imageRendering = "pixelated";
        img.style.background = "#0d0f12";
        d.appendChild(img);
      } else {
        // v2.5 round 12: a candidate is one of three states — computed (thumb),
        // "click to compute" (pending placeholder) or failed (reason + retry).
        const ph = document.createElement("div");
        ph.className = "cand-thumb-ph";
        ph.textContent = isPending ? t("cand.clickToCompute") : t("cand.failed");
        d.appendChild(ph);
      }
      const meta = document.createElement("div");
      meta.className = "meta";
      // v2.5 owner re-check 9 (problem 1): only a real, scored snap candidate is
      // "recommended"; a pixelize fallback says "fallback".
      let tag = "";
      if (c.failed) tag = '<span class="rec warn">' + t("cand.failed") + "</span>";
      else if (isPending) tag = '<span class="rec">' + t("cand.clickToCompute") + "</span>";
      else if (c.fallback) tag = '<span class="rec">' + t("cand.fallback") + "</span>";
      else if (i === state.selectedCandidate && Number(c.score || 0) > 0) {
        tag = '<span class="rec">' + t("cand.recommended") + "</span>";
      }
      if (c.escalated) tag += '<span class="rec">' + t("cand.escalated") + "</span>";
      meta.innerHTML = "<b>" + c.cols + "×" + c.rows + "</b> · " + Number(c.pitch_x).toFixed(2) + tag +
        "<br>score " + Number(c.score || 0).toFixed(3);
      if (c.failed) {
        // v2.5 round 14: the card stays within two lines — a short reason on the
        // card; the full guidance (raise pitch / lower Pixelize) moves to the
        // tooltip (title) and the click toast.  The internal code stays only in
        // the tooltip, never on the card.
        const code = (c.budget && c.budget.reason) || c.reason || "";
        d.title = t("cand.failedDetail") + (code ? " (" + code + ")" : "");
        const why = document.createElement("div");
        why.className = "cand-reason";
        why.textContent = t("cand.failedShort");
        meta.appendChild(why);
      } else if (isPending && c.pending_reason === "dense_grid") {
        // v2.5 round 13: say why this card was not computed automatically
        const why = document.createElement("div");
        why.className = "cand-reason";
        why.textContent = t("cand.densePending");
        meta.appendChild(why);
      }
      d.appendChild(meta);
      // pending → compute on click; failed → retry; computed → select.
      d.addEventListener("click", function () {
        if (c.failed) toast(t("cand.failedDetail"), true, {sticky: true});
        selectCandidate(i);
      });
      el.appendChild(d);
    });
  }

  async function selectCandidate(i) {
    state.selectedCandidate = i;
    state.manual = null;
    state.phaseDx = 0; state.phaseDy = 0;
    syncPhaseSliders();
    renderCandidates();
    await requestPreview();
  }

  // ---- preview ----------------------------------------------------------
  function previewPayload() {
    return {
      frame_id: state.activeFid,
      manual: state.manual,
      candidate_index: state.selectedCandidate,
      palette_size: state.paletteSize === "auto" ? null : parseInt(state.paletteSize, 10),
      outline: state.outline,
      dither: state.dither,
      phase_dx: state.phaseDx,
      phase_dy: state.phaseDy,
      orphan_max_delta_e: state.orphanDe,
      mode: state.mode,
      target_size: state.targetSize,
      bg_remove: state.bgRemove,
      palette_lock: state.paletteEdited,
    };
  }

  async function requestPreview() {
    if (!state.pid || !state.result) return;
    if (state.lockBusy) return;  // v0.3.5: don't race a running palette-lock commit
    if (state.uploading) { state.pendingPreview = true; return; }
    // A-18: abort the in-flight request and always render the latest slider value.
    if (state.previewAbort) state.previewAbort.abort();
    const ctrl = new AbortController();
    state.previewAbort = ctrl;
    state.pendingPreview = false;
    // v0.4.1: the preview request carries the active frame id and a job id so a
    // cancel can stop the server-side compute; a stale frame answer is ignored.
    const fid = state.activeFid;
    const seq = ++state.previewSeq;
    const jobId = newJobId();
    const body = previewPayload();
    body.job_id = jobId;
    const findJob = state.loadJob;
    if (findJob) findJob.jobId = jobId;   // the overlay cancel targets this preview
    setLoading(true);
    try {
      const r = await api("/api/projects/" + state.pid + "/stage-a/preview", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(body),
        signal: ctrl.signal,
      });
      if (ctrl.signal.aborted) return;
      if (r.ok) {
        const j = await r.json();
        if (seq !== state.previewSeq || state.activeFid !== fid) return null;
        if (j.frame_id && j.frame_id !== state.activeFid) return null;
        if (j.size) applyResult(j);
        return j;
      } else if (r.status === 409) {
        /* cancelled by the user */
      } else {
        const j = await r.json().catch(function () { return {}; });
        if (j.error_code === "E_DENSE_GRID_BUDGET") {
          // v2.5 round 12: the clicked candidate hit the dense-grid budget —
          // mark it failed (reason + retry) instead of leaving it pending.
          const ci = state.selectedCandidate;
          const c = state.candidates[ci];
          if (c) {
            c.pending = false;
            c.failed = true;
            c.thumb_b64 = null;
            c.message = j.message || "";
            c.budget = j.budget || null;
            renderCandidates();
          }
        }
        toast(t("toast.previewFail", {msg: errText(j, r.status)}), true);
        if (j.error_code === "E_BAD_GRID_OVERRIDE") { state.manual = null; updateManualUi(); updateBanner(); }
      }
    } catch (e) {
      if (e && e.name === "AbortError") return null;
      toast(t("toast.previewError"), true);
      return null;
    } finally {
      setLoading(false);
      if (state.previewAbort === ctrl) state.previewAbort = null;
    }
    return null;
  }

  // v0.2.5: 150ms debounce on slider input (addendum §3) — the server re-renders
  // A2..A5 only (grid_override skips A1), so a drag sends one request per pause.
  function schedulePreview() {
    clearTimeout(state.previewTimer);
    state.previewTimer = setTimeout(requestPreview, 150);
  }

  // ---- protection mask (A-18) -------------------------------------------
  async function pushMask() {
    if (!state.pid || !state.result) return;
    const rows = state.rows, cols = state.cols;
    const arr = new Array(rows * cols);
    for (let i = 0; i < arr.length; i++) arr[i] = 0;
    state.mask.forEach(function (k) {
      const p = k.split(":"); const r = +p[0], c = +p[1];
      if (r >= 0 && r < rows && c >= 0 && c < cols) arr[r * cols + c] = 1;
    });
    try {
      const r = await api("/api/projects/" + state.pid + "/frames/" + encodeURIComponent(state.activeFid) + "/mask", {
        method: "PUT",
        headers: { "content-type": "application/json", "if-match": '"' + state.revision + '"' },
        body: JSON.stringify({ mask: arr, w: cols, h: rows }),
      });
      if (r.ok) parseRevision(r);
      else if (r.status === 409) {
        const j = await r.json().catch(function () { return {}; });
        if (j.revision) state.revision = j.revision;
      }
    } catch (e) { /* local only */ }
  }

  function scheduleMaskSave() {
    clearTimeout(state.maskTimer);
    state.maskTimer = setTimeout(async function () {
      await pushMask();
      if (state.result) requestPreview();
    }, 220);
  }

  function resetImageState() {
    state.mask = new Set();
    state.undo = [];
    state.redo = [];
    state.paletteEdited = false;
    state.phaseDx = 0; state.phaseDy = 0;
    state.a0Suggestions = []; state.hitlUndo = 0; state.hitlApplied = [];
    state.bgRemove = "auto"; state.wandOn = false;
    state.pickedIdx = null; state.pickCanvas = null;
    resetPartsUi();
    state.partsBrushOn = false;
    if ($("parts-brush")) $("parts-brush").classList.remove("primary");
    renderBgRemoveToggle(); renderWandToggle();
    if (state.previewAbort) { state.previewAbort.abort(); state.previewAbort = null; }
    clearTimeout(state.previewTimer);
    clearTimeout(state.maskTimer);
  }

  // ---- upload -----------------------------------------------------------
  // v0.4.2: one-click retry of the last Snap upload in Pixelize mode, reusing
  // the held File without asking the user to pick it again.
  function pixelizePending() {
    const f = state.pendingFile, name = state.pendingName || "upload.png";
    clearPendingFile();
    if (!f) return;
    state.uploading = false;            // the failed Snap upload already ended
    setModeUi("pixelize");
    uploadBlob(f, name);
  }

  // v0.4.5: the E_HIGH_RES_SNAP toast is shared by the first upload
  // (POST /image → mode=pixelize retry) and "+ Add frame" (POST /frames →
  // pixelize upload of the held files).  The held File references are cleared
  // when the retry starts/finishes, the toast closes, or another upload starts.
  function isHighResSnap(j, r) {
    return !!(j && (j.error_code === "E_HIGH_RES_SNAP" ||
      (r && r.status === 400 && /snap_a1_budget_exceeded/.test(j.message || ""))));
  }
  function namesOf(files) {
    return files.map(function (f) { return (f && f.name) || "frame.png"; });
  }
  function releasePendingAdd() {
    state.pendingAddFiles = null;
    state.pendingAddNames = null;
  }
  function showHighResSnapToast(payload, nameOrNames, actionKey, isAdd) {
    if (isAdd) {
      state.pendingAddFiles = payload;
      state.pendingAddNames = nameOrNames;
      state.pendingFile = null; state.pendingName = null;
    } else {
      state.pendingFile = payload;
      state.pendingName = nameOrNames;
      releasePendingAdd();
    }
    toast(t("toast.highResSnap"), false,
          { actionLabel: t(actionKey), onAction: isAdd ? pixelizePendingAdd : pixelizePending,
            holdsFile: true, sticky: true });
    setBadge(t("badge.snapTimeout"), "warn");
  }
  // v0.4.5: one-click Pixelize retry for "+ Add frame" (POST /frames with
  // mode=pixelize&target_size=...): the held files are re-sent as frames and
  // each frame is pixelized with the current Pixelize target size.
  function pixelizePendingAdd() {
    const files = state.pendingAddFiles || [];
    releasePendingAdd();
    if (!files.length) return;
    state.uploading = false;
    setModeUi("pixelize");
    addSheetFiles(files, true);
  }

  async function uploadBlob(blob, filename, forceSnap) {
    if (state.uploading) return;
    if (state.lockBusy) { toast(t("film.busy"), true); return; }
    clearPendingFile();                 // v0.4.2: a new upload drops the held File
    hideToast();                        // and the stale Pixelize button goes with it
    hideAutoPzBanner();                 // v0.5.6: a new upload clears the old banner
    state.uploading = true;
    if (!state.pid) await ensureProject();
    if (!state.pid) { state.uploading = false; toast(t("toast.projectFail"), true); return; }
    const fd = new FormData();
    fd.append("file", blob, filename || "upload.png");
    resetImageState();
    state.rows = 0; state.cols = 0;
    // v2.5 owner re-check 9 (problem 1): while the upload runs, the info panel
    // says "calculating" instead of a stale "0 × 0"; a failed upload shows the
    // reason there too.
    state.calcPending = true; state.uploadError = null; renderInfo();
    setBadge(t("badge.analyzing"), "");
    setLoading(true);
    const job = beginLoadJob("upload");
    updateLoadOverlay("step.upload", 5);
    // v0.4.0: pixelize mode skips the heavy Snap A1 entirely on the server
    // v0.4.1: job_id lets the overlay cancel stop the server-side compute
    let q = "&job_id=" + job.jobId;
    if (state.paletteSize !== "auto") q += "&palette_size=" + state.paletteSize;
    q += "&orphan_max_delta_e=" + state.orphanDe;
    if (state.mode === "pixelize") q += "&mode=pixelize&target_size=" + state.targetSize;
    else q += "&target_size=" + state.targetSize;   // v0.5.6: high-res auto-Pixelize size
    if (forceSnap) q += "&force_snap=1";
    try {
      const r = (window.__GRIDLOCK_WEB_MODE__)
        ? await uploadFileToWorker("/api/projects/" + state.pid + "/image?x=1" + q, blob, filename || "upload.png")
        : await api("/api/projects/" + state.pid + "/image?x=1" + q,
          { method: "POST", body: fd, signal: job.ctrl.signal });
      if (!r.ok) {
        const j = await r.json().catch(function () { return {}; });
        state.calcPending = false;
        state.uploadError = errText(j, r.status);
        renderInfo();
        if (isHighResSnap(j, r)) {
          // v0.4.2: dedicated guidance + one-click Pixelize (holds the File until
          // the toast closes, a retry runs, or another upload starts)
          showHighResSnapToast(blob, filename || "upload.png", "toast.pixelizeOpen", false);
          return;
        }
        toast(t("toast.uploadFail", {msg: errText(j, r.status)}), true);
        setBadge(t("badge.uploadFailed"), "warn");
        return;
      }
      clearPendingFile();                  // v0.4.2: retry/upload finished
      if (r.status === 409) return;   // cancelled server-side
      const payload = await r.json();
      if (job.cancelled) return;
      state.calcPending = false; state.uploadError = null;
      await loadBeforeImage(payload.image);
      state.candidates = payload.candidates || [];
      // v2.5 owner re-check 9: the first candidate that actually succeeded is
      // the selected one (a skipped/failed dense candidate is never selected).
      state.selectedCandidate = 0;
      for (let ci = 0; ci < state.candidates.length; ci++) {
        if (!state.candidates[ci].failed) { state.selectedCandidate = ci; break; }
      }
      state.ambiguous = !!payload.ambiguous;
      state.phaseDx = 0; state.phaseDy = 0; state.paletteEdited = false;
      syncPhaseSliders();
      state.manual = null;
      state.bannerDismissed = false;
      state.frameStates = {};         // new project image: fresh per-frame state
      $("dropzone").hidden = true;
      $("workspace").hidden = false;
      state.activeFid = "0";
      // v0.5.6: a high-res Snap upload came back as Pixelize — switch the UI
      // and show the "opened in Pixelize" banner with a Snap retry button.
      if (payload.auto_pixelized && state.mode === "snap") {
        showAutoPzBanner("upload", payload.auto_pixelized,
                         {blob: blob, name: filename || "upload.png"});
      }
      applyResult(payload);
      await loadSheet();
      updateTargetSizeMax();
      fitZoom();
      if (state.mode === "pixelize") updateLoadOverlay("step.done", 100);
      // v0.4.0: a big non-pixel-art illustration in Snap mode is slow — say so
      const im = payload.image || {};
      if (state.mode === "snap" && Math.max(im.w || 0, im.h || 0) > 1024) {
        toast(t("toast.highResHint"));
      }
      // snap: a mode switch re-previews; pixelize already ran in the upload
      if (state.mode !== "snap" && state.mode !== "pixelize") requestPreview();
    } catch (e) {
      if (e && e.name === "AbortError") return;
      toast(t("toast.uploadError", {msg: e.message}), true);
      setBadge(t("badge.uploadError"), "warn");
    } finally {
      setLoading(false);
      state.uploading = false;
      hideLoadOverlay();
      if (state.pendingPreview) { state.pendingPreview = false; requestPreview(); }
    }
  }

  function loadBeforeImage(imageMeta) {
    return new Promise(function (resolve) {
      if (state.beforeURL && state.beforeURL.indexOf("blob:") === 0) URL.revokeObjectURL(state.beforeURL);
      const base = (imageMeta && imageMeta.url) ? imageMeta.url : ("/api/projects/" + state.pid + "/source");
      const loadFromUrl = function (url) {
        state.beforeURL = url;
        const img = new Image();
        img.onload = function () {
          state.before = img;
          state.imgW = img.naturalWidth;
          state.imgH = img.naturalHeight;
          resolve();
        };
        img.onerror = function () { resolve(); };
        img.src = url;
      };
      if (window.__GRIDLOCK_WEB_MODE__) {
        // web mode: the source image lives in the worker's virtual FS
        apiFetch(base).then(function (r) { return r.blob(); }).then(function (blob) {
          loadFromUrl(URL.createObjectURL(blob));
        }).catch(function () { resolve(); });
        return;
      }
      loadFromUrl(base + (base.indexOf("?") >= 0 ? "&" : "?") + "t=" + Date.now());
    });
  }

  // ---- v0.3.0 Step 3: multi-frame sheet ---------------------------------
  function sheetApi(path, opts) {
    const o = Object.assign({ credentials: "same-origin" }, opts || {});
    return apiFetch("/api/projects/" + state.pid + path, o);
  }

  async function loadSheet() {
    if (!state.pid) return;
    try {
      const r = await apiFetch("/api/projects/" + state.pid + "/sheet", { credentials: "same-origin" });
      if (!r.ok) return;
      const j = await r.json();
      state.sheetFrames = j.frames || [];
      if (typeof j.palette_lock_applied === "boolean") state.paletteLockApplied = j.palette_lock_applied;
      renderFilmstrip();
      renderAtlasHint();
    } catch (e) { /* ignore */ }
  }

  // v2.0 Step 2: per-frame atlas palette hint + palette-lock honesty notice
  function renderAtlasHint() {
    const hint = $("atlas-hint");
    const sel = $("atlas-palette-mode");
    if (hint) {
      const perFrame = sel && (sel.value === "per_frame" || sel.value === "shared_order");
      hint.hidden = !perFrame;
      const locked = !!(sel && sel.value === "per_frame" && state.paletteLockApplied);
      hint.textContent = perFrame ? (locked ? t("atlas.lockNotice") : t("atlas.hintShort")) : "";
      hint.title = perFrame ? (locked ? t("atlas.lockNotice") : t("atlas.hint")) : "";
      hint.classList.toggle("warn", locked);
    }
    if (sel) {
      sel.title = (sel.value === "per_frame" && state.paletteLockApplied)
        ? t("atlas.lockNotice") : t("atlas.title");
    }
  }

  function renderFilmstrip() {
    const el = $("filmstrip");
    if (!el) return;
    const multi = state.sheetFrames.length >= 2;
    const busy = !!state.lockBusy;
    const wrap = $("filmstrip-wrap");
    if (wrap) wrap.hidden = state.sheetFrames.length === 0;   // v0.4.1: add-frame always reachable once a frame exists
    el.hidden = !multi;
    const btn = $("btn-sheet-zip");
    if (btn) btn.disabled = !multi || busy;
    const lock = $("sheet-lock");
    if (lock) lock.disabled = !multi || busy;
    el.classList.toggle("busy", busy);
    if (!multi) { el.innerHTML = ""; return; }
    el.innerHTML = "";
    state.sheetFrames.forEach(function (f, i) {
      const d = document.createElement("div");
      d.className = "fchip" + (f.fid === state.activeFid ? " active" : "");
      d.title = f.filename || f.fid;
      const n = document.createElement("span");
      n.className = "fnum";
      n.textContent = String(i + 1);
      const img = document.createElement("img");
      img.src = "data:image/png;base64," + (f.thumb_b64 || "");
      img.alt = f.filename || f.fid;
      const nm = document.createElement("div");
      nm.className = "fname";
      nm.textContent = f.filename || f.fid;
      const del = document.createElement("button");
      del.className = "fdel";
      del.textContent = "✕";
      del.title = t("film.deleteTitle");
      if (f.fid === "0" || busy) { del.disabled = true; del.style.opacity = "0.25"; }
      del.addEventListener("click", function (ev) { ev.stopPropagation(); deleteSheetFrame(f.fid); });
      d.appendChild(n); d.appendChild(img); d.appendChild(nm); d.appendChild(del);
      d.addEventListener("click", function () { selectSheetFrame(f.fid); });
      el.appendChild(d);
    });
  }

  // ---- v0.4.1: per-frame UI state (undo/redo, manual grid, mode, palette) ----
  function snapshotFrameUi() {
    if (!state.activeFid) return;
    state.frameStates[state.activeFid] = {
      undo: state.undo.map(function (a) { return a.slice(); }),
      redo: state.redo.map(function (a) { return a.slice(); }),
      palette: state.palette.slice(),
      paletteEdited: state.paletteEdited,
      manual: state.manual ? Object.assign({}, state.manual) : null,
      phaseDx: state.phaseDx, phaseDy: state.phaseDy,
      mode: state.mode, targetSize: state.targetSize, orphanDe: state.orphanDe,
      outline: state.outline, paletteSize: state.paletteSize, dither: state.dither,
      selectedCandidate: state.selectedCandidate,
      bannerDismissed: state.bannerDismissed,
      a0Suggestions: (state.a0Suggestions || []).slice(),
      hitlUndo: state.hitlUndo,
      hitlApplied: (state.hitlApplied || []).slice(),
      bgRemove: state.bgRemove,
    };
  }

  function setModeUi(mode) {
    state.mode = mode === "pixelize" ? "pixelize" : "snap";
    document.querySelectorAll("#mode-group .seg").forEach(function (x) {
      x.classList.toggle("active", x.dataset.mode === state.mode);
    });
    const po = $("pixelize-opts");
    if (po) po.hidden = state.mode !== "pixelize";
    updateTargetSizeMax();
  }

  function updateTargetSizeMax() {
    const inp = $("target-size"), val = $("target-size-val");
    const srcMax = Math.max(state.imgW || 0, state.imgH || 0);
    const m = Math.max(8, Math.min(256, srcMax || 256));
    if (inp) {
      inp.max = String(m);
      if (parseInt(inp.value, 10) > m) inp.value = String(m);
    }
    const v = inp ? parseInt(inp.value, 10) : state.targetSize;
    state.targetSize = v;
    if (val) val.textContent = srcMax ? t("pixelize.value", {v: v, max: m}) : String(v);
  }

  function syncManualInputs() {
    const kind = $("manual-kind") ? $("manual-kind").value : "grid";
    const m = state.manual;
    if (m && m.kind === "grid") {
      $("manual-kind").value = "grid";
      $("manual-a").step = "1"; $("manual-b").step = "1";
      $("manual-a").value = m.cols; $("manual-b").value = m.rows;
      $("manual-x").textContent = "×";
    } else if (m && m.kind === "pitch") {
      $("manual-kind").value = "pitch";
      $("manual-a").step = "0.01"; $("manual-b").step = "0.01";
      $("manual-a").value = Number(m.pitch_x).toFixed(2);
      $("manual-b").value = Number(m.pitch_y).toFixed(2);
      $("manual-x").textContent = ",";
    } else {
      // no manual grid on this frame: show the frame's own cols/rows or pitch
      const g = state.result && state.result.grid;
      if (kind === "pitch") {
        const px = Math.max(1, Math.round((g ? Number(g.pitch_x) : 4) * 100) / 100);
        const py = Math.max(1, Math.round((g ? Number(g.pitch_y) : 4) * 100) / 100);
        $("manual-a").step = "0.01"; $("manual-b").step = "0.01";
        $("manual-a").value = px.toFixed(2); $("manual-b").value = py.toFixed(2);
        $("manual-x").textContent = ",";
      } else {
        $("manual-a").step = "1"; $("manual-b").step = "1";
        $("manual-a").value = state.cols || 16; $("manual-b").value = state.rows || 16;
        $("manual-x").textContent = "×";
      }
    }
    updateManualUi();
  }

  function restoreFrameUi(fid) {
    const f = state.frameStates[fid];
    if (f) {
      state.undo = f.undo.map(function (a) { return a.slice(); });
      state.redo = f.redo.map(function (a) { return a.slice(); });
      state.paletteEdited = f.paletteEdited;
      state.manual = f.manual ? Object.assign({}, f.manual) : null;
      state.phaseDx = f.phaseDx; state.phaseDy = f.phaseDy;
      state.targetSize = f.targetSize; state.orphanDe = f.orphanDe;
      state.outline = f.outline; state.paletteSize = f.paletteSize; state.dither = f.dither;
      state.selectedCandidate = f.selectedCandidate;
      state.bannerDismissed = f.bannerDismissed;
      state.a0Suggestions = (f.a0Suggestions || []).slice();
      state.hitlUndo = f.hitlUndo || 0;
      state.hitlApplied = (f.hitlApplied || []).slice();
      state.bgRemove = f.bgRemove === "off" ? "off" : "auto";
      renderBgRemoveToggle();
      setModeUi(f.mode);
    } else {
      state.undo = []; state.redo = [];
      state.paletteEdited = false;
      state.manual = null;
      state.phaseDx = 0; state.phaseDy = 0;
      state.bannerDismissed = false;
      state.a0Suggestions = []; state.hitlUndo = 0; state.hitlApplied = [];
      state.bgRemove = "auto";
      renderBgRemoveToggle();
    }
    // reflect restored controls in the panel
    const ps = $("palette-size"); if (ps) ps.value = state.paletteSize;
    const ol = $("outline"); if (ol) ol.value = state.outline;
    const od = $("orphan-de"); if (od) { od.value = state.orphanDe; $("orphan-de-val").textContent = Number(state.orphanDe).toFixed(2); }
    const ts = $("target-size"); if (ts) ts.value = state.targetSize;
    syncPhaseSliders();
    syncManualInputs();
    updateTargetSizeMax();
  }

  async function selectSheetFrame(fid) {
    if (!state.pid || fid === state.activeFid) return;
    if (state.lockBusy) { toast(t("film.busy")); return; }
    snapshotFrameUi();                      // v0.4.1: keep this frame's undo/palette/mode
    // v0.4.0: sequence guard — a late answer for an older click must not win
    const seq = ++state.frameSeq;
    if (state.previewAbort) { state.previewAbort.abort(); state.previewAbort = null; }
    clearTimeout(state.previewTimer);
    try {
      const r = await apiFetch("/api/projects/" + state.pid + "/sheet/frames/" + encodeURIComponent(fid),
        { credentials: "same-origin" });
      if (seq !== state.frameSeq) return;
      if (!r.ok) { toast(t("toast.frameOpenFail"), true); return; }
      const j = await r.json();
      if (seq !== state.frameSeq) return;
      state.activeFid = fid;
      // v0.4.0 Critical fix: every per-frame piece of state follows the click —
      // candidates (absent from a frame payload → must be cleared), the source
      // image, the grid, the palette and the ambiguous banner.
      state.candidates = j.candidates || [];
      state.ambiguous = !!j.ambiguous;
      restoreFrameUi(fid);                    // v0.4.1: this frame's undo/palette/manual/mode
      state.pickedIdx = null;                 // v0.5.8: a frame switch drops the picked swatch
      if (j.auto_pixelized) {
        // v0.5.6: the frame we just added in this action keeps its retry banner
        const keep = state.autoPz && state.autoPz.kind === "add" && state.autoPz.fid === fid;
        if (!keep) showAutoPzBanner("frame", j.auto_pixelized, null);
      } else {
        hideAutoPzBanner();
      }
      await loadBeforeImage(j.image);
      if (seq !== state.frameSeq) return;
      applyResult(j);
      {
        const f = state.frameStates[fid];
        if (f) {
          state.paletteEdited = !!f.paletteEdited;
          state.undo = f.undo.map(function (a) { return a.slice(); });
          state.redo = f.redo.map(function (a) { return a.slice(); });
        }
      }
      renderFilmstrip();
      fitZoom();
      draw();
      updateBanner();
    } catch (e) { toast(t("toast.frameSwitchError"), true); }
  }

  async function deleteSheetFrame(fid) {
    if (!state.pid || fid === "0") return;
    if (state.lockBusy) { toast(t("film.busy")); return; }
    try {
      const r = await sheetApi("/sheet/frames/" + encodeURIComponent(fid), {
        method: "DELETE",
        headers: { "if-match": '"' + state.revision + '"' },
      });
      if (!r.ok) {
        const j = await r.json().catch(function () { return {}; });
        toast(t("toast.frameDeleteFail", {msg: errText(j, r.status)}), true);
        return;
      }
      const j = await r.json();
      state.revision = j.revision || state.revision;
      state.sheetFrames = j.frames || [];
      if (state.activeFid === fid) {
        state.activeFid = "";
        renderFilmstrip();
        await selectSheetFrame("0");
      } else {
        renderFilmstrip();
      }
    } catch (e) { toast(t("toast.frameDeleteError"), true); }
  }

  async function addSheetFiles(files, pixelize, forceSnap) {
    if (!state.pid || !files || !files.length) return;
    if (state.lockBusy) { toast(t("film.busy"), true); return; }
    clearPendingFile();                 // v0.4.2: another upload drops the held File
    state.pendingAddFiles = null; state.pendingAddNames = null;
    hideAutoPzBanner();                 // v0.5.6: a new add clears the old banner
    snapshotFrameUi();                    // v0.4.1: keep the current frame's edits
    const jb = beginLoadJob("frames");
    updateLoadOverlay("step.frames", 20);
    const fd = new FormData();
    for (let i = 0; i < files.length; i++) fd.append("files", files[i], files[i].name || ("frame" + i + ".png"));
    setLoading(true);
    let addQ = "?job_id=" + encodeURIComponent(jb.jobId);
    if (pixelize || state.mode === "pixelize") {
      addQ += "&mode=pixelize&target_size=" + state.targetSize;
    } else {
      addQ += "&target_size=" + state.targetSize;   // v0.5.6: high-res auto-Pixelize size
    }
    if (forceSnap) addQ += "&force_snap=1";
    try {
      let r;
      if (window.__GRIDLOCK_WEB_MODE__) {
        // web mode: send each file's bytes to the worker (no FormData transport)
        const parts = [];
        for (let i = 0; i < files.length; i++) {
          // v0.5.9 hotfix: browser-side PNG normalization for non-PNG frames
          const pngBlob = await toPngBlobIfNeeded(files[i]);
          parts.push({ name: "files", filename: files[i].name || ("frame" + i + ".png"),
            content_type: "image/png", bytes: await pngBlob.arrayBuffer() });
        }
        r = await apiFetch("/api/projects/" + state.pid + "/sheet/frames" + addQ, {
          method: "POST", headers: { "if-match": '"' + state.revision + '"' }, webFiles: parts,
        });
      } else {
        r = await sheetApi("/sheet/frames" + addQ, {
          method: "POST", body: fd, headers: { "if-match": '"' + state.revision + '"' },
        });
      }
      if (!r.ok) {
        const j = await r.json().catch(function () { return {}; });
        if (isHighResSnap(j, r)) {
          // v0.4.5: the same dedicated guidance + one-click Pixelize button as
          // a first upload (the held files retry through POST /frames in pixelize)
          showHighResSnapToast(files, namesOf(files), "toast.pixelizeAdd", true);
          return;
        }
        if (j.error_code === "E_CANCELLED") {
          return;
        }
        toast(t("toast.frameFail", {msg: errText(j, r.status)}), true);
        return;
      }
      const j = await r.json();
      if (j.revision) state.revision = j.revision;
      state.sheetFrames = j.frames || [];
      renderFilmstrip();
      const added = j.added || [];
      // v0.5.6: high-res Snap frames came back as Pixelize — banner + retry
      const autoAdd = added.find(function (a) { return a && a.auto_pixelized; });
      if (autoAdd && state.mode === "snap") {
        showAutoPzBanner("add", autoAdd.auto_pixelized, files);
        state.autoPz.fid = autoAdd.fid;
      }
      if (added.length) {
        // v0.4.1: always APPEND — activate the newly added frame (last one)
        const newFid = added[added.length - 1].fid;
        const idx = state.sheetFrames.findIndex(function (f) { return f.fid === newFid; });
        toast(added.length === 1
          ? t("toast.frameAddedOne", {n: idx + 1})
          : t("toast.framesAdded", {n: added.length}));
        state.activeFid = "";               // force selectSheetFrame to load it
        await selectSheetFrame(newFid);
      } else {
        toast(t("toast.framesAdded", {n: files.length}));
      }
    } catch (e) {
      if (e && e.name === "AbortError") return;
      toast(t("toast.frameAddError"), true);
    } finally { setLoading(false); hideLoadOverlay(); }
  }

  // v0.5.7: RFC 5987 filename* carries the UTF-8 name (Korean/CJK sources);
  // the ASCII filename="..." fallback is only for old clients.
  function downloadName(cd, fallback) {
    let m = cd.match(/filename\*\s*=\s*UTF-8''([^;]+)/i);
    if (m) {
      try { return decodeURIComponent(m[1].trim()); } catch (e) { /* fall through */ }
    }
    m = cd.match(/filename="([^"]+)"/);
    return m ? m[1] : fallback;
  }

  async function doSheetExport() {
    if (!state.pid || !state.result) return;
    if (state.lockBusy) { toast(t("film.busy"), true); return; }
    const scaleSel = $("export-scale");
    const scale = scaleSel ? scaleSel.value : "1";
    const atlasSel = $("atlas-palette-mode");
    const atlasVal = atlasSel ? atlasSel.value : "shared";
    const atlasMode = (atlasVal === "per_frame" || atlasVal === "shared_order") ? atlasVal : "shared";
    const params = [];
    if (scale !== "1") params.push("scale=" + scale);
    if (atlasMode !== "shared") params.push("atlas_palette_mode=" + atlasMode);
    const lg = $("sheet-lock-grid");
    if (lg && lg.checked) params.push("lock_grid=1");
    try {
      const r = await sheetApi("/sheet/export" + (params.length ? "?" + params.join("&") : ""), {
        method: "POST", headers: { "if-match": '"' + state.revision + '"' },
      });
      if (!r.ok) {
        const j = await r.json().catch(function () { return {}; });
        toast(t("toast.sheetExportFail", {msg: errText(j, r.status)}), true);
        return;
      }
      const blob = await r.blob();
      const cd = r.headers.get("content-disposition") || "";
      const name = downloadName(cd, "sheet.zip");
      const bridge = window.pywebview && window.pywebview.api && window.pywebview.api.save_file;
      if (typeof bridge === "function") {
        const b64 = await blobToB64(blob);
        const res = await bridge(name, b64);
        if (res && res.status === "saved") toast(t("toast.saved", {path: res.path || name}));
        else if (res && res.status !== "cancelled") toast(t("toast.sheetExportFail", {msg: "error"}), true);
        return;
      }
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = name;
      document.body.appendChild(a);
      a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
      toast(t("toast.exported", {name: name}));
    } catch (e) { toast(t("toast.sheetExportError"), true); }
  }

  function setLockProgress(done, total, label) {
    const box = $("lock-progress"), fill = $("lock-bar-fill"), lb = $("lock-label");
    if (!box) return;
    box.hidden = false;
    const pct = total ? Math.round((done / total) * 100) : 0;
    if (fill) fill.style.width = pct + "%";
    if (lb) lb.textContent = label || t("palette.lockProgress", {cur: done, total: total});
  }
  function hideLockProgress() {
    const box = $("lock-progress");
    if (box) box.hidden = true;
  }

  async function startSheetLock() {
    if (!state.pid || state.sheetFrames.length < 2) return;
    if (state.lockBusy) return;
    try {
      const r = await sheetApi("/sheet/apply-lock", {
        method: "POST",
        headers: { "content-type": "application/json", "if-match": '"' + state.revision + '"' },
        body: JSON.stringify({ palette_hex: state.palette }),
      });
      if (!r.ok) {
        const j = await r.json().catch(function () { return {}; });
        toast(t("toast.lockFail", {msg: errText(j, r.status)}), true);
        return;
      }
      const j = await r.json();
      state.lockJobId = j.job_id;
      state.lockBusy = true;
      if (state.previewAbort) { state.previewAbort.abort(); state.previewAbort = null; }
      clearTimeout(state.previewTimer);
      renderFilmstrip();
      setLockProgress(0, j.total || state.sheetFrames.length);
      pollSheetLock();
    } catch (e) { toast(t("toast.lockError"), true); }
  }

  async function pollSheetLock() {
    if (!state.lockJobId) return;
    clearTimeout(state.lockTimer);
    try {
      const r = await sheetApi("/jobs/" + state.lockJobId);
      if (!r.ok) { hideLockProgress(); state.lockJobId = null; state.lockBusy = false; renderFilmstrip(); return; }
      const j = await r.json();
      if (j.status === "running") {
        setLockProgress(j.done || 0, j.total || 0);
        state.lockTimer = setTimeout(pollSheetLock, 150);
        return;
      }
      state.lockJobId = null;
      state.lockBusy = false;
      if (j.status === "done") {
        setLockProgress(j.total || 0, j.total || 0, t("palette.lockDone"));
        toast(t("toast.lockApplied"));
        state.undo = []; state.redo = [];  // old palettes would undo the lock
        state.paletteLockApplied = true;
        await loadSheet();
        await reloadActiveFrame();
        renderAtlasHint();
        $("lock-progress").hidden = true;
      } else if (j.status === "cancelled") {
        toast(t("toast.lockCancelled"));
        hideLockProgress();
      } else {
        toast(t("toast.lockFail", {msg: j.error || j.error_frame || "error"}), true);
        hideLockProgress();
      }
      renderFilmstrip();
    } catch (e) { hideLockProgress(); state.lockJobId = null; state.lockBusy = false; renderFilmstrip(); }
  }

  async function cancelSheetLock() {
    if (!state.pid || !state.lockJobId) return;
    try {
      await sheetApi("/jobs/" + state.lockJobId + "/cancel", { method: "POST" });
    } catch (e) { /* poll will settle */ }
  }

  async function reloadActiveFrame() {
    if (!state.pid) return;
    try {
      const r = await apiFetch("/api/projects/" + state.pid + "/sheet/frames/" + encodeURIComponent(state.activeFid),
        { credentials: "same-origin" });
      if (r.ok) applyResult(await r.json());
    } catch (e) { /* ignore */ }
  }

  // ---- export -----------------------------------------------------------
  function enableExport(on) {
    ["btn-export-png", "btn-export-gpl", "btn-export-zip", "btn-copy-png"].forEach(function (id) {
      const b = $(id); if (b) b.disabled = !on;
    });
  }

  async function doExport(fmt) {
    if (!state.pid || !state.result) return;
    try {
      const scaleSel = $("export-scale");
      const scale = scaleSel ? scaleSel.value : "1";
      const r = await api("/api/projects/" + state.pid + "/export?format=" + fmt
        + (scale && scale !== "1" ? "&scale=" + scale : "")
        + (state.activeFid && state.activeFid !== "0" ? "&frame_id=" + encodeURIComponent(state.activeFid) : ""), {
        method: "POST",
        headers: { "if-match": '"' + state.revision + '"' },
      });
      if (!r.ok) {
        const j = await r.json().catch(function () { return {}; });
        toast(t("toast.exportFail", {msg: errText(j, r.status)}), true);
        return;
      }
      const blob = await r.blob();
      const cd = r.headers.get("content-disposition") || "";
      const name = downloadName(cd, "gridlock." + fmt);
      // A-19: inside the packaged desktop app use the native SAVE_DIALOG bridge
      const bridge = window.pywebview && window.pywebview.api && window.pywebview.api.save_file;
      if (typeof bridge === "function") {
        const b64 = await blobToB64(blob);
        const res = await bridge(name, b64);
        if (res && res.status === "saved") {
          toast(t("toast.saved", {path: res.path || name}));
        } else if (res && res.status === "cancelled") {
          /* user cancelled: stay quiet */
        } else {
          toast(t("toast.exportFail", {msg: (res && (res.message || res.code)) || "unknown"}), true);
        }
        return;
      }
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = name;
      document.body.appendChild(a);
      a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
      toast(t("toast.exported", {name: name}));
    } catch (e) {
      toast(t("toast.exportError"), true);
    }
  }

  function blobToB64(blob) {
    return new Promise(function (resolve, reject) {
      const fr = new FileReader();
      fr.onload = function () {
        const s = String(fr.result || "");
        const i = s.indexOf(",");
        resolve(i >= 0 ? s.slice(i + 1) : s);
      };
      fr.onerror = function () { reject(fr.error || new Error("read failed")); };
      fr.readAsDataURL(blob);
    });
  }

  // ---- v2.5 (2.0 Step 5): 3D face-mapping preview --------------------------
  const VIEW3D_FACES = ["front", "back", "left", "right", "top", "bottom"];
  const VIEW3D_FACE_SHAPES = ["cube", "box"];
  let view3dDragEndedAt = 0;
  state.view3dFaces = state.view3dFaces || {};

  function view3dParams() {
    const shape = $("view3d-shape") ? $("view3d-shape").value : "cube";
    const size = $("view3d-size") ? $("view3d-size").value : "256";
    const yaw = $("view3d-yaw") ? $("view3d-yaw").value : "30";
    const pitch = $("view3d-pitch") ? $("view3d-pitch").value : "20";
    return { shape: shape, size: size, yaw: yaw, pitch: pitch };
  }

  function view3dModalOpen() {
    const m = $("view3d-modal");
    return !!(m && !m.hidden);
  }

  function syncView3dModal() {
    const pairs = [["view3d-shape", "view3d-m-shape"], ["view3d-size", "view3d-m-size"],
                   ["view3d-yaw", "view3d-m-yaw"], ["view3d-pitch", "view3d-m-pitch"]];
    pairs.forEach(function (pr) {
      const a = $(pr[0]), b = $(pr[1]);
      if (a && b) b.value = a.value;
    });
    if ($("view3d-m-yaw-val") && $("view3d-yaw")) $("view3d-m-yaw-val").textContent = $("view3d-yaw").value;
    if ($("view3d-m-pitch-val") && $("view3d-pitch")) $("view3d-m-pitch-val").textContent = $("view3d-pitch").value;
  }

  function openView3dModal() {
    const m = $("view3d-modal");
    if (!m) return;
    // default the big preview to the crispest size the panel offers
    if ($("view3d-size") && $("view3d-size").value !== "512") $("view3d-size").value = "512";
    syncView3dModal();
    renderFaceSlots();
    m.hidden = false;
    refreshView3d();
  }

  function closeView3dModal() {
    const m = $("view3d-modal");
    if (m) m.hidden = true;
  }

  // v2.5 re-check 9 (problem 3): the sliders must follow the drag live.  A
  // throttle (~70 ms) keeps at most one request in flight: the previous one is
  // aborted and a trailing timer always renders the final value.
  // v2.5 owner re-check 10 (failure 2): the 3D preview is rendered in the
  // browser (canvas 2D, View3DRender — the same geometry/projection/shading
  // as gridlock/view3d.py).  Drag and sliders redraw every frame with no
  // server request; exports (PNG/GIF/OBJ) still come from the server with the
  // same shape/yaw/pitch/size/faces.  scheduleView3d only coalesces redraws
  // into one requestAnimationFrame.
  let view3dRaf = null;
  let view3dCanvas = null;

  function scheduleView3d() {
    if (view3dRaf) return;
    const raf = (typeof requestAnimationFrame === "function")
      ? requestAnimationFrame : function (fn) { return setTimeout(fn, 16); };
    view3dRaf = raf(function () { view3dRaf = null; refreshView3d(); });
  }

  function view3dFaceSources() {
    const out = {};
    const faces = state.view3dFaces || {};
    Object.keys(faces).forEach(function (f) {
      const v = faces[f];
      if (!v || !v.idx_b64) return;
      if (!v._idx) v._idx = b64ToBytes(v.idx_b64);
      out[f] = { idx: v._idx, palette: v.palette || [], w: v.cols, h: v.rows };
    });
    return out;
  }

  function refreshView3d() {
    const img = $("view3d-img");
    const mimg = $("view3d-m-img");
    if ((!img && !mimg) || !state.result || !state.idx) return;
    if (typeof window.View3DRender === "undefined") return;
    const p = view3dParams();
    const size = Math.max(8, Math.min(1024, parseInt(p.size, 10) || 256));
    const src = { idx: state.idx, palette: state.palette || [],
                  w: state.cols, h: state.rows };
    const faces = view3dFaceSources();
    try {
      if (!view3dCanvas) view3dCanvas = document.createElement("canvas");
      const url = window.View3DRender.renderToDataUrl(
        src, p.shape, parseFloat(p.yaw) || 0, parseFloat(p.pitch) || 0,
        size, faces, view3dCanvas);
      if (img) img.src = url;
      if (mimg) mimg.src = url;
    } catch (e) { /* preview only — keep the last image */ }
  }

  // ---- v2.5 re-check 9: per-face textures (cube / box) ---------------------
  function faceLabelKey(f) { return "view3d.face" + f.charAt(0).toUpperCase() + f.slice(1); }

  function faceShapeOk() {
    const shape = $("view3d-shape") ? $("view3d-shape").value : "cube";
    return VIEW3D_FACE_SHAPES.indexOf(shape) >= 0;
  }

  function renderFaceSlots() {
    ["view3d-faces", "view3d-m-faces"].forEach(function (cid) {
      const box = $(cid);
      if (!box) return;
      const modal = cid === "view3d-m-faces";
      const ok = faceShapeOk();
      box.innerHTML = "";
      VIEW3D_FACES.forEach(function (f) {
        const row = document.createElement("div");
        row.className = "face-slot" + (ok ? "" : " disabled");
        const nm = document.createElement("span");
        nm.className = "face-name";
        nm.textContent = t(faceLabelKey(f));
        row.appendChild(nm);
        const inp = document.createElement("input");
        inp.type = "file"; inp.accept = "image/*";
        inp.className = "face-file";
        inp.id = (modal ? "view3d-m-face-" : "view3d-face-") + f;
        inp.disabled = !ok;
        inp.hidden = true;
        inp.tabIndex = -1;
        inp.addEventListener("change", function () {
          if (inp.files && inp.files[0]) uploadView3dFace(f, inp.files[0]);
        });
        row.appendChild(inp);
        // v2.5 round 15: the native file input's own text ("Choose file" /
        // "No file chosen") follows the browser language, so use a custom
        // button + localized placeholder instead.
        const pick = document.createElement("button");
        pick.type = "button";
        pick.className = "mini face-pick";
        pick.id = inp.id + "-pick";
        pick.textContent = t("view3d.faceChoose");
        pick.disabled = !ok;
        pick.addEventListener("click", function () { inp.click(); });
        row.appendChild(pick);
        const fn = document.createElement("span");
        fn.className = "face-file-name";
        fn.id = inp.id + "-name";
        const cur = (state.view3dFaces || {})[f];
        fn.textContent = cur ? cur.filename : t("view3d.faceNone");
        if (cur && cur.escalated) {
          const pt = document.createElement("span");
          pt.className = "face-pitch";
          pt.textContent = t("view3d.facePitch", {p: Number(cur.pitch || 0).toFixed(cur.pitch && cur.pitch % 1 ? 1 : 0)});
          fn.appendChild(pt);
        }
        row.appendChild(fn);
        const clr = document.createElement("button");
        clr.type = "button"; clr.className = "mini";
        clr.id = inp.id + "-clear";
        clr.textContent = t("view3d.faceClear");
        clr.disabled = !ok || !cur;
        clr.addEventListener("click", function () { clearView3dFace(f); });
        row.appendChild(clr);
        box.appendChild(row);
      });
      const dis = $(modal ? "view3d-m-faces-disabled" : "view3d-faces-disabled");
      if (dis) dis.hidden = ok;
    });
  }

  async function loadView3dFaces() {
    if (!state.pid) return;
    const fid = (state.activeFid && state.activeFid !== "0") ? state.activeFid : "0";
    try {
      const r = await api("/api/projects/" + state.pid + "/frames/" + encodeURIComponent(fid)
        + "/view3d/faces", {});
      if (r.ok) {
        const j = await r.json();
        state.view3dFaces = j.faces || {};
      }
    } catch (e) { /* preview only */ }
    renderFaceSlots();
    refreshView3d();
  }

  async function uploadView3dFace(face, file) {
    if (!state.pid) return;
    const fid = (state.activeFid && state.activeFid !== "0") ? state.activeFid : "0";
    const fn = $("view3d-face-" + face + "-name");
    if (fn) fn.textContent = t("view3d.faceLoading");
    try {
      const r = await api("/api/projects/" + state.pid + "/frames/" + encodeURIComponent(fid)
        + "/view3d/faces/" + encodeURIComponent(face) + "?filename=" + encodeURIComponent(file.name || (face + ".png")),
        { method: "POST", headers: { "content-type": file.type || "application/octet-stream" }, body: file });
      if (!r.ok) {
        const j = await r.json().catch(function () { return {}; });
        toast(t("view3d.faceFailed", {msg: errText(j, r.status)}), true);
        renderFaceSlots();
        return;
      }
      const j = await r.json();
      state.view3dFaces[face] = {
        filename: j.filename || file.name, cols: j.cols, rows: j.rows,
        pitch: j.pitch, escalated: !!j.escalated,
        palette: j.palette || [], idx_b64: j.idx_b64 || "",
      };
      renderFaceSlots();
      refreshView3d();
    } catch (e) {
      toast(t("view3d.faceFailed", {msg: e.message}), true);
      renderFaceSlots();
    }
  }

  async function clearView3dFace(face) {
    if (!state.pid) return;
    const fid = (state.activeFid && state.activeFid !== "0") ? state.activeFid : "0";
    try {
      const r = await api("/api/projects/" + state.pid + "/frames/" + encodeURIComponent(fid)
        + "/view3d/faces/" + encodeURIComponent(face), { method: "DELETE" });
      if (!r.ok) {
        const j = await r.json().catch(function () { return {}; });
        toast(t("view3d.faceFailed", {msg: errText(j, r.status)}), true);
        return;
      }
      delete state.view3dFaces[face];
      renderFaceSlots();
      refreshView3d();
    } catch (e) { toast(t("view3d.faceFailed", {msg: e.message}), true); }
  }

  function setView3dAngles(yaw, pitch) {
    yaw = ((Math.round(yaw) % 360) + 360) % 360;
    pitch = Math.max(-80, Math.min(80, Math.round(pitch)));
    const y = $("view3d-yaw"), p = $("view3d-pitch");
    if (y) y.value = String(yaw);
    if (p) p.value = String(pitch);
    if ($("view3d-yaw-val")) $("view3d-yaw-val").textContent = String(yaw);
    if ($("view3d-pitch-val")) $("view3d-pitch-val").textContent = String(pitch);
    if (view3dModalOpen()) syncView3dModal();
    scheduleView3d(60);
  }

  // v2.5 re-check 9 (problem 4): drag the preview to turn it (mouse + touch).
  function bindView3dDrag(el) {
    if (!el) return;
    // v2.5 re-check 9: an <img> starts the browser's native image drag on the
    // first mouse move, which swallows the following pointermove events (the
    // drag only moved one step).  Mark it non-draggable and cancel dragstart.
    try { el.draggable = false; } catch (err) { /* ignore */ }
    el.addEventListener("dragstart", function (e) { e.preventDefault(); });
    let drag = null;
    el.addEventListener("pointerdown", function (e) {
      if (e.button !== undefined && e.button !== 0) return;
      drag = { id: e.pointerId, x: e.clientX, y: e.clientY,
               yaw: parseFloat(($("view3d-yaw") || {}).value || "30"),
               pitch: parseFloat(($("view3d-pitch") || {}).value || "20"),
               moved: false };
      try { el.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
    });
    el.addEventListener("pointermove", function (e) {
      if (!drag || e.pointerId !== drag.id) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (!drag.moved && (Math.abs(dx) + Math.abs(dy)) > 3) drag.moved = true;
      if (!drag.moved) return;
      e.preventDefault();
      setView3dAngles(drag.yaw + dx * 0.5, drag.pitch - dy * 0.5);
    });
    function endDrag(e) {
      if (!drag) return;
      if (e && e.pointerId !== undefined && e.pointerId !== drag.id) return;
      if (drag.moved) view3dDragEndedAt = Date.now();
      drag = null;
    }
    el.addEventListener("pointerup", endDrag);
    el.addEventListener("pointercancel", endDrag);
  }

  async function view3dExport(fmt) {
    if (!state.pid || !state.result) return;
    const p = view3dParams();
    const fid = (state.activeFid && state.activeFid !== "0") ? state.activeFid : "0";
    try {
      const r = await api("/api/projects/" + state.pid + "/frames/" + encodeURIComponent(fid)
        + "/view3d/export?format=" + fmt + "&shape=" + encodeURIComponent(p.shape)
        + "&yaw=" + encodeURIComponent(p.yaw) + "&pitch=" + encodeURIComponent(p.pitch)
        + "&size=" + encodeURIComponent(p.size), {
        method: "POST",
        headers: { "if-match": '"' + state.revision + '"' },
      });
      if (!r.ok) {
        const j = await r.json().catch(function () { return {}; });
        toast(t("toast.exportFail", {msg: errText(j, r.status)}), true);
        return;
      }
      const blob = await r.blob();
      const cd = r.headers.get("content-disposition") || "";
      const name = downloadName(cd, "gridlock_3d." + fmt);
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = name;
      document.body.appendChild(a);
      a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
      toast(t("toast.exported", {name: name}));
    } catch (e) {
      toast(t("toast.exportError"), true);
    }
  }

  function bindView3d() {
    if (!$("view3d-shape")) return;
    ["view3d-shape", "view3d-size", "view3d-yaw", "view3d-pitch"].forEach(function (id) {
      const el = $(id);
      if (!el) return;
      el.addEventListener("input", function () {
        if (id === "view3d-yaw" && $("view3d-yaw-val")) $("view3d-yaw-val").textContent = el.value;
        if (id === "view3d-pitch" && $("view3d-pitch-val")) $("view3d-pitch-val").textContent = el.value;
        if (view3dModalOpen()) syncView3dModal();
        if (id === "view3d-shape") renderFaceSlots();
        scheduleView3d(0);
      });
      el.addEventListener("change", function () {
        if (id === "view3d-shape") renderFaceSlots();
        scheduleView3d(0);
      });
    });
    ["view3d-png", "view3d-gif", "view3d-obj", "view3d-m-png", "view3d-m-gif", "view3d-m-obj"].forEach(function (id) {
      const btn = $(id);
      if (!btn) return;
      btn.addEventListener("click", function () {
        view3dExport(id.indexOf("-png") > 0 ? "png" : (id.indexOf("-gif") > 0 ? "gif" : "obj"));
      });
    });
    // large preview: button, double-click on the panel image, Esc / backdrop
    const big = $("view3d-big");
    if (big) big.addEventListener("click", openView3dModal);
    const pimg = $("view3d-img");
    if (pimg) pimg.addEventListener("dblclick", function () {
      if (Date.now() - view3dDragEndedAt < 500) return;   // a drag is not a double-click
      openView3dModal();
    });
    bindView3dDrag(pimg);
    bindView3dDrag($("view3d-m-img"));
    const mclose = $("view3d-modal-close");
    if (mclose) mclose.addEventListener("click", closeView3dModal);
    const modal = $("view3d-modal");
    if (modal) modal.addEventListener("click", function (e) {
      if (e.target === modal) closeView3dModal();
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && view3dModalOpen()) closeView3dModal();
    });
    [["view3d-m-shape", "view3d-shape"], ["view3d-m-size", "view3d-size"],
     ["view3d-m-yaw", "view3d-yaw"], ["view3d-m-pitch", "view3d-pitch"]].forEach(function (pr) {
      const el = $(pr[0]), src = $(pr[1]);
      if (!el || !src) return;
      el.addEventListener("input", function () {
        src.value = el.value;
        if (pr[0] === "view3d-m-yaw" && $("view3d-m-yaw-val")) $("view3d-m-yaw-val").textContent = el.value;
        if (pr[0] === "view3d-m-yaw" && $("view3d-yaw-val")) $("view3d-yaw-val").textContent = el.value;
        if (pr[0] === "view3d-m-pitch" && $("view3d-m-pitch-val")) $("view3d-m-pitch-val").textContent = el.value;
        if (pr[0] === "view3d-m-pitch" && $("view3d-pitch-val")) $("view3d-pitch-val").textContent = el.value;
        if (pr[0] === "view3d-m-shape") renderFaceSlots();
        scheduleView3d(0);
      });
      el.addEventListener("change", function () {
        if (pr[0] === "view3d-m-shape") renderFaceSlots();
        scheduleView3d(0);
      });
    });
    renderFaceSlots();
    loadView3dFaces();
  }

  // ---- v0.4.0: copy result PNG to clipboard (Ctrl+C / button) ------------
  async function copyResultPng() {
    if (!state.pid || !state.result) return;
    const scaleSel = $("export-scale");
    const scale = scaleSel ? scaleSel.value : "1";
    try {
      const r = await api("/api/projects/" + state.pid + "/export?format=png"
        + (scale && scale !== "1" ? "&scale=" + scale : "")
        + (state.activeFid && state.activeFid !== "0" ? "&frame_id=" + encodeURIComponent(state.activeFid) : ""), {
        method: "POST",
        headers: { "if-match": '"' + state.revision + '"' },
      });
      if (!r.ok) { toast(t("toast.copyFailNoResult"), true); return; }
      const blob = await r.blob();
      if (navigator.clipboard && window.ClipboardItem) {
        await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
        toast(t("toast.copied"));
        return;
      }
      // pywebview / older browser fallback: hand the bytes to the host
      const bridge = window.pywebview && window.pywebview.api && window.pywebview.api.copy_png;
      if (typeof bridge === "function") {
        const res = await bridge(await blobToB64(blob));
        if (res && res.status === "ok") { toast(t("toast.copied")); return; }
      }
      toast(t("toast.clipboardUnsupported"), true);
    } catch (e) {
      toast(t("toast.clipboardError"), true);
    }
  }

  // ---- info -------------------------------------------------------------
  function renderInfo() {
    const el = $("info");
    if (!el) return;
    if (state.calcPending) {
      el.innerHTML = "";
      const dt = document.createElement("dt"); dt.textContent = t("info.resolution");
      const dd = document.createElement("dd"); dd.textContent = t("info.calculating");
      el.appendChild(dt); el.appendChild(dd);
      return;
    }
    if (state.uploadError) {
      el.innerHTML = "";
      const dt = document.createElement("dt"); dt.textContent = t("info.resolution");
      const dd = document.createElement("dd"); dd.textContent = t("info.failed", {msg: state.uploadError});
      el.appendChild(dt); el.appendChild(dd);
      return;
    }
    if (!state.result) return;
    const g = state.result.grid;
    const rows = [
      [t("info.resolution"), state.cols + " × " + state.rows],
      ["pitch", Number(g.pitch_x).toFixed(3) + " / " + Number(g.pitch_y).toFixed(3)],
      ["phase", Number(g.phase_x).toFixed(2) + " / " + Number(g.phase_y).toFixed(2)],
      ["bg", state.result.bg_mode || "—"],
      [t("info.palette"), t("palette.count", {n: state.result.palette_size || state.palette.length})],
      [t("info.transparent"), Math.round((state.result.idx0_ratio || 0) * 100) + "%"],
      ["topology", t("info.topologyCount", {n: state.result.topology_fixes || 0})],
    ];
    const tms = state.result.timings_ms || {};
    const total = Object.keys(tms).reduce(function (a, k) { return a + (tms[k] || 0); }, 0);
    rows.push([t("info.time"), Math.round(total) + " ms"]);
    el.innerHTML = "";
    rows.forEach(function (r) {
      const dt = document.createElement("dt"); dt.textContent = r[0];
      const dd = document.createElement("dd"); dd.textContent = r[1];
      el.appendChild(dt); el.appendChild(dd);
    });
  }

  function syncPhaseSliders() {
    $("phase-x").value = state.phaseDx; $("phase-x-val").textContent = state.phaseDx.toFixed(2);
    $("phase-y").value = state.phaseDy; $("phase-y-val").textContent = state.phaseDy.toFixed(2);
  }

  // ---- events -----------------------------------------------------------
  function bind() {
    // open file
    $("btn-open").addEventListener("click", function () { $("file-input").click(); });
    $("file-input").addEventListener("change", function (e) {
      const fl = e.target.files ? Array.prototype.slice.call(e.target.files) : [];
      clearPendingFile();
      if (!fl.length) { e.target.value = ""; return; }
      // v0.4.1: "파일 열기" replaces the project (single = one fresh image,
      // multiple = a fresh multi-frame project).  Use "+ 프레임 추가" to append.
      if (state.result) newProjectWithFiles(fl);
      else if (fl.length === 1) uploadBlob(fl[0], fl[0].name);
      else newProjectWithFiles(fl);
      e.target.value = "";
    });

    // v0.4.1: "+ 프레임 추가" button + filmstrip drop ALWAYS append (never replace)
    const addBtn = $("btn-add-frame"), frameInput = $("frame-input"), fsw = $("filmstrip-wrap");
    if (addBtn && frameInput) {
      addBtn.addEventListener("click", function () {
        if (state.lockBusy) { toast(t("film.busy"), true); return; }
        frameInput.click();
      });
      frameInput.addEventListener("change", function (e) {
        const fl = e.target.files ? Array.prototype.slice.call(e.target.files) : [];
        if (fl.length) addSheetFiles(fl);
        e.target.value = "";
      });
    }
    if (fsw) {
      ["dragenter", "dragover"].forEach(function (ev) {
        fsw.addEventListener(ev, function (e) {
          e.preventDefault(); e.stopPropagation();
          fsw.classList.add("dragover");
        });
      });
      ["dragleave", "drop"].forEach(function (ev) {
        fsw.addEventListener(ev, function (e) {
          e.preventDefault(); e.stopPropagation();
          fsw.classList.remove("dragover");
          if (ev === "drop") {
            const fl = e.dataTransfer && e.dataTransfer.files ? Array.prototype.slice.call(e.dataTransfer.files) : [];
            if (fl.length) addSheetFiles(fl);      // always append
          }
        });
      });
    }

    // drag & drop on the whole stage (canvas area)
    const dz = $("dropzone");
    const stage = $("stage");
    ["dragenter", "dragover"].forEach(function (ev) {
      stage.addEventListener(ev, function (e) {
        e.preventDefault();
        stage.classList.add("dragging-file");
        if (dz && !dz.hidden) dz.classList.add("drag");
      });
    });
    ["dragleave", "drop"].forEach(function (ev) {
      stage.addEventListener(ev, function (e) {
        e.preventDefault();
        stage.classList.remove("dragging-file");
        if (dz) dz.classList.remove("drag");
      });
    });
    async function newProjectWithFiles(fl) {
      // v0.4.1: a multi-file drop on the canvas starts a fresh multi-frame project
      clearPendingFile();
      sessionStorage.removeItem("gl_pid");
      state.pid = null; state.result = null; state.frameStates = {};
      state.sheetFrames = []; state.activeFid = "0";
      const ok = await ensureProject();
      if (!ok) { toast(t("toast.projectFail"), true); return; }
      await uploadBlob(fl[0], fl[0].name);
      if (fl.length > 1) await addSheetFiles(fl.slice(1));
    }
    stage.addEventListener("drop", function (e) {
      const fl = e.dataTransfer && e.dataTransfer.files ? Array.prototype.slice.call(e.dataTransfer.files) : [];
      if (fl.length === 1) {
        // single drop: append when the project already has a frame, else first upload
        if (state.result && state.sheetFrames.length >= 1) addSheetFiles(fl);
        else uploadBlob(fl[0], fl[0].name);
      } else if (fl.length > 1) {
        newProjectWithFiles(fl);
      }
    });

    // paste (Ctrl+V) — v0.4.0: overlay at once; multi-frame sheets take the
    // image as an extra frame, a single/no image replaces the current one.
    window.addEventListener("paste", function (e) {
      const items = e.clipboardData && e.clipboardData.items;
      if (!items) return;
      for (let i = 0; i < items.length; i++) {
        if (items[i].type.indexOf("image") === 0) {
          const f = items[i].getAsFile();
          if (f) {
            showLoadOverlay("step.upload");   // immediate feedback before any await
            if (state.result && state.sheetFrames.length >= 2) addSheetFiles([f]);
            else uploadBlob(f, "clipboard.png");
          }
          break;
        }
      }
    });

    // mode seg
    $("mode-group").addEventListener("click", function (e) {
      const b = e.target.closest("button[data-mode]");
      if (!b) return;
      document.querySelectorAll("#mode-group .seg").forEach(function (x) { x.classList.remove("active"); });
      b.classList.add("active");
      state.mode = b.dataset.mode;
      $("pixelize-opts").hidden = state.mode !== "pixelize";
      updateTargetSizeMax();
      if (state.result) requestPreview();
    });

    $("palette-size").addEventListener("change", function (e) {
      state.paletteSize = e.target.value;
      if (state.result) requestPreview();
    });
    $("outline").addEventListener("change", function (e) {
      state.outline = e.target.value;
      if (state.result) requestPreview();
    });

    // view seg
    $("view-modes").addEventListener("click", function (e) {
      const b = e.target.closest("button[data-view]");
      if (!b) return;
      document.querySelectorAll("#view-modes .seg").forEach(function (x) { x.classList.remove("active"); });
      b.classList.add("active");
      state.view = b.dataset.view;
      draw();
    });
    $("checker-style").addEventListener("change", function (e) { state.checker = e.target.value; draw(); });

    // zoom / pan
    $("btn-zoom-in").addEventListener("click", function () { zoomAt(1.25); });
    $("btn-zoom-out").addEventListener("click", function () { zoomAt(0.8); });
    $("btn-fit").addEventListener("click", fitZoom);
    $("btn-1to1").addEventListener("click", function () { state.zoom = 1; applyTransform(); updateSplitHandle(); });

    const vp = $("viewport");
    vp.addEventListener("wheel", function (e) {
      e.preventDefault();
      zoomAt(e.deltaY < 0 ? 1.15 : 1 / 1.15, e.clientX, e.clientY);
    }, { passive: false });

    vp.addEventListener("pointerdown", function (e) {
      if (e.target.closest("#split-handle")) { state.draggingSplit = true; return; }
      if (state.partsBrushOn && state.partsPartMap) { partsBrushDown(e); vp.setPointerCapture(e.pointerId); return; }
      if (state.partsLineOn && state.partsPartMap) { partsLineDown(e); vp.setPointerCapture(e.pointerId); return; }
      if (state.wandOn && state.result) { wandClick(e); return; }
      if (state.maskOn && state.result) { maskClick(e); return; }
      state.draggingPan = true;
      vp.classList.add("panning");
      vp.setPointerCapture(e.pointerId);
      state._px = e.clientX; state._py = e.clientY;
      state._clickStart = { id: e.pointerId, x: e.clientX, y: e.clientY, moved: false };
    });
    vp.addEventListener("pointermove", function (e) {
      if (state.partsStroke) { partsBrushMove(e); return; }
      if (state.partsLinePts) { partsLineMove(e); return; }
      if (state.partsBrushOn && state.partsPartMap) {
        // v0.6.5: hover probe — outline the cell that would be painted
        const hc = partsCellAt(e);
        const prev = state.partsHoverCell;
        const same = hc && prev && hc.r === prev.r && hc.c === prev.c;
        if (!same) {
          state.partsHoverCell = hc;
          partsStrokeCanvas();
          paintStrokePreview();
          draw();
        }
      }
      if (state.draggingSplit) {
        const r = vp.getBoundingClientRect();
        const x = (e.clientX - r.left - state.panX) / (state.imgW * state.zoom);
        state.splitRatio = Math.max(0.02, Math.min(0.98, x));
        draw();
        return;
      }
      if (state.draggingPan) {
        if (state._clickStart && Math.hypot(e.clientX - state._clickStart.x, e.clientY - state._clickStart.y) > 4) {
          state._clickStart.moved = true;
        }
        state.panX += e.clientX - state._px; state.panY += e.clientY - state._py;
        state._px = e.clientX; state._py = e.clientY;
        applyTransform(); updateSplitHandle();
      }
    });
    ["pointerup", "pointercancel"].forEach(function (ev) {
      vp.addEventListener(ev, function (e) {
        if (state.partsStroke) { partsBrushUp(); }
        if (state.partsLinePts) { partsLineUp(); }
        const cs = state._clickStart;
        state._clickStart = null;
        state.draggingPan = false; state.draggingSplit = false;
        vp.classList.remove("panning");
        // v0.5.8: a pure click (<= 4px) on the After side samples the dot's colour
        if (ev === "pointerup" && cs && !cs.moved && e.pointerId === cs.id) pickClick(e);
      });
    });

    const handle = $("split-handle");
    handle.addEventListener("pointerdown", function (e) { e.stopPropagation(); state.draggingSplit = true; });

    // sliders
    $("phase-x").addEventListener("input", function (e) {
      state.phaseDx = parseFloat(e.target.value);
      $("phase-x-val").textContent = state.phaseDx.toFixed(2);
      schedulePreview();
    });
    $("phase-y").addEventListener("input", function (e) {
      state.phaseDy = parseFloat(e.target.value);
      $("phase-y-val").textContent = state.phaseDy.toFixed(2);
      schedulePreview();
    });
    $("phase-reset").addEventListener("click", function () {
      state.phaseDx = 0; state.phaseDy = 0; syncPhaseSliders(); schedulePreview();
    });
    $("orphan-de").addEventListener("input", function (e) {
      state.orphanDe = parseFloat(e.target.value);
      $("orphan-de-val").textContent = state.orphanDe.toFixed(2);
      schedulePreview();
    });
    $("target-size").addEventListener("input", function (e) {
      state.targetSize = parseInt(e.target.value, 10);
      $("target-size-val").textContent = state.targetSize;
      schedulePreview();
    });

    // v0.3.0: manual grid input + ambiguous banner
    $("manual-kind").addEventListener("change", function () {
      // v0.4.1: switching kind shows this frame's applied manual grid (if any)
      // or the current cols/rows / pitch (direct input "1, 1" included)
      syncManualInputs();
    });
    $("manual-apply").addEventListener("click", async function () {
      if (!state.result) return;
      const kind = $("manual-kind").value;
      if (kind === "grid") {
        const a = parseInt($("manual-a").value, 10);
        const b = parseInt($("manual-b").value, 10);
        if (!(a >= 1) || !(b >= 1)) { toast(t("manual.errGridMin"), true); return; }
        if (a > 1024 || b > 1024) { toast(t("manual.errGridRange"), true); return; }
        state.manual = { kind: "grid", cols: a, rows: b };
      } else {
        const pa = parseFloat($("manual-a").value), pb = parseFloat($("manual-b").value);
        if (!(pa >= 1) || !(pb >= 1)) { toast(t("manual.errPitchMin"), true); return; }
        if (!isFinite(pa) || !isFinite(pb) || pa > 1024 || pb > 1024) { toast(t("manual.errPitchRange"), true); return; }
        state.manual = { kind: "pitch", pitch_x: pa, pitch_y: pb };
      }
      // v0.4.1: a manual grid only exists in Snap mode — switch back automatically
      if (state.mode === "pixelize") {
        setModeUi("snap");
        toast(t("manual.switchedToSnap"));
      }
      updateManualUi(); updateBanner();
      await requestPreview();
    });
    $("manual-auto").addEventListener("click", async function () {
      state.manual = null;
      updateManualUi(); updateBanner();
      const j = await requestPreview();
      // v0.4.2: sync the inputs with the automatic result's real cols/rows or
      // pitch (2dp) for the currently selected manual-kind dropdown.
      if (j && j.grid) {
        const g = j.grid;
        if ($("manual-kind").value === "pitch") {
          $("manual-a").value = Math.max(1, Math.round(Number(g.pitch_x) * 100) / 100).toFixed(2);
          $("manual-b").value = Math.max(1, Math.round(Number(g.pitch_y) * 100) / 100).toFixed(2);
        } else {
          $("manual-a").value = g.cols;
          $("manual-b").value = g.rows;
        }
      }
    });
    $("ambiguous-dismiss").addEventListener("click", function () {
      state.bannerDismissed = true;
      updateBanner();
    });
    // v0.5.6: auto-Pixelize banner — "Retry with Snap" (6 s budget) / close
    const apzRetry = $("auto-pixelize-retry");
    if (apzRetry) apzRetry.addEventListener("click", retryAutoPzWithSnap);
    const apzDismiss = $("auto-pixelize-dismiss");
    if (apzDismiss) apzDismiss.addEventListener("click", hideAutoPzBanner);
    const mxDismiss = $("mixel-dismiss");
    if (mxDismiss) mxDismiss.addEventListener("click", function () {
      state.mixelDismissed = true; renderMixelBanner();
    });

    // v0.3.0 Step 3: sheet controls
    $("btn-sheet-zip").addEventListener("click", doSheetExport);
    bindView3d();
    const atlasSel = $("atlas-palette-mode");
    if (atlasSel) atlasSel.addEventListener("change", function () { renderAtlasHint(); });
    $("sheet-lock").addEventListener("click", startSheetLock);
    $("lock-cancel").addEventListener("click", cancelSheetLock);

    // v0.6.5: right-panel accordion — collapsed by default, open sections remembered
    (function bindAccordion() {
      const KEY = "gl_panel_acc";
      let open = [];
      try { open = JSON.parse(localStorage.getItem(KEY) || "[]"); } catch (e) { open = []; }
      if (!Array.isArray(open)) open = [];
      const secs = Array.prototype.slice.call(document.querySelectorAll("#right-panel .acc"));
      secs.forEach(function (sec) {
        const head = sec.querySelector(".acc-head");
        const body = sec.querySelector(".acc-body");
        if (!head || !body) return;
        const key = head.dataset.acc;
        const isOpen = open.indexOf(key) >= 0;
        sec.classList.toggle("open", isOpen);
        head.setAttribute("aria-expanded", isOpen ? "true" : "false");
        body.hidden = !isOpen;
        const caret = head.querySelector(".acc-caret");
        if (caret) caret.textContent = isOpen ? "▾" : "▸";
        head.addEventListener("click", function () {
          const now = !sec.classList.contains("open");
          sec.classList.toggle("open", now);
          head.setAttribute("aria-expanded", now ? "true" : "false");
          body.hidden = !now;
          if (caret) caret.textContent = now ? "▾" : "▸";
          const cur = [];
          secs.forEach(function (s2) {
            const h2 = s2.querySelector(".acc-head");
            if (s2.classList.contains("open") && h2) cur.push(h2.dataset.acc);
          });
          try { localStorage.setItem(KEY, JSON.stringify(cur)); } catch (e) { /* ignore */ }
        });
      });
    })();

    // v0.4.5: language selector — applies at once without reload, saved
    const langSel = $("lang-select");
    if (langSel) {
      langSel.value = state.lang;
      langSel.addEventListener("change", function (e) { setLang(e.target.value); });
    }

    // exports
    $("btn-copy-png").addEventListener("click", copyResultPng);
    $("load-cancel").addEventListener("click", cancelLoadJob);
    $("btn-export-png").addEventListener("click", function () { doExport("png"); });
    $("btn-export-gpl").addEventListener("click", function () { doExport("gpl"); });
    $("btn-export-zip").addEventListener("click", function () { doExport("zip"); });

    // mask + undo/redo
    $("mask-toggle").addEventListener("click", function () {
      state.maskOn = !state.maskOn;
      if (state.maskOn) { state.wandOn = false; renderWandToggle(); }
      $("mask-toggle").classList.toggle("primary", state.maskOn);
      toast(t(state.maskOn ? "toast.maskOn" : "toast.maskOff"));
    });
    const bgT = $("bg-remove-toggle");
    if (bgT) bgT.addEventListener("click", toggleBgRemove);
    const wandT = $("wand-toggle");
    if (wandT) wandT.addEventListener("click", toggleWand);
    // v2.0 Step 4: Parts Split (Beta)
    if ($("parts-propose")) $("parts-propose").addEventListener("click", partsPropose);
    if ($("parts-reset")) $("parts-reset").addEventListener("click", function () {
      // v0.6.5: full reset — drop the proposal and every edit, back to the
      // empty panel (was: re-propose, which looked like nothing happened)
      if (!state.parts || !state.parts.exists) return;
      partsEdit("clear", {}, true).then(function (ok) {
        if (!ok) return;
        state.partsSelected = new Set(); state.partsHidden = new Set();
        state.partsActive = 1; state.partsNewTarget = false; state.partsHover = 0;
        if ($("parts-new-part")) $("parts-new-part").classList.remove("primary");
        resetPartsUi();
        toast(t("toast.partsCleared"));
      });
    });
    if ($("parts-line")) $("parts-line").addEventListener("click", partsToggleLine);
    if ($("parts-undo")) $("parts-undo").addEventListener("click", function () { partsEdit("undo", {}, true); });
    if ($("parts-redo")) $("parts-redo").addEventListener("click", function () { partsEdit("redo", {}, true); });
    if ($("parts-merge")) $("parts-merge").addEventListener("click", function () {
      const ids = Array.from(state.partsSelected);
      if (ids.length < 2) return;
      state.partsSelected = new Set();
      partsEdit("merge", { part_ids: ids }, true);
    });
    if ($("parts-brush")) $("parts-brush").addEventListener("click", partsToggleBrush);
    if ($("parts-brush-size")) $("parts-brush-size").addEventListener("change", function (e) {
      state.partsBrushSize = Math.max(1, Math.min(32, parseInt(e.target.value, 10) || 1));
    });
    if ($("parts-new-part")) $("parts-new-part").addEventListener("click", function () {
      state.partsNewTarget = !state.partsNewTarget;
      $("parts-new-part").classList.toggle("primary", state.partsNewTarget);
      renderPartsList();
    });
    if ($("parts-select-all")) $("parts-select-all").addEventListener("click", function () { partsSelectAll(); });
    if ($("parts-delete-selected")) $("parts-delete-selected").addEventListener("click", function () { partsDeleteSelected(); });
    if ($("parts-export-aseprite")) $("parts-export-aseprite").addEventListener("click", function () { partsExport("aseprite"); });
    if ($("parts-export-zip")) $("parts-export-zip").addEventListener("click", function () { partsExport("zip"); });
    $("undo-btn").addEventListener("click", undoPalette);
    $("redo-btn").addEventListener("click", redoPalette);
    const hitlUndoBtn = $("hitl-undo");
    if (hitlUndoBtn) hitlUndoBtn.addEventListener("click", undoHitl);

    window.addEventListener("keydown", function (e) {
      const tag = (e.target && e.target.tagName) || "";
      const typing = tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA" || (e.target && e.target.isContentEditable);
      if (typing) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); undoPalette(); }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") { e.preventDefault(); redoPalette(); }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "c" && state.result) { e.preventDefault(); copyResultPng(); }
      if (e.key === "Escape") clearPick();
      if (e.key === "1") fitZoom();
      if (e.key === "0") { state.zoom = 1; applyTransform(); updateSplitHandle(); }
      // v0.6.5: keyboard pan — arrows and WASD move the canvas
      const pan = panKeyDelta(e.key, e.shiftKey);
      if (pan) { e.preventDefault(); panBy(pan[0], pan[1]); }
    });
  }

  // v0.6.5: keyboard panning. Arrows/WASD nudge the view; Shift moves faster.
  function panKeyDelta(key, fast) {
    const k = String(key || "").toLowerCase();
    const step = fast ? 96 : 32;
    if (k === "arrowleft" || k === "a") return [-step, 0];
    if (k === "arrowright" || k === "d") return [step, 0];
    if (k === "arrowup" || k === "w") return [0, -step];
    if (k === "arrowdown" || k === "s") return [0, step];
    return null;
  }
  function panBy(dx, dy) {
    if (!state.result) return;
    state.panX += dx; state.panY += dy;
    applyTransform();
    updateSplitHandle();
  }

  function zoomAt(factor, cx, cy) {
    const vp = $("viewport").getBoundingClientRect();
    const px = cx != null ? cx - vp.left : vp.width / 2;
    const py = cy != null ? cy - vp.top : vp.height / 2;
    const old = state.zoom;
    const nz = Math.max(0.05, Math.min(64, old * factor));
    state.panX = px - (px - state.panX) * (nz / old);
    state.panY = py - (py - state.panY) * (nz / old);
    state.zoom = nz;
    applyTransform(); updateSplitHandle();
  }

  function maskClick(e) {
    const vp = $("viewport").getBoundingClientRect();
    const x = (e.clientX - vp.left - state.panX) / state.zoom;
    const y = (e.clientY - vp.top - state.panY) / state.zoom;
    const g = state.result.grid;
    // find cell from edges
    const c = Math.floor((x - g.phase_x) / g.pitch_x);
    const r = Math.floor((y - g.phase_y) / g.pitch_y);
    if (r < 0 || c < 0 || r >= state.rows || c >= state.cols) return;
    const key = r + ":" + c;
    if (state.mask.has(key)) state.mask.delete(key); else state.mask.add(key);
    draw();
    scheduleMaskSave();
  }

  function undoPalette() {
    if (!state.undo.length) return;
    state.redo.push(state.palette.slice());
    state.palette = state.undo.pop();
    state.pickedIdx = null;
    renderPalette(); draw(); pushPalette();
  }
  function redoPalette() {
    if (!state.redo.length) return;
    state.undo.push(state.palette.slice());
    state.palette = state.redo.pop();
    state.pickedIdx = null;
    renderPalette(); draw(); pushPalette();
  }

  // ---- v2.0 Step 4: Parts Split (Beta) -----------------------------------
  // A proposal is a partition map of the existing 1x grid.  The original
  // sprite is never touched; edits (boundary reassign / merge / split /
  // rename) are stored beside the result and can be undone.
  function partsUrl(suffix) {
    return "/api/projects/" + state.pid + "/frames/" + encodeURIComponent(state.activeFid) + "/parts" + suffix;
  }
  function partColor(id) {
    const h = Math.round((id * 137.508) % 360);
    return "hsl(" + h + ",70%,55%)";
  }
  function invalidatePartsOverlay() { state.partsOverlay = null; }
  // v0.6.5: highlight ONLY the selected part(s).  Unselected parts stay fully
  // transparent so the original sprite colours are readable; with no selection
  // the canvas stays clean and a single part is tinted on hover.
  function partsFocusSet() {
    if (state.partsSelected && state.partsSelected.size) return state.partsSelected;
    if (state.partsHover) { const s = new Set(); s.add(state.partsHover); return s; }
    return null;
  }
  function buildPartsOverlay() {
    const focus = partsFocusSet();
    if (!state.partsPartMap || !state.result || !focus) { state.partsOverlay = null; return; }
    const W = state.imgW, H = state.imgH;
    const g = state.result.grid;
    const ex = edgesFromGrid(g, state.cols, W);
    const ey = edgesYFromGrid(g, state.rows, H);
    const cv = document.createElement("canvas");
    cv.width = W; cv.height = H;
    const c2 = cv.getContext("2d");
    const pm = state.partsPartMap;
    const rows = state.rows, cols = state.cols;
    function cellId(r, c) {
      if (r < 0 || c < 0 || r >= rows || c >= cols) return 0;
      return pm[r * cols + c];
    }
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const id = pm[r * cols + c];
        if (!id || !focus.has(id) || state.partsHidden.has(id)) continue;
        const x0 = ex[c], y0 = ey[r], x1 = ex[c + 1], y1 = ey[r + 1];
        c2.globalAlpha = 0.34;
        c2.fillStyle = partColor(id);
        c2.fillRect(x0, y0, x1 - x0, y1 - y0);
        // crisp border where the selected part meets a different part or the background
        c2.globalAlpha = 0.95;
        c2.fillStyle = partColor(id);
        const t = Math.max(1, Math.round(Math.min(x1 - x0, y1 - y0) / 8));
        if (cellId(r - 1, c) !== id) c2.fillRect(x0, y0, x1 - x0, t);
        if (cellId(r + 1, c) !== id) c2.fillRect(x0, y1 - t, x1 - x0, t);
        if (cellId(r, c - 1) !== id) c2.fillRect(x0, y0, t, y1 - y0);
        if (cellId(r, c + 1) !== id) c2.fillRect(x1 - t, y0, t, y1 - y0);
      }
    }
    c2.globalAlpha = 1;
    state.partsOverlay = cv;
  }
  function applyPartsPayload(j) {
    if (!j) return;
    state.parts = j;
    state.partsFid = state.activeFid;
    if (j.part_map_b64 && j.size) {
      state.partsPartMap = b64ToBytes(j.part_map_b64);
      const ids = new Set();
      for (let i = 0; i < state.partsPartMap.length; i++) if (state.partsPartMap[i]) ids.add(state.partsPartMap[i]);
      Array.from(state.partsSelected).forEach(function (id) { if (!ids.has(id)) state.partsSelected.delete(id); });
      Array.from(state.partsHidden).forEach(function (id) { if (!ids.has(id)) state.partsHidden.delete(id); });
      if (!ids.has(state.partsActive)) state.partsActive = ids.size ? Math.min.apply(null, Array.from(ids)) : 0;
    } else {
      state.partsPartMap = null;
    }
    invalidatePartsOverlay();
    renderPartsList();
    draw();
  }
  function resetPartsUi() {
    state.parts = null; state.partsPartMap = null; state.partsFid = null;
    state.partsHidden = new Set(); state.partsSelected = new Set();
    state.partsActive = 1; state.partsNewTarget = false; state.partsHover = 0;
    state.partsStroke = null; state.partsLinePts = null;
    if (state.partsStrokeCanvas) {
      state.partsStrokeCanvas.getContext("2d").clearRect(0, 0, state.partsStrokeCanvas.width, state.partsStrokeCanvas.height);
    }
    if (state.partsLineCanvas) {
      state.partsLineCanvas.getContext("2d").clearRect(0, 0, state.partsLineCanvas.width, state.partsLineCanvas.height);
    }
    invalidatePartsOverlay();
    renderPartsList();
  }
  async function loadParts() {
    if (!state.pid || !state.result) return;
    try {
      const r = await api(partsUrl(""));
      if (!r.ok) return;
      const j = await r.json();
      if (j.frame_id === state.activeFid) applyPartsPayload(j);
    } catch (e) { /* optional panel */ }
  }
  function partsEditBody(op, extra) {
    return Object.assign({ op: op }, extra || {});
  }
  async function partsEdit(op, extra, quiet) {
    try {
      const r = await api(partsUrl("/edit"), {
        method: "POST",
        headers: { "content-type": "application/json", "if-match": '"' + state.revision + '"' },
        body: JSON.stringify(partsEditBody(op, extra)),
      });
      const j = await r.json().catch(function () { return {}; });
      if (!r.ok) {
        if (r.status === 409 && j.revision) state.revision = j.revision;
        toast(t("toast.partsEditFail", { msg: errText(j, r.status) }), true);
        return false;
      }
      parseRevision(r);
      applyPartsPayload(j);
      if (!quiet) toast(t("toast.partsEdited"));
      return true;
    } catch (e) { toast(t("toast.partsEditFail", { msg: e.message }), true); return false; }
  }
  async function partsPropose() {
    if (!state.pid || !state.result) return;
    const maxEl = $("parts-max"), minEl = $("parts-min-px"), tgtEl = $("parts-target-parts");
    const body = {};
    if (tgtEl && tgtEl.value) body.target_parts = Math.max(2, Math.min(16, parseInt(tgtEl.value, 10) || 8));
    if (maxEl && maxEl.value) body.max_parts = parseInt(maxEl.value, 10) || 24;
    if (minEl && minEl.value) body.min_part_px = parseInt(minEl.value, 10) || 16;
    if (state.partsBusy) return;
    partsSetBusy(true);
    try {
      const r = await api(partsUrl("/propose"), {
        method: "POST",
        headers: { "content-type": "application/json", "if-match": '"' + state.revision + '"' },
        body: JSON.stringify(body),
      });
      const j = await r.json().catch(function () { return {}; });
      if (!r.ok) { toast(t("toast.partsProposeFail", { msg: errText(j, r.status) }), true); return; }
      parseRevision(r);
      state.partsSelected = new Set();
      state.partsHidden = new Set();
      state.partsActive = 1;
      applyPartsPayload(j);
      toast(t("toast.partsProposed", { count: j.count || 0 }));
    } catch (e) { toast(t("toast.partsProposeFail", { msg: e.message }), true); }
    finally { partsSetBusy(false); }
  }
  async function partsExport(fmt) {
    if (!state.pid || !state.parts || !state.parts.exists) return;
    try {
      const r = await api(partsUrl("/export?format=" + fmt), {
        method: "POST", headers: { "if-match": '"' + state.revision + '"' },
      });
      if (!r.ok) {
        const j = await r.json().catch(function () { return {}; });
        toast(t("toast.partsExportFail", { msg: errText(j, r.status) }), true);
        return;
      }
      const blob = await r.blob();
      const cd = r.headers.get("content-disposition") || "";
      const name = downloadName(cd, fmt === "zip" ? "parts.zip" : "parts.aseprite");
      const bridge = window.pywebview && window.pywebview.api && window.pywebview.api.save_file;
      if (typeof bridge === "function") {
        const b64 = await blobToB64(blob);
        const res = await bridge(name, b64);
        if (res && res.status === "saved") toast(t("toast.saved", { path: res.path || name }));
        else if (res && res.status !== "cancelled") toast(t("toast.partsExportFail", { msg: (res.message || res.code || "error") }), true);
        return;
      }
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = name;
      document.body.appendChild(a);
      a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
      toast(t("toast.partsExported", { name: name }));
    } catch (e) { toast(t("toast.partsExportFail", { msg: e.message }), true); }
  }
  function partsSelectAll() {
    const j = state.parts;
    if (!j || !j.exists || !j.parts || !j.parts.length) return;
    const all = j.parts.every(function (p) { return state.partsSelected.has(p.id); });
    state.partsSelected.clear();
    if (!all) j.parts.forEach(function (p) { state.partsSelected.add(p.id); });
    state.partsHover = 0;
    invalidatePartsOverlay();
    renderPartsList();
    draw();
  }
  async function partsDeleteSelected() {
    if (state.partsBusy) return;
    const j = state.parts;
    if (!j || !j.exists || !j.parts) return;
    const ids = Array.from(state.partsSelected).sort(function (a, b) { return a - b; });
    if (!ids.length) return;
    if (j.parts.length - ids.length < 1) {
      toast(t("err.E_CANT_DELETE_LAST"), true);
      return;
    }
    const ok = await partsEdit("delete", { part_ids: ids }, true);
    if (ok) {
      // ids are renumbered after a delete, so a stale selection / hidden id
      // would point at a different part
      state.partsSelected = new Set();
      state.partsHidden = new Set();
      state.partsHover = 0;
      invalidatePartsOverlay();
      renderPartsList();
      draw();
      toast(t("toast.partsDeleted", { n: ids.length }));
    }
  }
  // v0.6.5: merge needs 2+, delete needs 1+ but never the last remaining part
  function syncPartsSelectionButtons() {
    const j = state.parts;
    const has = !!(j && j.exists && j.parts && j.parts.length);
    const n = state.partsSelected.size;
    const total = has ? j.parts.length : 0;
    const mergeBtn = $("parts-merge"); if (mergeBtn) mergeBtn.disabled = n < 2;
    const delBtn = $("parts-delete-selected");
    if (delBtn) {
      delBtn.disabled = !(has && n >= 1 && n < total);
      delBtn.title = t("parts.deleteSelectedTitle");
    }
  }
  function renderPartsList() {
    const list = $("parts-list"); if (!list) return;
    const j = state.parts;
    const has = !!(j && j.exists && j.parts && j.parts.length);
    list.innerHTML = "";
    const empty = $("parts-empty"); if (empty) empty.hidden = has;
    const cnt = $("parts-count"); if (cnt) cnt.textContent = has ? t("parts.countFmt", { count: j.count }) : "";
    ["parts-reset", "parts-undo", "parts-redo"].forEach(function (id) {
      const b = $(id); if (b) b.disabled = !has;
    });
    if ($("parts-undo")) {
      const nu = (j && j.undo) || 0;
      $("parts-undo").disabled = !(has && j.can_undo) || state.partsBusy;
      $("parts-undo").textContent = t("parts.undoN", { n: nu });
      $("parts-undo").title = t("parts.undoTitle", { n: nu });
    }
    if ($("parts-redo")) {
      const nr = (j && j.redo) || 0;
      $("parts-redo").disabled = !(has && j.can_redo) || state.partsBusy;
      $("parts-redo").textContent = t("parts.redoN", { n: nr });
      $("parts-redo").title = t("parts.redoTitle", { n: nr });
    }
    ["parts-export-aseprite", "parts-export-zip"].forEach(function (id) {
      const b = $(id); if (b) b.disabled = !has;
    });
    syncPartsSelectionButtons();
    const selBtn = $("parts-select-all");
    if (selBtn) {
      const allSel = has && j.parts.every(function (p) { return state.partsSelected.has(p.id); });
      selBtn.disabled = !has;
      selBtn.textContent = t(allSel ? "parts.selectNone" : "parts.selectAll");
    }
    const tgt = $("parts-target");
    if (tgt) tgt.textContent = state.partsNewTarget ? t("parts.targetNew") : t("parts.targetFmt", { id: state.partsActive });
    if (!has) return;
    j.parts.forEach(function (p) {
      const row = document.createElement("div");
      row.className = "parts-row" + (p.id === state.partsActive && !state.partsNewTarget ? " active" : "")
        + (state.partsHidden.has(p.id) ? " off" : "");
      row.dataset.id = p.id;
      const cb = document.createElement("input");
      cb.type = "checkbox"; cb.checked = state.partsSelected.has(p.id);
      // NOTE: the row click handler must not rebuild the list here — it would
      // replace this checkbox before its change event fires. Toggle in click
      // and stop propagation so the row's select handler does not run.
      cb.addEventListener("click", function (ev) {
        ev.stopPropagation();
        if (cb.checked) state.partsSelected.add(p.id); else state.partsSelected.delete(p.id);
        syncPartsSelectionButtons();
        invalidatePartsOverlay();
        draw();
      });
      const sw = document.createElement("span");
      sw.className = "parts-swatch"; sw.style.background = p.dominant_color || partColor(p.id);
      const nm = document.createElement("span");
      nm.className = "parts-name"; nm.textContent = p.name; nm.title = p.name;
      nm.addEventListener("click", function (ev) { ev.stopPropagation(); });
      nm.addEventListener("dblclick", function (ev) {
        ev.stopPropagation();
        nm.contentEditable = "true"; nm.focus();
        try {
          const r = document.createRange(); r.selectNodeContents(nm);
          const sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(r);
        } catch (e) { /* selection is a convenience */ }
      });
      nm.addEventListener("blur", function () {
        nm.contentEditable = "false";
        const v = (nm.textContent || "").trim();
        if (v && v !== p.name) partsEdit("rename", { part_id: p.id, name: v }, true);
        else nm.textContent = p.name;
      });
      nm.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); nm.blur(); } });
      const px = document.createElement("span");
      px.className = "parts-px"; px.textContent = t("parts.pxFmt", { px: p.pixel_count });
      const eye = document.createElement("button");
      eye.className = "mini"; eye.textContent = state.partsHidden.has(p.id) ? t("parts.show") : t("parts.hide");
      eye.addEventListener("click", function (ev) {
        ev.stopPropagation();
        if (state.partsHidden.has(p.id)) state.partsHidden.delete(p.id);
        else {
          state.partsHidden.add(p.id);
          // a hover tint on the part just hidden would leave the overlay empty
          if (state.partsHover === p.id) state.partsHover = 0;
        }
        invalidatePartsOverlay(); renderPartsList(); draw();
      });
      row.appendChild(cb); row.appendChild(sw); row.appendChild(nm); row.appendChild(px); row.appendChild(eye);
      row.addEventListener("mouseenter", function () {
        if (state.partsSelected.size) return;
        if (state.partsHidden.has(p.id)) return;
        state.partsHover = p.id; invalidatePartsOverlay(); draw();
      });
      row.addEventListener("mouseleave", function () {
        if (state.partsHover !== p.id) return;
        state.partsHover = 0; invalidatePartsOverlay(); draw();
      });
      row.addEventListener("click", function (ev) {
        if (ev.target && (ev.target.tagName === "INPUT" || ev.target.tagName === "BUTTON")) return;
        state.partsActive = p.id; state.partsNewTarget = false;
        Array.from(list.children).forEach(function (el) {
          el.classList.toggle("active", el.dataset.id === String(p.id));
        });
        invalidatePartsOverlay();
        const tgt = $("parts-target");
        if (tgt) tgt.textContent = t("parts.targetFmt", { id: state.partsActive });
        draw();
      });
      list.appendChild(row);
    });
  }
  function partsCellAt(e) {
    if (!state.partsPartMap || !state.result) return null;
    const vp = $("viewport").getBoundingClientRect();
    const x = (e.clientX - vp.left - state.panX) / state.zoom;
    const y = (e.clientY - vp.top - state.panY) / state.zoom;
    const g = state.result.grid;
    const c = Math.floor((x - g.phase_x) / g.pitch_x);
    const r = Math.floor((y - g.phase_y) / g.pitch_y);
    if (r < 0 || c < 0 || r >= state.rows || c >= state.cols) return null;
    return { r: r, c: c };
  }
  function partsCellRect(r, c) {
    const g = state.result.grid;
    const W = state.imgW, H = state.imgH;
    const ex = edgesFromGrid(g, state.cols, W);
    const ey = edgesYFromGrid(g, state.rows, H);
    return [ex[c], ey[r], ex[c + 1] - ex[c], ey[r + 1] - ey[r]];
  }
  // v0.6.5: live brush preview — every cell the stroke will move is tinted in
  // the target part's colour the moment the pointer touches it, so the user
  // sees the reassignment before letting go.
  function partsStrokeCanvas() {
    if (!state.partsStrokeCanvas) {
      const cv = document.createElement("canvas");
      cv.width = state.imgW; cv.height = state.imgH;
      state.partsStrokeCanvas = cv;
    }
    return state.partsStrokeCanvas;
  }
  function clearPartsPreviewCanvas(cv) {
    if (!cv) return;
    const c2 = cv.getContext("2d");
    c2.clearRect(0, 0, cv.width, cv.height);
  }
  function strokeTargetColor() {
    return state.partsNewTarget ? "hsl(140,70%,55%)" : partColor(state.partsActive);
  }
  function paintStrokePreview() {
    const cv = state.partsStrokeCanvas;
    if (!cv) return;
    const c2 = cv.getContext("2d");
    c2.clearRect(0, 0, cv.width, cv.height);
    const st = state.partsStroke;
    const col = strokeTargetColor();
    if (!st) {
      // v0.6.5: hover probe — a small outline shows whether the cell under the
      // cursor can be painted (opaque, and not already in the target part).
      const hc = state.partsHoverCell;
      if (hc && state.partsBrushOn && state.partsPartMap) {
        const k = hc.r * state.cols + hc.c;
        const ok = state.partsPartMap[k] && (state.partsNewTarget || state.partsPartMap[k] !== state.partsActive);
        const rc = partsCellRect(hc.r, hc.c);
        c2.globalAlpha = ok ? 0.95 : 0.45;
        c2.strokeStyle = ok ? col : "#d9635b";
        c2.lineWidth = Math.max(1, Math.round(Math.min(rc[2], rc[3]) / 8));
        c2.strokeRect(rc[0] + 0.5, rc[1] + 0.5, Math.max(1, rc[2] - 1), Math.max(1, rc[3] - 1));
        c2.globalAlpha = 1;
      }
      return;
    }
    c2.globalAlpha = 0.55;
    c2.fillStyle = col;
    st.coords.forEach(function (xy) {
      const rc = partsCellRect(xy[1], xy[0]);
      c2.fillRect(rc[0], rc[1], rc[2], rc[3]);
    });
    c2.globalAlpha = 1;
  }
  function partsBrushStroke(cell) {
    const n = Math.max(1, state.partsBrushSize | 0);
    const half = Math.floor((n - 1) / 2);
    const out = [];
    const pm = state.partsPartMap;
    const st = state.partsStroke;
    for (let dy = -half; dy <= half; dy++) {
      for (let dx = -half; dx <= half; dx++) {
        const r = cell.r + dy, c = cell.c + dx;
        if (r < 0 || c < 0 || r >= state.rows || c >= state.cols) continue;
        const k = r * state.cols + c;
        if (!pm[k]) continue;              // transparent pixels stay 0
        if (st.seen.has(k)) continue;
        // already in the target part: nothing to move
        if (!state.partsNewTarget && pm[k] === state.partsActive) continue;
        st.seen.add(k);
        // v0.6.5: preview only — the part map is NOT touched while dragging.
        // The move is committed on pointer-up (see partsBrushUp).
        st.prev[k] = pm[k];
        out.push([c, r]);
      }
    }
    return out;
  }
  function partsBrushDown(e) {
    const cell = partsCellAt(e);
    if (!cell) return;
    const pm = state.partsPartMap;
    const target = state.partsNewTarget ? (Math.max.apply(null, Array.from(new Set(pm))) + 1) : state.partsActive;
    state.partsStroke = { coords: [], seen: new Set(), prev: {}, target: target };
    partsStrokeCanvas();                  // create the preview layer if missing
    const add = partsBrushStroke(cell);
    add.forEach(function (xy) { state.partsStroke.coords.push(xy); });
    paintStrokePreview();
    draw();
  }
  function partsBrushMove(e) {
    if (!state.partsStroke) return;
    const cell = partsCellAt(e);
    if (!cell) return;
    const before = state.partsStroke.coords.length;
    partsBrushStroke(cell).forEach(function (xy) { state.partsStroke.coords.push(xy); });
    if (state.partsStroke.coords.length !== before) { paintStrokePreview(); draw(); }
  }
  function partsBrushUp() {
    if (!state.partsStroke) return;
    const st = state.partsStroke;
    const coords = st.coords;
    state.partsStroke = null;
    clearPartsPreviewCanvas(state.partsStrokeCanvas);
    if (!coords.length) { paintStrokePreview(); draw(); return; }
    // v0.6.5: commit now — move the cells optimistically so the canvas shows
    // the result at once, then confirm with the server (roll back on failure).
    const pm = state.partsPartMap;
    coords.forEach(function (xy) {
      const k = xy[1] * state.cols + xy[0];
      if (pm[k]) pm[k] = st.target;
    });
    invalidatePartsOverlay();
    draw();
    const req = state.partsNewTarget
      ? partsEdit("reassign", { coords: coords, create_new: true }, true)
      : partsEdit("reassign", { coords: coords, target_part_id: st.target }, true);
    req.then(function (ok) {
      if (ok) return;
      const pm2 = state.partsPartMap;
      if (pm2) {
        Object.keys(st.prev).forEach(function (k) { pm2[k] = st.prev[k]; });
        invalidatePartsOverlay(); draw();
      }
    });
  }
  // v0.6.5: the brush / line tools can start without a proposal — the server
  // creates a one-part partition covering the whole sprite (op "init").
  async function partsEnsureInit() {
    if (state.partsPartMap) return true;
    if (!state.pid || !state.result) return false;
    const ok = await partsEdit("init", {}, true);
    if (!ok) return false;
    // one part covering everything: painting "into part 1" would be a no-op,
    // so start with "new part" as the brush target
    state.partsNewTarget = true;
    if ($("parts-new-part")) $("parts-new-part").classList.add("primary");
    renderPartsList();
    return !!state.partsPartMap;
  }
  async function partsToggleBrush() {
    if (!state.partsBrushOn) {
      if (!state.partsPartMap && !(await partsEnsureInit())) return;
    }
    state.partsBrushOn = !state.partsBrushOn;
    if (state.partsBrushOn) {
      state.maskOn = false; state.wandOn = false;
      state.partsLineOn = false;
      const mt = $("mask-toggle"); if (mt) mt.classList.remove("primary");
      if ($("parts-line")) $("parts-line").classList.remove("primary");
      renderWandToggle();
    }
    const b = $("parts-brush"); if (b) b.classList.toggle("primary", state.partsBrushOn);
    if (!state.partsBrushOn) {
      state.partsHoverCell = null;
      if (!state.partsStroke) { clearPartsPreviewCanvas(state.partsStrokeCanvas); draw(); }
    }
    if ($("viewport")) $("viewport").style.cursor = (state.partsBrushOn || state.partsLineOn) ? "crosshair" : "";
  }
  // v0.6.5: manual line split — drag from one end to the other and the line
  // becomes the cut: every part it crosses is split in two along it.
  async function partsToggleLine() {
    if (!state.partsLineOn) {
      if (!state.partsPartMap && !(await partsEnsureInit())) return;
    }
    state.partsLineOn = !state.partsLineOn;
    if (state.partsLineOn) {
      state.maskOn = false; state.wandOn = false; state.partsBrushOn = false;
      const mt = $("mask-toggle"); if (mt) mt.classList.remove("primary");
      if ($("parts-brush")) $("parts-brush").classList.remove("primary");
      renderWandToggle();
    }
    const b = $("parts-line"); if (b) b.classList.toggle("primary", state.partsLineOn);
    if ($("viewport")) $("viewport").style.cursor = (state.partsBrushOn || state.partsLineOn) ? "crosshair" : "";
  }
  function partsLineCanvas() {
    if (!state.partsLineCanvas) {
      const cv = document.createElement("canvas");
      cv.width = state.imgW; cv.height = state.imgH;
      state.partsLineCanvas = cv;
    }
    return state.partsLineCanvas;
  }
  function paintLinePreview() {
    const cv = state.partsLineCanvas;
    if (!cv) return;
    const c2 = cv.getContext("2d");
    c2.clearRect(0, 0, cv.width, cv.height);
    const pts = state.partsLinePts;
    if (!pts || !pts.length) return;
    c2.fillStyle = "rgba(255,196,64,0.85)";
    pts.forEach(function (xy) {
      const rc = partsCellRect(xy[1], xy[0]);
      c2.fillRect(rc[0], rc[1], rc[2], rc[3]);
    });
  }
  function partsLineDown(e) {
    const cell = partsCellAt(e);
    if (!cell) return;
    partsLineCanvas();                    // create the preview layer if missing
    state.partsLinePts = [[cell.c, cell.r]];
    paintLinePreview();
    draw();
  }
  function partsLineMove(e) {
    if (!state.partsLinePts) return;
    const cell = partsCellAt(e);
    if (!cell) return;
    const last = state.partsLinePts[state.partsLinePts.length - 1];
    if (last[0] === cell.c && last[1] === cell.r) return;
    // walk every cell between the previous point and this one (Bresenham)
    let x0 = last[0], y0 = last[1];
    const x1 = cell.c, y1 = cell.r;
    const dx = Math.abs(x1 - x0), dy = Math.abs(y1 - y0);
    const sx = x0 < x1 ? 1 : -1, sy = y0 < y1 ? 1 : -1;
    let err = dx - dy;
    for (let guard = 0; guard < 4096; guard++) {
      if (x0 === x1 && y0 === y1) break;
      const e2 = 2 * err;
      if (e2 > -dy) { err -= dy; x0 += sx; }
      if (e2 < dx) { err += dx; y0 += sy; }
      state.partsLinePts.push([x0, y0]);
    }
    paintLinePreview();
    draw();
  }
  function partsLineUp() {
    const pts = state.partsLinePts;
    state.partsLinePts = null;
    if (!pts || pts.length < 2) {
      clearPartsPreviewCanvas(state.partsLineCanvas);
      draw();
      return;
    }
    // thin the point list (the server re-rasterises with Bresenham)
    const thin = [pts[0]];
    for (let i = 1; i < pts.length; i += 3) thin.push(pts[i]);
    thin.push(pts[pts.length - 1]);
    // v0.6.5: the preview stays on screen until the server answers, then the
    // split result replaces it.  A failed cut shows the reason as a toast
    // (partsEdit already surfaces errText for E_LINE_NO_SPLIT / E_EMPTY_LINE).
    partsEdit("line", { points: thin }, true).then(function (ok) {
      clearPartsPreviewCanvas(state.partsLineCanvas);
      draw();
      if (ok) toast(t("toast.partsLineSplit"));
    });
  }
  function partsSetBusy(on, msg) {
    state.partsBusy = !!on;
    state.partsBusyMsg = on ? (msg || "") : "";
    const sec = $("parts-section");
    if (sec) sec.classList.toggle("busy", !!on);
    const btn = $("parts-propose");
    if (btn) {
      btn.disabled = !!on;
      btn.textContent = on ? t("parts.proposing") : t("parts.propose");
    }
    const sp = $("parts-spinner");
    if (sp) sp.hidden = !on;
    const st = $("parts-status");
    if (st) {
      st.hidden = !on;
      st.textContent = on ? t("parts.proposingHint") : "";
    }
    if (!on) renderPartsList();
  }

  // ---- boot -------------------------------------------------------------
  async function main() {
    applyStaticI18n();
    bind();
    if (window.__GRIDLOCK_WEB_MODE__ && window.__GL_WEB__ && window.__GL_WEB__.waitReady) {
      try { await window.__GL_WEB__.waitReady(); } catch (e) { /* boot overlay shows the error */ }
    }
    const ok = await exchange();
    if (!ok) { toast(t("toast.sessionNone"), true); return; }
    await ensureProject();
    // restore a previous upload in this project (if any)
    try {
      const r = await api("/api/projects/" + state.pid + "/stage-a");
      if (r.ok) {
        const j = await r.json();
        if (j && j.size) {
          await loadBeforeImage({});
          $("dropzone").hidden = true;
          $("workspace").hidden = false;
          state.candidates = j.candidates || [];
          applyResult(j);
          await loadSheet();
          fitZoom();
        }
      }
    } catch (e) { /* fresh project */ }
    setBadge(t("badge.idle"), "");
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", main);
  } else {
    main();
  }
})();
