"use strict";
// Shared helpers for every EditForge page: icons, the top bar, custom controls, uploads, exports.
// Everything shown is added with textContent or built elements, never as HTML from data, so nothing typed can run as code.
const TOKEN = document.querySelector('meta[name="ef-token"]').content;
const $ = (id) => document.getElementById(id);

// ------------------------------------------------------------------ icons (24 x 24, drawn with lines)
const ICONS = {
  film: "M4 3h16v18H4zM8 3v18M16 3v18M4 8h4M4 13h4M4 18h4M16 8h4M16 13h4M16 18h4",
  scissors: "M6 6m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0M6 18m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0M8.1 8.1 20 20M8.1 15.9 20 4",
  pattern: "M4 5h4v4H4zM10 5h4v4h-4zM16 5h4v4h-4zM4 15h4v4H4zM10 15h4v4h-4zM16 15h4v4h-4z",
  music: "M9 18V5l12-2v13M9 18a3 3 0 1 1-6 0a3 3 0 0 1 6 0M21 16a3 3 0 1 1-6 0a3 3 0 0 1 6 0",
  type: "M4 7V4h16v3M9 20h6M12 4v16",
  crop: "M6 2v14a2 2 0 0 0 2 2h14M18 22V8a2 2 0 0 0-2-2H2",
  combine: "M3 4h7v16H3zM14 4h7v16h-7z",
  code: "M16 18l6-6-6-6M8 6l-6 6 6 6",
  play: "M7 4v16l13-8z",
  pause: "M7 4h3v16H7zM14 4h3v16h-3z",
  swap: "M4 8h15l-4-4M20 16H5l4 4",
  back: "M11 19l-9-7 9-7zM22 19l-9-7 9-7z",
  fwd: "M13 19l9-7-9-7zM2 19l9-7-9-7z",
  stepb: "M19 20 9 12l10-8zM5 19V5",
  stepf: "M5 4l10 8-10 8zM19 5v14",
  undo: "M9 14 4 9l5-5M4 9h10.5a5.5 5.5 0 0 1 0 11H11",
  redo: "M15 14l5-5-5-5M20 9H9.5a5.5 5.5 0 0 0 0 11H13",
  trash: "M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6M10 11v6M14 11v6",
  copy: "M9 9h11v11H9zM5 15H4V4h11v1",
  split: "M12 2v20M5 7l-3 5 3 5M19 7l3 5-3 5",
  zin: "M11 11m-7 0a7 7 0 1 0 14 0a7 7 0 1 0-14 0M21 21l-4.3-4.3M11 8v6M8 11h6",
  zout: "M11 11m-7 0a7 7 0 1 0 14 0a7 7 0 1 0-14 0M21 21l-4.3-4.3M8 11h6",
  fit: "M8 3H5a2 2 0 0 0-2 2v3M21 8V5a2 2 0 0 0-2-2h-3M3 16v3a2 2 0 0 0 2 2h3M16 21h3a2 2 0 0 0 2-2v-3",
  widen: "M3 5v14M21 5v14M7 12h10M7 12l3-3M7 12l3 3M17 12l-3-3M17 12l-3 3",
  plus: "M12 5v14M5 12h14",
  upload: "M12 16V4M7 9l5-5 5 5M4 17v3h16v-3",
  download: "M12 4v12M7 11l5 5 5-5M4 17v3h16v-3",
  folder: "M3 6a1 1 0 0 1 1-1h5l2 2h9a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z",
  check: "M5 12l5 5L20 7",
  x: "M18 6 6 18M6 6l12 12",
  chev: "M6 9l6 6 6-6",
  chevr: "M9 6l6 6-6 6",
  chevl: "M15 6l-6 6 6 6",
  eye: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 12m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0",
  fliph: "M12 3v18M8 7 3 12l5 5zM16 7l5 5-5 5z",
  flipv: "M3 12h18M7 8l5-5 5 5zM7 16l5 5 5-5z",
  mirror: "M12 3v18M4 6h5v12H4zM15 6h5v12h-5z",
  drop: "M12 3s7 7.5 7 12a7 7 0 0 1-14 0c0-4.5 7-12 7-12z",
  gauge: "M12 14l4-4M3.3 17a10 10 0 1 1 17.4 0",
  vol: "M11 5 6 9H2v6h4l5 4zM15.5 8.5a5 5 0 0 1 0 7M19 5a10 10 0 0 1 0 14",
  mic: "M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3M8 21h8",
  mute: "M11 5 6 9H2v6h4l5 4zM22 9l-6 6M16 9l6 6",
  reverse: "M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5",
  target: "M12 12m-9 0a9 9 0 1 0 18 0a9 9 0 1 0-18 0M12 12m-4 0a4 4 0 1 0 8 0a4 4 0 1 0-8 0M12 12h.01",
  face: "M12 12m-9 0a9 9 0 1 0 18 0a9 9 0 1 0-18 0M8 14s1.5 2 4 2 4-2 4-2M9 9h.01M15 9h.01",
  sparkles: "M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z",
  sliders: "M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6",
  info: "M12 12m-9 0a9 9 0 1 0 18 0a9 9 0 1 0-18 0M12 16v-4M12 8h.01",
  warn: "M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0zM12 9v4M12 17h.01",
  clock: "M12 12m-9 0a9 9 0 1 0 18 0a9 9 0 1 0-18 0M12 7v5l3 3",
  pulse: "M3 12h4l3-8 4 16 3-8h4",
  layers: "M12 2 2 7l10 5 10-5zM2 17l10 5 10-5M2 12l10 5 10-5",
  bookmark: "M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z",
  export: "M14 3h7v7M10 14 21 3M21 14v7H3V3h7",
  zoom: "M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7",
  palette: "M12 22a10 10 0 1 1 10-10c0 2.8-2.2 3-4 3h-1.5a1.5 1.5 0 0 0-1 2.6A1.5 1.5 0 0 1 14 20.4 2 2 0 0 1 12 22zM7.5 10.5h.01M12 7.5h.01M16.5 10.5h.01",
  ratio: "M7 3h10a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z",
  mark: "M12 2v20M6 6l6-4 6 4",
  inp: "M4 4v16M8 12h12M14 6l6 6-6 6",
  outp: "M20 4v16M16 12H4M10 6l-6 6 6 6",
  list: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
  up: "M12 19V5M5 12l7-7 7 7",
  down: "M12 5v14M19 12l-7 7-7-7",
  restore: "M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.7 2.7L3 8M3 3v5h5",
  magnet: "M6 3v8a6 6 0 0 0 12 0V3M6 7h4M14 7h4",
  home: "M3 11 12 3l9 8M5 9.5V21h5v-6h4v6h5V9.5",
  search: "M11 11m-7 0a7 7 0 1 0 14 0a7 7 0 1 0-14 0M21 21l-4.3-4.3",
  grid: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
  more: "M5 12h.01M12 12h.01M19 12h.01",
  edit: "M4 20h4L19 9l-4-4L4 16zM14 6l4 4",
  disk: "M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3v12c0 1.7-3.6 3-8 3s-8-1.3-8-3zM4 6c0 1.7 3.6 3 8 3s8-1.3 8-3M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3",
  link: "M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1",
  pin: "M12 17v5M9 3h6l-1 6 4 4H6l4-4z",
  lock: "M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4",
  unlock: "M6 11h12v10H6zM8 11V7a4 4 0 0 1 7.7-1.5",
  cutb: "M16 3v18M12 12H3M6 8.5 2.5 12 6 15.5M20 7v10",
  cuta: "M8 3v18M12 12h9M18 8.5l3.5 3.5-3.5 3.5M4 7v10",
  grip: "M9 6h.01M15 6h.01M9 12h.01M15 12h.01M9 18h.01M15 18h.01",
};
/** An <svg> icon element. */
function icon(name, cls) {
  const ns = "http://www.w3.org/2000/svg";
  const s = document.createElementNS(ns, "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("class", "ic" + (cls ? " " + cls : ""));
  s.setAttribute("aria-hidden", "true");
  const p = document.createElementNS(ns, "path");
  p.setAttribute("d", ICONS[name] || ICONS.info);
  s.append(p);
  return s;
}
/** Replace every <i data-ic="name"> in the page with its icon. */
function paintIcons(root) {
  for (const n of (root || document).querySelectorAll("i[data-ic]")) n.replaceWith(icon(n.dataset.ic, n.className));
}

// ------------------------------------------------------------------ small helpers
function el(tag, props, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") n.className = v; else if (k === "text") n.textContent = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v); else n.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids) if (kid !== null && kid !== undefined && kid !== false) n.append(kid);
  return n;
}
/** A button with an optional icon. */
function btn(label, opts) {
  const o = opts || {};
  const b = el("button", { class: "btn" + (o.cls ? " " + o.cls : "") + (label ? "" : " icon"), type: "button", title: o.title || label || "", onclick: o.onclick, "aria-label": label ? null : o.title });
  if (o.icon) b.append(icon(o.icon, "s"));
  if (label) b.append(el("span", { text: label }));
  return b;
}
async function api(path, opts = {}) {
  const headers = Object.assign({ "X-EditForge-Token": TOKEN }, opts.headers || {});
  if (opts.json !== undefined) { headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(opts.json); }
  const res = await fetch(path, { method: opts.method || "GET", headers, body: opts.body });
  let data = {};
  try { data = await res.json(); } catch (e) { /* not JSON */ }
  if (!res.ok) { const err = new Error(data.error || ("Request failed (" + res.status + ")")); err.fix = data.fix; throw err; }
  return data;
}
function errText(e) { return e.message + (e.fix ? " " + e.fix : ""); }
/** preview: false = the original, true = the 480p light copy, "q" = the quick copy (picture as it is, sound made playable). */
function mediaUrl(id, preview) { return "/media?id=" + encodeURIComponent(id) + (preview ? "&preview=" + (preview === "q" ? "q" : "1") : "") + "&t=" + encodeURIComponent(TOKEN); }
function thumbUrl(id, at, big) { return "/thumb?id=" + encodeURIComponent(id) + "&at=" + Math.max(0, at).toFixed(2) + (big ? "&h=240" : "") + "&t=" + encodeURIComponent(TOKEN); }
/** Timeline and strip pictures: at most 3 load at once and the newest (on screen) first, so a button press never waits
 *  behind a pile of pictures (a browser only talks to the app over 6 lines at a time). Pictures seen before show at once. */
const Thumbs = { q: [], busy: 0, max: 3, seen: new Set(), timer: 0 };
function lazyThumb(url, cls, first) {
  const img = el("img", { alt: "", class: cls || "", draggable: "false" });
  if (Thumbs.seen.has(url)) { img.src = url; return img; }
  img.dataset.src = url;
  if (first) Thumbs.urgent = (Thumbs.urgent || []).concat([img]); else Thumbs.q.push(img);
  if (Thumbs.q.length > 4000) Thumbs.q.splice(0, Thumbs.q.length - 4000);
  if (!Thumbs.timer) Thumbs.timer = setTimeout(pumpThumbs, 0);           // after the picture is on the page
  return img;
}
function pumpThumbs() {
  Thumbs.timer = 0;
  while (Thumbs.busy < Thumbs.max && (Thumbs.q.length || (Thumbs.urgent || []).length)) {
    const img = (Thumbs.urgent || []).length ? Thumbs.urgent.shift() : Thumbs.q.pop();
    if (!img.isConnected || img.src) continue;                             // redrawn or scrolled away: not needed any more
    Thumbs.busy++;
    const url = img.dataset.src;
    const done = (ok) => { Thumbs.busy--; img.onload = img.onerror = null; if (ok) Thumbs.seen.add(url); if (!Thumbs.timer) Thumbs.timer = setTimeout(pumpThumbs, 0); };
    img.onload = () => done(true); img.onerror = () => done(false);
    img.src = url;
  }
}
function fmtSize(b) { return b > 1e9 ? (b / 1e9).toFixed(1) + " GB" : (b / 1e6).toFixed(1) + " MB"; }
/** CapCut-style short size: 320.8M, 1.4G, 553.8K. */
function fmtShort(b) { return b >= 1e9 ? (b / 1e9).toFixed(1) + "G" : b >= 1e6 ? (b / 1e6).toFixed(1) + "M" : (b / 1e3).toFixed(1) + "K"; }
/** 3725.5 -> "1:02:05.5" (tenths) ; digits=0 -> "1:02:05"; digits=3 -> milliseconds. */
function fmtTime(s, digits) {
  if (s === null || s === undefined || !isFinite(s)) return "-";
  const d = digits === undefined ? 1 : digits, k = Math.pow(10, d);
  const tot = Math.round(Math.max(0, s) * k);
  const whole = Math.floor(tot / k), frac = tot % k;
  const h = Math.floor(whole / 3600), m = Math.floor((whole % 3600) / 60), sec = whole % 60;
  let out = (h ? h + ":" + String(m).padStart(2, "0") : String(m)) + ":" + String(sec).padStart(2, "0");
  if (d) out += "." + String(frac).padStart(d, "0");
  return out;
}
/** Accepts 75, 75.5, 1:15, 1:02:05.5 and returns seconds, or null. */
function parseTime(text) {
  const t = String(text).trim().replace(",", ".");
  if (!t) return null;
  const parts = t.split(":");
  if (parts.length > 3) return null;
  let total = 0;
  for (const p of parts) { if (!/^\d+(\.\d+)?$/.test(p)) return null; total = total * 60 + parseFloat(p); }
  return total;
}
function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
/** Sound shaping heard live (the same as the export, see project.py TONES): Tone presets, Low cut, High cut, Dynamics.
 *  Clean (noise removal) is only in the export and Quick preview: it cannot be done live. */
const TONES = {
  voice: [["highpass", 90], ["peaking", 250, -3, 1], ["peaking", 3000, 4, 1.2]],
  cutbass: [["lowshelf", 180, -10]],
  bright: [["highshelf", 5000, 5]],
  warm: [["lowshelf", 200, 3], ["highshelf", 8000, -3]],
  phone: [["highpass", 400], ["lowpass", 3400]],
};
const TONE_NAMES = [["", "Off"], ["voice", "Clear voice"], ["cutbass", "Cut bass"], ["bright", "Bright"], ["warm", "Warm"], ["phone", "Phone"]];
/** A chain of filters in an audio context whose settings change with the part being heard: input -> ... -> output. */
function toneChain(ctx) {
  const f = [], mk = () => { const b = ctx.createBiquadFilter(); b.type = "allpass"; return b; };
  for (let i = 0; i < 5; i++) f.push(mk());
  const comp = ctx.createDynamicsCompressor(), thru = ctx.createGain();
  f.reduce((a, b) => { a.connect(b); return b; });
  f[4].connect(thru);
  let key = "", dynOn = false;
  return {
    input: f[0], output: thru,
    set(sh) {
      sh = sh || {};
      const k = [sh.tone || "", sh.hp || 0, sh.lp || 0, sh.dyn || 0].join();
      if (k === key) return; key = k;
      const list = [];
      if (sh.hp) list.push(["highpass", +sh.hp]);
      if (sh.lp) list.push(["lowpass", +sh.lp]);
      for (const x of TONES[sh.tone] || []) list.push(x);
      f.forEach((b, i) => {
        const x = list[i];
        if (!x) { b.type = "allpass"; return; }
        b.type = x[0]; b.frequency.value = x[1];
        if (x[2] !== undefined) b.gain.value = x[2];
        b.Q.value = x[3] !== undefined ? x[3] * 1.4 : 0.707;
      });
      const want = +sh.dyn || 0;
      if (want && !dynOn) { f[4].disconnect(); f[4].connect(comp); comp.connect(thru); dynOn = true; }
      if (!want && dynOn) { f[4].disconnect(); comp.disconnect(); f[4].connect(thru); dynOn = false; }
      if (want) { comp.threshold.value = want === 2 ? -28 : -20; comp.ratio.value = want === 2 ? 6 : 3; comp.attack.value = 0.008; comp.release.value = 0.14; }
      thru.gain.value = want ? Math.pow(10, (want === 2 ? 4 : 2) / 20) : 1;
    },
  };
}
/** A volume line (points [seconds, loudness]) at a time: straight between points, flat before the first and after the last. */
function lineAt(line, t) {
  if (!line || !line.length) return 1;
  if (t <= line[0][0]) return +line[0][1];
  for (let i = 1; i < line.length; i++) {
    const [a, ga] = line[i - 1], [b, gb] = line[i];
    if (t <= b) return b > a ? ga + (gb - ga) * (t - a) / (b - a) : gb;
  }
  return +line[line.length - 1][1];
}
/** Where live sound goes: through a soft limiter, so loudness up to 500 % stays clean instead of crackling (one per audio context). */
function soundOut(ctx) {
  if (!ctx._out) {
    try {
      const c = ctx.createDynamicsCompressor();
      c.threshold.value = -1.5; c.knee.value = 1; c.ratio.value = 20; c.attack.value = 0.003; c.release.value = 0.12;
      c.connect(ctx.destination); ctx._out = c;
    } catch (e) { ctx._out = ctx.destination; }
  }
  return ctx._out;
}

// ------------------------------------------------------------------ toasts
function toast(text, bad, action) {
  let box = document.querySelector(".toasts");
  if (!box) { box = el("div", { class: "toasts", "aria-live": "polite" }); document.body.append(box); }
  const t = el("div", { class: "toast" + (bad ? " bad" : "") }, icon(bad ? "warn" : "check", "s"), el("span", { text }));
  if (action) t.append(el("button", { type: "button", class: "toast-act", text: action[0], onclick: () => { t.remove(); action[1](); } }));
  box.append(t);
  setTimeout(() => t.remove(), action ? 9000 : bad ? 6500 : 3200);
}

// ------------------------------------------------------------------ top bar (same on every page)
const APP_NAME = "Nyenz Edit";
const PAGES = [["/", "Home", "home"], ["/clips", "Clips", "scissors"], ["/edit", "Edit", "layers"], ["/final", "Final", "check"]];
/** The pages you came through, each with where you were in it (tab, scroll, playhead...), so Back returns to that very place.
 *  Kept for this window only. A page tells its place with Trail.place = () => ({...}) and reads Trail.was when you come back. */
const Trail = {
  KEY: "ef.trail", MAX: 40, was: null, place: null,
  read() { try { const t = JSON.parse(sessionStorage.getItem(this.KEY) || "[]"); return Array.isArray(t) ? t : []; } catch (e) { return []; } },
  write(t) { try { sessionStorage.setItem(this.KEY, JSON.stringify(t.slice(-this.MAX))); } catch (e) { /* storage may be off */ } },
  here() { return location.pathname + (location.pathname === "/" ? "" : location.search); },
  enter() {
    const t = this.read(), url = this.here();
    let nav = ""; try { nav = performance.getEntriesByType("navigation")[0].type; } catch (e) { /* old window */ }
    let back = ""; try { back = sessionStorage.getItem("ef.back") || ""; sessionStorage.removeItem("ef.back"); } catch (e) { /* off */ }
    const k = t.map((x) => x.u).lastIndexOf(url);
    if (k >= 0 && (k === t.length - 1 || back === url || nav === "back_forward")) { t.length = k + 1; this.was = t[k].s || null; }     // back here, or loaded again
    else t.push({ u: url });
    this.write(t);
    this.on = true;
  },
  /** Remember where you are on this page (called when you leave it). */
  keep() {
    if (!this.on) return;
    const t = this.read(), top = t[t.length - 1];
    if (!top) return;
    top.u = this.here();                                            // (a page may give itself another address: a new project)
    let s = {}; try { s = this.place ? this.place() : {}; } catch (e) { /* a page still loading */ }
    top.s = s; this.write(t);
  },
  /** This page could not be shown (it moved, it is gone): Back must not lead to it. */
  drop() { const t = this.read(); if (t.length && t[t.length - 1].u === this.here()) { t.pop(); this.write(t); } this.on = false; },
  last() { const t = this.read(); return t.length > 1 ? t[t.length - 2].u : ""; },
};
window.addEventListener("pagehide", () => Trail.keep());
window.addEventListener("pageshow", (e) => { if (e.persisted) { const t = Trail.read(), k = t.map((x) => x.u).lastIndexOf(Trail.here()); if (k >= 0) { t.length = k + 1; Trail.write(t); } } });
/** Back: to the page you were on before this one, just as you left it; with none, to Home at this stage. */
function goBack(active) {
  const to = Trail.last();
  if (to) {
    Trail.keep();
    const t = Trail.read(); t.pop(); Trail.write(t); Trail.on = false;
    try { sessionStorage.setItem("ef.back", to); } catch (e) { /* off */ }
    location.href = to; return;
  }
  if (active === "/" || location.pathname === "/") return;
  location.href = "/?phase=" + ({ "/clips": "clips", "/edit": "edit", "/final": "final", "/studio": "studio" }[active] || "clips");
}
function topBar(active, extra) {
  Trail.enter();
  const nav = el("nav", { class: "nav", "aria-label": "Pages" });
  PAGES.slice(1, 4).forEach(([href, name, ic], i) => nav.append(el("a", { href, class: active === href ? "on" : "", title: ["Stage 1: take clips out of a movie", "Stage 2: sections, versions and scenes", "Stage 3: sound, picture and export"][i] },
    el("span", { class: "n", text: String(i + 1) }), icon(ic, "s"), el("span", { text: name }))));
  // Studio: not a stage (no number), set apart: open any video and change anything
  const studio = el("a", { href: "/?phase=studio", class: "studio-link" + (active === "/studio" ? " on" : ""), title: "Studio: open any video, also a finished one, and change anything (not one of the stages)" },
    icon("sparkles", "s"), el("span", { text: "Studio" }));
  const back = el("button", { type: "button", class: "btn ghost back-btn", id: "backBtn", title: "Back (Alt + Left arrow)", onclick: () => goBack(active) }, icon("chevl", "s"), el("span", { text: "Back" }));
  document.addEventListener("keydown", (e) => { if (e.altKey && e.key === "ArrowLeft") { e.preventDefault(); goBack(active); } });
  const bar = el("header", { class: "top" }, back,
    el("a", { class: "brand", href: "/", title: "Home" }, el("img", { src: "/static/logo.svg", alt: "" }), el("span", { text: APP_NAME })),
    nav, studio, el("div", { class: "grow" }), Update.pill());
  for (const x of extra || []) if (x) bar.append(x);
  bar.append(activityButton(), exportsButton());
  Exports.start(); Activity.start();
  document.body.prepend(bar);
  return bar;
}
function exportsButton() {
  const ex = btn("Exports", { icon: "download", cls: "ghost", onclick: () => Exports.show() });
  ex.append(el("span", { class: "count", id: "exportsCount", hidden: true }));
  return ex;
}

// ------------------------------------------------------------------ small dialogs (instead of the browser's own boxes)
function dialogBox(title, body, buttons, onopen) {
  return new Promise((resolve) => {
    const prev = document.activeElement;
    const done = (v) => { scrim.remove(); dlg.remove(); document.removeEventListener("keydown", key, true); if (prev && prev.focus) prev.focus(); resolve(v); };
    const scrim = el("div", { class: "scrim", onclick: () => done(null) });
    const row = el("div", { class: "btns end" });
    for (const [label, value, cls] of buttons) row.append(btn(label, { cls, onclick: () => done(typeof value === "function" ? value() : value) }));
    const dlg = el("div", { class: "dialog small", role: "dialog", "aria-label": title },
      el("div", { class: "side-h" }, el("h2", { text: title }), btn("", { icon: "x", cls: "ghost", title: "Close", onclick: () => done(null) })),
      el("div", { class: "pad" }, ...body, row));
    const key = (e) => {
      if (e.key === "Escape") { e.stopPropagation(); done(null); }
      if (e.key === "Enter" && e.target.tagName !== "BUTTON") { e.preventDefault(); const last = buttons[buttons.length - 1]; done(typeof last[1] === "function" ? last[1]() : last[1]); }
    };
    document.addEventListener("keydown", key, true);
    document.body.append(scrim, dlg);
    const f = dlg.querySelector("input") || row.lastChild; if (f) { f.focus(); if (f.select) f.select(); }
    if (onopen) onopen(done, dlg);
  });
}
/** Yes / no question. Resolves true or false. */
async function askYes(text, yes, danger) {
  return (await dialogBox("Are you sure?", [el("p", { class: "msg", text })], [["Cancel", false, "ghost"], [yes || "Yes", true, danger ? "danger-fill" : "primary"]])) === true;
}
/** Ask for a short text. Resolves the text, or null. */
async function askText(title, value, placeholder) {
  const inp = el("input", { class: "input", value: value || "", placeholder: placeholder || "", maxlength: "80", "aria-label": title });
  const v = await dialogBox(title, [inp], [["Cancel", null, "ghost"], ["OK", () => inp.value.trim() || null, "primary"]]);
  return v || null;
}

// ------------------------------------------------------------------ choosing files: linked where they are, no copy
/**
 * Opens the computer's own file window. The file is used where it is (nothing is copied).
 * Where there is no such window, the browser's chooser sends a copy instead (`onprog` shows that).
 * Resolves with the file facts (id, name, size, duration ...), or null when cancelled.
 */
async function chooseFile(kind, onprog, accept) {
  const r = await api("/api/choose", { method: "POST", json: { kind } });
  if (r.cancelled) return null;
  if (!r.no_dialog) { toast("Linked, not copied: " + r.where); return r; }
  const f = await pickFile(accept || { video: "video/*,.mkv,.mov,.avi,.ts", audio: "audio/*,.mp3,.wav,.m4a,.flac,.ogg", subtitles: ".srt,.vtt" }[kind] || "");
  if (!f) return null;
  return uploadFile(f, onprog);
}

// ------------------------------------------------------------------ updates: a quiet button when a new version is out
const Update = {
  node: null, st: null,
  // Always in the top bar: the version you have. When a newer one is out it turns into "Update to x.y.z" (one click).
  pill() {
    this.label = el("span", { text: "Nyenz Edit" });
    this.node = el("button", { type: "button", class: "update-pill quiet", title: "Check for updates", onclick: () => this.click() }, icon("up", "s"), this.label);
    setTimeout(() => this.refresh(), 1500);              // never slows the first screen
    setInterval(() => this.refresh(), 10 * 60 * 1000);    // the app looks again every few hours; the page picks that up
    return this.node;
  },
  paint() {
    const st = this.st;
    if (!this.node || !st) return;
    this.node.classList.toggle("quiet", !st.available);
    this.label.textContent = st.available ? "Update to " + st.latest : "Version " + st.current;
    this.label.dataset.v = st.available ? "Update to " + st.latest : "v" + st.current;
    this.node.title = st.available ? "Version " + st.latest + " is out. Click to update." : "You have version " + st.current + ". Click to check for a newer one.";
  },
  async refresh() {
    try { this.st = await api("/api/update"); } catch (e) { return; }
    this.paint();
    if (this.st.available) {                             // say it once per new version
      let seen = ""; try { seen = localStorage.getItem("ef.updateSeen") || ""; } catch (e) { /* ignore */ }
      if (seen !== this.st.latest) { toast("Version " + this.st.latest + " is out. Click \"Update to " + this.st.latest + "\" at the top to get it."); try { localStorage.setItem("ef.updateSeen", this.st.latest); } catch (e) { /* ignore */ } }
    }
  },
  async click() {
    if (this.st && this.st.available) return this.dialog();
    this.label.textContent = "Checking…";
    try { this.st = await api("/api/update/check", { method: "POST", json: {} }); } catch (e) { this.paint(); toast(errText(e), true); return; }
    this.paint();
    if (this.st.available) return this.dialog();
    toast(this.st.latest ? "You have the newest version (" + this.st.current + ")." : "Could not reach GitHub to check. Check your internet and try again.", !this.st.latest);
  },
  async dialog() {
    const st = this.st; if (!st) return;
    const bar = el("div", { class: "prog" }, el("i")), note = el("p", { class: "hint" });
    const body = [el("p", { class: "msg", text: "Version " + st.latest + " is ready (you have " + st.current + ")." + (st.size ? " Download: " + fmtSize(st.size) + "." : "") }),
      el("p", { class: "hint", text: st.can_install ? "One click: it downloads and checks the update, waits until no video is being made, then the app closes, updates and opens again by itself. Your projects and videos stay." : "Updates install themselves only in the installed Windows app. Download the new installer from the release page." }), bar, note];
    bar.hidden = true;
    let timer = null;
    const watch = async () => {
      let s; try { s = await api("/api/update"); } catch (e) { note.textContent = "Closing for the update…"; return; }
      const j = s.job; bar.hidden = j.state === "idle";
      bar.firstChild.style.width = Math.round((j.progress || 0) * 100) + "%";
      note.textContent = { downloading: (j.note || "Downloading") + "… " + Math.round((j.progress || 0) * 100) + "%", ready: "Downloaded and checked.", waiting: "Waiting for your export to finish, then updating…", installing: "Updating: the app closes and opens again by itself…", failed: j.error }[j.state] || "";
      if (j.state === "failed") { clearInterval(timer); closeBtn.hidden = false; }
      if (j.state === "ready") { clearInterval(timer); await api("/api/update/install", { method: "POST", json: {} }).catch((e) => { note.textContent = errText(e); closeBtn.hidden = false; }); timer = setInterval(watch, 1000); }
    };
    const choice = await dialogBox("Update available", body, [["Skip this version", "skip", "ghost"], ["Later", null, "ghost"], [st.can_install ? "Update now" : "OK", "go", "primary"]]);
    if (choice === "skip") { await api("/api/update/skip", { method: "POST", json: { version: st.latest } }); this.refresh(); return; }
    if (choice !== "go" || !st.can_install) return;
    // keep a small progress window open while it downloads and installs
    const scrim = el("div", { class: "scrim" });
    const closeBtn = btn("Close", { cls: "ghost", onclick: () => { clearInterval(timer); box.remove(); scrim.remove(); } });
    closeBtn.hidden = true;
    const box = el("div", { class: "dialog small", role: "dialog", "aria-label": "Updating" },
      el("div", { class: "side-h" }, el("h2", { text: "Updating to " + st.latest })), el("div", { class: "pad" }, bar, note, el("div", { class: "btns" }, closeBtn)));
    document.body.append(scrim, box);
    bar.hidden = false;
    try { await api("/api/update/download", { method: "POST", json: {} }); } catch (e) { note.textContent = errText(e); closeBtn.hidden = false; return; }
    timer = setInterval(watch, 700);
  },
};

// ------------------------------------------------------------------ custom dropdown on top of a hidden <select>
const Selects = [];
function enhanceSelect(sel) {
  if (sel.dataset.enhanced) return;
  sel.dataset.enhanced = "1";
  sel.classList.add("native");
  const label = el("span");
  const button = el("button", { type: "button", "aria-haspopup": "listbox" }, label, icon("chev", "s"));
  const wrap = el("div", { class: "sel" + (sel.dataset.wide ? " wide" : "") }, button);
  if (sel.style.width) wrap.style.width = sel.style.width;
  if (sel.id) button.setAttribute("aria-label", sel.getAttribute("aria-label") || sel.id);
  sel.after(wrap);
  const sync = () => {
    const o = sel.options[sel.selectedIndex];
    label.textContent = o ? o.textContent : "";
    button.disabled = sel.disabled;
  };
  let menu = null, hl = -1;
  const close = () => { if (menu) { menu.remove(); menu = null; wrap.classList.remove("open"); document.removeEventListener("mousedown", outside, true); } };
  const outside = (e) => { if (menu && !menu.contains(e.target) && !wrap.contains(e.target)) close(); };
  const choose = (i) => { if (i >= 0 && i < sel.options.length) { sel.selectedIndex = i; sel.dispatchEvent(new Event("change", { bubbles: true })); sync(); } close(); button.focus(); };
  const paint = () => [...menu.children].forEach((d, i) => d.classList.toggle("hl", i === hl));
  const open = () => {
    if (menu) { close(); return; }
    menu = el("div", { class: "menu", role: "listbox" });
    [...sel.options].forEach((o, i) => {
      const d = el("div", { role: "option", class: i === sel.selectedIndex ? "cur" : "", text: o.textContent });
      d.addEventListener("mousedown", (e) => { e.preventDefault(); choose(i); });
      menu.append(d);
    });
    document.body.append(menu);
    const r = button.getBoundingClientRect();
    menu.style.minWidth = r.width + "px";
    const below = window.innerHeight - r.bottom;
    menu.style.left = Math.min(r.left, window.innerWidth - menu.offsetWidth - 8) + "px";
    if (below < Math.min(320, menu.offsetHeight) + 10 && r.top > below) menu.style.bottom = (window.innerHeight - r.top + 4) + "px"; else menu.style.top = (r.bottom + 4) + "px";
    hl = sel.selectedIndex; paint();
    if (menu.children[hl]) menu.children[hl].scrollIntoView({ block: "nearest" });
    wrap.classList.add("open");
    document.addEventListener("mousedown", outside, true);
  };
  button.addEventListener("click", open);
  button.addEventListener("keydown", (e) => {
    if (!menu && (e.key === "ArrowDown" || e.key === "ArrowUp")) { e.preventDefault(); const i = clamp(sel.selectedIndex + (e.key === "ArrowDown" ? 1 : -1), 0, sel.options.length - 1); choose(i); return; }
    if (!menu) return;
    if (e.key === "Escape") { e.preventDefault(); close(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); hl = Math.min(sel.options.length - 1, hl + 1); paint(); menu.children[hl].scrollIntoView({ block: "nearest" }); }
    else if (e.key === "ArrowUp") { e.preventDefault(); hl = Math.max(0, hl - 1); paint(); menu.children[hl].scrollIntoView({ block: "nearest" }); }
    else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); choose(hl); }
  });
  window.addEventListener("blur", close);
  new MutationObserver(sync).observe(sel, { childList: true, subtree: true, attributes: true });
  Selects.push({ sel, sync, last: "" });
  sync();
}
function enhanceAll(root) {
  for (const s of (root || document).querySelectorAll("select")) enhanceSelect(s);
  for (const r of (root || document).querySelectorAll("input.rng")) paintRange(r);
}
// a value set from code fires no event, so keep the labels honest
setInterval(() => { for (const s of Selects) { const v = s.sel.value + "|" + s.sel.disabled; if (v !== s.last) { s.last = v; s.sync(); } } }, 250);
function paintRange(r) {
  const f = () => { const p = ((parseFloat(r.value) - parseFloat(r.min || 0)) / ((parseFloat(r.max || 100) - parseFloat(r.min || 0)) || 1)) * 100; r.style.setProperty("--p", p + "%"); };
  if (!r.dataset.painted) { r.dataset.painted = "1"; r.addEventListener("input", f); }
  f();
}
/** A segmented choice; onpick(value). */
/** What to say about a finished video's measured loudness: the YouTube standard, or the Overall loudness chosen in Export. */
function loudVerdict(ld) {
  const chosen = ld.chosen === undefined || ld.chosen === null ? -14 : +ld.chosen;
  if (Math.abs(chosen + 14) < 0.05) return { good: !!ld.ok, text: ld.ok ? "meets the YouTube standard" : "outside the YouTube standard" };
  const near = Math.abs(ld.lufs - chosen) <= 1 && ld.true_peak <= -1.45;
  const step = Math.round((chosen + 14) / 1.5), name = (step > 0 ? "+" : "−") + Math.abs(step);
  return { good: near, text: near ? "as you chose (Overall loudness " + name + ")" : "not quite what you chose (Overall loudness " + name + ")" };
}

