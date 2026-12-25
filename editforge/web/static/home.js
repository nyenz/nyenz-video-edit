"use strict";
// Home: the three phases of the work, each with its own projects.
//   1 Clips: take many clips out of a movie.   2 Edit: cut, patterns, sound, look.   3 Final: finished videos.
const PHASES = [
  ["clips", "Clips", "scissors", "Take clips out of a movie"],
  ["edit", "Edit", "layers", "Versions, sections and scenes"],
  ["final", "Final", "check", "Sound, picture and export"],
  ["auto", "Automation", "pulse", "Shorts, made for you"],
  ["studio", "Studio", "sparkles", "Any video, every tool"],
];
const H = { phase: "clips", clipsets: [], projects: [], runs: [], final: [], library: [], trash: false, view: "grid", q: "", sub: "projects", lib: "all",
  pick: new Set(), anchor: "" };                // pick: cards chosen together (Ctrl / Shift + click)
try {
  if (localStorage.getItem("ef.home.sub") === "made") H.sub = "made";
  H.view = localStorage.getItem("ef.home.view") === "list" ? "list" : "grid";
  const ph = localStorage.getItem("ef.home.phase");
  if (PHASES.some((p) => p[0] === ph)) H.phase = ph;
} catch (e) { /* storage may be off */ }
try {
  const want = new URLSearchParams(location.search).get("phase");          // the top-bar Studio link: /?phase=studio
  if (PHASES.some((p) => p[0] === want)) H.phase = want;
} catch (e) { /* storage may be off */ }

// ------------------------------------------------------------------ loading
async function loadAll() {
  try {
    const [a, b, c, d, e, f] = await Promise.all([api("/api/clipsets"), api("/api/projects"), api("/api/final"), api("/api/clips/library"), api("/api/cleanup"),
      api("/api/auto").catch(() => ({ runs: [] }))]);
    H.clipsets = a.clipsets; H.projects = b.projects; H.final = c.videos; H.library = d.clips; H.tidy = e.items; H.runs = f.runs;
  } catch (e) { toast(errText(e), true); return; }
  render(); paintTidy();
}
const loadProjects = loadAll;                // older name, used by the actions below
const stageOf = (p) => (p.stage === "final" || p.stage === "studio" ? p.stage : "edit");
const pageOf = (p) => "/" + stageOf(p) + "?p=" + p.id;
/** Edit: the edit projects. Final: the final projects, then the videos they made (their results). */
function itemsOf(phase) {
  return phase === "clips" ? H.clipsets : phase === "edit" ? H.projects.filter((p) => stageOf(p) === "edit" && !p.auto)
    : phase === "auto" ? H.runs.filter((r) => !r.trashed)
    : phase === "studio" ? H.projects.filter((p) => stageOf(p) === "studio")
    : H.projects.filter((p) => stageOf(p) === "final" && !p.auto).concat(H.final);        // (Automation keeps its own finals; every finished video shows here)
}
const madeView = () => H.phase === "clips" && H.sub === "made";
function shownMade() {
  const q = H.q.toLowerCase();
  return H.library.filter((c) => (H.lib === "all" || (H.lib === "used" ? c.in_use : !c.in_use)) &&
    (!q || c.name.toLowerCase().includes(q) || c.movie.toLowerCase().includes(q) || c.used_by.some((u) => u.name.toLowerCase().includes(q))));
}
function shown() {
  if (madeView()) return shownMade();
  const q = H.q.toLowerCase();
  const list = itemsOf(H.phase);
  return list.filter((p) => (p.job ? !H.trash : !!p.trashed === H.trash) &&
    (!q || (p.name || "").toLowerCase().includes(q) || (p.source_name || p.project_name || "").toLowerCase().includes(q)));
}

