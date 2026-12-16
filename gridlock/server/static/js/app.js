/* GridLock cockpit — vanilla JS, no framework. */
(function () {
  "use strict";

  const state = {
    revision: null,
    palette: [],
    grid: null,
    phase: 0,
    overlay: false,
    undo: [],
    redo: [],
    mask: new Set(),
    maskOn: false,
    projectId: null,
  };

  function status(text) {
    const el = document.getElementById("status");
    if (el) el.textContent = text;
  }

  async function exchange() {
    const m = location.hash.match(/token=([^&]+)/);
    if (!m) { status("토큰 없음"); return false; }
    const token = decodeURIComponent(m[1]);
    history.replaceState(null, "", location.pathname);
    const r = await fetch("/api/session/exchange", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ token }),
    });
    if (!r.ok) { status("세션 교환 실패"); return false; }
    status("연결됨");
    return true;
  }

  async function api(path, opts) {
    const r = await fetch(path, Object.assign({ credentials: "same-origin" }, opts || {}));
    if (r.status === 409) {
      const j = await r.json();
      state.revision = j.revision;
    }
    return r;
  }

  function draw(canvas, grid) {
    const ctx = canvas.getContext("2d");
    const h = grid.length, w = grid[0].length;
    const cw = Math.floor(canvas.width / w), ch = Math.floor(canvas.height / h);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const v = grid[y][x];
        if (v === 0) continue;
        ctx.fillStyle = state.palette[v - 1] || "#888";
        ctx.fillRect(x * cw, y * ch, cw, ch);
      }
    }
  }

  function renderPalette() {
    const el = document.getElementById("palette");
    if (!el) return;
    el.innerHTML = "";
    state.palette.forEach(function (hex) {
      const d = document.createElement("div");
      d.className = "swatch";
      d.style.background = hex;
      d.title = hex;
      el.appendChild(d);
    });
  }

  function pushUndo() {
    state.undo.push(JSON.parse(JSON.stringify(state.grid)));
    if (state.undo.length > 50) state.undo.shift();
    state.redo = [];
  }

  function edit(x, y, v) {
    if (!state.grid) return;
    if (state.maskOn && state.mask.has(y + ":" + x)) return;
    pushUndo();
    state.grid[y][x] = v;
    draw(document.getElementById("canvas"), state.grid);
  }

  function bind() {
    const canvas = document.getElementById("canvas");
    if (canvas) {
      canvas.addEventListener("click", function (ev) {
        if (!state.grid) return;
        const rect = canvas.getBoundingClientRect();
        const h = state.grid.length, w = state.grid[0].length;
        const x = Math.floor((ev.clientX - rect.left) / rect.width * w);
        const y = Math.floor((ev.clientY - rect.top) / rect.height * h);
        edit(x, y, state.palette.length ? 1 : 0);
      });
    }
    const phase = document.getElementById("phase");
    if (phase) phase.addEventListener("input", function () { state.phase = parseFloat(phase.value); });
    const overlay = document.getElementById("overlay");
    if (overlay) overlay.addEventListener("change", function () { state.overlay = overlay.checked; });
    const undo = document.getElementById("undo");
    if (undo) undo.addEventListener("click", function () {
      if (!state.undo.length) return;
      state.redo.push(JSON.parse(JSON.stringify(state.grid)));
      state.grid = state.undo.pop();
      draw(document.getElementById("canvas"), state.grid);
    });
    const redo = document.getElementById("redo");
    if (redo) redo.addEventListener("click", function () {
      if (!state.redo.length) return;
      state.undo.push(JSON.parse(JSON.stringify(state.grid)));
      state.grid = state.redo.pop();
      draw(document.getElementById("canvas"), state.grid);
    });
    const mask = document.getElementById("mask-toggle");
    if (mask) mask.addEventListener("click", function () { state.maskOn = !state.maskOn; });
  }

  async function main() {
    bind();
    if (!(await exchange())) return;
    // Load a demo 16x16 grid until a project is opened.
    const n = 16;
    state.palette = ["#e23b3b", "#3be25b", "#3b7fe2", "#e2c23b"];
    state.grid = [];
    for (let y = 0; y < n; y++) {
      const row = [];
      for (let x = 0; x < n; x++) row.push((x + y) % 5 === 0 ? 0 : 1 + ((x * 3 + y) % 4));
      state.grid.push(row);
    }
    renderPalette();
    draw(document.getElementById("canvas"), state.grid);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", main);
  } else {
    main();
  }
})();