function segmented(options, value, onpick) {
  const box = el("div", { class: "seg", role: "radiogroup" });
  const set = (v) => { for (const b of box.children) b.classList.toggle("on", b.dataset.v === String(v)); };
  for (const [v, text] of options) box.append(el("button", { type: "button", "data-v": String(v), role: "radio", text, onclick: () => { set(v); onpick(v); } }));
  set(value); box.set = set;
  return box;
}

// ------------------------------------------------------------------ uploads
/** Send a file with progress. Calls onprog(0..1), resolves with the server's reply. */
function uploadFile(file, onprog) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/upload?name=" + encodeURIComponent(file.name));
    xhr.setRequestHeader("X-EditForge-Token", TOKEN);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = (e) => { if (e.lengthComputable && onprog) onprog(e.loaded / e.total); };
    xhr.onerror = () => reject(new Error("The file could not be added. Check that Nyenz Edit is still running."));
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText); } catch (e) { /* not JSON */ }
      if (xhr.status >= 300) { const err = new Error(data.error || "The file could not be added."); err.fix = data.fix; reject(err); } else resolve(data);
    };
    xhr.send(file);
  });
}
/** Open the file chooser; resolves with the File or null. */
function pickFile(accept) {
  return new Promise((resolve) => {
    const inp = el("input", { type: "file", accept: accept || "" });
    inp.style.display = "none";
    inp.addEventListener("change", () => { resolve(inp.files[0] || null); inp.remove(); });
    document.body.append(inp); inp.click();
  });
}
/** Make an element accept dropped files. */
function dropTarget(node, onfile) {
  for (const ev of ["dragenter", "dragover"]) node.addEventListener(ev, (e) => { e.preventDefault(); node.classList.add("over"); });
  for (const ev of ["dragleave", "drop"]) node.addEventListener(ev, (e) => { e.preventDefault(); node.classList.remove("over"); });
  node.addEventListener("drop", (e) => { const f = e.dataTransfer.files[0]; if (f) onfile(f); });
}

