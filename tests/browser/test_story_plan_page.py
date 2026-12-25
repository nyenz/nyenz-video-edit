"""1.51.0, in a real browser: the story plan can be read and changed, the reasons are shown, and the length is told before and after."""

from __future__ import annotations

from test_automation_page import film_id, wait_done  # noqa: F401 - the same small film

PLOT = ["Leo trains his men in the hills.", "A messenger demands earth and water, and Leo kicks him into a well.", "The first wave attacks the pass.", "Leo falls."]
KNOW = {"title": "Iron Gate", "line": "Iron Gate is a 2006 war film.", "plot_from": "Wikipedia", "plot": PLOT, "quotes": 1, "people": [{"name": "Leo", "actor": "Gerard Hill", "places": 2}],
        "places": [{"name": "Wikipedia", "ok": True, "note": "plot, 2 characters", "url": ""}, {"name": "Wikiquote", "ok": False, "note": "no page for it", "url": ""}]}


def plan(file, **kw):
    return dict({"file": file, "title": "Iron Gate", "where": [1, 2], "sure": 3.0, "guess": False, "lined": False, "note": "", "at": [0, 90], "passage": PLOT[1:3],
                 "before": PLOT[0], "after": PLOT[3],
                 "who": [{"name": "Leo", "actor": "Gerard Hill", "told": 0.9, "face": 0, "how": "face", "main": True, "places": 2, "pic": "", "seen": 0.5},
                         {"name": "Messenger", "actor": "", "told": 0.2, "face": -1, "how": "plot", "main": False, "places": 1, "pic": "", "seen": 0}],
                 "moments": [{"text": "a man kicks a man into a well", "span": [5, 7], "score": 3.0, "heard": False, "on": True, "places": 2}],
                 "lines": [{"text": "This is our gate!", "who": "Leo", "span": [8, 9], "famous": True, "on": True}]}, **kw)


def test_read_the_plan_change_it_and_run_again(live, page, film_id):
    rid = live.call("POST", "/api/auto", {"source": film_id, "settings": {"shorts": 1, "lmin": 45, "lmax": 60, "versions": "odd", "ask": "never", "split": False}})["run"]["id"]
    run = wait_done(live, rid)
    assert run["state"] == "done", run.get("error")
    live.state.auto._update(rid, know=KNOW, plans=[plan(film_id)])
    listed = next(r for r in live.call("GET", "/api/auto")["runs"] if r["id"] == rid)
    assert "know" not in listed and "plans" not in listed and listed["story"]["keep"] == 2 and listed["story"]["missed"] == 1
    page.goto(f"{live.base}/?phase=auto")
    box = page.locator(f'.plan-box[data-run="{rid}"]')
    assert "Read in 1 place, 1 gave nothing" in box.inner_text()                       # a place that failed is said, also when folded
    box.locator(".auto-fold").click()
    box.locator(".plan-clip").wait_for()
    txt = box.inner_text()
    for want in ("no page for it", "kicks him into a well", "Gerard Hill", "A man kicks a man into a well", "This is our gate!", "told in 2 places"):
        assert want in txt, want
    # change it: another main character, a moment off, another place in the plot
    box.locator(".plan-one", has_text="Messenger").locator("input").click()
    page.wait_for_selector(".plan-one.on >> text=Messenger")
    box.locator(".plan-moment", has_text="This is our gate").locator("input").click()
    page.wait_for_selector(".plan-moment.off >> text=This is our gate")
    box.locator("button", has_text="Not here?").click()
    page.locator(".plan-pick-row", has_text="Leo falls").click()
    page.locator(".dialog button", has_text="Use this place").click()
    page.wait_for_selector(".plan-box >> text=Chosen by you")
    box.locator("button", has_text="Run again with these changes").click()
    page.wait_for_function("(id) => H.runs.length && H.runs[0].id !== id", arg=rid)
    new = live.call("GET", "/api/auto")["runs"][0]
    assert new["changes"] == {"1": {"from": 3, "who": {"Messenger": True}, "lines": {"0": False}}}
    live.call("POST", f"/api/auto/{new['id']}/stop", {})
    wait_done(live, new["id"])
    # why each piece is there: in Automation ...
    page.goto(f"{live.base}/?phase=auto")
    card = page.locator(".auto-run").filter(has=page.locator(f'.plan-box[data-run="{rid}"]'))
    if card.locator(".auto-tabs button", has_text="Edit").count():
        card.locator(".auto-tabs button", has_text="Edit").click()
    assert "All rules kept" in card.locator(".auto-notes").inner_text() or "Look at" in card.locator(".auto-notes").inner_text() or "To reach" in card.locator(".auto-notes").inner_text()
    card.locator("button", has_text="Why").first.click()
    page.wait_for_selector(".why-row")
    vid = run["shorts"][0]["versions"][0]["id"]
    kept = [p for p in live.call("GET", f"/api/projects/{vid}")["project"]["pieces"] if not p["off"]]
    assert page.locator(".why-row").count() == len(kept) and page.locator(".why-job >> text=Opening").count() == 1
    # ... and on the Edit page, for the piece you press
    page.locator(".dialog button", has_text="Open in Edit").click()
    page.wait_for_url(f"**/edit?p={vid}")
    page.wait_for_function("() => typeof S !== 'undefined' && S.proj && S.info && document.querySelector('#laneV > *')", timeout=30000)
    page.evaluate("() => { S.sel = new Set([kept()[0].id !== undefined ? kept()[0] : kept()[0]]); renderInspector(); }")
    page.wait_for_selector(".why-box >> text=Opening")
    # saving an edit keeps the reasons
    page.evaluate("() => change(() => { S.proj.pieces[1].volume = 1.5; })")
    page.wait_for_timeout(1500)
    assert live.call("GET", f"/api/projects/{vid}")["project"]["why"]
    assert not page.errors, page.errors


