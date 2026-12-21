/* GridLock Web demo — Pyodide Web Worker (v0.5.9).
 *
 * Loads Pyodide (numpy + Pillow built in), mounts the bundled `gridlock.zip`
 * on the virtual FS and answers `/api/...` requests through
 * `gridlock.web_bridge.handle`.  No SharedArrayBuffer / COOP-COEP needed:
 * plain postMessage, one request at a time.
 */
// Module worker (Pyodide 314 rejects classic workers).
let CFG = self.GL_WEB_CONFIG || null;
async function loadConfig() {
  if (CFG) return CFG;
  try {
    const r = await fetch(new URL("web_config.json", import.meta.url), { cache: "no-store" });
    if (r.ok) CFG = await r.json();
  } catch (e) { /* fall through */ }
  if (!CFG) CFG = { pyodideVersion: "314.0.8", cdnBase: "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/" };
  return CFG;
}

let pyodide = null;
let handleFn = null;
let readyPromise = null;

function postProgress(pid, step, pct, label) {
  self.postMessage({ type: "progress", pid: pid, step: step, pct: pct, label: label || "" });
}

async function boot() {
  self.postMessage({ type: "status", phase: "pyodide", pct: 5 });
  await loadConfig();
  const pyoMod = await import(CFG.cdnBase + "pyodide.mjs");
  pyodide = await pyoMod.loadPyodide({ indexURL: CFG.cdnBase });
  self.postMessage({ type: "status", phase: "packages", pct: 35 });
  await pyodide.loadPackage(["numpy", "pillow"], {
    messageCallback: function (m) {
      if (/^(Loading|Loaded)/.test(m)) self.postMessage({ type: "status", phase: "packages", pct: 45, msg: m });
    },
  });
  self.postMessage({ type: "status", phase: "gridlock", pct: 75 });
  const resp = await fetch("gridlock.zip", { cache: "no-store" });
  if (!resp.ok) throw new Error("gridlock.zip fetch failed: " + resp.status);
  const zipBytes = new Uint8Array(await resp.arrayBuffer());
  pyodide.FS.writeFile("/gl_gridlock.zip", zipBytes);
  pyodide.globals.set("_gl_progress_cb", function (pid, step, pct, label) {
    postProgress(pid, step, pct, label);
  });
  pyodide.runPython(
    "import sys\n" +
    "sys.path.insert(0, '/gl_gridlock.zip')\n" +
    "import gridlock.web_bridge as wb\n" +
    "wb.set_progress_hook(_gl_progress_cb)\n" +
    "def _gl_handle(req_json, raw):\n" +
    "    return wb.handle(req_json, raw)\n"
  );
  handleFn = pyodide.globals.get("_gl_handle");
  self.postMessage({ type: "status", phase: "ready", pct: 100 });
}

function ensureReady() {
  if (!readyPromise) {
    readyPromise = boot().catch(function (e) {
      self.postMessage({ type: "status", phase: "error", pct: 0, msg: String((e && e.message) || e) });
      throw e;
    });
  }
  return readyPromise;
}

self.onmessage = async function (ev) {
  const msg = ev.data;
  if (!msg || msg.type !== "req") return;
  const id = msg.id;
  try {
    await ensureReady();
    const raw = msg.raw ? new Uint8Array(msg.raw) : new Uint8Array(0);
    const out = handleFn(msg.reqJson, raw);
    const jsOut = out.toJs({ dict_converter: Object.fromEntries });
    out.destroy();
    const jsonStr = jsOut[0];
    const body = jsOut[1];
    let bodyBuf = null;
    if (body && body.length) {
      bodyBuf = body.buffer.slice(body.byteOffset, body.byteOffset + body.byteLength);
    }
    if (bodyBuf) self.postMessage({ id: id, json: jsonStr, raw: bodyBuf }, [bodyBuf]);
    else self.postMessage({ id: id, json: jsonStr, raw: null });
  } catch (e) {
    self.postMessage({ id: id, json: JSON.stringify({
      status: 500, json: JSON.stringify({ error_code: "E_WORKER", message: String((e && e.message) || e) }),
      headers: {},
    }), raw: null });
  }
};

ensureReady();