// ------------------------------------------------------------------ light copy for smooth playback
/**
 * Browsers cannot play every file: an .mkv, or sound in Dolby (AC-3, E-AC-3, DTS), plays without
 * sound or not at all. Then a light 480p copy with normal sound is made, only for watching.
 * Finished videos are always made from the original. onstate({state, progress, error}).
 */
async function ensurePreview(fileId, info, onstate, always, onquick) {
  if (!info.has_video) return false;
  if (info.preview && info.preview.state === "ready") { onstate({ state: "ready", progress: 1 }); return true; }
  if (!always && info.plays_in_browser) return false;
  try { await api("/api/preview", { method: "POST", json: { input: fileId } }); }
  catch (e) { onstate({ state: "failed", error: errText(e) }); return false; }
  return new Promise((resolve) => {
    const tick = async () => {
      let st;
      try { st = await api("/api/preview?id=" + encodeURIComponent(fileId)); } catch (e) { setTimeout(tick, 1500); return; }
      onstate(st);
      if (st.quick && onquick) { onquick(); onquick = null; }          // the quick copy plays already (picture as it is, sound fixed)
      if (st.state === "ready") resolve(true); else if (st.state === "failed") resolve(false); else setTimeout(tick, 1000);
    };
    tick();
  });
}

// ------------------------------------------------------------------ exports drawer (finished videos and progress)
const Exports = {
  visible: false, openIds: new Set(), sig: "", timer: null, onFiles: null,
  busy: false,
  seq: 0, gone: new Set(), struct: "",
  async refresh(force) {
    let data;
    const mine = ++this.seq;
    try { data = await api("/api/jobs"); } catch (e) { return; }
    if (mine !== this.seq) return;                       // a newer answer is on its way: an old one must not bring back what was just removed
    const ids = new Set(data.jobs.map((j) => j.id));
    for (const id of [...this.gone]) if (!ids.has(id)) this.gone.delete(id);       // the app has caught up with the removal
    data.jobs = data.jobs.filter((j) => !this.gone.has(j.id));
    this.jobs = data.jobs;
    const running = data.jobs.filter((j) => j.status === "running" || j.status === "queued").length;
    this.busy = running > 0;
    const pill = $("exportsCount");
    if (pill) { pill.textContent = running ? String(running) : ""; pill.hidden = !running; }
    if (!this.visible) return;
    // two kinds of change: the list itself (rebuilt) and only the numbers of what is running (updated where they are,
    // so the list does not jump, a click on Stop is not lost and the bars do not restart)
    const struct = JSON.stringify(data.jobs.map((j) => [j.id, j.status, j.title, j.file_id, j.error, (j.warnings || []).length, j.result && j.result.duration])) + [...this.openIds].join() + "|" + this.tab + "|" + this.q;
    if (!force && struct === this.struct && $("exportsBody") && $("exportsBody").querySelector(".ex-tabs")) { this.live(data.jobs); return; }
    const sig = struct + JSON.stringify(data.jobs.map((j) => [j.id, Math.round((j.progress || 0) * 100), j.message]));
    if (!force && sig === this.sig) return;
    const body = $("exportsBody");
    // while a finished video is being watched here (playing, or full screen), the list is not rebuilt: that would stop
    // it or throw it out of full screen. It catches up as soon as the video is paused.
    const playing = [...body.querySelectorAll(".mini video")].some((v) => !v.paused);
    const full = document.fullscreenElement && body.contains(document.fullscreenElement);
    if (full || (playing && !force)) { this.later = true; return; }
    this.sig = sig; this.struct = struct; this.later = false;
    const keep = body.scrollTop;
    const fa = document.activeElement, typing = fa && fa.classList && fa.classList.contains("ex-find") ? (fa.selectionStart || fa.value.length || 0.1) : 0;
    body.replaceChildren();
    // tabs, so finished videos, clips and previews never show at once; newest on top, and what is being made first
    const TABS = [["final", "Finals", "film"], ["clip", "Clips", "scissors"], ["studio", "Studio", "edit"], ["preview", "Previews", "eye"]];
    const groupOf = (j) => j.group || "final";
    if (this.jump && data.jobs.length) { this.tab = groupOf(data.jobs[0]); this.jump = false; }
    this.tab = this.tab || (() => { try { return localStorage.getItem("exTab") || "final"; } catch (e) { return "final"; } })();
    const shown = TABS.filter(([g]) => g !== "studio" || data.jobs.some((j) => groupOf(j) === "studio"));
    if (!shown.some(([g]) => g === this.tab)) this.tab = "final";
    const bar = el("div", { class: "ex-tabs", role: "tablist" });
    for (const [g, title, ic] of shown) {
      const n = data.jobs.filter((j) => groupOf(j) === g).length, run = data.jobs.some((j) => groupOf(j) === g && (j.status === "running" || j.status === "queued"));
      bar.append(el("button", { type: "button", role: "tab", class: "ex-tab" + (g === this.tab ? " on" : "") + (run ? " busy" : ""), "aria-selected": String(g === this.tab), "data-tab": g,
        onclick: () => { this.tab = g; try { localStorage.setItem("exTab", g); } catch (e) {} this.refresh(true); } },
        icon(ic, "s"), el("span", { text: title }), el("span", { class: "note num", text: String(n) })));
    }
    const find = el("input", { class: "input ex-find", type: "text", placeholder: "Find by name", value: this.q || "", "aria-label": "Find an export by name" });
    find.addEventListener("input", () => { this.q = find.value; this.refresh(true); });
    body.append(bar, find);
    if (typing) { find.focus(); try { find.setSelectionRange(typing, typing); } catch (e) {} }
    const q = (this.q || "").trim().toLowerCase();
    const list = data.jobs.filter((j) => groupOf(j) === this.tab && (!q || this.nameOf(j).toLowerCase().includes(q)));
    const busy = list.filter((j) => j.status === "running" || j.status === "queued");
    const rest = list.filter((j) => !busy.includes(j));
    if (!list.length) body.append(el("p", { class: "hint", text: q ? "Nothing here matches '" + this.q + "'." : { final: "No finished videos yet. Export from Final and they appear here, newest on top.", clip: "No clips yet. Clips you make appear here, newest on top.", studio: "Nothing from Studio yet.", preview: "No quick previews yet." }[this.tab] }));
    for (const j of busy.concat(rest)) {
      try { body.append(this.card(j)); }
      catch (e) { body.append(el("div", { class: "job", "data-id": j.id }, el("div", { class: "facts warn", text: (j.title || "An export") + ": its details could not be shown." }))); }   // one odd record never empties the list
    }
    body.scrollTop = keep;
  },
  /** Only the running cards' bar, percentage and message. */
  live(jobs) {
    for (const j of jobs) {
      if (j.status !== "running" && j.status !== "queued") continue;
      const node = $("exportsBody").querySelector('.job[data-id="' + j.id + '"]'); if (!node) continue;
      const pct = Math.round((j.progress || 0) * 100);
      const st = node.querySelector(".st"), bar = node.querySelector(".prog i"), facts = node.querySelector(".facts.live");
      const label = j.status === "queued" ? "Waiting" : pct + "%";
      if (st && st.textContent !== label) st.textContent = label;
      if (bar) bar.style.width = pct + "%";
      const text = (j.message || "") + (j.eta ? " · about " + fmtTime(j.eta, 0) + " left" : "");
      if (facts && facts.textContent !== text) facts.textContent = text;
    }
  },
  nameOf(j) { return j.title || (j.output_path || "").split(/[\\/]/).pop() || "Waiting to start"; },
  card(j) {
    const pct = Math.round((j.progress || 0) * 100);
    const name = this.nameOf(j);
    const label = { queued: "Waiting", running: pct + "%", done: "Done", failed: "Failed", cancelled: "Stopped", interrupted: "Stopped" }[j.status] || j.status;
    const node = el("div", { class: "job", "data-id": j.id }, el("div", { class: "hd" }, icon(j.preview ? "eye" : "film", "s"), el("b", { text: name, title: name }), el("span", { class: "st " + j.status, text: label })));
    if (j.status === "running" || j.status === "queued") {
      const bar = el("div", { class: "prog" }, el("i")); bar.firstChild.style.width = pct + "%"; node.append(bar);
      node.append(el("div", { class: "facts live", text: (j.message || "") + (j.eta ? " · about " + fmtTime(j.eta, 0) + " left" : "") }));
    }
    const v = j.result && j.result.verify;
    if (j.status === "done" && j.result) node.append(el("div", { class: "facts", text: fmtTime(j.result.duration) + " long" + (v && v.width ? " · " + v.width + "×" + v.height : "") + (v && v.size_bytes ? " · " + fmtSize(v.size_bytes) : "") + (j.preview ? " · quick preview" : "") }));
    const ld = j.status === "done" && j.result && j.result.loudness;
    if (ld && typeof ld.lufs === "number" && typeof ld.true_peak === "number") { const lv = loudVerdict(ld); node.append(el("div", { class: "facts " + (lv.good ? "good" : "warn"), text: "Loudness " + ld.lufs.toFixed(1) + " LUFS · peak " + ld.true_peak.toFixed(1) + " dBTP · " + lv.text })); }
    if (j.status === "done" && j.kind === "project" && !j.preview || j.status === "done" && j.preview && (j.songs || []).length)
      node.append(el("div", { class: "facts songs", text: (j.songs || []).length ? "With " + (j.songs.length > 1 ? "songs: " : "song: ") + j.songs.join(", ") : "No song in this one" }));
    for (const w of j.warnings || []) node.append(el("div", { class: "facts warn", text: w }));
    if (j.error) node.append(el("div", { class: "facts err", text: j.error + (j.error_fix ? " " + j.error_fix : "") }));
    const acts = el("div", { class: "btns" });
    if (j.status === "running" || j.status === "queued") acts.append(btn("Stop", { icon: "x", onclick: async (e) => { const b = e.currentTarget; if (b.disabled) return; b.disabled = true; b.querySelector("span").textContent = "Stopping…";
      try { await api("/api/jobs/" + j.id + "/cancel", { method: "POST", json: {} }); } catch (er) { toast(errText(er), true); } this.refresh(true); } }));
    if (["interrupted", "failed", "cancelled"].includes(j.status)) acts.append(btn("Try again", { icon: "restore", onclick: async (e) => { const b = e.currentTarget; if (b.disabled) return; b.disabled = true;
      try { await api("/api/jobs/" + j.id + "/resume", { method: "POST", json: {} }); } catch (er) { b.disabled = false; toast(errText(er), true); return; } this.refresh(true); } }));
    if (j.status === "done" && j.file_id) {
      acts.append(btn(this.openIds.has(j.id) ? "Hide" : "Watch", { icon: "play", cls: "primary", onclick: () => { if (this.openIds.has(j.id)) this.openIds.delete(j.id); else this.openIds.add(j.id); this.refresh(true); } }));
      acts.append(el("a", { class: "btn", href: "/download/" + j.id + "?t=" + encodeURIComponent(TOKEN) }, icon("download", "s"), el("span", { text: "Save" })));
      if (!j.preview) {
        acts.append(btn("Edit", { icon: "layers", title: "Open this video in the Editor", onclick: () => openInEditor(j.file_id) }));
        acts.append(el("a", { class: "btn ghost", href: "/clips?open=" + encodeURIComponent(j.file_id), title: "Cut clips from this video" }, icon("scissors", "s")));
      }
      if (j.file_id && !j.preview) acts.append(btn("", { icon: "sparkles", cls: "ghost", title: "Open in Studio (change anything)", onclick: () => openInStudio(j.file_id) }));
      acts.append(btn("", { icon: "edit", cls: "ghost", title: "Rename", onclick: async () => {
        const v = await askText("Rename", name, "Name of this export"); if (v === null || !v.trim() || v.trim() === name) return;
        try { await api("/api/jobs/" + j.id + "/rename", { method: "POST", json: { name: v.trim() } }); } catch (e) { toast(errText(e), true); return; }
        this.refresh(true);
      } }));
      acts.append(btn("", { icon: "folder", cls: "ghost", title: "Show the file in its folder", onclick: async () => {
        try { const r = await api("/api/jobs/" + j.id + "/reveal", { method: "POST", json: {} }); if (!r.ok) toast("The folder could not be opened here. Use Save instead.", true); } catch (e) { toast(errText(e), true); }
      } }));
    }
    if (["done", "failed", "cancelled", "interrupted"].includes(j.status)) acts.append(btn("", { icon: "trash", cls: "ghost danger", title: "Remove", onclick: async (e) => {
      const b = e.currentTarget; if (b.disabled) return;
      if (!(await askYes("Remove '" + name + "'? The file is deleted from the app (copies you saved are kept).", "Remove", true))) return;
      b.disabled = true; node.classList.add("removing");
      let r;
      try { r = await api("/api/jobs/" + j.id, { method: "DELETE" }); }
      catch (er) { b.disabled = false; node.classList.remove("removing"); toast(errText(er), true); return; }       // e.g. a project still uses it: the card stays
      if (!r || r.ok === false) { b.disabled = false; node.classList.remove("removing"); toast("It could not be removed now. Try again in a moment.", true); return; }
      this.gone.add(j.id); this.openIds.delete(j.id);
      node.style.height = node.offsetHeight + "px"; node.getBoundingClientRect(); node.classList.add("gone");
      setTimeout(() => { if (this.onFiles) this.onFiles(); this.refresh(true); }, 220);
      toast("Removed '" + name + "'.");
    } }));
    node.append(acts);
    if (j.status === "done" && j.file_id && this.openIds.has(j.id)) node.append(miniPlayer(mediaUrl(j.file_id, false), { meter: j.options && j.options.kind === "project" || !!(j.result && j.result.loudness), loudness: j.result && j.result.loudness }));
    return node;
  },
  show() {
    if ($("exportsDrawer")) return;
    this.visible = true; this.sig = ""; this.jump = true;
    const close = () => { this.visible = false; scrim.remove(); drawer.remove(); };
    const scrim = el("div", { class: "scrim", onclick: close });
    const drawer = el("aside", { class: "drawer", id: "exportsDrawer", "aria-label": "Exports" },
      el("div", { class: "side-h" }, el("h2", { text: "Exports" }), btn("", { icon: "x", cls: "ghost", title: "Close", onclick: close })),
      el("div", { class: "body", id: "exportsBody" }));
    document.body.append(scrim, drawer);
    document.addEventListener("keydown", function esc(e) { if (e.key === "Escape") { close(); document.removeEventListener("keydown", esc); } });
    this.refresh(true);
  },
  // Every second while a video is being made or the panel is open; otherwise every 5 seconds (less work for the app).
  start() {
    if (this.timer) return;
    let n = 0;
    this.refresh();
    this.timer = setInterval(() => { n++; if (this.busy || this.visible || n % 5 === 0 || document.hasFocus() && n % 3 === 0) this.refresh(); }, 1000);
  },
};
// ------------------------------------------------------------------ Activity: everything the app is working on, on every page
/** The top-bar button shows how many things are being worked on, with one bar for all of them. The panel lists each
 *  one with its own bar, the project it belongs to (click to go there) and Stop. A toast says when one is finished. */
