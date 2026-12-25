/* Automation: the Edit and Final tabs of a run. (The normal Edit and Final stages are not touched by anything here.) */
"use strict";
const AUTO_UI = { tab: {}, open: {} };          // which tab a run shows, and whether its steps are unfolded (kept while the page is open)

// ------------------------------------------------------------------ steps
/** The steps of a run, folded: a line that says how far it is; unfolded: every step with what it found. */
function autoSteps(id, steps, busy, overall, eta, waiting) {
  const box = el("div", { class: "auto-prog" });
  const done = steps.filter((s) => s.state === "done").length, cur = steps.find((s) => s.state === "running"), bad = steps.find((s) => s.state === "failed");
  const warn = steps.filter((s) => s.warn).length;
  const open = !!AUTO_UI.open[id];
  const line = busy ? (waiting ? "Waiting: another automation is working first" : cur ? cur.name : "Starting") : bad ? "Stopped at: " + bad.name : done + " of " + steps.length + " steps done";
  const head = el("button", { type: "button", class: "auto-fold" + (open ? " on" : ""), "aria-expanded": String(open), title: open ? "Hide the steps" : "Show every step and what it found" },
    el("span", { class: "auto-dot" + (bad ? " bad" : busy ? " run" : " ok") }, icon(bad ? "warn" : busy ? "clock" : "check", "s")),
    el("span", { class: "t" }, el("b", { text: line }), el("small", { class: "num", text: busy && !waiting ? "Step " + (done + 1) + " of " + steps.length + (cur ? " · " + Math.floor((cur.progress || 0) * 100) + " %" : "") : warn ? warn + (warn === 1 ? " step needs a look" : " steps need a look") : "Press to see what each step found" })),
    busy ? el("span", { class: "auto-pct num", text: waiting ? "" : Math.floor((overall || 0) * 100) + " %" }) : null,
    busy && !waiting ? el("span", { class: "note num", text: etaText(eta) }) : null,
    icon("chev", "s"));
  head.addEventListener("click", () => { AUTO_UI.open[id] = !AUTO_UI.open[id]; box.replaceWith(autoSteps(id, steps, busy, overall, eta, waiting)); });
  box.append(head);
  if (busy) box.append(autoBar(waiting ? 0 : Math.max(0.005, overall || 0)));
  if (open) {
    const ol = el("ol", { class: "auto-lines" });
    for (const s of steps) {
      const st = !busy && s.state === "running" ? "waiting" : s.state;
      ol.append(el("li", { class: st + (s.warn ? " warn" : "") },
        el("span", { class: "auto-dot" }, st === "waiting" ? null : icon(st === "failed" || s.warn ? "warn" : st === "running" ? "clock" : "check", "s")),
        el("b", { text: s.name }), el("span", { class: "d", text: s.note || (st === "running" ? "Working…" : "") })));
    }
    box.append(ol);
  }
  return box;
}

