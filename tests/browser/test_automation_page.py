"""Automation, in a real browser: start it from Home, it finds the best parts and makes the Edit versions by itself
(nothing rendered), the projects show under Automation and not in Edit, a version opens in the Edit page, and Delete
sends its projects to the trash of Edit."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest

from editforge.automation import STEPS

SPEECH = Path(__file__).resolve().parents[1] / "data" / "speech_silero.flac"


@pytest.fixture(scope="module")
def film_id(live, tmp_path_factory):
    pytest.importorskip("onnxruntime")
    from editforge.core.ffmpeg import get_tools
    d = tmp_path_factory.mktemp("auto")
    p = d / "The Test Film 2024 1080p.webm"
    # 90 s: talking (blue), quiet (green), talking again (red, then grey); a scene change every 30 s
    subprocess.run([get_tools().ffmpeg, "-v", "error", "-y",
                    "-f", "lavfi", "-i", "color=c=blue:s=320x180:r=25:d=30", "-f", "lavfi", "-i", "color=c=green:s=320x180:r=25:d=30",
                    "-f", "lavfi", "-i", "color=c=red:s=320x180:r=25:d=15", "-f", "lavfi", "-i", "color=c=gray:s=320x180:r=25:d=15",
                    "-i", str(SPEECH), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono",
                    "-filter_complex", "[0][1][2][3]concat=n=4:v=1[v];[4]aresample=48000,aformat=channel_layouts=mono,asplit[s1][s2];"
                    "[5]atrim=0:30[q];[s1][q][s2]concat=n=3:v=0:a=1[a]",
                    "-map", "[v]", "-map", "[a]", "-t", "90", "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8",
                    "-pix_fmt", "yuv420p", "-c:a", "libopus", str(p)], check=True)
    return live.upload(str(p))


def wait_done(live, rid, timeout=240):
    t0 = time.time()
    while time.time() - t0 < timeout:
        runs = {r["id"]: r for r in live.call("GET", "/api/auto")["runs"]}
        if runs[rid]["state"] not in ("running", "waiting"):
            return runs[rid]
        time.sleep(1)
    raise AssertionError("the automation did not finish")


def test_automation_from_home_to_the_edit_page(live, page, film_id):
    page.goto(f"{live.base}/?phase=auto")
    page.wait_for_selector(".phase.on >> text=Automation")
    page.wait_for_selector("text=No automations yet.")
    # New automation: the dialog after the movie is chosen
    page.evaluate("(id) => { newAuto({ id, name: 'The Test Film 2024 1080p.webm' }); }", film_id)     # not awaited: the dialog stays open
    page.wait_for_selector(".dialog >> text=New automation")
    page.locator(".dialog button", has_text="2").first.click()                       # 2 shorts
    page.locator(".dialog button", has_text="1:00–1:20").click()
    page.locator(".dialog button", has_text="Never").click()
    page.locator(".dialog button", has_text="No, quicker").click()                    # (separating the voices takes minutes on a test computer)
    page.locator(".dialog button", has_text="Start").click()
    page.wait_for_selector(".auto-run")
    rid = live.call("GET", "/api/auto")["runs"][0]["id"]
    run = wait_done(live, rid)
    assert run["state"] == "done", run.get("error")
    assert run["settings"] == {"shorts": 2, "lmin": 60, "lmax": 80, "versions": "both", "mode": "movie", "ask": "never", "split": False}
    assert run["name"] == "The Test Film (2024)"                                            # the title and year come from the file name
    assert run["kind"]["type"] in ("action", "horror", "comedy", "drama", "mixed")
    assert [s["key"] for s in run["steps"]] == [k for k, _n, _w in STEPS["movie"]]
    assert [s["state"] for s in run["steps"]] == ["done"] * len(STEPS["movie"])
    assert run["shorts"] and all(len(s["versions"]) == 2 for s in run["shorts"])
    # the page shows it as ready, with every step ticked, without a reload
    page.wait_for_selector(".auto-run .pill >> text=Ready to check", timeout=15000)
    page.locator(".auto-run .auto-fold:not(.plan-box .auto-fold)").first.click()                                            # the steps are folded: open them
    assert page.locator(".auto-lines li.done").count() == len(STEPS["movie"])
    page.locator(".auto-run .auto-fold:not(.plan-box .auto-fold)").first.click()
    assert page.locator(".auto-lines").count() == 0
    page.wait_for_selector(".auto-movie")                                              # what the movie was recognised as (or not)
    # the quiet middle (30..60 s) is left out of every version
    for s in run["shorts"]:
        for v in s["versions"]:
            proj = live.call("GET", f"/api/projects/{v['id']}")["project"]
            quiet = sum(max(0, min(p["end"], 60) - max(p["start"], 30)) for p in proj["pieces"] if not p["off"])
            assert quiet < 2.5, (v["name"], quiet)
            assert proj.get("stage") == "edit" and proj.get("rule", {}).get("scenes") and proj["rule"].get("thin")
    # nothing was rendered
    assert not any(j for j in live.state.store.list(200) if j.get("options", {}).get("project_id") in {v["id"] for s in run["shorts"] for v in s["versions"]})
    # they are not in the Edit list
    page.click(".phase >> text=Edit")
    names = page.locator("#grid").inner_text()
    assert "The Test Film" not in names
    # a version opens in the Edit page with its sections
    page.click(".phase >> text=Automation")
    page.locator(".auto-short button", has_text="Odd").first.click()
    page.wait_for_function("() => typeof S !== 'undefined' && S.proj && S.info && document.querySelector('#laneV > *')", timeout=30000)
    assert page.evaluate("() => S.proj.pieces.filter((p) => !p.off).length") >= 3
    assert not page.errors, page.errors


def test_stop_again_and_delete(live, page, film_id):
    rid = live.call("POST", "/api/auto", {"source": film_id, "settings": {"shorts": 1, "lmin": 45, "lmax": 60, "versions": "odd", "ask": "never", "split": False}})["run"]["id"]
    live.call("POST", f"/api/auto/{rid}/stop", {})
    run = wait_done(live, rid)
    assert run["state"] == "stopped" and run["error"]
    new = live.call("POST", f"/api/auto/{rid}/again", {})["run"]["id"]
    run = wait_done(live, new)
    assert run["state"] == "done" and len(run["shorts"][0]["versions"]) == 1
    made = [run["shorts"][0]["clip"]] + [v["id"] for v in run["shorts"][0]["versions"]]
    page.goto(f"{live.base}/?phase=auto")
    page.wait_for_selector(".auto-run")
    n = page.locator(".auto-run").count()
    card = page.locator(".auto-run", has_text="Odd only").filter(has_text="Ready to check").first
    card.locator("button[title^='Move to the trash']").click()
    page.wait_for_function("(n) => document.querySelectorAll('.auto-run').length === n - 1", arg=n)
    projs = {p["id"]: p for p in live.call("GET", "/api/projects")["projects"]}
    for pid in made:                                                   # trashed with the run, still the run's (not in Edit)
        assert projs[pid]["trashed"] and projs[pid]["auto"] == new
    # Edit's 'Empty trash' leaves them alone
    live.call("POST", "/api/trash/empty", {})
    projs = {p["id"]: p for p in live.call("GET", "/api/projects")["projects"]}
    assert all(pid in projs for pid in made)
    # the Automation trash: Restore brings the run and its projects back
    page.click("#trashBtn")
    page.wait_for_selector(".auto-run >> text=Restore")
    page.locator(".auto-run button", has_text="Restore").first.click()
    page.wait_for_function("() => !H.trash || !document.querySelector('.auto-run')", timeout=10000)
    page.wait_for_function("(id) => H.runs.some((r) => r.id === id && !r.trashed)", arg=new)
    projs = {p["id"]: p for p in live.call("GET", "/api/projects")["projects"]}
    assert all(not projs[pid]["trashed"] for pid in made)
    run = next(r for r in live.call("GET", "/api/auto")["runs"] if r["id"] == new)
    assert len(run["shorts"][0]["versions"]) == 1                      # it shows its versions again
    # Delete forever: the run goes, its projects wait in the trash of Edit
    live.call("POST", f"/api/auto/{new}/delete", {})
    page.goto(f"{live.base}/?phase=auto")
    page.click("#trashBtn")
    page.locator(".auto-run", has_text="Odd only").locator("button", has_text="Delete forever").first.click()
    page.locator(".dialog button", has_text="Delete forever").click()
    page.wait_for_function("(id) => !H.runs.some((r) => r.id === id)", arg=new)
    projs = {p["id"]: p for p in live.call("GET", "/api/projects")["projects"]}
    for pid in made:
        assert projs[pid]["trashed"] and not projs[pid]["auto"]
    assert not page.errors, page.errors


def test_activity_lists_a_working_automation_with_stop(live, page, film_id):
    rid = live.call("POST", "/api/auto", {"source": film_id, "settings": {"shorts": 1, "lmin": 45, "lmax": 60, "ask": "never", "split": False}})["run"]["id"]
    try:
        items = []
        for _ in range(40):
            items = [i for i in live.call("GET", "/api/activity")["items"] if i["kind"] == "auto"]
            if items:
                break
            time.sleep(0.1)
        assert items and items[0]["link"] == "/?phase=auto"
        if items[0]["state"] in ("running", "queued"):
            assert items[0]["stop"] == f"/api/auto/{rid}/stop"
    finally:
        live.call("POST", f"/api/auto/{rid}/stop", {})
        wait_done(live, rid)


def test_from_my_own_clips(live, page, film_id):
    """New automation -> My clips -> tick clips (one added 'from the computer') -> each clip becomes one short."""
    page.goto(f"{live.base}/?phase=auto")
    page.wait_for_selector("#create")
    page.evaluate("(id) => { window.chooseFile = async () => ({ id, name: 'My clip.webm', duration: 90, has_video: true, has_audio: true }); }", film_id)
    page.click("#create")
    page.locator(".auto-how-b", has_text="My clips").click()
    page.wait_for_selector(".dialog >> text=Choose your clips")
    page.locator(".dialog button", has_text="Add a video from my computer").click()
    page.wait_for_selector(".auto-pick-row.on")
    assert "1 chosen" in page.locator(".dialog").inner_text()
    page.locator(".dialog button", has_text="Next").click()
    page.wait_for_selector(".dialog >> text=Length of each")
    assert page.locator(".dialog >> text=How many shorts").count() == 0          # one short per clip
    page.locator(".dialog button", has_text="1:00–1:20").click()
    page.locator(".dialog button", has_text="Never").click()
    page.locator(".dialog button", has_text="No, quicker").click()                    # (separating the voices takes minutes on a test computer)
    page.locator(".dialog button", has_text="Start").click()
    page.wait_for_function("() => H.runs.length && H.runs[0].settings.mode === 'clips'", timeout=15000)
    rid = live.call("GET", "/api/auto")["runs"][0]["id"]
    run = wait_done(live, rid)
    assert run["state"] == "done", run.get("error")
    assert [s["key"] for s in run["steps"]] == [k for k, _n, _w in STEPS["clips"]]
    assert len(run["shorts"]) == 1 and run["shorts"][0]["start"] == 0 and len(run["shorts"][0]["versions"]) == 2
    for v in run["shorts"][0]["versions"]:
        assert v["length"] <= 80.01
    page.wait_for_selector(".auto-short >> text=Your clip")
    assert not page.errors, page.errors


def test_progress_shows_percent_and_time_left(live, page):
    page.goto(f"{live.base}/?phase=auto")
    page.wait_for_selector("#create")
    txt = page.evaluate("""() => autoCard({ id: "aaaaaaaaaaaa", name: "X", movie: "x.mkv", state: "running", overall: 0.4237, eta: 250, error: "",
        settings: { mode: "movie", shorts: 3, lmin: 90, lmax: 120, versions: "both" }, shorts: [],
        steps: [{ key: "listen", name: "Listen to the movie", state: "done", progress: 1, note: "" },
                { key: "scenes", name: "Find the scenes in the best parts", state: "running", progress: 0.512, note: "" }] }).innerText""")
    assert "42" in txt and "about 4 min left" in txt and "Find the scenes in the best parts" in txt and "Step 2 of 2 · 51" in txt and "1:30–2:00" in txt
    assert not page.errors, page.errors


def test_activity_can_stop_finding_scenes_and_pause_a_light_copy(live, film_id):
    src = live.state.resolve_input(film_id)
    live.state.scenes.stop(src)
    live.state.scenes.start(src, 90.0, True)
    items = [i for i in live.call("GET", "/api/activity")["items"] if i["kind"] == "scenes" and i["state"] in ("running", "queued")]
    if items:                                                        # (a 90 s video can be done before we look)
        assert items[0]["stop"].startswith("/api/activity/stop/scenes/")
        assert live.call("POST", items[0]["stop"], {})["stopped"] is True
        assert live.state.scenes.status(src)["state"] != "running"
    assert live.call("POST", "/api/activity/stop/copy/nothing-here.480p.mp4", {})["stopped"] is False


def test_give_the_movie_its_name(live, page, film_id, monkeypatch):
    """A run that did not recognise its movie: 'Give its name' looks it up (Wikipedia faked here) and shows it."""
    from editforge.analysis import movietype
    rid = live.call("POST", "/api/auto", {"source": film_id, "settings": {"shorts": 1, "lmin": 45, "lmax": 60, "versions": "odd", "ask": "never", "split": False}})["run"]["id"]
    wait_done(live, rid)
    asked = []

    def fake(title, year, timeout=8.0):
        asked.append((title, year))
        return {"type": "action", "how": "wikipedia", "page": "Riddick (film)", "line": "Riddick is a 2013 science fiction action film"}
    monkeypatch.setattr(movietype, "lookup", fake)
    page.goto(f"{live.base}/?phase=auto")
    card = page.locator(".auto-run").filter(has=page.locator(".auto-movie")).first
    card.locator(".auto-movie button").click()
    page.locator(".dialog input").fill("Riddick 2013")
    page.locator(".dialog button", has_text="Look it up").click()
    page.wait_for_selector(".auto-movie.known >> text=Recognised: Riddick (film)")
    assert asked == [("Riddick", 2013)]
    run = next(r for r in live.call("GET", "/api/auto")["runs"] if r["id"] == rid)
    assert run["name"] == "Riddick" and run["kind"]["type"] == "action"
    assert not page.errors, page.errors


def test_the_app_asks_you_about_scenes(live, page, film_id):
    """Ask: always -> the run waits with the scenes shown; your Skip is used; 'Go on' finishes it."""
    rid = live.call("POST", "/api/auto", {"source": film_id, "settings": {"shorts": 1, "lmin": 45, "lmax": 60, "versions": "odd", "ask": "always", "split": False}})["run"]["id"]
    for _ in range(240):
        run = next(r for r in live.call("GET", "/api/auto")["runs"] if r["id"] == rid)
        if run["state"] != "running" and run["state"] != "waiting":
            break
        time.sleep(0.5)
    assert run["state"] == "review" and run["review"]["rows"]
    assert any(i["kind"] == "auto" and "your choices" in i["what"] for i in live.call("GET", "/api/activity")["items"])
    page.goto(f"{live.base}/?phase=auto")
    page.wait_for_selector(".auto-review .auto-rev")
    assert page.locator(".auto-run .pill", has_text="Needs you").count() == 1
    first = run["review"]["rows"][0]
    page.locator(".auto-rev").first.locator("button", has_text="Skip").click()
    page.locator(".auto-review button", has_text="Go on with these").click()
    run = wait_done(live, rid)
    assert run["review"]["choices"][first["id"]] == "skip"
    if len(run["review"]["rows"]) == 1:                                  # the whole film was one scene: no empty short, and it says why
        assert run["state"] == "failed" and "Every scene was skipped" in run["error"] and not run["shorts"]
        return
    assert run["state"] == "done", run.get("error")
    v = run["shorts"][0]["versions"][0]
    proj = live.call("GET", f"/api/projects/{v['id']}")["project"]
    kept = sum(max(0, min(p["end"], first["end"]) - max(p["start"], first["start"])) for p in proj["pieces"] if not p["off"])
    assert kept < 0.05                                                  # the scene you skipped is not in it
    assert not page.errors, page.errors


def test_final_makes_itself_waits_for_yes_and_renders(live, page, film_id):
    """The whole of Automation's Final in the browser: Final tab, Make Final, a preview, Approve, the full video."""
    rid = live.call("POST", "/api/auto", {"source": film_id, "settings": {"shorts": 1, "lmin": 15, "lmax": 25, "versions": "odd", "ask": "never", "split": False}})["run"]["id"]
    run = wait_done(live, rid)
    assert run["state"] == "done", run.get("error")
    vid = run["shorts"][0]["versions"][0]["id"]
    page.goto(f"{live.base}/?phase=auto")
    page.wait_for_selector(".auto-run")
    page.evaluate("(id) => { AUTO_UI.tab[id] = 'final'; render(); }", rid)
    # the settings open, every tab, and save
    page.locator("button", has_text="Final settings").first.click()
    for tab in ("Camera", "Sound", "Song", "Captions", "Picture"):
        page.locator(".fd button", has_text=tab).first.click()
        assert page.locator(".fd-row").count() >= 3
    page.locator(".dialog button", has_text="Save").last.click()
    page.wait_for_selector(".toast >> text=Saved")
    page.locator(".auto-fin button", has_text="Make Final").first.click()
    page.wait_for_selector(".dialog >> text=No song")
    page.locator(".dialog button", has_text="Start").last.click()

    def fin():
        return next(r for r in live.call("GET", "/api/auto")["runs"] if r["id"] == rid)["finals"].get(vid) or {}
    t0 = time.time()
    while fin().get("state") in (None, "running", "waiting") and time.time() - t0 < 600:
        time.sleep(1)
    f = fin()
    assert f["state"] == "ready", (f.get("state"), f.get("error"))
    assert all(s["state"] == "done" for s in f["steps"]), [(s["key"], s["state"]) for s in f["steps"]]
    assert not (f.get("render_job") or {}).get("status")                                    # nothing in full quality before you say yes
    page.wait_for_selector(".auto-fin button:has-text('Approve')", timeout=15000)
    page.locator(".auto-fin button", has_text="Watch the preview").first.click()
    page.wait_for_selector(".dialog video")
    page.locator(".dialog button", has_text="Approve and make it").click()
    t0 = time.time()
    while (fin().get("render_job") or {}).get("status") not in ("done", "failed") and time.time() - t0 < 600:       # (4K, on a slow test computer)
        time.sleep(1)
    rj = fin()["render_job"]
    assert rj["status"] == "done" and rj["file"], rj
    page.wait_for_selector(".auto-fin >> text=Finished", timeout=15000)
    out = live.state.resolve_input(rj["file"]) if not str(rj["file"]).startswith("/") else rj["file"]
    from editforge.core.media import probe_media
    m = probe_media(str(out))
    assert m.height > m.width and abs(m.duration - run["shorts"][0]["versions"][0]["length"]) < 1.0
    # it is Automation's: not in the normal Final list
    page.click(".phase >> text=Final")
    page.wait_for_timeout(500)
    assert page.evaluate("() => itemsOf('final').filter((p) => !p.job && p.auto).length") == 0
    assert page.locator(".pcard", has_text="Odd - Final").filter(has_text="Project").count() == 0
    assert not page.errors, page.errors
