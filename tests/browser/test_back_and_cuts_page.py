"""1.50.0, in a real browser: Back returns to the very place, Final goes back to Edit, small cuts from the right-click menu."""

from __future__ import annotations

from test_improve_page import improve, open_with_pieces, pieces, talk_id  # noqa: F401 - the talking video is the same one


def ready(page):
    page.wait_for_function("() => typeof S !== 'undefined' && S.proj && S.info && document.querySelector('#laneV > *')", timeout=30000)


def project(live, src, name, **more):
    pid = live.call("POST", "/api/projects", {"source": src, "name": name, "interval": 5})["project"]["id"]
    if more:
        live.state.edit_project(pid, **more)
    return pid


def test_back_goes_to_the_page_before_as_you_left_it(live, page, talk_id):
    one, two = project(live, talk_id, "Trail one"), project(live, talk_id, "Trail two")
    page.goto(f"{live.base}/?phase=edit")
    page.wait_for_selector("#grid > *")
    page.fill("#search", "Trail")
    page.wait_for_timeout(200)
    page.evaluate("(p) => { location.href = '/edit?p=' + p; }", one)
    page.wait_for_url(f"**/edit?p={one}"); ready(page)
    page.evaluate("() => seek(7)")
    page.wait_for_timeout(200)
    page.evaluate("(p) => { location.href = '/edit?p=' + p; }", two)               # from one edit straight to another
    page.wait_for_url(f"**/edit?p={two}"); ready(page)
    page.click("#backBtn")
    page.wait_for_url(f"**/edit?p={one}"); ready(page)
    page.wait_for_function("() => Math.abs(S.t - 7) < 0.1")                         # the first one, at the same moment
    page.keyboard.press("Alt+ArrowLeft")
    page.wait_for_selector("#grid")
    page.wait_for_function("() => typeof H !== 'undefined' && H.phase === 'edit' && document.querySelector('#search').value === 'Trail'")
    assert page.errors == []


def test_a_project_that_moved_or_is_gone_is_never_a_trap_for_back(live, page, talk_id):
    pid = project(live, talk_id, "Moved")
    page.goto(f"{live.base}/?phase=final")
    page.wait_for_selector("#grid")
    page.goto(f"{live.base}/final?p={pid}")                                         # it is an Edit project: the page sends itself on
    page.wait_for_url(f"**/edit?p={pid}"); ready(page)
    page.click("#backBtn")
    page.wait_for_function("() => typeof H !== 'undefined' && H.phase === 'final'")
    assert page.errors == []


def test_final_goes_back_to_edit_and_forth_with_the_new_cuts(live, page, talk_id):
    pid = project(live, talk_id, "Round trip")
    fid = live.call("POST", f"/api/projects/{pid}/to-final", {})["project"]["id"]
    page.goto(f"{live.base}/final?p={fid}"); ready(page)
    page.evaluate("() => { change(() => { S.proj.pieces[0].volume = 2; S.proj.pieces.splice(1, 1); }); }")
    page.click("#backEditBtn")
    page.click(".dialog button:has-text('The cuts from here')")
    page.wait_for_url(f"**/edit?p={pid}"); ready(page)
    page.wait_for_function("() => S.undo.length === 1")
    now = pieces(page)
    assert len(now) == len(live.call("GET", f"/api/projects/{fid}")["project"]["pieces"])
    page.keyboard.press("Control+z")
    assert len(pieces(page)) == len(now) + 1                                        # the cuts from before are one undo away
    page.evaluate("() => { change(() => { S.proj.pieces = S.proj.pieces.slice(0, 2); }); }")
    page.click("#secFinal")
    page.click(".dialog button:has-text('Use the new cuts in it')")
    page.wait_for_url(f"**/final?p={fid}"); ready(page)
    page.wait_for_function("() => kept().length === 2")
    assert page.evaluate("() => S.proj.pieces[0].volume") == 2                       # what was set in Final stays
    assert page.errors == []