function activityButton() {
  const b = el("button", { type: "button", class: "btn ghost act-btn", id: "activityBtn", title: "Everything the app is working on", onclick: () => Activity.show() },
    icon("pulse", "s"), el("span", { class: "act-label", text: "Activity" }), el("span", { class: "count", id: "activityCount", hidden: true }),
    el("span", { class: "act-bar", hidden: true }, el("i")));
  return b;
}
const ACT_ICON = { scenes: "layers", clips: "scissors", export: "download", copy: "film", split: "music", auto: "pulse" };
const Activity = {
  items: [], busy: 0, visible: false, timer: null, seen: null, n: 0,
  key(i) { return i.kind + "|" + (i.link || "") + "|" + i.title; },
  async refresh() {
    let data;
    try { data = await api("/api/activity"); } catch (e) { return; }
    const before = this.seen;
    this.items = data.items; this.busy = data.busy;
    // tell when something finished while you were looking at something else
    const now = new Map(data.items.map((i) => [this.key(i), i]));
    if (before) for (const [k, st] of before) {
      const i = now.get(k);
      if ((st === "running" || st === "queued") && i && (i.state === "done" || i.state === "failed") && !location.search.includes(i.project || "~"))
        toast(i.title + ": " + i.what, i.state === "failed", i.kind === "export" && i.state === "done" && i.job && typeof Exports !== "undefined"
          ? ["Watch", () => { const j = (Exports.jobs || []).find((x) => x.id === i.job); if (j) Exports.tab = j.group || "final"; Exports.openIds.add(i.job); Exports.show(); Exports.refresh(true); }]
          : i.link ? ["Open", () => { location.href = i.link; }] : null);
    }
    this.seen = new Map(data.items.map((i) => [this.key(i), i.state]));
    this.paintButton();
    if (this.visible) this.paint();
    document.dispatchEvent(new CustomEvent("activity", { detail: data }));
  },
  paintButton() {
    const c = $("activityCount"), b = $("activityBtn");
    if (!b) return;
    const run = this.items.filter((i) => i.state === "running" || i.state === "queued");
    c.textContent = String(run.length); c.hidden = !run.length;
    b.classList.toggle("busy", run.length > 0);
    const bar = b.querySelector(".act-bar");
    bar.hidden = !run.length;
    if (run.length) bar.firstChild.style.width = Math.round(100 * run.reduce((a, i) => a + (i.progress || 0), 0) / run.length) + "%";
    b.title = run.length ? run.map((i) => i.title + ": " + i.what + (i.state === "running" ? " " + Math.round((i.progress || 0) * 100) + "%" : "")).join("\n") : "Everything the app is working on";
  },
  row(i) {
    const pct = Math.round((i.progress || 0) * 100);
    const going = i.state === "running" || i.state === "queued";
    let eta = "";
    if (i.state === "running" && i.progress > 0.03 && i.since) { const el2 = Date.now() / 1000 - i.since, left = el2 * (1 - i.progress) / i.progress; if (left > 2 && left < 36000) eta = " · about " + fmtTime(left, 0) + " left"; }
    const label = i.state === "running" ? pct + "%" : i.state === "queued" ? "Waiting" : i.state === "done" ? "Done" : "Failed";
    const node = el("div", { class: "job act-row " + i.state + (i.link ? " link" : ""), title: i.link ? "Click to open" : "" },
      el("div", { class: "hd" }, icon(ACT_ICON[i.kind] || "clock", "s"), el("b", { text: i.title }), el("span", { class: "st " + (i.state === "queued" ? "queued" : i.state), text: label })),
      el("div", { class: "facts", text: i.what + eta }));
    if (going) { const bar = el("div", { class: "prog" + (i.state === "queued" ? " wait" : "") }, el("i")); bar.firstChild.style.width = (i.state === "queued" ? 0 : pct) + "%"; node.append(bar); }
    const acts = el("div", { class: "btns" });
    if (i.link) acts.append(el("a", { class: "btn sm" + (i.state === "done" ? " primary" : ""), href: i.link }, icon("chevr", "s"), el("span", { text: "Open" })));
    if (going && i.stop) acts.append(btn(i.stop_label || "Stop", { icon: i.stop_label === "Pause" ? "pause" : "x", cls: "sm ghost", title: i.stop_tip || "",
      onclick: async (e) => { e.stopPropagation(); await api(i.stop, { method: "POST", json: {} }).then(() => toast(i.stop_label === "Pause" ? "Paused." : "Stopped.")).catch((er) => toast(errText(er), true)); this.refresh(); if (typeof loadAll === "function" && location.pathname === "/") loadAll(); } }));
    if (going && i.job) acts.append(btn("Stop", { icon: "x", cls: "sm ghost", onclick: async (e) => { e.stopPropagation(); await api("/api/jobs/" + i.job + "/cancel", { method: "POST", json: {} }); this.refresh(); } }));
    if (acts.childNodes.length) node.append(acts);
    if (i.link) node.addEventListener("click", (e) => { if (!e.target.closest("button, a")) location.href = i.link; });
    return node;
  },
  paint() {
    const body = $("activityBody"); if (!body) return;
    body.replaceChildren();
    const groups = [["Working now", (i) => i.state === "running"], ["Waiting in line", (i) => i.state === "queued"], ["Finished (last 15 minutes)", (i) => i.state === "done" || i.state === "failed"]];
    let any = false;
    for (const [title, f] of groups) {
      const list = this.items.filter(f); if (!list.length) continue;
      any = true;
      body.append(el("div", { class: "act-group" }, el("span", { text: title }), el("span", { class: "num", text: String(list.length) })));
      for (const i of list) body.append(this.row(i));
    }
    if (!any) body.append(el("div", { class: "howto" }, el("b", { text: "Nothing is being worked on." }),
      el("p", { class: "hint", text: "Slow work (separating scenes, making clips, exporting) shows here with its own bar. It goes on while you work on other projects: start it, then open something else." })));
  },
  show() {
    if ($("activityDrawer")) return;
    this.visible = true;
    const close = () => { this.visible = false; scrim.remove(); drawer.remove(); document.removeEventListener("keydown", esc); };
    const esc = (e) => { if (e.key === "Escape") close(); };
    const scrim = el("div", { class: "scrim", onclick: close });
    const drawer = el("aside", { class: "drawer", id: "activityDrawer", "aria-label": "Activity" },
      el("div", { class: "side-h" }, el("h2", { text: "Activity" }), btn("", { icon: "x", cls: "ghost", title: "Close", onclick: close })),
      el("div", { class: "body", id: "activityBody" }));
    document.body.append(scrim, drawer);
    document.addEventListener("keydown", esc);
    this.paint(); this.refresh();
  },
  // every 2 seconds while something is being worked on or the panel is open; otherwise every 6 seconds
  start() {
    if (this.timer) return;
    this.refresh();
    this.timer = setInterval(() => { this.n++; if (this.busy || this.visible || this.n % 3 === 0) this.refresh(); }, 2000);
  },
};