// ------------------------------------------------------------------ drawing
function renderPhases() {
  const box = $("phases"); box.replaceChildren();
  PHASES.forEach(([key, name, ic, line], i) => {
    const n = itemsOf(key).filter((p) => !p.trashed).length;
    const b = el("button", { class: "phase" + (H.phase === key ? " on" : "") + (key === "studio" ? " studio" : ""), type: "button", role: "tab", "aria-selected": String(H.phase === key),
      onclick: () => { H.phase = key; H.trash = false; try { localStorage.setItem("ef.home.phase", key); } catch (e) { /* off */ } render(); } },
      key === "studio" || key === "auto" ? null : el("span", { class: "phase-n", text: String(i + 1) }), el("span", { class: "phase-ic" }, icon(ic)),
      el("span", { class: "t" }, el("b", { text: name }), el("small", { text: line })), el("span", { class: "count num", text: String(n) }));
    box.append(b);
  });
}
function renderSub() {
  const box = $("subTabs"), on = H.phase === "clips";
  box.hidden = !on; $("projTitle").hidden = on;
  if (!on) return;
  box.replaceChildren();
  const projects = H.clipsets.filter((p) => !p.trashed).length;
  for (const [k, label, n] of [["projects", "Clip projects", projects], ["made", "Made clips", H.library.length]]) {
    box.append(el("button", { class: "subtab" + (H.sub === k ? " on" : ""), type: "button", role: "tab", "aria-selected": String(H.sub === k),
      onclick: () => { H.sub = k; H.trash = false; try { localStorage.setItem("ef.home.sub", k); } catch (e) { /* off */ } render(); } },
      el("span", { text: label }), el("span", { class: "count num", text: String(n) })));
  }
}
function render() {
  const view = H.phase + H.sub + H.trash;
  if (H.pickView !== view) { H.pick.clear(); H.pickView = view; }
  $("pickBar").hidden = true;
  renderPhases();
  renderSub();
  $("viewToggle").hidden = H.phase === "auto";
  if (H.phase === "auto") { renderAuto(); return; }
  const final = H.phase === "final", made = madeView();
  $("libFilter").hidden = !made;
  $("createRow").hidden = final || made;
  const hasTrash = true;
  $("createTitle").textContent = H.phase === "clips" ? "New clip project" : H.phase === "studio" ? "Open a video in Studio" : "New edit project";
  $("createLine").textContent = H.phase === "clips" ? "Choose a movie, then mark as many clips as you like. Nothing is copied."
    : H.phase === "studio" ? "Any video, also one you finished before: cut to the frame and use every tool. Not one of the stages."
    : "Choose a video to cut into pieces. It is used where it is, nothing is copied.";
  $("fromClip").hidden = H.phase !== "edit";
  const list = shown(), grid = $("grid"), all = itemsOf(H.phase), trashN = all.filter((p) => p.trashed && !p.job).length;
  $("projTitle").textContent = H.trash ? "Trash" : { clips: "Clip projects", edit: "Edit projects", final: "Final projects and finished videos", studio: "Studio projects" }[H.phase];
  $("projCount").textContent = list.length ? String(list.length) : "";
  $("trashBtn").hidden = !hasTrash || made;
  $("trashCount").textContent = String(trashN); $("trashCount").hidden = !trashN || H.trash;
  $("trashBtn").classList.toggle("on", H.trash);
  $("trashLabel").textContent = H.trash ? "Back to projects" : "Trash";
  $("emptyTrash").hidden = !(H.trash && trashN) || made;
  if (made) $("projCount").textContent = "";
  grid.className = "proj-grid" + (H.view === "list" ? " as-list" : "");
  grid.replaceChildren();
  if (made && !list.length) {
    grid.append(el("div", { class: "proj-empty" }, icon("film", "l"),
      el("b", { text: H.q ? "Nothing matches '" + H.q + "'." : H.library.length ? "No clips here." : "No made clips yet." }),
      el("span", { class: "hint", text: H.library.length ? "" : "Open a clip project and press Save & make clips. Made clips stay here, also after you delete their clip project." })));
    return;
  }
  if (made) { for (const c of list) grid.append(madeCard(c)); return; }
  if (!list.length) {
    const hint = H.trash || H.q ? "" : { clips: "Press New clip project and choose a movie.", edit: "Press New edit project, or open a made clip.",
      final: "Press 'Send to Final' in an Edit project. Videos you export from a Final project appear here too.",
      studio: "Press Open a video in Studio. A finished video can also be opened from Exports (the Studio button)." }[H.phase];
    grid.append(el("div", { class: "proj-empty" }, icon(H.trash ? "trash" : final ? "check" : "film", "l"),
      el("b", { text: H.q ? "Nothing matches '" + H.q + "'." : H.trash ? "The trash is empty." : final ? "Nothing in Final yet." : "No projects yet." }),
      el("span", { class: "hint", text: hint })));
    return;
  }
  if (H.phase === "clips" || H.trash) { for (const p of list) grid.append(H.phase === "clips" ? clipCard(p) : p.job ? finalCard(p) : card(p)); }
  else {
    grid.className = "proj-folders";
    for (const g of folders(list)) grid.append(folderNode(g, (p) => (p.job ? finalCard(p) : card(p))));
  }
  const ids = new Set(list.map((x) => x.id));
  for (const id of [...H.pick]) if (!ids.has(id)) H.pick.delete(id);
  paintPicks();
}
function thumbBox(missing, extraCls) { return el("div", { class: "pthumb" + (missing ? " missing" : "") + (extraCls ? " " + extraCls : "") }); }
function addImg(pic, url) {
  const img = el("img", { alt: "", loading: "lazy", decoding: "async", src: url, draggable: "false" });
  img.addEventListener("error", () => img.remove());
  pic.append(img);
}
function cardShell(p, pic, lines, open, title, items) {
  const list = items || (() => menuItems(p));
  const more = btn("", { icon: "more", cls: "ghost more", title: "More (or right-click the card)", onclick: (e) => { e.stopPropagation(); menuAt(more, list()); } });
  pic.append(more);
  const pickable = !p.job && !madeView();
  const node = el("div", { class: "pcard" + (p.missing && !p.freed ? " is-missing" : "") + (H.pick.has(p.id) ? " picked" : ""), tabindex: "0", role: "button",
    title: (title || "") + (pickable ? "\nCtrl + click: choose more than one" : ""), "aria-label": p.name, "data-id": p.id || "" },
    pic, el("div", { class: "pinfo" }, el("b", { class: "ellip", text: p.name }), ...lines));
  if (pickable) pic.append(el("span", { class: "pick-box", "aria-hidden": "true" }, icon("check", "s")));
  node.addEventListener("click", (e) => {
    if (pickable && (e.ctrlKey || e.metaKey || e.shiftKey || (H.pick.size && e.target.closest(".pick-box")))) { e.preventDefault(); pickCard(p, e); return; }
    if (pickable && e.target.closest(".pick-box")) { pickCard(p, { ctrlKey: true }); return; }
    open();
  });
  node.addEventListener("keydown", (e) => { if (e.key === "Enter") open(); else if (e.key === "ContextMenu" || (e.shiftKey && e.key === "F10")) { e.preventDefault(); menuAt(more, list()); } });
  onRightClick(node, list);
  return node;
}
// ------------------------------------------------------------------ choosing several cards (Ctrl / Shift + click)
function pickCard(p, e) {
  if (e.shiftKey && H.anchor) {
    const ids = shown().map((x) => x.id), a = ids.indexOf(H.anchor), b = ids.indexOf(p.id);
    if (a >= 0 && b >= 0) { for (let k = Math.min(a, b); k <= Math.max(a, b); k++) H.pick.add(ids[k]); paintPicks(); return; }
  }
  if (H.pick.has(p.id)) H.pick.delete(p.id); else H.pick.add(p.id);
  H.anchor = p.id; paintPicks();
}
function picked() { return shown().filter((x) => H.pick.has(x.id)); }
function paintPicks() {
  for (const n of document.querySelectorAll("#grid .pcard")) n.classList.toggle("picked", H.pick.has(n.dataset.id));
  const bar = $("pickBar"), list = picked();
  bar.hidden = !list.length;
  if (!list.length) return;
  bar.replaceChildren(el("b", { class: "num", text: list.length + " chosen" }));
  const edit = H.phase === "edit" && !H.trash;
  if (edit) bar.append(btn("Separate scenes", { icon: "layers", cls: "primary", title: "Find and separate the scenes of every chosen project. They wait in line and go on while you work.", onclick: () => scenesFor(list) }));
  if (H.trash) bar.append(btn("Restore", { icon: "restore", onclick: () => manyDo(list, "restore") }));
  else bar.append(btn("Move to trash", { icon: "trash", onclick: () => manyDo(list, "trash") }));
  bar.append(btn("Clear", { icon: "x", cls: "ghost", title: "Esc", onclick: () => { H.pick.clear(); paintPicks(); } }));
}
async function manyDo(list, what) {
  const base = H.phase === "clips" ? "/api/clipsets/" : "/api/projects/";
  let n = 0;
  for (const p of list) { try { await api(base + p.id + "/" + what, { method: "POST", json: {} }); n++; } catch (e) { toast(p.name + ": " + errText(e), true); } }
  if (n) toast((what === "trash" ? "Moved " : "Brought back ") + n + " project" + (n > 1 ? "s" : "") + (what === "trash" ? " to the trash." : "."));
  H.pick.clear(); loadAll();
}
/** Separate scenes in one or more Edit projects. The app does them one after another; you can open other projects meanwhile. */
async function scenesFor(list) {
  let ok = 0;
  for (const p of list) {
    try { await api("/api/projects/" + p.id + "/scenes", { method: "POST", json: {} }); ok++; } catch (e) { toast(p.name + ": " + errText(e), true); }
  }
  if (ok) toast(ok === 1 ? "Separating the scenes of '" + list[0].name + "'. See Activity (top right) for how far it is." : "Separating the scenes of " + ok + " projects, one after another. See Activity (top right).");
  H.pick.clear(); await loadAll(); Activity.refresh();
}
/** A project's background work, on its card: a bar while it runs, a tag when it is done. */
function taskBadge(t) {
  if (!t || t.state === "none") return null;
  const box = el("div", { class: "ptask " + t.state });
  const pct = Math.round((t.progress || 0) * 100);
  const text = t.state === "running" ? "Separating scenes " + pct + "%" : t.state === "queued" ? "Waiting to separate scenes" + (t.place ? " · " + t.place + " in line" : "")
    : t.state === "done" ? (t.seen ? "" : t.scenes + " scenes separated") : "Scenes failed";
  if (!text) return null;
  box.append(el("span", { text }));
  if (t.state === "running" || t.state === "queued") { const bar = el("div", { class: "prog" + (t.state === "queued" ? " wait" : "") }, el("i")); bar.firstChild.style.width = (t.state === "queued" ? 0 : pct) + "%"; box.append(bar); }
  return box;
}
/** The Activity list changed: move the bars on the cards, and load again when one finished. */
let lastTaskSig = "";
document.addEventListener("activity", (e) => {
  const items = e.detail.items.filter((i) => i.kind === "scenes" && i.project);
  const sig = items.map((i) => i.project + i.state).join();
  if (lastTaskSig && sig !== lastTaskSig) { lastTaskSig = sig; loadAll(); return; }
  lastTaskSig = sig;
  for (const i of items) {
    const p = H.projects.find((x) => x.id === i.project);
    if (!p || !p.task || (i.state !== "running" && i.state !== "queued")) continue;
    p.task.progress = i.progress; p.task.state = i.state;
    const node = document.querySelector('#grid .pcard[data-id="' + i.project + '"] .ptask');
    if (node) node.replaceWith(taskBadge(p.task));
  }
});

/** Stage 1 result: one made clip. It stays here when its clip project is deleted. */
function madeCard(c) {
  const pic = thumbBox(false);
  addImg(pic, thumbUrl(c.file, Math.min(0.5, (c.length || 1) / 2), true));
  pic.append(el("span", { class: "chip-tag", text: fmtTime(c.length, 0) }));
  pic.append(el("span", { class: "chip-tag top" + (c.in_use ? " good" : " plain"), text: c.in_use ? "In use" : "Not used" }));
  const uses = c.used_by.filter((u) => !u.trashed);
  const where = uses.length ? "Used in " + uses.map((u) => u.name).join(", ") : "Not used in Edit or Final";
  const from = c.clipset && !c.clipset_trashed ? "From " + (c.clipset_name || c.movie) : "From " + (c.movie || "a movie") + " · project deleted";
  return cardShell(c, pic, [el("small", { class: "num ellip", text: fmtShort(c.size) + " | " + (uses.length ? uses.length === 1 ? uses[0].name : uses.length + " projects" : from) }),
    H.view === "list" ? el("small", { class: "num when", text: from + " · " + where }) : null], () => watchClip(c), c.name + "\n" + from + "\n" + where, () => madeItems(c));
}
function watchClip(c) { watch({ id: c.file, name: c.name }); }
function madeItems(c) {
  const uses = c.used_by;
  const blocked = uses.length ? "It is used by " + uses.map((u) => "'" + u.name + "'" + (u.trashed ? " (in the trash)" : "")).join(", ") + ". Delete that project first." : "";
  return [
    ["Watch", "play", () => watchClip(c)],
    ["New edit project from it", "layers", () => openInEditor(c.file, 2)],
    ["Open in Studio", "sparkles", () => openInStudio(c.file)],
    ...uses.filter((u) => !u.trashed).slice(0, 4).map((u) => ["Open '" + u.name + "'", u.stage === "final" ? "check" : u.stage === "studio" ? "sparkles" : "layers", () => { location.href = "/" + u.stage + "?p=" + u.id; }]),
    c.clipset && !c.clipset_trashed ? ["Open its clip project", "scissors", () => { location.href = "/clips?c=" + c.clipset; }] : null,
    ["Save a copy", "download", () => { location.href = "/download/" + c.job + "?t=" + encodeURIComponent(TOKEN); }],
    "-",
    ["Remove this clip", "trash", async () => {
      if (!(await askYes("Remove the made clip '" + c.name + "'? Its file is deleted from the app (copies you saved are kept).", "Remove", true))) return;
      try { await api("/api/jobs/" + c.job, { method: "DELETE" }); toast("Removed '" + c.name + "'."); } catch (e) { toast(errText(e), true); }
      loadAll();
    }, { danger: true, off: !!uses.length, why: blocked }],
  ];
}