def test_an_edit_that_is_gone_is_made_again_from_the_final(live, talk_id):
    pid = project(live, talk_id, "Gone")
    fid = live.call("POST", f"/api/projects/{pid}/to-final", {})["project"]["id"]
    live.state.edit_project(pid, trashed=1.0)
    assert live.call("POST", f"/api/projects/{fid}/back-to-edit", {}) == {"id": pid, "name": "Gone", "restored": True, "made": False}
    live.state.project_path(pid).unlink()
    r = live.call("POST", f"/api/projects/{fid}/back-to-edit", {})
    assert r["made"] and live.call("GET", f"/api/projects/{r['id']}")["project"]["stage"] == "edit"
    assert live.call("GET", f"/api/projects/{fid}")["project"]["stage"] == "final"


def menu(page, first, then=None):
    page.locator("#laneV .clipb").first.click()
    page.keyboard.press("Control+a")
    page.locator("#laneV .clipb").first.click(button="right")
    if then:
        page.hover(f".menu.ctx [role=menuitem]:has-text('{first}')")
        page.click(f".menu.ctx.sub [role=menuitem]:has-text('{then}')")
    else:
        page.click(f".menu.ctx [role=menuitem]:has-text('{first}')")


def test_the_cut_pattern_cuts_and_is_remembered(live, page, talk_id):
    open_with_pieces(live, page, talk_id, "Pattern")
    before = pieces(page)
    menu(page, "Cut in a pattern", "Cut now")
    page.wait_for_function("(n) => cur().length > n", arg=len(before))
    on = [(b - a) for a, b, off in pieces(page) if not off]
    assert max(on) <= 0.83 and min(on) >= 0.19
    page.keyboard.press("Control+z")
    assert pieces(page) == before
    menu(page, "Cut in a pattern", "Change the pattern")
    page.locator(".dialog .input.num").nth(0).fill("1")
    page.click(".dialog .seg button:has-text('Seconds')")
    page.locator(".dialog .input.num").nth(1).fill("0.25")
    page.click(".dialog button:has-text('Only save the numbers')")
    page.wait_for_timeout(300)
    assert live.call("GET", "/api/cut-pattern")["pattern"] == {"keep": 1.0, "cut": 0.25, "unit": "s"}
    page.reload(); ready(page)
    page.locator("#laneV .clipb").first.click(button="right")
    page.hover(".menu.ctx [role=menuitem]:has-text('Cut in a pattern')")
    assert "keep 1 s, cut 0.25 s" in page.inner_text(".menu.ctx.sub")
    live.call("POST", "/api/cut-pattern", {"keep": 0.5, "cut": 3, "unit": "frames"})
    assert page.errors == []


def test_micro_pauses_come_out_and_undo_brings_them_back(live, page, talk_id):
    open_with_pieces(live, page, talk_id, "Pauses")
    before = pieces(page)
    menu(page, "Remove micro pauses")
    page.wait_for_function("() => [...document.querySelectorAll('.toast')].some((t) => /taken out|No micro pauses/.test(t.innerText))", timeout=60000)
    after = pieces(page)
    said = " ".join(page.locator(".toast").all_inner_texts())
    if "taken out" in said:
        assert sum(b - a for a, b, o in after if not o) < sum(b - a for a, b, o in before if not o)
        page.keyboard.press("Control+z")
    assert pieces(page) == before
    assert page.errors == []


def test_a_scene_can_be_played_before_you_choose(live, talk_id):
    r = live.call("POST", "/api/auto/scene", {"file": talk_id, "start": 2.0, "end": 6.0})
    assert r["seconds"] == 4.0 and not r["cut"]
    from editforge.core.media import probe_media
    info = probe_media(live.state.resolve_input(r["file"]))
    assert abs(info.duration - 4.0) < 0.2 and info.has_video and info.has_audio
    assert live.call("POST", "/api/auto/scene", {"file": talk_id, "start": 2.0, "end": 6.0})["file"] == r["file"]
