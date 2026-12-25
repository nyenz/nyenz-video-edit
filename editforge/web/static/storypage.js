"use strict";
/* The story plan of an automation: what the app read about the movie and where, which part of the plot each clip is, who
   matters, the moments and lines that must stay (all of it yours to change), and why every piece of a version is there. */
const PLAN_UI = { open: {}, short: {}, changes: {}, data: {}, runs: {} };       // run id -> folded out?, which short, your changes (kept while the page redraws)
const JOBS = { opening: "Opening", "build-up": "Build-up", "epic moment": "Epic moment", clash: "Clash", reaction: "Reaction", story: "Story", ending: "Ending", pace: "Pace" };
const planChange = (rid, n) => { const all = PLAN_UI.changes[rid] || (PLAN_UI.changes[rid] = {}); return all[n] || (all[n] = {}); };
const planTouched = (rid) => Object.values(PLAN_UI.changes[rid] || {}).some((c) => Object.keys(c).length);
const planNow = (r, n, key, id, was) => { const c = ((PLAN_UI.changes[r.id] || {})[n] || {})[key]; return c && id in c ? c[id] : was; };

function planRedraw(r) {
  const old = document.querySelector('.plan-box[data-run="' + r.id + '"]');
  const now = autoPlan(PLAN_UI.runs[r.id] || r);
  if (old && now) old.replaceWith(now);
}
/** The whole plan is asked for when the fold is open, and again when the run has moved on. */
async function planLoad(r) {
  const mark = r.state + JSON.stringify(r.story), had = PLAN_UI.data[r.id];
  if (had && had.mark === mark) return;
  const mine = PLAN_UI.data[r.id] = { mark, know: had && had.know, plans: had ? had.plans : null, error: "" };
  try { Object.assign(mine, await api("/api/auto/" + r.id + "/story")); } catch (e) { mine.error = errText(e); }
  if (PLAN_UI.data[r.id] === mine && !document.querySelector(".plan-body input:focus")) planRedraw(r);
}
/** The fold on an automation's card. Null while there is nothing to show yet. */
function autoPlan(r) {
  const st = r.story;
  if (r.trashed || !st) return null;
  PLAN_UI.runs[r.id] = r;
  const open = PLAN_UI.open[r.id] === undefined ? r.state === "review" && st.guess > 0 : PLAN_UI.open[r.id];      // the app asks where the clip is: shown at once
  const known = st.known, good = st.read, missed = st.missed;
  const box = el("div", { class: "plan-box", "data-run": r.id });
  const head = el("button", { type: "button", class: "auto-fold" + (open ? " on" : ""), "aria-expanded": String(open), title: open ? "Hide the story plan" : "What the app knows about the movie, and what it wants to keep" },
    el("span", { class: "auto-dot " + (known ? "ok" : "run") }, icon(known ? "check" : "warn", "s")),
    el("span", { class: "t" }, el("b", { text: "Story plan" }),
      el("small", { text: (known ? "Read in " + good + " place" + (good === 1 ? "" : "s") + (missed ? ", " + missed + " gave nothing" : "") : "The movie is not known: judged by the clip itself")
        + (st.planned ? " · " + (st.keep ? st.keep + " moment" + (st.keep === 1 ? "" : "s") + " and lines that count more" : "no special moments") : "") + (st.guess ? " · where it is in the plot is a guess" : "") + (planTouched(r.id) ? " · changed by you" : "") })),
    icon("chev", "s"));
  head.addEventListener("click", () => { PLAN_UI.open[r.id] = !open; planRedraw(r); });
  box.append(head);
  if (!open) return box;
  planLoad(r);
  const got = PLAN_UI.data[r.id];
  const body = el("div", { class: "plan-body" });
  if (got.error || !got.plans) {
    body.append(got.error ? el("p", { class: "auto-err", text: got.error }) : el("div", { class: "prog going" }, el("i")));
    box.append(body); return box;
  }
  const plans = got.plans, k = got.know;
  r = Object.assign({}, r, { know: k });
  if (k) body.append(planPlaces(k));
  const n = Math.min(PLAN_UI.short[r.id] || 1, Math.max(1, plans.length));
  if (plans.length > 1) body.append(segmented(plans.map((_p, i) => [String(i + 1), "Short " + (i + 1)]), String(n), (v) => { PLAN_UI.short[r.id] = +v; planRedraw(r); }));
  const p = plans[n - 1];
  if (p) body.append(planClip(r, p, n));
  const can = !["running", "waiting"].includes(r.state);
  if (p && planTouched(r.id)) body.append(el("div", { class: "row end plan-go" },
    btn("Undo my changes", { cls: "sm ghost", onclick: () => { delete PLAN_UI.changes[r.id]; planRedraw(r); } }),
    r.state === "review" ? el("span", { class: "note", text: "Used when you press Go on with these." })
      : can ? btn("Run again with these changes", { icon: "restore", cls: "sm primary", onclick: () => planAgain(r) }) : null));
  box.append(body);
  return box;
}
async function planAgain(r) {
  try {
    await api("/api/auto/" + r.id + "/again", { method: "POST", json: { plan: PLAN_UI.changes[r.id] } });
    delete PLAN_UI.changes[r.id];
    toast("Started again with your story plan. This one stays as it is.");
    await loadAll();
  } catch (e) { toast(errText(e), true); }
}
function planPlaces(k) {
  const row = el("div", { class: "plan-places" });
  for (const p of k.places) row.append(el("div", { class: "plan-place" + (p.ok && p.got !== false ? " ok" : p.ok ? " none" : "") }, icon(p.ok && p.got !== false ? "check" : p.ok ? "x" : "warn", "s"),
    el("span", { class: "t" }, el("b", { text: p.name }), el("small", { text: p.note || (p.ok ? "Read" : "Nothing found") }))));
  return el("div", { class: "plan-sec" }, el("h4", { text: "Where it read about the movie" }), row, k.line ? el("p", { class: "note", text: k.line }) : null);
}
function planClip(r, p, n) {
  const can = !["running", "waiting"].includes(r.state), out = el("div", { class: "plan-clip" });
  const sw = (key, id, was, label) => {
    const on = planNow(r, n, key, id, was);
    const b = el("input", { type: "checkbox", class: "sw", "aria-label": label }); b.checked = on; b.disabled = !can;
    b.addEventListener("change", () => { const c = planChange(r.id, n); (c[key] || (c[key] = {}))[id] = b.checked; planRedraw(r); });
    return b;
  };
  const from = ((PLAN_UI.changes[r.id] || {})[n] || {}).from;
  // where in the plot
  const where = el("div", { class: "plan-sec" }, el("div", { class: "row between" }, el("h4", { text: "Where it is in the plot" }),
    can && r.know && r.know.plot.length ? el("div", { class: "row" }, p.guess && from === undefined ? btn("Yes, it is here", { icon: "check", cls: "sm", onclick: () => { planChange(r.id, n).from = p.where[0]; planRedraw(r); } }) : null,
      btn(p.where[0] < 0 ? "Choose the place" : "Not here?", { icon: "edit", cls: "sm ghost", onclick: () => planPick(r, p, n) })) : null));
  if (from !== undefined && r.know) where.append(el("p", { class: "plan-say", text: r.know.plot.slice(from, from + 2).join(" ") }), el("p", { class: "note", text: "Chosen by you. Its moments are looked for when it runs with this." }));
  else {
    if (p.passage.length) where.append(p.before ? el("p", { class: "plan-say far", text: p.before }) : "", el("p", { class: "plan-say", text: p.passage.join(" ") }), p.after ? el("p", { class: "plan-say far", text: p.after }) : "");
    if (p.note) where.append(el("p", { class: "note warn", text: p.note }));
    else if (p.lined) where.append(el("p", { class: "note", text: "Found by laying the whole movie next to its plot." }));
  }
  out.append(where);
  // who matters
  if (p.who.length) {
    const g = el("div", { class: "plan-who" });
    for (const w of p.who) {
      const main = planNow(r, n, "who", w.name, w.main);
      g.append(el("div", { class: "plan-one" + (main ? " on" : "") },
        w.pic ? el("img", { alt: "", src: w.pic }) : el("span", { class: "ph", text: w.name.slice(0, 1) }),
        el("span", { class: "t" }, el("b", { class: "ellip", text: w.name }),
          el("small", { class: "ellip", text: (w.actor && w.actor !== w.name ? w.actor + " · " : "") + ({ face: "seen (matched by face)", seen: "seen in " + Math.round(w.seen * 100) + " % of the looks", plot: "named in the plot", named: "named by someone" }[w.how] || "") })),
        el("label", { class: "swl" }, el("small", { text: main ? "Main" : "Side" }), sw("who", w.name, w.main, w.name + ": a main character"))));
    }
    out.append(el("div", { class: "plan-sec" }, el("h4", { text: "Who matters" }), g));
  }
  // the moments and the lines
  const rows = el("div", { class: "plan-moments" });
  const row = (key, i, x, text, small) => rows.append(el("div", { class: "plan-moment" + (planNow(r, n, key, String(i), x.on) ? "" : " off") },
    el("img", { class: "thumb", alt: "", loading: "lazy", src: thumbUrl(p.file, (x.span[0] + x.span[1]) / 2) }),
    el("span", { class: "t" }, el("b", { text }), el("small", { class: "num", text: mss(x.span[0]) + " · " + small })), sw(key, String(i), x.on, text)));
  if (from === undefined) p.moments.forEach((m, i) => row("moments", i, m, m.text[0].toUpperCase() + m.text.slice(1), (m.heard ? "they talk about it" : "seen in the picture") + (m.places > 1 ? ", told in " + m.places + " places" : "")));
  p.lines.forEach((l, i) => row("lines", i, l, "“" + l.text + "”", "a line people remember" + (l.who ? ", " + l.who : "")));
  out.append(el("div", { class: "plan-sec" }, el("h4", { text: "Moments that count more" }), rows.children.length ? rows
    : el("p", { class: "note", text: "None yet. The edit goes by what is said, who is seen and the hits." })));
  return out;
}
/** Choose where in the plot the clip starts: the whole plot, sentence by sentence. */
async function planPick(r, p, n) {
  const list = el("div", { class: "plan-pick" });
  const c = ((PLAN_UI.changes[r.id] || {})[n] || {}).from;
  let at = c === undefined ? p.where[0] : c;
  r.know.plot.forEach((s, i) => {
    const b = el("button", { type: "button", class: "plan-pick-row" + (i === at ? " on" : "") }, el("span", { class: "num", text: String(i + 1) }), el("span", { text: s }));
    b.addEventListener("click", () => { at = i; for (const x of list.children) x.classList.toggle("on", x === b); });
    list.append(b);
  });
  const ok = await dialogBox("Where does this clip start?", [el("p", { class: "hint", text: "Press the sentence that tells what happens at the start of the clip." }), list],
    [["Cancel", null, "ghost"], ["Use this place", () => true, "primary"]], () => setTimeout(() => { const on = list.querySelector(".on"); if (on) list.scrollTop = on.offsetTop - list.offsetTop - 60; }, 30));
  if (!ok || at < 0) return;
  const ch = planChange(r.id, n); delete ch.moments; ch.from = at;
  planRedraw(r);
}
/** What was done to a version's length and what is left to look at: always on the card, not hidden in a hint. */
function versionNotes(s) {
  const out = el("div", { class: "auto-notes" });
  for (const v of s.versions) {
    const n = (s.notes || {})[v.version];
    if (!n || n.length === undefined) continue;
    const say = [];
    if (n.filled) say.push("To reach the length: " + n.filled + ".");
    if (n.issues && n.issues.length) say.push("Look at: " + n.issues.join("; ") + ".");
    if (n.left && n.left.length) say.push("Not in it: " + n.left.join("; ") + ".");
    out.append(el("p", { class: n.issues && n.issues.length ? "warn" : "" }, el("b", { text: v.name.split(" - ").pop() + " " }), el("span", { text: say.join(" ") || "All rules kept." })));
  }
  return out.children.length ? out : null;
}
/** Why every piece of a version is there: its job and the reason, in the order of the short. */
async function showWhy(v) {
  let p;
  try { p = (await api("/api/projects/" + v.id)).project; } catch (e) { toast(errText(e), true); return; }
  const why = p.why || [], pieces = (p.pieces || []).filter((x) => !x.off);
  const list = el("div", { class: "why-list" }), count = {};
  let t = 0;
  for (const x of pieces) {
    const w = whyOf(why, x), job = w ? w[2] : "";
    if (job) count[job] = (count[job] || 0) + (x.end - x.start);
    list.append(el("div", { class: "why-row" }, el("img", { class: "thumb", alt: "", loading: "lazy", src: thumbUrl(p.source, (x.start + x.end) / 2) }),
      el("span", { class: "num", text: mss(t) }), el("span", { class: "why-job j-" + job.replace(/\W/g, "") }, JOBS[job] || "Yours"),
      el("span", { class: "d", text: w ? w[3] : "Changed by you after the app made it." })));
    t += (x.end - x.start) / (x.speed || 1);
  }
  const sum = Object.entries(count).sort((a, b) => b[1] - a[1]).map(([k, s]) => (JOBS[k] || k) + " " + Math.round(s) + " s").join(" · ");
  await dialogBox("Why each piece is in " + v.name.split(" - ").pop(), [el("p", { class: "hint num", text: pieces.length + " pieces, " + mss(t) + ". " + sum }), list],
    [["Close", null, "ghost"], ["Open in Edit", () => { location.href = "/edit?p=" + v.id; return true; }, "primary"]], (_done, dlg) => dlg.classList.add("roomy"));
}