/** Phase 1 card: a movie and its clips. */
function clipCard(p) {
  const pic = thumbBox(p.missing && !p.freed && !p.thumb_file);
  if (p.missing && !p.freed && !p.thumb_file) {
    pic.append(el("span", { class: "miss-t", text: "Movie not found" }));
  } else if (p.thumb_file) addImg(pic, thumbUrl(p.thumb_file, 0.5, true));
  else if (p.has_video) addImg(pic, thumbUrl(p.source, p.thumb_at, true));
  else pic.append(icon("music", "l"));
  pic.append(el("span", { class: "chip-tag" + (p.made && p.made === p.clips ? " good" : ""), text: p.clips ? p.made + " / " + p.clips + " made" : "No clips yet" }));
  if (p.freed) pic.append(el("span", { class: "chip-tag top", text: "Movie freed" }));
  const meta = p.clips + " clip" + (p.clips === 1 ? "" : "s") + " | " + fmtTime(p.length, 0);
  const open = () => { if (!H.trash) location.href = "/clips?c=" + p.id; };
  const ticks = stageOf(p) === "edit" ? levelLine(p) : null;
  return cardShell(p, pic, [el("small", { class: "num", text: meta }), ticks,
    H.view === "list" ? el("small", { class: "num when", text: "From " + p.source_name + " · opened " + ago(p.opened) }) : null], open, "From " + p.source_name);
}
/** Where an Edit project stands: the steps done (1 2 3, then Final) and what comes next. */
function levelOf(p) {
  const f = p.done || {}, root = !p.version;
  const steps = [[1, !!(f.versions || f.made_versions), "Odd / Even versions"], [2, !!f.thin, "Remove every 4th second"], [3, !!f.scenes, "Separate scenes"]];
  const next = p.sent ? "In Final" : root && !f.made_versions ? "Next: step 1, Odd / Even" : root ? "Versions made: work on Odd and Even"
    : !f.thin ? "Next: step 2, remove every 4th second" : !f.scenes ? "Next: step 3, separate scenes" : "Ready: send to Final";
  return { steps, next, sent: !!p.sent, ready: !p.sent && !root && f.thin && f.scenes };
}
function levelLine(p) {
  const L = levelOf(p);
  return el("span", { class: "plevel" },
    el("span", { class: "vsteps" }, ...L.steps.map(([n, on, what]) => el("i", { class: on ? "done" : "", title: what + (on ? ": done" : ": not yet"), text: String(n) })),
      el("i", { class: "fin" + (L.sent ? " done" : ""), title: L.sent ? "Sent to Final" : "Not in Final yet" }, icon("check", "s"))),
    el("small", { class: "next" + (L.sent ? " good" : L.ready ? " ready" : ""), text: L.next }));
}
// ------------------------------------------------------------------ folders: one per video (Edit and Final)
const FOLD = (() => { try { return new Set(JSON.parse(localStorage.getItem("ef.home.folded") || "[]")); } catch (e) { return new Set(); } })();
const OLDER = new Set();                       // final projects whose older exports are shown
function rootOf(x) {
  if (x.job) { const p = H.projects.find((q) => q.id === x.project_id); return p ? p.root : ""; }
  return x.root || x.id;
}
const verRank = (p) => (p.version === "odd" ? 1 : p.version === "even" ? 2 : 0);
/** The shown items, in folders: [{ id, name, items }]. Inside: the original, then Odd, then Even; in Final each project is followed by its newest video. */
function folders(list) {
  const map = new Map();
  for (const x of list) {
    const r = rootOf(x) || "~loose";
    if (!map.has(r)) { const rp = H.projects.find((q) => q.id === r); map.set(r, { id: r, name: r === "~loose" ? "Other finished videos" : (rp ? rp.name : x.root_name || x.name), items: [], opened: 0 }); }
    const g = map.get(r); g.items.push(x); g.opened = Math.max(g.opened, x.opened || x.when || 0);
  }
  const out = [...map.values()].sort((a, b) => (a.id === "~loose") - (b.id === "~loose") || b.opened - a.opened);
  for (const g of out) {
    const projs = g.items.filter((x) => !x.job).sort((a, b) => verRank(a) - verRank(b) || a.name.localeCompare(b.name));
    const vids = g.items.filter((x) => x.job).sort((a, b) => b.when - a.when);
    const rows = [];
    for (const p of projs) {
      rows.push(p);
      const mine = vids.filter((v) => v.project_id === p.id);
      mine.forEach((v, k) => { v.older = k > 0; v.olderCount = k === 0 ? mine.length - 1 : 0; if (k === 0 || OLDER.has(p.id)) rows.push(v); });
    }
    for (const v of vids) if (!projs.some((p) => p.id === v.project_id)) { v.older = false; v.olderCount = 0; rows.push(v); }
    g.items = rows;
  }
  return out;
}
function folderNode(g, make) {
  const shut = FOLD.has(g.id);
  const projs = g.items.filter((x) => !x.job), vids = g.items.filter((x) => x.job && !x.older);
  const sum = H.phase === "edit"
    ? projs.length + (projs.length === 1 ? " version" : " versions") + " · " + projs.filter((p) => p.sent).length + " in Final"
    : (projs.length ? projs.length + (projs.length === 1 ? " project" : " projects") + " · " : "") + vids.length + (vids.length === 1 ? " finished video" : " finished videos");
  const body = el("div", { class: "proj-grid" + (H.view === "list" ? " as-list" : "") });
  for (const x of g.items) body.append(make(x));
  const head = el("button", { class: "vf-h", type: "button", "aria-expanded": String(!shut), title: shut ? "Open this folder" : "Close this folder",
    onclick: () => { if (FOLD.has(g.id)) FOLD.delete(g.id); else FOLD.add(g.id); try { localStorage.setItem("ef.home.folded", JSON.stringify([...FOLD].slice(-200))); } catch (e) { /* off */ } render(); } },
    icon("folder", "s"), el("b", { class: "ellip", text: g.name }), el("span", { class: "note num", text: sum }), el("span", { class: "grow" }), icon(shut ? "chevr" : "chev", "s"));
  const node = el("section", { class: "vfolder" + (shut ? " shut" : ""), "data-root": g.id }, head);
  if (!shut) node.append(body);
  return node;
}
/** Phase 2 card: an edit project. */
function card(p) {
  const meta = fmtShort(p.size) + " | " + fmtTime(p.duration, 0);
  const pic = thumbBox(p.missing);
  if (p.missing) {
    pic.append(el("span", { class: "miss-t", text: "Video not found" }),
      p.trashed ? null : btn("Find it again", { icon: "link", cls: "sm", onclick: (e) => { e.stopPropagation(); relink(p); } }));
  } else if (p.has_video) addImg(pic, thumbUrl(p.source, p.thumb_at, true));
  else pic.append(icon("music", "l"));
  pic.append(el("span", { class: "chip-tag top" + (p.version ? " ver-" + p.version : " plain"), text: p.version ? p.version.charAt(0).toUpperCase() + p.version.slice(1) : "Original" }));
  if (stageOf(p) === "final") pic.append(el("span", { class: "chip-tag", text: "Project" }));
  const tb = taskBadge(p.task);
  if (tb) pic.append(tb);
  const edited = "Edited: " + fmtTime(p.length, 0) + " · " + p.pieces + " pieces" + (p.where ? "\n" + (p.linked ? "Used where it is: " : "Copy: ") + p.where : "");
  const open = () => { if (H.trash) return; if (p.missing) relink(p); else location.href = pageOf(p); };
  const ticks = stageOf(p) === "edit" ? levelLine(p) : null;
  return cardShell(p, pic, [el("small", { class: "num", text: meta }), ticks,
    H.view === "list" ? el("small", { class: "num when", text: "Edited " + fmtTime(p.length, 0) + " · opened " + ago(p.opened) }) : null], open, edited);
}
/** Phase 3 card: a finished video. */
function finalCard(v) {
  const pic = thumbBox(false);
  addImg(pic, thumbUrl(v.id, Math.min(1, (v.duration || 2) / 2), true));
  pic.append(el("span", { class: "chip-tag", text: fmtTime(v.duration, 0) }));
  if (v.loudness) pic.append(el("span", { class: "chip-tag top" + (v.loudness.ok ? " good" : ""), text: v.loudness.lufs.toFixed(1) + " LUFS" }));
  const open = () => watch(v);
  pic.append(el("span", { class: "chip-tag kind" + (v.older ? " plain" : " good"), text: v.older ? "Older export" : "Finished video" }));
  const more = v.olderCount ? el("button", { type: "button", class: "older-btn", title: "Earlier exports of the same project",
    onclick: (e) => { e.stopPropagation(); if (OLDER.has(v.project_id)) OLDER.delete(v.project_id); else OLDER.add(v.project_id); render(); } },
    el("span", { text: (OLDER.has(v.project_id) ? "Hide " : "Show ") + v.olderCount + " older" })) : null;
  return cardShell(v, pic, [el("small", { class: "num", text: fmtShort(v.size) + " | made " + ago(v.when) }), more], open, v.name + (v.project_name ? "\nFrom " + v.project_name : ""));
}
function watch(v) {
  const box = el("div", { class: "watch" }, miniPlayer(mediaUrl(v.id, false), { meter: !!v.loudness, loudness: v.loudness }));
  dialogBox(v.name, [box], [["Close", null, "ghost"]], (done, dlg) => dlg.classList.add("wide"));
}
function ago(t) {
  const s = Date.now() / 1000 - t;
  if (s < 3600) return Math.max(1, Math.round(s / 60)) + " min ago";
  if (s < 86400) return Math.round(s / 3600) + " h ago";
  if (s < 86400 * 30) return Math.round(s / 86400) + " days ago";
  return new Date(t * 1000).toLocaleDateString();
}

