"""1.45.0, in a real browser: Improve on selected sections (right-click > Improve), and Compare with my edit."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest

SPEECH = Path(__file__).resolve().parents[1] / "data" / "speech_silero.flac"


@pytest.fixture(scope="module")
def talk_id(live, tmp_path_factory):
    pytest.importorskip("onnxruntime")
    from editforge.core.ffmpeg import get_tools
    p = tmp_path_factory.mktemp("improve") / "Talking.mp4"
    subprocess.run([get_tools().ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x305070:s=320x180:r=25:d=30", "-i", str(SPEECH),
                    "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", str(p)], check=True)
    return live.upload(str(p))


def open_with_pieces(live, page, fid, name):
    pid = live.call("POST", "/api/projects", {"source": fid, "name": name, "interval": 0})["project"]["id"]
    page.goto(f"{live.base}/edit?p={pid}")
    page.wait_for_function("() => typeof S !== 'undefined' && S.proj && S.info && document.querySelector('#laneV > *')", timeout=30000)
    page.evaluate("""() => { change(() => { S.proj.pieces = [[0, 1, 0], [1, 3.5, 1], [3.5, 8, 0], [8, 10, 1], [10, 12, 0], [12, 30, 1]].map(([a, b, off]) =>
        fixPiece(Object.assign(clone(S.proj.pieces[0]), { start: a, end: b, off: !!off }))); S.sel.clear(); }); }""")
    return pid


def pieces(page):
    return page.evaluate("() => cur().map((p) => [p.start, p.end, !!p.off])")


def improve(page, label):
    page.locator("#laneV .clipb").first.click()
    page.keyboard.press("Control+a")
    page.locator("#laneV .clipb").first.click(button="right")
    page.hover(".menu.ctx [role=menuitem]:has-text('Improve')")
    page.click(f".menu.ctx.sub [role=menuitem]:has-text('{label}')")


def test_improve_finish_the_words_and_undo(live, page, talk_id):
    open_with_pieces(live, page, talk_id, "Improve")
    before = pieces(page)
    improve(page, "Finish the words")
    page.wait_for_function("(b) => JSON.stringify(cur().map((p) => [p.start, p.end, !!p.off])) !== JSON.stringify(b)", arg=before, timeout=60000)
    after = pieces(page)
    kept_before = sum(b - a for a, b, off in before if not off)
    kept_after = sum(b - a for a, b, off in after if not off)
    assert kept_after > kept_before                                 # sentences cut by the sections were finished
    assert any("Ctrl+Z" in t for t in page.locator(".toast").all_inner_texts())
    page.keyboard.press("Control+z")
    assert pieces(page) == before
    assert page.errors == []


def test_improve_fit_to_seconds(live, page, talk_id):
    open_with_pieces(live, page, talk_id, "Fit")
    improve(page, "Fit to")
    page.wait_for_selector(".dialog input[type=number]")
    page.fill(".dialog input[type=number]", "5")
    page.click(".dialog button:has-text('Fit')")
    page.wait_for_function("() => cur().filter((p) => !p.off).reduce((t, p) => t + p.end - p.start, 0) < 7", timeout=60000)
    kept = sum(b - a for a, b, off in pieces(page) if not off)
    assert 3.0 <= kept <= 5.6
    assert page.errors == []


def test_compare_with_my_edit(live, page, talk_id, tmp_path):
    from editforge.core.ffmpeg import get_tools
    rid = live.call("POST", "/api/auto", {"source": "", "sources": [talk_id], "settings": {"lmin": 15, "lmax": 25, "versions": "odd", "ask": "never", "split": False}})["run"]["id"]
    for _ in range(240):
        run = next(r for r in live.call("GET", "/api/auto")["runs"] if r["id"] == rid)
        if run["state"] not in ("running", "waiting", "review"):
            break
        time.sleep(0.5)
    assert run["state"] == "done", run.get("error")
    mine = tmp_path / "My edit.mp4"                                  # 'my edit': 2..9 s and 14..20 s of the clip
    src = live.state.resolve_input(talk_id)
    subprocess.run([get_tools().ffmpeg, "-v", "error", "-y", "-i", src, "-filter_complex",
                    "[0:v]trim=2:9,setpts=PTS-STARTPTS[v1];[0:a]atrim=2:9,asetpts=PTS-STARTPTS[a1];"
                    "[0:v]trim=14:20,setpts=PTS-STARTPTS[v2];[0:a]atrim=14:20,asetpts=PTS-STARTPTS[a2];"
                    "[v1][a1][v2][a2]concat=n=2:v=1:a=1[v][a]", "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast",
                    "-c:a", "aac", str(mine)], check=True)
    edit_id = live.upload(str(mine))
    page.goto(f"{live.base}/?phase=auto")
    page.evaluate("(id) => { window.chooseFile = async () => ({ id, name: 'My edit.mp4' }); }", edit_id)
    page.locator(".auto-run button", has_text="Compare with my edit").first.click()
    page.wait_for_selector(".auto-compare .auto-cmp-row", timeout=60000)
    run = next(r for r in live.call("GET", "/api/auto")["runs"] if r["id"] == rid)
    res = run["compare"]["results"][0]
    assert run["compare"]["state"] == "done" and 12.0 <= res["yours"] <= 14.0    # 7 s + 6 s of the clip were found
    assert 0 <= res["alike"] <= 100
    assert "% alike" in page.inner_text(".auto-compare")
    assert page.errors == []