// ------------------------------------------------------------------ the Final tab
function finalState(f) {
  if (!f || !f.state) return ["Not made yet", ""];
  const rj = f.render_job;
  if (f.state === "rendered" && rj) {
    if (rj.status === "done") return ["Finished", " good"];
    if (["failed", "cancelled", "interrupted"].includes(rj.status)) return ["The render stopped", " bad"];
    return ["Rendering " + Math.floor((rj.progress || 0) * 100) + " %", ""];
  }
  return { waiting: ["Waiting", ""], running: ["Working", ""], ready: ["Ready to check", " warn"], failed: ["Failed", " bad"], stopped: ["Stopped", " bad"], rendered: ["Finished", " good"] }[f.state] || [f.state, ""];
}
function finalBusy(f) {
  return !!f && (f.state === "running" || f.state === "waiting" || (f.state === "rendered" && f.render_job && ["running", "queued"].includes(f.render_job.status)));
}
/** One Edit version and its Final. */
function finalRow(r, s, v) {
  const f = (r.finals || {})[v.id], [label, cls] = finalState(f), n = (s.notes || {})[v.version] || {};
  const acts = el("div", { class: "row" });
  const call = async (what, text) => {
    try { await api("/api/auto/" + r.id + "/final/" + v.id + "/" + what, { method: "POST", json: {} }); if (text) toast(text); await loadAll(); }
    catch (e) { toast(errText(e), true); }
  };
  const again = () => finalStart(r, v, f);
  if (!f || !f.state) acts.append(btn("Make Final", { icon: "sparkles", cls: "sm primary", title: "Turn this version into a finished tall short, by itself", onclick: again }));
  else if (f.state === "running" || f.state === "waiting") acts.append(btn("Stop", { icon: "x", cls: "sm ghost", onclick: () => call("stop", "Stopped.") }));
  else {
    const pj = f.preview_job, rj = f.render_job;
    if (rj && rj.file) acts.append(btn("Watch", { icon: "play", cls: "sm primary", onclick: () => watchFinal(v.name, rj.file, f, true) }));
    else if (pj && pj.file) acts.append(btn("Watch the preview", { icon: "play", cls: "sm" + (f.state === "ready" ? " primary" : ""), onclick: () => watchFinal(v.name, pj.file, f, false, () => call("approve", "Approved. The full render has started.")) }));
    if (f.project_ok) acts.append(btn("Open", { icon: "sliders", cls: "sm ghost", title: "Open it in the Final page and change anything by hand", onclick: () => { location.href = "/final?p=" + f.project; } }));
    if (f.state === "ready" && f.project_ok) acts.append(btn("Approve", { icon: "check", cls: "sm", title: "Make the full video, in full quality", onclick: () => call("approve", "Approved. The full render has started.") }));
    acts.append(btn("Back to Edit", { icon: "layers", cls: "sm ghost", title: "Open this version in Edit and change its cuts. This Final stays until you press Make again.", onclick: () => { location.href = "/edit?p=" + v.id; } }));
    acts.append(btn("Make again", { icon: "restore", cls: "sm ghost", title: "Start again from this version (another song or other settings). The one before goes to the trash.", onclick: again }));
  }
  const row = el("div", { class: "auto-fin" },
    el("div", { class: "auto-fin-top" },
      el("div", { class: "t" }, el("b", { class: "ellip", text: v.name }),
        el("small", { class: "num", text: mss(v.length) + (s.best && s.best === v.version ? " · the stronger one" : "") })),
      el("span", { class: "auto-word" + cls, text: label }), acts));
  if (f && f.state && (f.state !== "rendered" || finalBusy(f))) {
    if (f.state === "rendered") row.append(autoBar(f.render_job.progress || 0.005));
    else row.append(autoSteps(r.id + v.id, f.steps || [], f.state === "running" || f.state === "waiting", f.overall, f.eta, f.state === "waiting"));
  }
  if (f && f.state && f.edited && (f.state === "ready" || f.state === "rendered")) row.append(el("p", { class: "auto-look", text: "You changed this version in Edit after this Final was made. Press Make again to use the new cuts." }));
  if (f && f.error && f.state === "failed") row.append(el("p", { class: "auto-err", text: f.error }));
  if (f && f.render_job && f.render_job.error && f.state === "rendered") row.append(el("p", { class: "auto-err", text: f.render_job.error }));
  if (f && (f.state === "ready" || f.state === "rendered") && (f.checks || []).length) row.append(el("p", { class: "auto-look", text: "Look at: " + f.checks.join("; ") + "." }));
  return row;
}
function autoFinalTab(r) {
  const box = el("div", { class: "auto-finals" });
  const versions = r.shorts.flatMap((s) => s.versions.map((v) => [s, v]));
  const left = versions.filter(([, v]) => !((r.finals || {})[v.id] || {}).state);
  box.append(el("div", { class: "auto-fin-bar" },
    el("span", { class: "note", text: "Check a version in Edit first. Then its Final makes itself: tall picture, camera, captions, sound and song." }),
    btn("Final settings", { icon: "sliders", cls: "sm ghost", title: "Your own defaults: levels, fades, the strip, the camera, captions", onclick: finalDefaults })));
  for (const [s, v] of versions) box.append(finalRow(r, s, v));
  if (!versions.length) box.append(el("p", { class: "hint", text: "No version yet. They appear here when Edit is done." }));
  void left;
  return box;
}
function watchFinal(name, file, f, full, approve) {
  const p = miniPlayer(mediaUrl(file));
  p.classList.add("tall");
  return dialogBox(name, [p, el("p", { class: "note", text: full ? "The finished video, in full quality. It is also in Exports." : "A small, quick preview. The approved video is made in full quality." }),
    (f.checks || []).length ? el("p", { class: "auto-look", text: "Look at: " + f.checks.join("; ") + "." }) : null].filter(Boolean),
  approve && f.state === "ready" ? [["Not yet", null, "ghost"], ["Approve and make it", () => { approve(); return true; }, "primary"]] : [["Close", null, "primary"]]);
}