// ------------------------------------------------------------------ the card menu
function menuItems(p) {
  if (p.job) {
    return [["Watch", "play", () => watch(p)],
      ["Save a copy", "download", () => { location.href = "/download/" + p.job + "?t=" + encodeURIComponent(TOKEN); }],
      p.project_id ? ["Open its project", "layers", () => { location.href = "/final?p=" + p.project_id; }] : null,
      ["Edit it again", "edit", () => openInEditor(p.id)],
      ["Remove", "trash", async () => {
        if (!(await askYes("Remove '" + p.name + "'? The file is deleted from the app (copies you saved are kept).", "Remove", true))) return;
        try { const r = await api("/api/jobs/" + p.job, { method: "DELETE" }); toast(r && r.ok === false ? "It could not be removed now. Try again in a moment." : "Removed '" + p.name + "'.", !!(r && r.ok === false)); }
        catch (e) { toast(errText(e), true); }
        loadAll();
      }]].filter(Boolean);
  }
  const base = H.phase === "clips" ? "/api/clipsets/" : "/api/projects/";
  if (H.trash) return [["Restore", "restore", () => act(base, p, "restore")], ["Delete forever", "trash", () => forget(base, p)]];
  if (H.phase === "clips") {
    return [["Open", "scissors", () => { location.href = "/clips?c=" + p.id; }], ["Rename", "edit", () => rename(base, p)],
      ["Move to trash", "trash", () => act(base, p, "trash")]];
  }
  const group = picked();
  if (group.length > 1 && H.pick.has(p.id)) {
    return [stageOf(p) === "edit" ? ["Separate scenes in " + group.length + " projects", "layers", () => scenesFor(group)] : null,
      ["Move " + group.length + " to the trash", "trash", () => manyDo(group, "trash")], "-",
      ["Clear the choice", "x", () => { H.pick.clear(); paintPicks(); }, { key: "Esc" }]];
  }
  const busy = p.task && (p.task.state === "running" || p.task.state === "queued");
  return [["Open", "layers", () => { if (p.missing) relink(p); else location.href = pageOf(p); }],
    stageOf(p) === "edit" && !p.missing ? (busy ? ["Stop separating scenes", "x", async () => { await api("/api/projects/" + p.id + "/scenes-stop", { method: "POST", json: {} }); loadAll(); Activity.refresh(); }]
      : ["Separate scenes", "layers", () => scenesFor([p])]) : null,
    ["Choose more (Ctrl + click)", "check", () => { H.pick.add(p.id); H.anchor = p.id; paintPicks(); }],
    "-", ["Rename", "edit", () => rename(base, p)],
    ["Duplicate", "copy", () => act(base, p, "duplicate")], ["Move to trash", "trash", () => act(base, p, "trash")]];
}
async function act(base, p, what) {
  try {
    await api(base + p.id + "/" + what, { method: "POST", json: {} });
    if (what === "trash") toast("Moved '" + p.name + "' to the trash. Open Trash to bring it back." + (base.includes("clipsets") && p.made ? " Its made clips stay in Made clips." : ""));
    await loadAll();
  } catch (e) { toast(errText(e), true); }
}
async function rename(base, p) {
  const name = await askText("Rename project", p.name);
  if (!name || name === p.name) return;
  try { await api(base + p.id + "/rename", { method: "POST", json: { name } }); await loadAll(); } catch (e) { toast(errText(e), true); }
}
async function forget(base, p) {
  const extra = H.phase === "clips" ? (p.made ? " Its " + p.made + " made clip" + (p.made === 1 ? "" : "s") + " stay in Made clips, and Edit projects that use them keep working." : "") : " Exported videos are kept.";
  if (!(await askYes("Delete '" + p.name + "' for good? Your video file itself is not touched. The app's own copies of it " +
    "(light copy, pictures) are deleted too, to free space." + extra, "Delete", true))) return;
  try { const r = await api(base + p.id, { method: "DELETE" }); toast("Deleted '" + p.name + "'." + freedText(r.freed)); } catch (e) { toast(errText(e), true); }
  loadAll();
}
function freedText(b) { return b > 1e6 ? " Freed " + (b >= 1e9 ? (b / 1e9).toFixed(1) + " GB" : Math.round(b / 1e6) + " MB") + "." : ""; }
/** "Find it again": choose the moved video; the project keeps all its pieces and steps. */
async function relink(p) {
  try {
    let r = await api("/api/projects/" + p.id + "/relink", { method: "POST", json: {} });
    if (r.cancelled) return;
    if (r.no_dialog) {
      const d = await chooseFile("video"); if (!d) return;
      r = await api("/api/projects/" + p.id + "/relink", { method: "POST", json: { file: d.id } });
    }
    if (r.note) toast(r.note, true); else toast("Found. '" + p.name + "' uses " + (r.project.src.path || r.project.src.name) + " now.");
    await loadAll();
  } catch (e) { toast(errText(e), true); }
}

// ------------------------------------------------------------------ create
async function createProject(dropped) {
  const bar = $("createProg");
  const prog = (k) => { bar.hidden = false; bar.firstChild.style.width = Math.round(k * 100) + "%"; };
  try {
    if (H.phase === "auto" && !dropped) {                    // Automation: from a movie, or from clips you chose yourself
      const how = await autoHow();
      if (!how) return;
      if (how === "clips") { await autoClips(); return; }
    }
    const d = dropped ? await uploadFile(dropped, prog) : await chooseFile("video", prog);
    if (!d) return;
    if (!d.has_video && !d.has_audio) { toast("That file has no picture or sound to edit.", true); return; }
    if (H.phase === "clips") {
      const r = await api("/api/clipsets", { method: "POST", json: { source: d.id } });
      location.href = "/clips?c=" + r.clipset.id;
    } else if (H.phase === "studio") await openInStudio(d.id);
    else if (H.phase === "auto") await newAuto(d);
    else await openInEditor(d.id, 2);
  } catch (e) { toast(errText(e), true); }
  finally { bar.hidden = true; }
}
/** Edit a clip made in phase 1. */
async function fromClip() {
  let clips;
  try { clips = (await api("/api/clips/made")).clips; } catch (e) { toast(errText(e), true); return; }
  const list = el("div", { class: "list pick-list" });
  if (!clips.length) list.append(el("p", { class: "hint", text: "No made clips yet. Open a clip project and press Make clips." }));
  for (const c of clips) {
    list.append(el("div", { class: "item", onclick: () => list.dispatchEvent(new CustomEvent("pick", { detail: c.file })) },
      el("img", { class: "thumb", alt: "", src: thumbUrl(c.file, 0.5), loading: "lazy" }),
      el("div", { class: "t" }, el("b", { text: c.name }), el("small", { class: "num", text: fmtTime(c.length, 1) + " · " + (c.clipset_name || c.movie) + (c.in_use ? " · in use" : "") }))));
  }
  const file = await dialogBox("Edit a made clip", [list], [["Cancel", null, "ghost"]], (done) => list.addEventListener("pick", (e) => done(e.detail)));
  if (file) openInEditor(file, 2);
}

