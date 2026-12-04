"""Click-through crawler: every page, every visible button, tab, chip, toggle, menu item and sub-menu item.

For each page it loads a fresh copy, lists everything that can be clicked, then for each one: reload, click it, and
if a menu or window opened, click each of ITS items too (on fresh reloads). Right-click menus of the timeline rows are
crawled the same way. A finding is any of:
  * a JavaScript error, an unhandled promise rejection, a console error
  * a server answer 500 or more
  * an error message (toast) that is not one of the app's normal, friendly answers
  * an element that is visible but outside the window, or a pop-up cut off by the window edge

Run:  python tests/fuzz/crawl_ui.py [--pages home,clips,edit,final,studio] [--max 400]
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("EDITFORGE_NO_DOWNLOAD", "1")
os.environ.setdefault("EDITFORGE_NO_REVEAL", "1")

CLICKABLE = ("button:visible, [role=tab]:visible, [role=menuitem]:visible, summary:visible, .chip:visible, "
             "a[href]:visible, label.switch:visible, input[type=checkbox]:visible, input[type=range]:visible, select:visible")
# normal answers of the app (asking, saying something is not possible yet), not faults
FRIENDLY = re.compile(r"first|choose|pick|select|nothing|no |not |empty|already|need|only|can't|cannot|type|add|press|set an|open|"
                      r"at least|too |must|wait|try again in a moment|locked|older step", re.I)


def describe(page, h) -> str:
    try:
        return page.evaluate("""(e) => {
          const t = (e.getAttribute('aria-label') || e.title || e.innerText || e.value || e.id || e.className || e.tagName).toString().replace(/\\s+/g, ' ').trim();
          return e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + ' "' + t.slice(0, 50) + '"';
        }""", h)
    except Exception:
        return "?"


class Crawler:
    def __init__(self, base, browser, out):
        self.base, self.browser, self.out = base, browser, out
        self.findings = []

    def fresh(self, url, ready):
        ctx = self.browser.new_context(viewport={"width": 1366, "height": 768}, accept_downloads=True)
        page = ctx.new_page()
        page.errs = []
        page.on("pageerror", lambda e: page.errs.append("JS error: " + str(e)[:300]))
        page.on("console", lambda m: page.errs.append("console: " + m.text[:300]) if m.type == "error" and "Failed to load resource" not in m.text else None)
        # /api/update answers 501 when the app is not installed (a test run): that is expected here
        page.on("response", lambda r: page.errs.append(f"server {r.status}: {r.url[-90:]}") if r.status >= 500 and "/api/update" not in r.url and "/reveal" not in r.url else None)
        page.on("dialog", lambda d: (page.errs.append("native dialog: " + d.message[:100]), d.dismiss()))
        page.goto(self.base + url)
        page.wait_for_function(ready, timeout=30000)
        page.wait_for_timeout(400)
        page.evaluate("""() => { window.__toasts = []; new MutationObserver((ms) => { for (const m of ms) for (const n of m.addedNodes)
          if (n.nodeType === 1 && (n.classList.contains('toast') || n.querySelector && n.querySelector('.toast'))) window.__toasts.push({ bad: n.classList.contains('bad') || n.classList.contains('err'), text: n.innerText.slice(0, 200) }); })
          .observe(document.body, { childList: true, subtree: true }); }""")
        return ctx, page

    def check(self, page, where):
        out = list(page.errs)
        try:
            for t in page.evaluate("() => window.__toasts || []"):
                if t["bad"] and not FRIENDLY.search(t["text"]):
                    out.append("error message: " + t["text"])
            cut = page.evaluate("""() => { const W = innerWidth, H = innerHeight, bad = [];
              for (const m of document.querySelectorAll('.menu, .dialog, .pop, .dropdown, [role=menu], [role=dialog]')) {
                const r = m.getBoundingClientRect(); if (!r.width || getComputedStyle(m).visibility === 'hidden') continue;
                if (r.left < -1 || r.top < -1 || r.right > W + 1 || r.bottom > H + 1) bad.push((m.className || m.tagName) + ' ' + [r.left, r.top, r.right, r.bottom].map(Math.round).join(','));
              } return bad; }""")
            out += ["cut off: " + c for c in cut]
        except Exception as exc:
            out.append("page gone: " + str(exc)[:120])
        for x in out:
            self.findings.append({"where": where, "what": x})
            print("   !!", where, "::", x[:300], flush=True)
        page.errs.clear()
        try:
            page.evaluate("() => { window.__toasts = []; }")
        except Exception:
            pass

    def handles(self, page, scope=None):
        root = page.locator(scope) if scope else page
        hs = []
        for el in root.locator(CLICKABLE).element_handles():
            try:
                if el.is_visible() and el.is_enabled():
                    hs.append(el)
            except Exception:
                pass
        return hs

    def click_index(self, url, ready, idx, where, depth=0, scope=None, right=None, setup=None):
        ctx, page = self.fresh(url, ready)
        try:
            if setup:
                setup(page)
            if right:
                right(page)
                page.wait_for_timeout(250)
            hs = self.handles(page, scope)
            if idx >= len(hs):
                return []
            h = hs[idx]
            name = describe(page, h)
            label = f"{where} > {name}"
            print(" " * depth + "click", label, flush=True)
            before = page.url
            try:
                tag = h.evaluate("e => e.tagName + '|' + (e.type || '')")
                if tag.startswith("INPUT|range"):
                    h.evaluate("e => { e.value = e.max; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); }")
                elif tag.startswith("SELECT"):
                    h.evaluate("e => { if (e.options.length > 1) { e.selectedIndex = e.options.length - 1; e.dispatchEvent(new Event('change', { bubbles: true })); } }")
                else:
                    h.click(timeout=3000)
            except Exception as exc:
                self.findings.append({"where": label, "what": "could not click: " + str(exc).splitlines()[0][:200]})
            page.wait_for_timeout(700)
            self.check(page, label)
            # something new opened (menu, window, drawer): crawl it, one level
            opened = None
            for sel in (".menu.ctx", ".dialog", "#exportsDrawer", ".pop", "[role=menu]"):
                if page.locator(sel + ":visible").count():
                    opened = sel + ":visible"
                    break
            n = len(self.handles(page, opened)) if (opened and depth < 1 and page.url == before) else 0
            return [(label, opened, n, name)]
        finally:
            ctx.close()

    def crawl(self, url, ready, where, limit, right=None, scope=None, setup=None):
        ctx, page = self.fresh(url, ready)
        if setup:
            setup(page)
        if right:
            right(page)
            page.wait_for_timeout(250)
        n = len(self.handles(page, scope))
        self.check(page, where + " (open)")
        ctx.close()
        print(f"== {where}: {n} things to click", flush=True)
        for i in range(min(n, limit)):
            try:
                res = self.click_index(url, ready, i, where, 0, scope, right, setup)
            except Exception:
                self.findings.append({"where": f"{where} #{i}", "what": "crawler: " + traceback.format_exc()[-300:]})
                continue
            for label, opened, m, name in res:
                if not opened or not m:
                    continue
                # the items of what opened: reopen it on a fresh page each time
                def opener(page, i=i, scope=scope, right=right, setup=setup):
                    if setup:
                        setup(page)
                    if right:
                        right(page)
                        page.wait_for_timeout(250)
                    self.handles(page, scope)[i].click(timeout=3000)
                    page.wait_for_timeout(500)
                for j in range(min(m, 40)):
                    try:
                        self.click_index(url, ready, j, label, 1, opened, opener)
                    except Exception:
                        self.findings.append({"where": f"{label} #{j}", "what": "crawler: " + traceback.format_exc()[-300:]})
            with open(self.out, "w") as fh:
                json.dump(self.findings, fh, indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", default="home,clips,edit,final,studio")
    ap.add_argument("--skip", default="")
    ap.add_argument("--max", type=int, default=400)
    ap.add_argument("--work", default=str(ROOT.parent / "work" / "crawl"))
    a = ap.parse_args()
    work = Path(a.work)
    home = work / "home"
    os.environ["EDITFORGE_HOME"] = str(home)
    from playwright.sync_api import sync_playwright
    from editforge.web.server import make_server
    from test_web_workshop import Client
    from tools.make_samples import run
    work.mkdir(parents=True, exist_ok=True)
    movie = work / "movie.webm"
    if not movie.exists():
        run(["-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25:duration=40", "-f", "lavfi", "-i", "sine=frequency=440:duration=40",
             "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-g", "25", "-pix_fmt", "yuv420p", "-c:a", "libopus", "-shortest", str(movie)])
    song = work / "song.mp3"
    if not song.exists():
        run(["-f", "lavfi", "-i", "sine=frequency=880:duration=60", "-c:a", "libmp3lame", str(song)])
    srv, state = make_server("127.0.0.1", 0, home=home)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    c = Client(state.port, state.token)
    base = f"http://127.0.0.1:{state.port}"
    mid = c.upload(str(movie))
    sid = c.upload(str(song))
    state.chooser = lambda kind, start: str(song) if kind == "audio" else str(movie)
    # something to see on every page
    cid = c.json("POST", "/api/clipsets", {"source": mid, "name": "Crawl movie"})[1]["clipset"]["id"]
    cs = c.json("GET", f"/api/clipsets/{cid}")[1]["clipset"]
    c.json("PUT", f"/api/clipsets/{cid}", dict(cs, clips=[{"name": "A", "parts": [{"start": 1, "end": 4}]}, {"name": "B", "parts": [{"start": 10, "end": 14}]}]))
    pages = {}
    for stage in ("edit", "final", "studio"):
        p = c.json("POST", "/api/projects", {"source": mid, "interval": 2 if stage == "edit" else 0, "stage": stage, "name": f"Crawl {stage}"})[1]["project"]
        body = dict(p, texts=[{"text": "Hello", "start": 1, "end": 3}],
                    settings=dict(p["settings"], layers=[{"file": sid, "volume": 0.5}], markers=[{"t": 2, "note": "m"}]))
        if stage != "edit":
            body["pieces"] = [{"start": i * 4, "end": i * 4 + 4} for i in range(8)]
        c.json("PUT", f"/api/projects/{p['id']}", body)
        pages[stage] = p["id"]
    c.json("POST", f"/api/projects/{pages['final']}/render", {"preview": True})
    ready_ed = "() => typeof S !== 'undefined' && S.proj && S.info && document.querySelector('#laneV .clipb')"
    targets = {
        "home": ("/", "() => document.querySelector('.phase')"),
        "clips": (f"/clips?c={cid}", "() => typeof C !== 'undefined' && C.info && document.querySelector('#stripAll img')"),
        "edit": (f"/edit?p={pages['edit']}", ready_ed),
        "final": (f"/final?p={pages['final']}", ready_ed),
        "studio": (f"/studio?p={pages['studio']}", ready_ed),
    }
    out = work / "crawl-findings.json"
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        cr = Crawler(base, br, str(out))
        for name in a.pages.split(","):
            url, ready = targets[name]
            if f"{name}:top" not in a.skip:
                cr.crawl(url, ready, name, a.max)
            if name in ("final", "studio", "edit"):
                # every side tab, with every section opened, and the right panel with a piece chosen
                tabs = ["sound", "frame", "text"] + (["cut"] if name == "studio" else [])
                for tab in (tabs if name != "edit" else [None]):
                    def setup(page, tab=tab):
                        page.evaluate("""(t) => { if (t) openPanel(t); for (const d of document.querySelectorAll('#left details, #right details')) d.open = true; }""", tab)
                        page.wait_for_timeout(200)
                    scope = f"#left section[data-for={tab}]" if tab else "#left"
                    cr.crawl(url, ready, f"{name} tab {tab or 'left'}", a.max, setup=setup, scope=scope)
                def pick(page):
                    page.evaluate("""() => { const p = kept()[1] || kept()[0]; S.sel = new Set([p]); refreshAll({ keepVideo: true });
                      for (const d of document.querySelectorAll('#right details')) d.open = true; }""")
                    page.wait_for_timeout(200)
                cr.crawl(url, ready, f"{name} piece chosen", a.max, setup=pick, scope="#right")
            if name in ("edit", "final", "studio", "clips"):
                # right-click menus on the timeline rows
                for row in ("#laneV .clipb", "#laneM .mrow", ".lane-item.music", "#laneT .txt", ".lane-head"):
                    def right(page, row=row):
                        page.wait_for_timeout(600)
                        loc = page.locator(row).first
                        if loc.count():
                            loc.scroll_into_view_if_needed()
                            loc.click(button="right")
                            page.wait_for_timeout(300)
                    cr.crawl(url, ready, f"{name} right-click {row}", 80, right=right, scope=".menu.ctx")
        br.close()
    print(f"FINDINGS {len(cr.findings)} -> {out}")
    state.manager.shutdown()
    state.previews.shutdown()


if __name__ == "__main__":
    main()
