/* v2.5 owner re-check 10 (failure 2): browser-side 3D preview renderer.
 *
 * Mirrors gridlock/view3d.py (build_geometry, render_view) so the panel and
 * modal previews follow drag/slider input at frame rate with no server
 * request, while the server keeps the CLI and export path unchanged.
 * Plain canvas 2D + typed arrays, no external library.
 */
(function (global) {
  "use strict";

  var SHAPES = ["plane", "cube", "box", "octa"];
  var FACES = ["front", "back", "left", "right", "top", "bottom"];
  var FACE_SHAPES = ["cube", "box"];
  var CAMERA_DISTANCE = 5.0;
  var FILL_FRACTION = 0.90;

  function buildGeometry(shape, w, h) {
    var x0 = -w / 2, x1 = w / 2, y0 = -h / 2, y1 = h / 2;
    var verts = [], uvs = [], tris = [], triFaces = [];
    function add(corners, uv, face) {
      var base = verts.length / 3;
      var ub = uvs.length / 2;
      for (var i = 0; i < corners.length; i++) verts.push(corners[i][0], corners[i][1], corners[i][2]);
      for (var j = 0; j < uv.length; j++) uvs.push(uv[j][0], uv[j][1]);
      var pairs = [[0, 1, 2], [0, 2, 3]];
      for (var k = 0; k < 2; k++) {
        var p = pairs[k];
        tris.push([base + p[0], base + p[1], base + p[2], ub + p[0], ub + p[1], ub + p[2]]);
        triFaces.push(face === undefined ? null : face);
      }
    }
    var quadUv = [[0, 0], [1, 0], [1, 1], [0, 1]];
    if (shape === "plane") {
      add([[x0, y0, 0], [x1, y0, 0], [x1, y1, 0], [x0, y1, 0]], quadUv, null);
    } else if (shape === "octa") {
      var r = Math.max(w, h) / 2;
      var top = verts.length / 3;
      verts.push(0, r, 0, 0, -r, 0);
      var ring = [[r, 0, 0], [0, 0, r], [-r, 0, 0], [0, 0, -r]];
      var rb = verts.length / 3;
      for (var q = 0; q < 4; q++) verts.push(ring[q][0], ring[q][1], ring[q][2]);
      for (var i = 0; i < 4; i++) {
        var j = (i + 1) % 4;
        var ub = uvs.length / 2;
        uvs.push(0.5, 1.0, 1.0, 0.0, 0.0, 0.0);
        tris.push([top, rb + j, rb + i, ub, ub + 1, ub + 2]);
        triFaces.push(null);
        ub = uvs.length / 2;
        uvs.push(0.5, 0.0, 0.0, 1.0, 1.0, 1.0);
        tris.push([top + 1, rb + i, rb + j, ub, ub + 1, ub + 2]);
        triFaces.push(null);
      }
    } else {
      var d = shape === "cube" ? w : w / 2.0;
      var z0 = -d / 2, z1 = d / 2;
      add([[x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], quadUv, "front");
      add([[x1, y0, z0], [x0, y0, z0], [x0, y1, z0], [x1, y1, z0]], quadUv, "back");
      add([[x1, y0, z1], [x1, y0, z0], [x1, y1, z0], [x1, y1, z1]], quadUv, "right");
      add([[x0, y0, z0], [x0, y0, z1], [x0, y1, z1], [x0, y1, z0]], quadUv, "left");
      add([[x0, y1, z1], [x1, y1, z1], [x1, y1, z0], [x0, y1, z0]], quadUv, "top");
      add([[x0, y0, z0], [x1, y0, z0], [x1, y0, z1], [x0, y0, z1]], quadUv, "bottom");
    }
    return { verts: verts, uvs: uvs, tris: tris, triFaces: triFaces, w: w, h: h };
  }

  function hexToRgb(hx) {
    hx = String(hx || "").replace("#", "");
    return [parseInt(hx.slice(0, 2), 16) || 0,
            parseInt(hx.slice(2, 4), 16) || 0,
            parseInt(hx.slice(4, 6), 16) || 0];
  }

  // palette index → [r, g, b, a]; index 0 is transparent (same as the server)
  function buildPalette(hexes) {
    var out = new Uint8Array(256 * 4);
    var n = Math.min(255, (hexes || []).length);
    for (var i = 0; i < n; i++) {
      var c = hexToRgb(hexes[i]);
      out[(i + 1) * 4] = c[0];
      out[(i + 1) * 4 + 1] = c[1];
      out[(i + 1) * 4 + 2] = c[2];
      out[(i + 1) * 4 + 3] = 255;
    }
    return out;
  }

  function decodeB64(b64) {
    var bin = atob(b64 || "");
    var out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  function rotMatrix(yawDeg, pitchDeg) {
    var y = yawDeg * Math.PI / 180, p = pitchDeg * Math.PI / 180;
    var cy = Math.cos(y), sy = Math.sin(y), cp = Math.cos(p), sp = Math.sin(p);
    // R = Rx @ Ry   (row-major 3x3)
    return [
      cy, 0, sy,
      sp * sy, cp, -sp * cy,
      -cp * sy, sp, cp * cy
    ];
  }

  /**
   * Render one view into an ImageData-like RGBA buffer.
   * src = { idx: Uint8Array (w*h), palette: [hex...], w, h }
   * faces = { front: {idx, palette, w, h}, ... } (cube/box only)
   */
  function renderView(src, shape, yaw, pitch, size, faces, out) {
    var w = src.w, h = src.h;
    var geo = buildGeometry(shape, w, h);
    var R = rotMatrix(yaw, pitch);
    var nV = geo.verts.length / 3;
    var P = new Float64Array(nV * 3);
    for (var i = 0; i < nV; i++) {
      var vx = geo.verts[i * 3], vy = geo.verts[i * 3 + 1], vz = geo.verts[i * 3 + 2];
      P[i * 3] = R[0] * vx + R[1] * vy + R[2] * vz;
      P[i * 3 + 1] = R[3] * vx + R[4] * vy + R[5] * vz;
      P[i * 3 + 2] = R[6] * vx + R[7] * vy + R[8] * vz;
    }
    var span = Math.max(w, h) * 1.15;
    var cam = CAMERA_DISTANCE * span;
    var f = (size * 0.5) * (cam / span);
    var zc = new Float64Array(nV), sx = new Float64Array(nV), sy = new Float64Array(nV);
    var bx0 = Infinity, bx1 = -Infinity, by0 = Infinity, by1 = -Infinity;
    for (i = 0; i < nV; i++) {
      zc[i] = cam - P[i * 3 + 2];
      sx[i] = size * 0.5 + f * P[i * 3] / zc[i];
      sy[i] = size * 0.5 - f * P[i * 3 + 1] / zc[i];
      if (sx[i] < bx0) bx0 = sx[i];
      if (sx[i] > bx1) bx1 = sx[i];
      if (sy[i] < by0) by0 = sy[i];
      if (sy[i] > by1) by1 = sy[i];
    }
    var bw = Math.max(bx1 - bx0, 1e-9), bh = Math.max(by1 - by0, 1e-9);
    var kFit = Math.min(size * FILL_FRACTION / bw, size * FILL_FRACTION / bh);
    var cx = (bx0 + bx1) * 0.5, cy = (by0 + by1) * 0.5;
    for (i = 0; i < nV; i++) {
      sx[i] = (sx[i] - cx) * kFit + size * 0.5;
      sy[i] = (sy[i] - cy) * kFit + size * 0.5;
    }

    var pix = out || new Uint8ClampedArray(size * size * 4);
    pix.fill(0);
    var zbuf = new Float32Array(size * size);
    zbuf.fill(Infinity);

    var lx = 0.35, ly = 0.55, lz = 0.75;
    var ln = Math.sqrt(lx * lx + ly * ly + lz * lz);
    lx /= ln; ly /= ln; lz /= ln;

    var pal = buildPalette(src.palette);
    var ftab = {};
    if (faces && FACE_SHAPES.indexOf(shape) >= 0) {
      for (var fi = 0; fi < FACES.length; fi++) {
        var fn = FACES[fi], ft = faces[fn];
        if (ft && ft.idx) {
          ftab[fn] = { idx: ft.idx, pal: buildPalette(ft.palette || []), w: ft.w, h: ft.h };
        }
      }
    }

    var order = [];
    for (var ti = 0; ti < geo.tris.length; ti++) {
      var t = geo.tris[ti];
      var a = t[0], b = t[1], c = t[2];
      var depth = (zc[a] + zc[b] + zc[c]) / 3.0;
      var ux = P[b * 3] - P[a * 3], uy = P[b * 3 + 1] - P[a * 3 + 1], uz = P[b * 3 + 2] - P[a * 3 + 2];
      var wx = P[c * 3] - P[a * 3], wy = P[c * 3 + 1] - P[a * 3 + 1], wz = P[c * 3 + 2] - P[a * 3 + 2];
      var nx = uy * wz - uz * wy, ny = uz * wx - ux * wz, nz = ux * wy - uy * wx;
      var nn = Math.sqrt(nx * nx + ny * ny + nz * nz);
      if (nn < 1e-9) continue;
      nx /= nn; ny /= nn; nz /= nn;
      if (nz <= 0.0 && shape !== "plane") continue;
      var dot = nx * lx + ny * ly + nz * lz;
      var shade = 0.55 + 0.45 * Math.max(0.0, dot);
      order.push({ depth: depth, shade: shade, ti: ti, t: t });
    }
    order.sort(function (p, q) { return q.depth - p.depth; });

    for (var oi = 0; oi < order.length; oi++) {
      var o = order[oi];
      var tt = o.t;
      var fname = geo.triFaces[o.ti];
      var ftx = fname && ftab[fname] ? ftab[fname] : null;
      var idxU = ftx ? ftx.idx : src.idx;
      var palU = ftx ? ftx.pal : pal;
      var wU = ftx ? ftx.w : w, hU = ftx ? ftx.h : h;
      var i0 = tt[0], i1 = tt[1], i2 = tt[2];
      var x0s = sx[i0], x1s = sx[i1], x2s = sx[i2];
      var y0s = sy[i0], y1s = sy[i1], y2s = sy[i2];
      var z0s = zc[i0], z1s = zc[i1], z2s = zc[i2];
      var uv = geo.uvs;
      var u0 = uv[tt[3] * 2], v0 = uv[tt[3] * 2 + 1];
      var u1 = uv[tt[4] * 2], v1 = uv[tt[4] * 2 + 1];
      var u2 = uv[tt[5] * 2], v2 = uv[tt[5] * 2 + 1];
      var minx = Math.max(0, Math.floor(Math.min(x0s, x1s, x2s)));
      var maxx = Math.min(size - 1, Math.ceil(Math.max(x0s, x1s, x2s)));
      var miny = Math.max(0, Math.floor(Math.min(y0s, y1s, y2s)));
      var maxy = Math.min(size - 1, Math.ceil(Math.max(y0s, y1s, y2s)));
      if (maxx < minx || maxy < miny) continue;
      var den = (y1s - y2s) * (x0s - x2s) + (x2s - x1s) * (y0s - y2s);
      if (Math.abs(den) < 1e-9) continue;
      var iz0 = 1.0 / Math.max(z0s, 1e-6), iz1 = 1.0 / Math.max(z1s, 1e-6), iz2 = 1.0 / Math.max(z2s, 1e-6);
      for (var py = miny; py <= maxy; py++) {
        var gy = py + 0.5;
        for (var px = minx; px <= maxx; px++) {
          var gx = px + 0.5;
          var b0 = ((y1s - y2s) * (gx - x2s) + (x2s - x1s) * (gy - y2s)) / den;
          var b1 = ((y2s - y0s) * (gx - x2s) + (x0s - x2s) * (gy - y2s)) / den;
          var b2 = 1.0 - b0 - b1;
          if (b0 < -1e-6 || b1 < -1e-6 || b2 < -1e-6) continue;
          var zz = 1.0 / Math.max(b0 * iz0 + b1 * iz1 + b2 * iz2, 1e-9);
          var pidx = py * size + px;
          if (!(zz < zbuf[pidx])) continue;
          var u = b0 * u0 + b1 * u1 + b2 * u2;
          var v = b0 * v0 + b1 * v1 + b2 * v2;
          var col = Math.min(wU - 1, Math.max(0, Math.floor(u * wU)));
          var row = Math.min(hU - 1, Math.max(0, Math.floor((1.0 - v) * hU)));
          var tex = idxU[row * wU + col];
          var pa = tex * 4;
          if (palU[pa + 3] === 0) continue;
          zbuf[pidx] = zz;
          var po = pidx * 4;
          pix[po] = Math.floor(palU[pa] * o.shade);
          pix[po + 1] = Math.floor(palU[pa + 1] * o.shade);
          pix[po + 2] = Math.floor(palU[pa + 2] * o.shade);
          pix[po + 3] = palU[pa + 3];
        }
      }
    }
    return pix;
  }

  /** Render to an offscreen canvas and return a data URL (PNG). */
  function renderToDataUrl(src, shape, yaw, pitch, size, faces, canvas) {
    var cv = canvas || document.createElement("canvas");
    cv.width = size; cv.height = size;
    var ctx = cv.getContext("2d");
    var img = ctx.createImageData(size, size);
    renderView(src, shape, yaw, pitch, size, faces, img.data);
    ctx.putImageData(img, 0, 0);
    return cv.toDataURL("image/png");
  }

  global.View3DRender = {
    SHAPES: SHAPES,
    FACES: FACES,
    FACE_SHAPES: FACE_SHAPES,
    buildGeometry: buildGeometry,
    buildPalette: buildPalette,
    decodeB64: decodeB64,
    renderView: renderView,
    renderToDataUrl: renderToDataUrl
  };
})(typeof window !== "undefined" ? window : this);