// ------------------------------------------------------------------ starting one: the song and the part of it
async function finalStart(r, v, old) {
  const st = { song: null, info: null, part: null, auto: true };
  const box = el("div", { class: "song-box" });
  const audio = new Audio();
  audio.preload = "none";
  const len = v.length || 90;
  const draw = () => {
    box.replaceChildren();
    if (!st.song) {
      box.append(el("div", { class: "song-none" }, icon("music"), el("span", { class: "t" }, el("b", { text: "No song" }), el("small", { text: "Only the movie's own sound. Add a song if you want one." })),
        btn("Choose a song", { icon: "plus", cls: "sm", onclick: pick })));
      return;
    }
    const i = st.info;
    box.append(el("div", { class: "song-none" }, icon("music"),
      el("span", { class: "t" }, el("b", { class: "ellip", text: st.song.name }), el("small", { class: "num", text: i ? mss(i.duration) + (i.tempo ? " · " + Math.round(i.tempo) + " beats a minute" : "") : "Listening to it…" })),
      btn("Change", { cls: "sm ghost", onclick: pick }), btn("", { icon: "x", cls: "sm ghost", title: "No song", onclick: () => { audio.pause(); st.song = st.info = st.part = null; draw(); } })));
    if (!i) { box.append(el("div", { class: "prog going" }, el("i"))); return; }
    const short = i.duration <= len + 0.5;
    const bars = el("div", { class: "song-bars", title: short ? "" : "Drag to choose the part that plays" });
    const N = 90, lo = Math.min(...i.energy.filter((x) => x > -80), -40), hi = Math.max(...i.energy);
    for (let k = 0; k < N; k++) {
      const e = i.energy.slice(Math.floor(k / N * i.energy.length), Math.max(Math.floor(k / N * i.energy.length) + 1, Math.floor((k + 1) / N * i.energy.length)));
      const h = Math.max(0.06, Math.min(1, ((e.reduce((a, b) => a + b, 0) / e.length) - lo) / Math.max(1, hi - lo)));
      const b = el("i"); b.style.height = Math.round(h * 100) + "%"; bars.append(b);
    }
    const win = el("div", { class: "song-win" });
    const text = el("span", { class: "note num" });
    const paint = () => {
      const [a, b] = st.part;
      win.style.left = a / i.duration * 100 + "%"; win.style.width = (b - a) / i.duration * 100 + "%";
      [...bars.querySelectorAll("i")].forEach((n, k) => n.classList.toggle("on", (k + 0.5) / N * i.duration >= a && (k + 0.5) / N * i.duration <= b));
      text.textContent = short ? "The whole song. It is shorter than the video, so it repeats: one end melts into the next start, on the beat." : mss(a) + " to " + mss(b) + (st.auto ? " · picked by the app: its strongest part" : " · your part");
    };
    bars.append(win);
    if (!short) {
      bars.addEventListener("pointerdown", (e) => {
        const box2 = bars.getBoundingClientRect(), size = st.part[1] - st.part[0];
        const at = (x) => Math.max(0, Math.min(i.duration - size, (x - box2.left) / box2.width * i.duration - grab));
        const t0 = (e.clientX - box2.left) / box2.width * i.duration;
        const grab = t0 >= st.part[0] && t0 <= st.part[1] ? t0 - st.part[0] : size / 2;
        const move = (x) => { const a = at(x); st.part = [a, a + size]; st.auto = false; paint(); };
        bars.setPointerCapture(e.pointerId); move(e.clientX);
        const mv = (ev) => move(ev.clientX), up = () => { bars.removeEventListener("pointermove", mv); bars.removeEventListener("pointerup", up); if (!audio.paused) audio.currentTime = st.part[0]; draw(); };
        bars.addEventListener("pointermove", mv); bars.addEventListener("pointerup", up);
      });
    }
    const play = btn(audio.paused ? "Play this part" : "Pause", { icon: audio.paused ? "play" : "pause", cls: "sm ghost", onclick: () => {
      if (audio.paused) { audio.currentTime = st.part[0]; audio.play().catch(() => toast("This song cannot be played here, but it will be in the video.", true)); } else audio.pause();
      draw();
    } });
    box.append(bars, el("div", { class: "row between" }, text, el("div", { class: "row" }, st.auto || short ? null : btn("Let the app pick", { cls: "sm ghost", onclick: () => { st.part = i.suggest.slice(); st.auto = true; draw(); } }), play)));
    paint();
  };
  const listen = async () => {
    draw();
    try { st.info = await api("/api/auto/song", { method: "POST", json: { file: st.song.id, length: len } }); st.part = st.info.suggest.slice(); st.auto = true; }
    catch (e) { st.song = null; toast(errText(e), true); }
    draw();
  };
  const pick = async () => {
    try { const d = await chooseFile("audio"); if (!d) return; audio.pause(); audio.src = mediaUrl(d.id); st.song = d; st.info = st.part = null; await listen(); }
    catch (e) { toast(errText(e), true); }
  };
  audio.addEventListener("timeupdate", () => { if (st.part && audio.currentTime >= st.part[1]) { audio.pause(); draw(); } });
  draw();
  let preset = "";
  try { preset = (await api("/api/auto/final/defaults")).current; } catch (e) { /* shown when it starts */ }
  const go = await dialogBox("Make the Final", [
    el("p", { class: "hint", text: v.name + ", " + mss(v.length) + " long." }), box,
    el("p", { class: "note", text: "Everything else comes from your settings “" + preset + "”. It makes a quick preview by itself; you watch it and approve before the full video is made." }),
    old && old.project_ok ? el("p", { class: "auto-look", text: "The Final you have now goes to the trash (you can restore it)." }) : null,
  ].filter(Boolean), [["Cancel", null, "ghost"], ["Start", () => true, "primary"]]);
  audio.pause();
  if (!go) return;
  try {
    await api("/api/auto/" + r.id + "/final", { method: "POST", json: { version: v.id, song: st.song ? st.song.id : "", part: st.part && !st.auto ? st.part : null } });
    toast("Started. It goes on by itself, also when you leave this page.");
    await loadAll();
  } catch (e) { toast(errText(e), true); }
}