// ------------------------------------------------------------------ right-click menu (used on every page)
/** Show a menu at the mouse. items: [label, icon, fn, {danger, off, why, key}] or "-" for a line. Esc, a click outside,
 *  scrolling or the window losing focus closes it. Arrow keys and Enter work too. */
const Ctx = { m: null };
function ctxMenu(items, x, y) {
  closeCtx();
  const list = items.filter(Boolean);
  if (!list.length) return null;
  const origin = document.elementFromPoint(x, y);          // what was right-clicked (or the button the menu hangs from)
  const m = el("div", { class: "menu ctx", role: "menu" });
  const rows = [];
  let sub = null;
  const closeSub = () => { if (sub) { sub.remove(); sub = null; m._sub = null; } for (const r of rows) r.classList.remove("open"); };
  /** A sub-menu (a menu item with { sub: [...] }): opens beside its row, where there is room. */
  const openSub = (row, items2) => {
    closeSub(); row.classList.add("open");
    sub = el("div", { class: "menu ctx sub", role: "menu" });
    for (const it of items2.filter(Boolean)) {
      if (it === "-") { sub.append(el("hr")); continue; }
      const [l2, i2, f2, o2] = it, op = o2 || {};
      const r2 = el("div", { role: "menuitem", class: (op.danger ? "danger" : "") + (op.off ? " off" : "") + (op.on ? " on" : ""), title: op.off && op.why ? op.why : (op.tip || "") },
        i2 ? icon(i2, "s") : el("i", { class: "noic" }), el("span", { text: l2 }), op.on ? icon("check", "s") : null, op.key ? el("kbd", { text: op.key }) : null);
      r2.addEventListener("mousedown", (e) => e.preventDefault());
      r2.addEventListener("click", (e) => { e.stopPropagation(); if (op.off) { if (op.why) toast(op.why, true); return; } closeCtx(); f2(); });
      sub.append(r2);
    }
    document.body.append(sub); m._sub = sub;
    const rr = row.getBoundingClientRect(), sr = sub.getBoundingClientRect();
    const right = rr.right + sr.width + 6 < window.innerWidth;
    sub.style.left = (right ? rr.right + 2 : rr.left - sr.width - 2) + "px";
    sub.style.top = Math.max(4, Math.min(rr.top - 5, window.innerHeight - sr.height - 6)) + "px";
  };
  for (const it of list) {
    if (it === "-") { m.append(el("hr")); continue; }
    const [label, ic, fn, o] = it, opt = o || {};
    const row = el("div", { role: "menuitem", class: (opt.danger ? "danger" : "") + (opt.off ? " off" : "") + (opt.sub ? " has-sub" : ""), title: opt.off && opt.why ? opt.why : (opt.tip || "") },
      ic ? icon(ic, "s") : el("i", { class: "noic" }), el("span", { text: label }), opt.key ? el("kbd", { text: opt.key }) : null, opt.sub ? icon("chevr", "s") : null);
    row.addEventListener("mousedown", (e) => e.preventDefault());
    if (opt.sub) {
      row.addEventListener("mouseenter", () => { if (!opt.off) openSub(row, opt.sub); });
      row.addEventListener("click", (e) => { e.stopPropagation(); if (opt.off) { if (opt.why) toast(opt.why, true); return; } openSub(row, opt.sub); });
    } else {
      row.addEventListener("mouseenter", closeSub);
      row.addEventListener("click", (e) => { e.stopPropagation(); if (opt.off) { if (opt.why) toast(opt.why, true); return; } closeCtx(); fn(); });
    }
    m.append(row); rows.push(row);
  }
  document.body.append(m);
  const r = m.getBoundingClientRect();
  m.style.left = Math.max(4, Math.min(x, window.innerWidth - r.width - 6)) + "px";
  m.style.top = Math.max(4, Math.min(y, window.innerHeight - r.height - 6)) + "px";
  let hl = -1;
  const paint = () => rows.forEach((rw, i) => rw.classList.toggle("hl", i === hl));
  const key = (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeCtx(); }
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); e.stopPropagation(); hl = (hl + (e.key === "ArrowDown" ? 1 : rows.length - 1)) % rows.length; paint(); }
    else if ((e.key === "Enter" || e.key === "ArrowRight") && hl >= 0) { e.preventDefault(); e.stopPropagation(); if (e.key === "Enter" || rows[hl].classList.contains("has-sub")) rows[hl].click(); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); closeSub(); }
  };
  const outside = (e) => { if (!m.contains(e.target) && !(m._sub && m._sub.contains(e.target))) closeCtx(); };
  const away = () => closeCtx();
  // only a scroll that moves what was clicked closes the menu: a list still gliding to a chosen row elsewhere must not
  const opened = performance.now();
  // a scroll right after opening is the browser bringing the clicked button into view (or a list settling): not you
  const scrolled = (e) => { if (performance.now() - opened < 350) return; const t = e.target; if (!t || t === document || t === document.documentElement || t === document.body || !origin || (t.contains && t.contains(origin))) closeCtx(); };
  setTimeout(() => { document.addEventListener("mousedown", outside, true); document.addEventListener("contextmenu", outside, true); }, 0);
  document.addEventListener("keydown", key, true);
  window.addEventListener("blur", away); window.addEventListener("resize", away); document.addEventListener("scroll", scrolled, true);
  Ctx.m = m;
  Ctx.off = () => {
    document.removeEventListener("mousedown", outside, true); document.removeEventListener("contextmenu", outside, true);
    document.removeEventListener("keydown", key, true);
    window.removeEventListener("blur", away); window.removeEventListener("resize", away); document.removeEventListener("scroll", scrolled, true);
  };
  return m;
}
function closeCtx() { if (Ctx.m) { if (Ctx.m._sub) Ctx.m._sub.remove(); Ctx.m.remove(); Ctx.m = null; Ctx.off(); } }
/** Right-click on node (or a "..." button) opens the menu that items() gives. */
function onRightClick(node, items) {
  node.addEventListener("contextmenu", (e) => { e.preventDefault(); e.stopPropagation(); ctxMenu(items(e), e.clientX, e.clientY); });
}
/** Open a menu under a button (for the "..." buttons). */
function menuAt(anchor, items) { const r = anchor.getBoundingClientRect(); return ctxMenu(items, r.right - 200, r.bottom + 4); }
// The app's own menus replace the browser's right-click menu everywhere except where you type.
document.addEventListener("contextmenu", (e) => {
  const t = e.target, tag = (t.tagName || "").toLowerCase();
  if (tag === "input" || tag === "textarea" || t.isContentEditable) return;
  e.preventDefault();
});