// ------------------------------------------------------------------ storage
// ------------------------------------------------------------------ Clean up: what is most likely not needed any more
const KEEP = (() => { try { return new Set(JSON.parse(localStorage.getItem("ef.tidy.keep") || "[]")); } catch (e) { return new Set(); } })();
const tidyList = () => (H.tidy || []).filter((x) => !KEEP.has(x.key));
function paintTidy() {
  const n = tidyList().length, c = $("tidyCount");
  if (c) { c.textContent = String(n); c.hidden = !n; }
  const b = $("tidyBtn"); if (b) b.classList.toggle("has", n > 0);
}
async function clearItem(x) {
  const a = x.act;
  if (a.type === "free") return api("/api/clipsets/" + a.id + "/free", { method: "POST", json: {} });
  if (a.type === "job") return api("/api/jobs/" + a.id, { method: "DELETE" });
  if (a.type === "video") {
    for (const id of a.projects) await api("/api/projects/" + id + "/trash", { method: "POST", json: {} });
    if (a.clip_job) await api("/api/jobs/" + a.clip_job, { method: "DELETE" });
  }
}
const TIDY_WHAT = { movie: "Movie (clips made)", video: "Video done", old: "Older export", preview: "Quick preview", clip: "Older clip file" };
function tidyPanel() {
  if ($("tidyDrawer")) return;
  const close = () => { scrim.remove(); drawer.remove(); };
  const scrim = el("div", { class: "scrim", onclick: close });
  const body = el("div", { class: "body" });
  const drawer = el("aside", { class: "drawer", id: "tidyDrawer", "aria-label": "Clean up" },
    el("div", { class: "side-h" }, el("h2", { text: "Clean up" }), btn("", { icon: "x", cls: "ghost", title: "Close", onclick: close })), body);
  document.body.append(scrim, drawer);
  const fill = () => {
    body.replaceChildren();
    const list = tidyList(), total = list.reduce((a, x) => a + (x.size || 0), 0);
    body.append(el("p", { class: "hint", text: list.length ? "These are most likely not needed any more. Nothing is removed until you press Clear. Projects go to the Trash first; your finished videos always stay." : "Nothing to clean up. Well done." }));
    if (list.length) body.append(el("div", { class: "box" }, el("div", { class: "stat" }, el("span", { class: "lbl", text: list.length + " things" }), el("b", { class: "num", text: "about " + fmtSize(total) + " free after" }))));
    for (const [stage, title] of [["clips", "Stage 1 · Clips"], ["final", "Stage 2 and 3 · Edit and Final"]]) {
      const mine = list.filter((x) => x.stage === stage); if (!mine.length) continue;
      body.append(el("h3", { class: "tidy-h", text: title }));
      for (const x of mine) {
        const row = el("div", { class: "tidy-row" },
          el("div", { class: "t" }, el("span", { class: "tidy-kind k-" + x.kind, text: TIDY_WHAT[x.kind] || x.kind }), el("b", { class: "ellip", text: x.title, title: x.title }), el("small", { text: x.why })),
          el("span", { class: "num", text: x.size ? fmtSize(x.size) : "" }),
          el("div", { class: "btns" },
            btn("Keep", { cls: "sm ghost", title: "Keep it and stop suggesting it", onclick: () => { KEEP.add(x.key); try { localStorage.setItem("ef.tidy.keep", JSON.stringify([...KEEP].slice(-500))); } catch (e) { /* off */ } paintTidy(); fill(); } }),
            btn("Clear", { cls: "sm", onclick: async () => {
              const what = x.kind === "video" ? "Move its Edit and Final projects to the Trash" + (x.act.clip_job ? " and delete its clip file" : "") + "? The finished videos stay."
                : x.kind === "movie" ? "Free up the movie? The made clips stay in Made clips." : "Delete this file? It cannot be brought back.";
              if (!(await askYes("'" + x.title + "': " + what, "Clear", x.kind !== "video"))) return;
              try { await clearItem(x); toast("Cleared '" + x.title + "'."); } catch (e) { toast(errText(e), true); }
              await loadAll(); fill();
            } })));
        body.append(row);
      }
    }
  };
  fill();
}
async function storagePanel() {
  if ($("storageDrawer")) return;
  const close = () => { scrim.remove(); drawer.remove(); };
  const scrim = el("div", { class: "scrim", onclick: close });
  const body = el("div", { class: "body" });
  const drawer = el("aside", { class: "drawer", id: "storageDrawer", "aria-label": "Storage" },
    el("div", { class: "side-h" }, el("h2", { text: "Storage" }), btn("", { icon: "x", cls: "ghost", title: "Close", onclick: close })), body);
  document.body.append(scrim, drawer);
  const fill = (st) => {
    body.replaceChildren();
    const z = st.sizes;
    body.append(el("div", { class: "box" },
      el("div", { class: "stat" }, el("span", { class: "lbl", text: "Used by the app" }), el("b", { class: "num", text: fmtSize(st.total) })),
      el("div", { class: "stat" }, el("span", { class: "lbl", text: "Free on this disk" }), el("span", { class: "num", text: fmtSize(st.free) }))),
      el("p", { class: "hint", text: st.linked + " video" + (st.linked === 1 ? " is" : "s are") + " used where " + (st.linked === 1 ? "it is" : "they are") + " (linked, no copy)." }));
    const row = (title, hint, bytes, what, sure) => body.append(el("div", { class: "store-row" },
      el("div", { class: "t" }, el("b", { text: title }), el("small", { text: hint })), el("span", { class: "num", text: fmtSize(bytes) }),
      what ? btn("Free up", { cls: "sm", onclick: async () => {
        if (sure && !(await askYes(sure, "Free up", true))) return;
        try { const r = await api("/api/storage/clean", { method: "POST", json: { what } }); toast("Freed. " + r.removed + " removed."); fill(r.storage); }
        catch (e) { toast(errText(e), true); }
      } }) : btn("Open", { cls: "sm", onclick: () => { close(); Exports.show(); } })));
    row("Light copies", "Small copies for smooth playing. Made again when needed.", z.previews, "previews");
    row("Pictures", "Small pictures for timelines and cards. Made again when needed.", z.thumbs, "thumbs");
    row("Sent-in copies", "Videos added by dragging, that no project uses (" + fmtSize(st.loose_uploads) + "). All copies: " + fmtSize(z.uploads) + ".", st.loose_uploads, "uploads",
      "Delete the copies of videos you added by dragging, that no project uses? Your own files are not touched.");
    row("Sound layers", "Voices, music and effects split from videos. Made again when needed.", z.stems || 0, "stems");
    row("Work folders", "Left over from making videos.", z.work, "work");
    row("Exports", "Your made clips and finished videos. Remove them one by one in Exports.", z.exports, "");
    body.append(el("p", { class: "hint", text: "Tip: after all clips of a movie are made, open the clip project and press Free up the movie. Everything is in " + st.home }));
  };
  try { fill(await api("/api/storage")); } catch (e) { body.append(el("p", { class: "hint", text: errText(e) })); }
}

// ------------------------------------------------------------------ start
(function init() {
  const nav = $("homeNav");
  for (const [href, name, ic] of PAGES) {
    nav.append(el("a", { href, class: "home-link" + (href === "/" ? " on" : "") }, icon(ic), el("span", { text: name })));
    if (href === "/clips") nav.append(el("a", { href: "/?phase=made", class: "home-link sub", title: "Every clip you made, also after its clip project is deleted",
      onclick: (e) => { e.preventDefault(); H.phase = "clips"; H.sub = "made"; H.trash = false; try { localStorage.setItem("ef.home.phase", "clips"); localStorage.setItem("ef.home.sub", "made"); } catch (er) { /* off */ } render(); } },
      icon("film"), el("span", { text: "Made clips" })));
  }
  nav.append(el("a", { href: "/?phase=auto", class: "home-link", title: "Automation: shorts out of a movie, Clips and Edit done by the app",
    onclick: (e) => { e.preventDefault(); H.phase = "auto"; H.trash = false; try { localStorage.setItem("ef.home.phase", "auto"); } catch (er) { /* off */ } render(); } },
    icon("pulse"), el("span", { text: "Automation" })));
  nav.append(el("a", { href: "/?phase=studio", class: "home-link studio-side", title: "Studio: open any video, also a finished one, and change anything",
    onclick: (e) => { e.preventDefault(); H.phase = "studio"; H.trash = false; try { localStorage.setItem("ef.home.phase", "studio"); } catch (er) { /* off */ } render(); } },
    icon("sparkles"), el("span", { text: "Studio" })));
  $("homeTop").append(el("span", { class: "grow" }), Update.pill(), activityButton(), exportsButton());
  Trail.enter();
  Exports.start(); Activity.start();
  Exports.onFiles = () => loadAll();
  paintIcons();
  document.addEventListener("keydown", (e) => {
    const tag = (e.target.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || document.querySelector(".dialog")) return;
    if (e.key === "Escape" && H.pick.size) { H.pick.clear(); paintPicks(); }
    else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a" && !madeView()) {
      e.preventDefault(); for (const x of shown()) if (!x.job) H.pick.add(x.id); paintPicks();
    }
  });
  const create = $("create");
  create.addEventListener("click", () => createProject());
  create.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); createProject(); } });
  dropTarget(create, (f) => createProject(f));
  $("fromClip").addEventListener("click", fromClip);
  $("search").addEventListener("input", () => { H.q = $("search").value.trim(); render(); });
  $("viewToggle").append(segmented([["grid", "Grid"], ["list", "List"]], H.view, (v) => { H.view = v; try { localStorage.setItem("ef.home.view", v); } catch (e) { /* off */ } render(); }));
  $("trashBtn").addEventListener("click", () => { H.trash = !H.trash; render(); });
  $("libFilter").append(segmented([["all", "All"], ["used", "In use"], ["free", "Not used"]], H.lib, (v) => { H.lib = v; render(); }));
  $("emptyTrash").addEventListener("click", async () => {
    if (!(await askYes("Delete everything in this trash for good? Video files themselves are not touched.", "Empty trash", true))) return;
    let freed = 0;
    if (H.phase === "clips") {
      for (const p of H.clipsets.filter((x) => x.trashed)) freed += await api("/api/clipsets/" + p.id, { method: "DELETE" }).then((r) => r.freed || 0).catch(() => 0);
    } else freed = await api("/api/trash/empty", { method: "POST", json: {} }).then((r) => r.freed || 0).catch((e) => { toast(errText(e), true); return 0; });
    toast("The trash is empty." + freedText(freed));
    loadAll();
  });
  $("storageBtn").addEventListener("click", storagePanel);
  $("tidyBtn").addEventListener("click", tidyPanel);
  const params = new URLSearchParams(location.search);
  const msg = params.get("msg"), ph = params.get("phase");
  if (ph === "made") { H.phase = "clips"; H.sub = "made"; } else if (PHASES.some((p) => p[0] === ph)) H.phase = ph;
  if (msg) toast(msg, true);
  if (msg || ph) history.replaceState(null, "", "/");
  const was = !ph && !msg ? Trail.was : null;                  // back from a project: the same tab, search and place
  if (was) {
    if (PHASES.some((p) => p[0] === was.phase)) H.phase = was.phase;
    if (was.sub) H.sub = was.sub; H.trash = !!was.trash; if (was.lib) H.lib = was.lib;
    if (was.q) { H.q = was.q; $("search").value = was.q; }
    Object.assign(AUTO_UI.tab, was.tab || {}); Object.assign(AUTO_UI.open, was.open || {});
  }
  Trail.place = () => ({ phase: H.phase, sub: H.sub, trash: H.trash, lib: H.lib, q: H.q, tab: AUTO_UI.tab, open: AUTO_UI.open, y: Math.round($("projScroll").scrollTop) });
  render();
  loadAll().then(() => { if (was && was.y) requestAnimationFrame(() => { $("projScroll").scrollTop = was.y; }); });
})();