def test_a_guess_is_asked_about_and_not_used_before(live, page, film_id):
    rid = live.call("POST", "/api/auto", {"source": film_id, "settings": {"shorts": 1, "lmin": 45, "lmax": 60, "versions": "odd", "ask": "never", "split": False}})["run"]["id"]
    assert wait_done(live, rid)["state"] == "done"
    guess = plan(film_id, guess=True, note="This is a guess: choose the right place in the plot, and the moments of it are used.")
    guess["moments"][0]["on"] = False
    live.state.auto._update(rid, state="review", know=KNOW, plans=[guess], review={"rows": [], "place": [1], "asked": 0, "plan": ""})
    page.goto(f"{live.base}/?phase=auto")
    box = page.locator(f'.plan-box[data-run="{rid}"]')
    box.locator(".plan-clip").wait_for()                                               # open by itself: the app asks
    assert "is a guess" in box.inner_text() and box.locator(".plan-moment.off").count() == 1
    assert "Is this the right place in the plot?" in page.locator(".auto-run").first.inner_text()
    box.locator("button", has_text="Yes, it is here").click()
    page.wait_for_selector(".plan-box >> text=Chosen by you")
    assert page.evaluate("(id) => PLAN_UI.changes[id][1].from", rid) == 1
    live.state.auto._update(rid, state="done")
    assert not page.errors, page.errors


def test_the_length_is_told_before_it_starts(live, page):
    page.goto(f"{live.base}/?phase=auto")
    page.wait_for_selector("#create")
    page.evaluate("() => { localStorage.removeItem('ef.auto'); autoSettings('clips', '2 clips', [240, 150]); }")
    page.wait_for_selector(".auto-expect")
    txt = page.locator(".auto-expect").inner_text()
    assert "a 4:00 clip gives 1:26 to 1:40" in txt and "a 2:30 clip gives 0:54 to 1:05" in txt and "1 of them is shorter than you asked" in txt
    page.locator(".dialog button", has_text="1:00–1:20").click()
    assert "shorter than you asked" not in page.locator(".auto-expect").inner_text() and "1:00" in page.locator(".auto-expect").inner_text()
    assert not page.errors, page.errors