// ------------------------------------------------------------------ drag rows of a list to put them in another order
/** Rows (rowSel inside box) can be dragged up and down with the mouse. onmove(from, to) is called once, on drop.
 *  A drag starts after the mouse moves 6 pixels, so a plain click still works. Buttons and fields inside a row are left alone. */
function dragSort(box, rowSel, onmove, enabled) {
  if (box.dataset.sortable) return;
  box.dataset.sortable = "1";
  box.addEventListener("dragstart", (e) => e.preventDefault());           // pictures in a row must not start the browser's own drag
  box.addEventListener("click", (e) => { if (Date.now() - +(box.dataset.dragEnd || 0) < 250) { e.stopPropagation(); e.preventDefault(); } }, true);
  box.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || (enabled && !enabled())) return;
    const row = e.target.closest(rowSel);
    if (!row || !box.contains(row) || e.target.closest("button, input, select, textarea, a")) return;
    const rows = Array.from(box.querySelectorAll(rowSel));
    if (rows.length < 2) return;
    const from = rows.indexOf(row), y0 = e.clientY;
    let on = false, to = from, line = null;
    const move = (ev) => {
      if (!on) {
        if (Math.abs(ev.clientY - y0) < 6) return;
        on = true; row.classList.add("dragging"); document.body.classList.add("is-sorting");
        line = el("div", { class: "drop-line" }); document.body.append(line);
      }
      ev.preventDefault();
      const fresh = Array.from(box.querySelectorAll(rowSel));            // the list may be drawn again while dragging
      if (fresh.length === rows.length) { rows.splice(0, rows.length, ...fresh); fresh[from].classList.add("dragging"); }
      to = rows.length - 1;
      for (let i = 0; i < rows.length; i++) { const r = rows[i].getBoundingClientRect(); if (ev.clientY < r.top + r.height / 2) { to = i; break; } }
      const ref = rows[Math.min(to, rows.length - 1)].getBoundingClientRect(), last = rows[rows.length - 1].getBoundingClientRect();
      const y = ev.clientY >= last.top + last.height / 2 ? last.bottom + 1 : ref.top - 2;
      line.style.left = ref.left + "px"; line.style.width = ref.width + "px"; line.style.top = y + "px";
      if (ev.clientY >= last.top + last.height / 2) to = rows.length;
      const sc = box.closest(".pad, .list, .cliplist") || box, r = sc.getBoundingClientRect();
      if (ev.clientY < r.top + 24) sc.scrollTop -= 8; else if (ev.clientY > r.bottom - 24) sc.scrollTop += 8;
    };
    const up = () => {
      document.removeEventListener("pointermove", move); document.removeEventListener("pointerup", up); document.removeEventListener("pointercancel", up);
      if (!on) return;
      row.classList.remove("dragging"); for (const r of box.querySelectorAll(".dragging")) r.classList.remove("dragging");
      document.body.classList.remove("is-sorting"); if (line) line.remove();
      const dest = to > from ? to - 1 : to;
      box.dataset.dragEnd = String(Date.now());          // the click that ends a drag must not also choose the row
      if (dest !== from) onmove(from, dest);
    };
    document.addEventListener("pointermove", move); document.addEventListener("pointerup", up); document.addEventListener("pointercancel", up);
  });
}