// ------------------------------------------------------------------ your defaults
const FIN_TABS = {
  Picture: [["strip", "Height of the sharp strip", "%", 20, 100, 1, 100], ["strip_y", "Its place, from the top", "%", 20, 80, 1, 100], ["feather", "Softness of its edges", "", 0, 60, 1, 1],
    ["blur", "Blur of the background", "%", 0, 100, 1, 1], ["lift_dark", "Lift dark shots"], ["even_look", "Even out the brightness"]],
  Camera: [["track", "Follow people and things"], ["follow_who", "Who to follow", [["auto", "Anyone"], ["people", "People"], ["faces", "Faces"], ["biggest", "The biggest"]]],
    ["follow_feel", "How it moves", [["steady", "Calm"], ["lively", "Quick"]]], ["follow_room", "Leave space in front"], ["beats", "Cuts on the song's beat"], ["beat_reach", "How far a cut may move", " s", 0.05, 0.5, 0.05, 1]],
  Sound: [["split", "Separate voices, music, effects"], ["voices", "Voices", "%", 0, 300, 5, 100], ["effects", "Effects (hits, gunshots)", "%", 0, 300, 5, 100], ["movie_music", "The movie's own music", "%", 0, 100, 1, 100],
    ["noise", "Noise removal", [["off", "Off"], ["light", "Light"], ["medium", "Medium"], ["strong", "Strong"]]], ["voice_boost", "Clearer voices"]],
  Song: [["song", "Song loudness", "%", 0, 150, 1, 100], ["song_fade_in", "Fades in over", " s", 0, 10, 0.5, 1], ["song_fade_out", "Fades out over", " s", 0, 10, 0.5, 1], ["crossfade", "When it repeats, blend for", " s", 0.5, 10, 0.5, 1],
    ["duck", "Lower it while people talk"], ["duck_level", "Down to", "%", 0, 100, 5, 100]],
  Captions: [["captions", "Captions"], ["caption_style", "Look", [["plain", "Plain"], ["karaoke", "Word by word"], ["boxed", "In a box"]]], ["caption_size", "Size", [["small", "Small"], ["medium", "Medium"], ["large", "Large"]]], ["caption_height", "Height above the bottom", "%", 0, 60, 1, 1]],
};
async function finalDefaults() {
  let d;
  try { d = await api("/api/auto/final/defaults"); } catch (e) { toast(errText(e), true); return; }
  let tab = "Picture";
  const body = el("div", { class: "fd" });
  const cur = () => d.presets[d.current];
  const draw = () => {
    body.replaceChildren();
    const names = Object.keys(d.presets);
    body.append(el("div", { class: "fd-top" },
      names.length > 1 ? segmented(names.map((n) => [n, n]), d.current, (v) => { d.current = v; draw(); }) : el("b", { text: d.current }),
      btn("", { icon: "more", cls: "sm ghost", title: "Copy, rename, reset or delete these settings", onclick: (e) => menuAt(e.currentTarget, [
        ["Save as a new set", "copy", async () => { const n = await askText("Name of the new set", d.current + " 2"); if (!n) return; d.presets[n] = Object.assign({}, cur()); d.current = n; draw(); }],
        ["Rename", "edit", async () => { const n = await askText("New name", d.current); if (!n || n === d.current) return; d.presets = Object.fromEntries(Object.entries(d.presets).map(([k, v]) => [k === d.current ? n : k, v])); d.current = n; draw(); }],
        ["Back to the app's own values", "restore", () => { d.presets[d.current] = Object.assign({}, d.factory); draw(); }],
        names.length > 1 ? ["Delete this set", "trash", () => { delete d.presets[d.current]; d.current = Object.keys(d.presets)[0]; draw(); }] : null].filter(Boolean)) })));
    body.append(segmented(Object.keys(FIN_TABS).map((t) => [t, t]), tab, (t) => { tab = t; draw(); }));
    const card = el("div", { class: "fd-card" });
    for (const [key, name, kind, lo, hi, step, times] of FIN_TABS[tab]) {
      const v = cur()[key];
      if (kind === undefined) card.append(el("div", { class: "fd-row" }, el("span", { text: name }), segmented([["on", "On"], ["off", "Off"]], v ? "on" : "off", (x) => { cur()[key] = x === "on"; })));
      else if (Array.isArray(kind)) card.append(el("div", { class: "fd-row" }, el("span", { text: name }), segmented(kind, v, (x) => { cur()[key] = x; })));
      else {
        const show = el("b", { class: "num" });
        const r = el("input", { type: "range", class: "rng", min: String(lo), max: String(hi), step: String(step), value: String(v * times), "aria-label": name });
        const paint = () => { show.textContent = (Math.round(parseFloat(r.value) * 100) / 100) + kind; paintRange(r); };
        r.addEventListener("input", () => { cur()[key] = parseFloat(r.value) / times; paint(); });
        card.append(el("div", { class: "fd-row" }, el("span", { text: name }), r, show)); paint();
      }
    }
    if (tab === "Picture") card.append(el("div", { class: "fd-row" }, el("span", { text: "Copy the look of one of my shorts" }), btn("Choose a short", { icon: "film", cls: "sm ghost", onclick: async (e) => {
      const b = e.currentTarget;
      try { const f = await chooseFile("video"); if (!f) return; b.disabled = true; const s = await api("/api/auto/final/style", { method: "POST", json: { file: f.id } }); Object.assign(cur(), s.style); toast("Copied: strip height, place and edges."); draw(); }
      catch (er) { b.disabled = false; toast(errText(er), true); }
    } })));
    body.append(card);
  };
  draw();
  const ok = await dialogBox("Final settings", [el("p", { class: "hint", text: "Used by every new Final that Automation makes. The normal Final page keeps its own settings." }), body], [["Cancel", null, "ghost"], ["Save", () => true, "primary"]], (_done, dlg) => dlg.classList.add("mid"));
  if (!ok) return;
  try { await api("/api/auto/final/defaults", { method: "POST", json: { current: d.current, presets: d.presets } }); toast("Saved. The next Final uses “" + d.current + "”."); } catch (e) { toast(errText(e), true); }
}
