/* GridLock Web demo — page-side transport adapter (v0.5.9).
 *
 * Exposes window.__GL_WEB__.request(path, opts) which returns a
 * fetch-Response-like object.  Requests are serialised to the Pyodide worker
 * (one at a time, latest-wins is handled by app.js abort/seq logic).
 */
/* global GL_WEB_CONFIG */
"use strict";
(function () {
  var CFG = window.GL_WEB_CONFIG || {};
  var worker = new Worker("gridlock_worker.js", { type: "module" });
  var pending = new Map();
  var nextId = 1;
  var readyResolvers = [];
  var bootState = { phase: "boot", pct: 0, msg: "" };
  var statusListeners = [];

  function emitStatus(s) {
    bootState = s;
    statusListeners.forEach(function (fn) { try { fn(s); } catch (e) { /* ignore */ } });
  }

  function makeResponse(status, headers, bodyBuf, jsonStr) {
    var hdrs = {};
    Object.keys(headers || {}).forEach(function (k) { hdrs[String(k).toLowerCase()] = String(headers[k]); });
    var bodyBytes = bodyBuf ? new Uint8Array(bodyBuf) : null;
    return {
      ok: status >= 200 && status < 300,
      status: status,
      headers: { get: function (k) { return hdrs[String(k).toLowerCase()] || null; } },
      json: function () {
        var text = jsonStr !== null && jsonStr !== undefined ? jsonStr :
          (bodyBytes ? new TextDecoder().decode(bodyBytes) : "{}");
        return Promise.resolve().then(function () { return JSON.parse(text); });
      },
      text: function () {
        return Promise.resolve(jsonStr !== null && jsonStr !== undefined ? jsonStr :
          (bodyBytes ? new TextDecoder().decode(bodyBytes) : ""));
      },
      arrayBuffer: function () {
        return Promise.resolve(bodyBytes ? bodyBytes.buffer.slice(bodyBytes.byteOffset, bodyBytes.byteOffset + bodyBytes.byteLength) : new ArrayBuffer(0));
      },
      blob: function () {
        var ct = hdrs["content-type"] || "application/octet-stream";
        return Promise.resolve(new Blob(bodyBytes ? [bodyBytes] : [], { type: ct }));
      },
    };
  }

  worker.onmessage = function (ev) {
    var m = ev.data;
    if (!m) return;
    if (m.type === "status") {
      emitStatus({ phase: m.phase, pct: m.pct || 0, msg: m.msg || "" });
      if (m.phase === "ready" || m.phase === "error") {
        var rs = readyResolvers; readyResolvers = [];
        rs.forEach(function (fn) { fn(m); });
      }
      return;
    }
    if (m.type === "progress") {
      window.__GL_WEB_PROGRESS__ = { pid: m.pid, step: m.step, pct: m.pct, label: m.label };
      return;
    }
    if (m.id && pending.has(m.id)) {
      var p = pending.get(m.id);
      pending.delete(m.id);
      var meta = JSON.parse(m.json);
      p.resolve(makeResponse(meta.status, meta.headers, m.raw, meta.json));
    }
  };
  worker.onerror = function (e) {
    emitStatus({ phase: "error", pct: 0, msg: String((e && e.message) || e) });
  };

  function waitReady() {
    if (bootState.phase === "ready") return Promise.resolve(bootState);
    if (bootState.phase === "error") return Promise.reject(new Error(bootState.msg || "worker failed"));
    return new Promise(function (resolve, reject) {
      readyResolvers.push(function (m) {
        if (m.phase === "ready") resolve(bootState); else reject(new Error(m.msg || "worker failed"));
      });
    });
  }

  function toRaw(opts) {
    // returns { raw: ArrayBuffer|Uint8Array, bodyType, form }
    if (opts.webFiles && opts.webFiles.length) {
      var total = 0;
      opts.webFiles.forEach(function (f) { total += f.bytes.byteLength; });
      var buf = new Uint8Array(total);
      var off = 0;
      var desc = opts.webFiles.map(function (f) {
        var b = new Uint8Array(f.bytes);
        buf.set(b, off);
        var d = { name: f.name || "files", filename: f.filename || "frame.png",
          content_type: f.content_type || "image/png", start: off, end: off + b.byteLength };
        off += b.byteLength;
        return d;
      });
      return { raw: buf, bodyType: "form", form: desc };
    }
    if (opts.webFileName) {
      var bytes = opts.body instanceof ArrayBuffer ? new Uint8Array(opts.body)
        : (opts.body && opts.body.buffer ? new Uint8Array(opts.body.buffer, opts.body.byteOffset || 0, opts.body.byteLength)
          : new Uint8Array(0));
      return { raw: bytes, bodyType: "form",
        form: [{ name: "file", filename: opts.webFileName, content_type: "image/png", start: 0, end: bytes.byteLength }] };
    }
    if (typeof opts.body === "string") {
      return { raw: new TextEncoder().encode(opts.body), bodyType: "json", form: null };
    }
    if (opts.body instanceof ArrayBuffer) {
      return { raw: new Uint8Array(opts.body), bodyType: "bytes", form: null };
    }
    if (opts.body && opts.body.byteLength !== undefined) {
      return { raw: new Uint8Array(opts.body.buffer || opts.body, opts.body.byteOffset || 0, opts.body.byteLength), bodyType: "bytes", form: null };
    }
    return { raw: new Uint8Array(0), bodyType: "none", form: null };
  }

  function request(path, opts) {
    opts = opts || {};
    return waitReady().then(function () {
      return new Promise(function (resolve, reject) {
        var id = nextId++;
        pending.set(id, { resolve: resolve, reject: reject });
        var rawInfo = toRaw(opts);
        var headers = {};
        if (opts.headers) {
          Object.keys(opts.headers).forEach(function (k) { headers[k.toLowerCase()] = String(opts.headers[k]); });
        }
        var req = {
          method: (opts.method || "GET").toUpperCase(),
          path: path,
          headers: headers,
          body_type: rawInfo.bodyType,
          form: rawInfo.form,
        };
        try {
          var ab = rawInfo.raw.buffer.slice(rawInfo.raw.byteOffset, rawInfo.raw.byteOffset + rawInfo.raw.byteLength);
          worker.postMessage({ type: "req", id: id, reqJson: JSON.stringify(req), raw: ab }, [ab]);
        } catch (e) {
          pending.delete(id);
          reject(e);
        }
      });
    });
  }

  window.__GL_WEB__ = {
    request: request,
    waitReady: waitReady,
    status: function () { return bootState; },
    onStatus: function (fn) { statusListeners.push(fn); if (bootState.phase !== "boot") fn(bootState); },
  };
})();