/** A small custom video player: picture, play, a seek bar, time, sound and full screen. */
// ------------------------------------------------------------------ loudness meter (live, on a playing video)
/** Shows the loudness of what you hear, the way YouTube measures it: K-weighted, over the last 3 seconds (short-term LUFS),
 *  and the highest peak. The target (-14) is marked. The whole-video number measured from the file is shown above it. */
function loudnessMeter(v, measured) {
  const LO = -32, HI = 0, TARGET = -14;
  const pos = (x) => Math.max(0, Math.min(100, (x - LO) / (HI - LO) * 100));
  const fill = el("i", { class: "fill" }), mark = el("i", { class: "mark", title: "YouTube target: -14 LUFS" });
  mark.style.left = pos(TARGET) + "%";
  const bar = el("div", { class: "lbar" }, fill, mark);
  const live = el("b", { class: "num", text: "–" }), peak = el("span", { class: "num", text: "–" });
  const head = el("div", { class: "lhead" });
  if (measured) {
    const lv = loudVerdict(measured);
    head.append(icon(lv.good ? "check" : "info", "s"), el("span", { class: "lnum", text: "Whole video: " + measured.lufs.toFixed(1) + " LUFS · peak " + measured.true_peak.toFixed(1) + " dBTP" }),
      el("small", { class: lv.good ? "good" : "warn", text: lv.text }));
  } else head.append(icon("sliders", "s"), el("span", { class: "lnum", text: "Loudness while it plays" }));
  const box = el("div", { class: "lmeter" }, head, bar, el("div", { class: "lrow" }, el("span", { text: "Now " }), live, el("span", { text: " LUFS" }), el("span", { class: "grow" }), el("span", { text: "Peak " }), peak, el("span", { text: " dB" })));
  let ctx = null, timer = 0, ring = [], hold = -99;
  const start = () => {
    if (ctx) { if (ctx.state === "suspended") ctx.resume(); return; }
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    try {
      ctx = new AC();
      const src = ctx.createMediaElementSource(v);
      const shelf = ctx.createBiquadFilter(); shelf.type = "highshelf"; shelf.frequency.value = 1681.97; shelf.gain.value = 4;
      const hp = ctx.createBiquadFilter(); hp.type = "highpass"; hp.frequency.value = 38.14; hp.Q.value = 0.5;
      const split = ctx.createChannelSplitter(2), merge = ctx.createChannelMerger(2);
      const an = [0, 1].map(() => { const a = ctx.createAnalyser(); a.fftSize = 4096; return a; });
      const raw = ctx.createAnalyser(); raw.fftSize = 4096;
      src.connect(ctx.destination); src.connect(raw);
      src.connect(shelf); shelf.connect(hp); hp.connect(split);
      split.connect(an[0], 0); split.connect(an[1], 1);
      void merge;
      const buf = new Float32Array(4096), rbuf = new Float32Array(4096);
      timer = setInterval(() => {
        if (v.paused) return;
        let ms = 0;
        an.forEach((a, k) => { a.getFloatTimeDomainData(buf); let s = 0; for (let i = 0; i < buf.length; i++) s += buf[i] * buf[i]; ms += s / buf.length; if (k === 1 && ms === 0) ms = 0; });
        ring.push(ms); if (ring.length > 30) ring.shift();
        raw.getFloatTimeDomainData(rbuf); let pk = 0; for (let i = 0; i < rbuf.length; i++) pk = Math.max(pk, Math.abs(rbuf[i]));
        const avg = ring.reduce((a, b) => a + b, 0) / ring.length;
        const lufs = avg > 1e-10 ? -0.691 + 10 * Math.log10(avg) : -99;
        const pdb = pk > 1e-6 ? 20 * Math.log10(pk) : -99;
        hold = Math.max(hold, pdb);
        live.textContent = lufs > -90 ? lufs.toFixed(1) : "–"; peak.textContent = hold > -90 ? hold.toFixed(1) : "–";
        fill.style.width = pos(lufs) + "%";
        fill.classList.toggle("hot", lufs > TARGET + 1.5); fill.classList.toggle("on", lufs >= TARGET - 2 && lufs <= TARGET + 1.5);
      }, 100);
    } catch (e) { ctx = null; }
  };
  v.addEventListener("play", start);
  v.addEventListener("seeked", () => { ring = []; });
  const observer = new MutationObserver(() => { if (!box.isConnected) { clearInterval(timer); try { ctx && ctx.close(); } catch (e) { /* closed */ } observer.disconnect(); } });
  setTimeout(() => observer.observe(document.body, { childList: true, subtree: true }), 0);
  return box;
}