// ------------------------------------------------------------------ Automation: shorts out of a movie, Clips and Edit done by the app
const AUTO_RANGES = [["60-80", "1:00–1:20"], ["80-100", "1:20–1:40"], ["90-100", "1:30–1:40"], ["100-120", "1:40–2:00"], ["120-140", "2:00–2:20"]];
function autoSaved() {
  const o = { shorts: "3", range: "90-100", versions: "both", ask: "unsure", split: "on" };
  try { Object.assign(o, JSON.parse(localStorage.getItem("ef.auto") || "{}")); } catch (e) { /* off */ }
  if (!AUTO_RANGES.some((r) => r[0] === o.range)) o.range = "90-100";
  if (!["unsure", "always", "never"].includes(o.ask)) o.ask = "unsure";
  return o;
}
/** First question: from a movie, or from your own clips. */
function autoHow() {
  return dialogBox("New automation", [
    el("p", { class: "hint", text: "Where should the shorts come from?" }),
    el("div", { class: "auto-how" },
      el("button", { type: "button", class: "auto-how-b", "data-how": "movie" }, icon("film"), el("b", { text: "A movie" }),
        el("small", { text: "The app finds the best parts, cuts the clips and edits them." })),
      el("button", { type: "button", class: "auto-how-b", "data-how": "clips" }, icon("scissors"), el("b", { text: "My clips" }),
        el("small", { text: "You choose the clips (made in the app, or from your computer). Each becomes one short." }))),
  ], [["Cancel", null, "ghost"]], (done, dlg) => {
    for (const b of dlg.querySelectorAll(".auto-how-b")) b.addEventListener("click", () => done(b.dataset.how));
  });
}
/** The settings, the same for both: name, how many (movie only), length range, versions. Resolves the body to send, or null. */
async function autoSettings(mode, line, lens) {
  const o = autoSaved();
  const name = el("input", { class: "input", placeholder: mode === "movie" ? "From the file name" : "Optional: the movie's name (for its type)", maxlength: "60", "aria-label": "Movie name" });
  const long = el("p", { class: "note num auto-expect" });
  const sayLong = () => {                                  // how long the shorts will be, before anything starts
    if (!lens || !lens.length) { long.hidden = true; return; }
    const [lo, hi] = o.range.split("-").map(Number);
    const about = (d) => { const [a, b] = expectShort(d, lo, hi); return mss(a) === mss(b) ? mss(a) : mss(a) + " to " + mss(b); };
    const less = lens.filter((d) => expectShort(d, lo, hi)[1] < lo).length;
    long.textContent = "About: " + lens.slice(0, 4).map((d) => "a " + mss(d) + " clip gives " + about(d)).join(", ") + (lens.length > 4 ? ", …" : "") + "."
      + (less ? " " + (lens.length === 1 ? "It is" : less + " of them " + (less === 1 ? "is" : "are")) + " shorter than you asked, to stay tight." : "");
  };
  sayLong();
  const body = [
    el("p", { class: "hint", text: line }),
    el("div", { class: "field" }, el("span", { text: "Movie name" }), name),
    mode === "movie" ? el("div", { class: "field" }, el("span", { text: "How many shorts" }), segmented(["1", "2", "3", "4", "5", "6", "8", "10"].map((v) => [v, v]), o.shorts, (v) => { o.shorts = v; })) : null,
    el("div", { class: "field" }, el("span", { text: "Length of each (1:30–1:40 is the best for Shorts)" }), segmented(AUTO_RANGES, o.range, (v) => { o.range = v; sayLong(); }), long),
    el("div", { class: "field" }, el("span", { text: "Versions" }), segmented([["both", "Odd and Even"], ["odd", "Odd only"]], o.versions, (v) => { o.versions = v; })),
    el("div", { class: "field" }, el("span", { text: "Ask me about scenes" }), segmented([["unsure", "When not sure"], ["always", "Always"], ["never", "Never"]], o.ask, (v) => { o.ask = v; })),
    el("div", { class: "field" }, el("span", { text: "Separate the voices first (hears the words better; the slowest step)" }), segmented([["on", "Yes, best result"], ["off", "No, quicker"]], o.split, (v) => { o.split = v; })),
    el("p", { class: "note", text: (mode === "movie" ? "It looks at the whole movie, picks its best parts, " : "For each clip it ")
      + "reads what is said, who is there and what happens, makes Odd and Even, and weighs the whole edit. You check each version; then its Final makes itself." }),
  ].filter(Boolean);
  const go = await dialogBox("New automation", body, [["Cancel", null, "ghost"], ["Start", () => true, "primary"]]);
  if (!go) return null;
  try { localStorage.setItem("ef.auto", JSON.stringify(o)); } catch (e) { /* off */ }
  const [lmin, lmax] = o.range.split("-").map(Number);
  return { name: name.value.trim(), settings: { shorts: +o.shorts, lmin, lmax, versions: o.versions, ask: o.ask, split: o.split !== "off" } };
}
async function newAuto(d) {
  const b = await autoSettings("movie", d.name);
  if (!b) return;
  await api("/api/auto", { method: "POST", json: Object.assign({ source: d.id }, b) });
  toast("Started. It goes on by itself, also when you leave this page.");
  await loadAll();
}
/** From your own clips: tick made clips, or add videos from your computer. */
async function autoClips() {
  let made = [];
  try { made = (await api("/api/clips/made")).clips; } catch (e) { toast(errText(e), true); return; }
  const chosen = new Map();                                // file id -> name
  const secs = new Map();                                  // file id -> how long it is
  const movies = new Map();                                // file id -> the movie it was cut from (to recognise it)
  const list = el("div", { class: "auto-pick" });
  const count = el("span", { class: "note num" });
  const paint = () => { count.textContent = chosen.size ? chosen.size + " chosen" : "None chosen"; };
  const row = (file, name, sub, thumb, movie, len) => {
    secs.set(file, len);
    if (movie) movies.set(file, movie);
    const r = el("button", { type: "button", class: "auto-pick-row", "aria-pressed": "false" },
      thumb ? el("img", { class: "thumb", alt: "", src: thumb, loading: "lazy" }) : el("span", { class: "thumb" }, icon("film")),
      el("span", { class: "t" }, el("b", { class: "ellip", text: name }), el("small", { class: "num ellip", text: sub })),
      el("span", { class: "tick" }, icon("check", "s")));
    r.addEventListener("click", () => {
      if (chosen.has(file)) chosen.delete(file); else chosen.set(file, name);
      r.classList.toggle("on", chosen.has(file)); r.setAttribute("aria-pressed", String(chosen.has(file))); paint();
    });
    return r;
  };
  const none = el("p", { class: "hint", text: "No made clips yet. Add videos from your computer below." });
  if (!made.length) list.append(none);
  for (const c of made) list.append(row(c.file, c.name, fmtTime(c.length, 1) + " · " + (c.clipset_name || c.movie) + (c.in_use ? " · in use" : ""), thumbUrl(c.file, 0.5), c.movie || c.clipset_name, c.length));
  const add = btn("Add a video from my computer", { icon: "plus", cls: "ghost", onclick: async () => {
    try {
      const d = await chooseFile("video"); if (!d) return;
      const r = row(d.id, d.name, fmtTime(d.duration, 1) + " · from your computer", thumbUrl(d.id, 0.5), "", d.duration);
      if (chosen.has(d.id)) { toast("That one is in the list already."); return; }
      none.remove(); list.prepend(r); r.click(); list.scrollTop = 0;
    } catch (e) { toast(errText(e), true); }
  } });
  paint();
  const ok = await dialogBox("Choose your clips", [el("p", { class: "hint", text: "Each clip you choose becomes one short." }), list, el("div", { class: "row between" }, add, count)],
    [["Cancel", null, "ghost"], ["Next", () => true, "primary"]]);
  if (!ok) return;
  if (!chosen.size) { toast("Choose at least one clip.", true); return; }
  const b = await autoSettings("clips", chosen.size + " clip" + (chosen.size > 1 ? "s" : "") + ": " + [...chosen.values()].slice(0, 3).join(", ") + (chosen.size > 3 ? " …" : ""), [...chosen.keys()].map((f) => secs.get(f)).filter(Boolean));
  if (!b) return;
  try {
    const hints = [...new Set([...chosen.keys()].map((f) => movies.get(f)).filter(Boolean))];
    await api("/api/auto", { method: "POST", json: Object.assign({ sources: [...chosen.keys()], hints }, b) });
    toast("Started. It goes on by itself, also when you leave this page.");
    await loadAll();
  } catch (e) { toast(errText(e), true); }
}
async function autoDo(r, act) {
  if (act === "delete" && (r.state === "running" || r.state === "waiting") && !(await askYes("'" + r.name + "' is still working. Stop it and move it to the trash? You can restore it, with what it made so far.", "Stop and delete", true))) return;
  if (act === "purge" && !(await askYes("Delete '" + r.name + "' for good? Its projects stay in the trash of Edit, where you can still restore them.", "Delete forever", true))) return;
  try {
    await api("/api/auto/" + r.id + "/" + act, { method: "POST", json: {} });
    if (act === "delete") toast("Moved to the trash. Open Trash to restore it.");
    if (act === "restore") toast("Restored, with its projects.");
    await loadAll();
  }
  catch (e) { toast(errText(e), true); }
}
function autoState(r) {
  return { review: ["Needs you", " warn"], running: ["Working", ""], waiting: ["Waiting for another one", ""], done: ["Ready to check", " good"], failed: ["Failed", " bad"], stopped: ["Stopped", " bad"] }[r.state] || [r.state, ""];
}
const mss = (t) => { t = Math.max(0, Math.round(t || 0)); return Math.floor(t / 60) + ":" + String(t % 60).padStart(2, "0"); };
function autoBar(f) {
  const bar = el("i"); bar.style.width = Math.round((f || 0) * 100) + "%";
  return el("span", { class: "prog" + (f ? "" : " wait") }, bar);
}
/** What the movie was recognised as (or that it was not), with a way to give its name. */
function autoMovie(r) {
  const k = r.kind;
  if (!k || !k.type || r.trashed) return null;
  const known = k.how === "wikipedia" || k.how === "tvmaze";
  const busy = r.state === "running" || r.state === "waiting";
  const typeName = k.type[0].toUpperCase() + k.type.slice(1);
  return el("div", { class: "auto-movie" + (known ? " known" : "") },
    icon(known ? "check" : "warn", "s"),
    el("span", { class: "t" },
      el("b", { text: known ? "Recognised: " + k.page : "Movie not recognised" }),
      el("small", { text: known ? (k.how === "tvmaze" ? "An episode (from TVmaze). Type from the sound: " + typeName : typeName + " movie (from Wikipedia)") + (k.line ? " · " + k.line : "")
        : "Type guessed from the sound: " + typeName + "." + (k.tried && k.tried.length ? " Looked for: " + k.tried.join(", ") + "." : "") })),
    busy ? null : btn(known ? "Not this movie?" : "Give its name", { icon: "edit", cls: "sm ghost", onclick: () => autoName(r) }));
}
async function autoName(r) {
  const input = el("input", { class: "input", placeholder: "For example: Riddick 2013", maxlength: "80", value: r.title ? r.title + (r.year ? " " + r.year : "") : "" });
  const go = await dialogBox("Which movie is it?", [el("p", { class: "hint", text: "The movie's name, and its year if you know it. It is looked up on Wikipedia." }), input],
    [["Cancel", null, "ghost"], ["Look it up", () => input.value.trim(), "primary"]], () => setTimeout(() => input.focus(), 30));
  if (!go) return;
  try {
    const run = (await api("/api/auto/" + r.id + "/identify", { method: "POST", json: { name: go } })).run;
    toast(run.kind && run.kind.how === "wikipedia" ? "Recognised: " + run.kind.page + ". Press Run again to edit with it." : "Wikipedia does not know '" + go + "'. Try the exact title and year.", !(run.kind && run.kind.how === "wikipedia"));
    await loadAll();
  } catch (e) { toast(errText(e), true); }
}
/** Compare with my edit: choose your own finished edit; its sound shows which parts of the clip you kept. */
async function autoCompare(r) {
  try {
    const d = await chooseFile("video");
    if (!d) return;
    await api("/api/auto/" + r.id + "/compare", { method: "POST", json: { edit: d.id } });
    toast("Comparing with " + d.name + "…");
    await loadAll();
  } catch (e) { toast(errText(e), true); }
}
function autoCompared(r) {
  const c = r.compare;
  const head = el("div", { class: "t" }, el("b", { text: "Compared with your edit: " + (c.file || "") }));
  const box = el("div", { class: "auto-compare" }, head);
  if (c.state === "working") { head.append(el("small", { text: "Matching its sound… " + Math.round((c.progress || 0) * 100) + " %" })); return box; }
  if (c.state === "failed") { box.classList.add("bad"); head.append(el("small", { text: c.error || "It could not be compared." })); return box; }
  const span = (x) => mss(x[0]) + "–" + mss(x[1]);
  for (const v of c.results || []) {
    box.append(el("div", { class: "auto-cmp-row" },
      el("span", { class: "auto-cmp-pct num" + (v.alike >= 70 ? " good" : v.alike < 40 ? " low" : ""), text: v.alike + " %" }),
      el("div", { class: "t" },
        el("b", { text: (v.name || "Version") + " · " + v.alike + " % alike" + (v.cuts !== null && v.cuts !== undefined ? " · " + v.cuts + " % of your cuts matched" : "") }),
        el("small", { class: "num", text: "Yours " + mss(v.yours) + ", this one " + mss(v.mine) + "." }),
        v.missing.length ? el("small", { text: "You kept, it left out: " + v.missing.map(span).join(", ") }) : null,
        v.extra.length ? el("small", { text: "It kept, you left out: " + v.extra.map(span).join(", ") }) : null),
      btn("Open", { cls: "sm ghost", onclick: () => { location.href = "/edit?p=" + v.version; } })));
  }
  return box;
}
/** Play one scene right under its row (a small copy is made of it, so every kind of video plays). One at a time. */
async function playScene(button, x) {
  const row = button.closest(".auto-rev"), open = row.nextElementSibling && row.nextElementSibling.classList.contains("auto-rev-play");
  for (const n of document.querySelectorAll(".auto-rev-play")) { const v = n.querySelector("video"); if (v) v.pause(); n.remove(); }
  for (const n of document.querySelectorAll(".thumb-play.on")) { n.classList.remove("on"); n.lastChild.replaceWith(icon("play")); }
  if (open) return;
  button.classList.add("on"); button.lastChild.replaceWith(icon("x"));
  const box = el("div", { class: "auto-rev-play" }, el("div", { class: "prog going" }, el("i")), el("p", { class: "note", text: "Getting the scene ready…" }));
  row.after(box);
  try {
    const r = await api("/api/auto/scene", { method: "POST", json: { file: x.file, start: x.start, end: x.end } });
    if (!box.isConnected) return;
    const p = miniPlayer(mediaUrl(r.file)), v = p.querySelector("video");
    box.replaceChildren(p);
    v.addEventListener("loadedmetadata", () => { const list = row.parentElement; if (list && list.scrollHeight > list.clientHeight) list.scrollTo({ top: row.offsetTop - list.offsetTop - 6, behavior: "smooth" }); }, { once: true });
    if (r.cut) box.append(el("p", { class: "note", text: "The first " + Math.round(r.seconds) + " s of this scene." }));
    const pr = v.play(); if (pr && pr.catch) pr.catch(() => {});
  } catch (e) { box.replaceChildren(el("p", { class: "auto-err", text: errText(e) })); }
}
/** The scenes the app wants your word on: each with a picture, why, and Must keep / Keep / Skip. */
const TOUCHED = {};                                        // run id -> the scenes you chose for yourself (the rest is the app's idea)
const REVIEW = {};                                         // run id -> your picks so far (kept while the page redraws)
function autoReview(r) {
  const rows = r.review.rows || [];
  const picks = REVIEW[r.id] || (REVIEW[r.id] = Object.fromEntries(rows.map((x) => [x.id, x.suggest])));
  let all = r.settings.ask === "always" || !rows.some((x) => !x.sure);
  const list = el("div", { class: "auto-rev-list" });
  const many = new Set(rows.map((x) => x.short)).size > 1;
  const paint = () => {
    list.replaceChildren();
    for (const x of rows.filter((x) => all || !x.sure)) {
      const mid = (x.start + x.end) / 2;
      list.append(el("div", { class: "auto-rev" + (x.sure ? "" : " unsure") },
        el("button", { type: "button", class: "thumb-play", title: "Play this scene", "aria-label": "Play this scene", onclick: (e) => playScene(e.currentTarget, x) },
          el("img", { class: "thumb", alt: "", loading: "lazy", src: thumbUrl(x.file, mid) }), icon("play")),
        el("div", { class: "t" },
          el("b", { class: "num", text: (many ? "Short " + x.short + " · " : "") + mss(x.start) + "–" + mss(x.end) + (x.sure ? "" : " · not sure") }),
          el("small", { text: x.why }),
          x.lines && x.lines.length ? el("small", { class: "q", text: "“" + x.lines.join(" ") + "”" }) : null),
        segmented([["must", "Must keep"], ["keep", "Keep"], ["skip", "Skip"]], picks[x.id], (v) => { picks[x.id] = v; (TOUCHED[r.id] || (TOUCHED[r.id] = {}))[x.id] = v; })));
    }
  };
  paint();
  const unsure = rows.filter((x) => !x.sure).length;
  const toggle = btn(all ? "Show only the unsure" : "Show all " + rows.length, { cls: "sm ghost", onclick: () => {
    all = !all; toggle.lastChild.textContent = all ? "Show only the unsure" : "Show all " + rows.length; paint();
  } });
  const send = async (decide) => {
    H.reviewing = false;
    try { await api("/api/auto/" + r.id + "/choose", { method: "POST", json: decide ? { decide: true } : { choices: TOUCHED[r.id] || {}, plan: PLAN_UI.changes[r.id] || {} } }); delete REVIEW[r.id]; delete PLAN_UI.changes[r.id]; toast(decide ? "The app decides. Going on." : "Thanks: going on with your choices."); await loadAll(); }
    catch (e) { toast(errText(e), true); }
  };
  H.reviewing = true;
  return el("div", { class: "auto-review" },
    el("div", { class: "auto-rev-head" },
      el("div", { class: "t" }, el("b", { text: unsure ? unsure + " scene" + (unsure === 1 ? "" : "s") + " the app is not sure of" : (r.review.place || []).length ? "Is this the right place in the plot?" : "Your choices" }),
        el("small", { text: ((r.review.place || []).length ? "Check the story plan above: with the right place, the app keeps the plot's moments. " : "") + (r.review.plan || "") + " Must keep: always in. Skip: never in." })),
      rows.some((x) => x.sure) && unsure ? toggle : null),
    list,
    el("div", { class: "row end" },
      btn("Decide for me", { cls: "ghost", onclick: () => send(true) }),
      btn("Go on with these", { icon: "check", cls: "primary", onclick: () => send(false) })));
}
function autoLine(r) {
  const st = r.settings, range = mss(st.lmin) + "–" + mss(st.lmax);
  const kind = r.kind && r.kind.type ? " · " + r.kind.type[0].toUpperCase() + r.kind.type.slice(1) : "";
  return r.movie + " · " + (st.mode === "clips" ? range + " each" : st.shorts + " × " + range) + (st.versions === "odd" ? " · Odd only" : "") + kind;
}
function etaText(s) {
  if (s === null || s === undefined) return "working out the time left";
  if (s < 45) return "less than a minute left";
  const m = Math.round(s / 60);
  return m < 60 ? "about " + m + " min left" : "about " + Math.floor(m / 60) + " h " + (m % 60) + " min left";
}
/** The two halves of an automation: Edit (choosing and cutting) and Final (the finished short). */
function autoBody(r, busy, shorts) {
  const edit = [autoSteps(r.id, r.steps, busy, r.overall, r.eta, r.state === "waiting"), r.shorts.length ? shorts : null];
  if (r.trashed || !r.shorts.some((s) => s.versions.length)) return edit;
  const fin = Object.values(r.finals || {}), working = fin.filter(finalBusy).length, ready = fin.filter((f) => f.state === "ready").length;
  const tab = AUTO_UI.tab[r.id] || (fin.length ? "final" : "edit");
  const body = el("div", { class: "auto-body" }, ...(tab === "final" ? [autoFinalTab(r)] : edit).filter(Boolean));
  const seg = segmented([["edit", "Edit"], ["final", "Final" + (working ? " · working" : ready ? " · " + ready + " ready" : "")]], tab, (t) => { AUTO_UI.tab[r.id] = t; render(); });
  return [el("div", { class: "auto-tabs" }, seg), body];
}
function autoCard(r) {
  const [label, cls] = autoState(r), busy = r.state === "running" || r.state === "waiting" || r.state === "review";
  const acts = el("div", { class: "row" });
  if (r.trashed) {
    acts.append(btn("Restore", { icon: "restore", cls: "sm", title: "Back to Automation, with the projects it made", onclick: () => autoDo(r, "restore") }));
    acts.append(btn("Delete forever", { icon: "trash", cls: "sm ghost danger", onclick: () => autoDo(r, "purge") }));
  } else if (busy) acts.append(btn("Stop", { icon: "x", cls: "sm ghost", onclick: () => autoDo(r, "stop") }));
  else {
    if (r.state === "done") acts.append(btn("Compare with my edit", { icon: "layers", cls: "sm ghost", title: "Your own edit of the same clip or movie: how alike each version is, and what differs", onclick: () => autoCompare(r) }));
    acts.append(btn("Run again", { icon: "restore", cls: "sm ghost", title: "The same movie and settings, as a new automation", onclick: () => autoDo(r, "again") }));
  }
  if (!r.trashed) acts.append(btn("", { icon: "trash", cls: "sm ghost", title: "Move to the trash (you can restore it with its projects)", onclick: () => autoDo(r, "delete") }));
  const shorts = el("div", { class: "auto-shorts" });
  for (const s of r.shorts) {
    const row = el("div", { class: "auto-short" },
      el("div", { class: "t" }, el("b", { class: "ellip", text: s.name }), el("small", { class: "num", text: r.settings.mode === "clips" ? "Your clip, " + mss(s.end - s.start) + " long" : "From " + mss(s.start) + " to " + mss(s.end) + " of the movie" })));
    if (r.trashed) { row.append(el("span", { class: "note", text: s.versions.length + " version" + (s.versions.length === 1 ? "" : "s") + " in the trash" })); shorts.append(row); continue; }
    if (s.clip_ok) row.append(btn("Clip", { icon: "scissors", cls: "sm ghost", title: "The whole part of the movie (make other versions from it by hand)", onclick: () => { location.href = "/edit?p=" + s.clip; } }));
    for (const v of s.versions) {
      const n = (s.notes || {})[v.version] || {};
      const best = s.best && s.best === v.version;
      const tip = (n.longest ? "Longest piece " + n.longest.toFixed(1) + " s, " + Math.round((n.own || 0) * 100) + " % from its own sections. " : "") + (n.issues && n.issues.length ? "Look at: " + n.issues.join("; ") + "." : "All rules kept.");
      row.append(btn(v.name.split(" - ").pop() + " · " + mss(v.length), { icon: "layers", cls: "sm" + (best ? " best" : ""), title: tip + (best ? " The stronger of the two." : "") + " Open it to check.", onclick: () => { location.href = "/edit?p=" + v.id; } }),
        btn("Why", { cls: "sm ghost", title: "Why each piece of " + v.name.split(" - ").pop() + " is there", onclick: () => showWhy(v) }));
    }
    const said = versionNotes(s);
    shorts.append(...[row, said].filter(Boolean));
  }
  return el("div", { class: "auto-run" },
    el("div", { class: "auto-head" },
      el("div", { class: "t" }, el("b", { class: "ellip", text: r.name }), el("small", { class: "ellip", text: autoLine(r) })),
      el("span", { class: "pill" + cls, text: label }), acts),
    r.error ? el("p", { class: "auto-err", text: r.error }) : null,
    r.state === "review" ? autoPlan(r) : null,
    r.state === "review" && r.review ? autoReview(r) : null,
    r.compare && !r.trashed ? autoCompared(r) : null,
    autoMovie(r),
    r.state === "review" ? null : autoPlan(r),
    ...autoBody(r, busy, shorts));
}
function renderAuto() {
  $("pickBar").hidden = true;
  $("libFilter").hidden = true;
  $("createRow").hidden = false; $("fromClip").hidden = true;
  $("createTitle").textContent = "New automation";
  $("createLine").textContent = "From a movie (the app picks the best parts) or from your own clips. It picks, cuts and finishes the shorts; you check them and approve.";
  const trashN = H.runs.filter((r) => r.trashed).length;
  if (!trashN && H.trash) H.trash = false;
  $("projTitle").hidden = false; $("projTitle").textContent = H.trash ? "Trash" : "Automations";
  $("trashBtn").hidden = !trashN; $("emptyTrash").hidden = true;
  $("trashCount").textContent = String(trashN); $("trashCount").hidden = !trashN || H.trash;
  $("trashBtn").classList.toggle("on", H.trash);
  $("trashLabel").textContent = H.trash ? "Back to automations" : "Trash";
  const q = H.q.toLowerCase(), list = H.runs.filter((r) => !!r.trashed === H.trash && (!q || r.name.toLowerCase().includes(q) || r.movie.toLowerCase().includes(q)));
  $("projCount").textContent = list.length ? String(list.length) : "";
  const grid = $("grid"); grid.className = "auto-list"; grid.replaceChildren();
  if (!list.length) {
    grid.append(el("div", { class: "proj-empty" }, icon(H.trash ? "trash" : "pulse", "l"), el("b", { text: H.q ? "Nothing matches '" + H.q + "'." : H.trash ? "The trash is empty." : "No automations yet." }),
      el("span", { class: "hint", text: H.q || H.trash ? "" : "Press New automation: start from a movie or from your own clips." })));
  }
  for (const r of list) grid.append(autoCard(r));
  clearTimeout(H.autoTimer);
  if (H.runs.some((r) => r.state === "running" || r.state === "waiting" || Object.values(r.finals || {}).some(finalBusy) || (r.state === "review" && !H.reviewing) || (r.compare && r.compare.state === "working"))) {
    H.autoTimer = setTimeout(async () => {
      if (H.phase !== "auto") return;
      try { H.runs = (await api("/api/auto")).runs; } catch (e) { /* tried again next time */ }
      if (H.phase === "auto") render();
    }, 1500);
  }
}