function miniPlayer(url, opts) {
  const v = el("video", { preload: "metadata", src: url, playsinline: "" });
  const playB = btn("", { icon: "play", cls: "icon ghost", title: "Play" });
  const bar = el("input", { type: "range", class: "rng", min: "0", max: "1000", value: "0", "aria-label": "Position" });
  const time = el("span", { class: "num note", text: "0:00 / 0:00" });
  const muteB = btn("", { icon: "vol", cls: "icon ghost", title: "Sound on/off" });
  const fullB = btn("", { icon: "fit", cls: "icon ghost", title: "Full screen" });
  const box = el("div", { class: "mini" }, v, el("div", { class: "mini-bar" }, playB, bar, time, muteB, fullB));
  if (opts && opts.meter) box.append(loudnessMeter(v, opts.loudness));
  paintRange(bar);
  const show = () => {
    const d = v.duration || 0;
    time.textContent = fmtTime(v.currentTime, 0) + " / " + fmtTime(d, 0);
    if (!bar.matches(":active")) { bar.value = String(d ? Math.round(v.currentTime / d * 1000) : 0); paintRange(bar); }
  };
  const toggle = () => { if (v.paused) { const pr = v.play(); if (pr && pr.catch) pr.catch(() => {}); } else v.pause(); };
  playB.addEventListener("click", toggle); v.addEventListener("click", toggle);
  v.addEventListener("play", () => playB.replaceChildren(icon("pause")));
  v.addEventListener("pause", () => playB.replaceChildren(icon("play")));
  v.addEventListener("timeupdate", show); v.addEventListener("loadedmetadata", show);
  bar.addEventListener("input", () => { if (v.duration) v.currentTime = parseFloat(bar.value) / 1000 * v.duration; paintRange(bar); });
  muteB.addEventListener("click", () => { v.muted = !v.muted; muteB.replaceChildren(icon(v.muted ? "mute" : "vol")); });
  fullB.addEventListener("click", () => { if (document.fullscreenElement) document.exitFullscreen(); else if (box.requestFullscreen) box.requestFullscreen().catch(() => {}); });
  const catchUp = () => { if (typeof Exports !== "undefined" && Exports.later) setTimeout(() => { if (v.paused && !document.fullscreenElement) Exports.refresh(); }, 300); };
  v.addEventListener("pause", catchUp); v.addEventListener("ended", catchUp);
  document.addEventListener("fullscreenchange", () => { fullB.replaceChildren(icon(document.fullscreenElement === box ? "x" : "fit")); fullB.title = document.fullscreenElement === box ? "Leave full screen (Esc)" : "Full screen"; box.classList.toggle("is-full", document.fullscreenElement === box); catchUp(); });
  v.addEventListener("dblclick", () => fullB.click());
  return box;
}

/** Make a project from a video and open it in the Editor. */
/** Open a video (a file, or one of the exports) in Studio: outside the stages, every tool on one page. */
async function openInStudio(fileId) {
  try {
    const r = await api("/api/projects", { method: "POST", json: { source: fileId, interval: 0, stage: "studio" } });
    window.location.href = "/studio?p=" + r.project.id;
  } catch (e) { toast(errText(e), true); }
}
async function openInEditor(fileId, interval) {
  try {
    const r = await api("/api/projects", { method: "POST", json: { source: fileId, interval: interval || 2 } });
    window.location.href = "/edit?p=" + r.project.id;
  } catch (e) { toast(errText(e), true); }
}

/** The reason the app gave for a piece ([start, end, job, reason]): the one that covers most of it. */
function whyOf(why, p) {
  let best = null, most = 0.5 * (p.end - p.start);
  for (const w of why || []) { const c = Math.min(w[1], p.end) - Math.max(w[0], p.start); if (c >= most) { most = c; best = w; } }
  return best;
}
/** About how long the short of a clip this long will be: [from, to] in seconds (the same sum as the app's own, method.expect). */
function expectShort(clip, lmin, lmax) { const low = Math.min(lmin, 0.36 * clip); return [low, Math.max(low, Math.min(lmax, 0.43 * clip))]; }
