"""1.40.7, in a real browser: Finish the sentences. Sections cut in the middle of real speech get just long enough to
finish it (and start where the sentence starts); a removed piece next to them gives way; Ctrl + Z undoes it."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

SPEECH = Path(__file__).resolve().parents[1] / "data" / "speech_silero.flac"


@pytest.fixture(scope="module")
def talk_id(live, tmp_path_factory):
    pytest.importorskip("onnxruntime")
    from editforge.core.ffmpeg import get_tools
    p = tmp_path_factory.mktemp("talk") / "Talking.mp4"
    subprocess.run([get_tools().ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x305070:s=320x180:r=25:d=30", "-i", str(SPEECH),
                    "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", str(p)], check=True)
    return live.upload(str(p))


def open_with_pieces(live, page, fid, name):
    pid = live.call("POST", "/api/projects", {"source": fid, "name": name, "interval": 0})["project"]["id"]
    page.goto(f"{live.base}/edit?p={pid}")
    page.wait_for_function("() => typeof S !== 'undefined' && S.proj && S.info && document.querySelector('#laneV > *')", timeout=30000)
    # like after Odd / Even: kept, removed, kept, removed ...
    page.evaluate("""() => { change(() => { S.proj.pieces = [[0, 1, 0], [1, 3.5, 1], [3.5, 8, 0], [8, 10, 1], [10, 12, 0], [12, 30, 1]].map(([a, b, off]) =>
        fixPiece(Object.assign(clone(S.proj.pieces[0]), { start: a, end: b, off: !!off }))); S.sel.clear(); }); }""")
    return pid


def pieces(page):
    return page.evaluate("() => cur().map((p) => [p.start, p.end, !!p.off])")


def test_finish_the_sentences_in_edit(live, page, talk_id):
    pid = open_with_pieces(live, page, talk_id, "Talk")
    page.click("details[data-sec=talk] summary")
    page.wait_for_selector("#talkBtn", state="visible")
    before = pieces(page)
    page.click("#talkBtn")
    page.wait_for_function("() => /made longer|No section/.test(document.getElementById('talkNote').textContent)", timeout=60000)
    after = pieces(page)
    note = page.inner_text("#talkNote")
    assert "made longer" in note and "Ctrl + Z" in note, note
    (a0, b0, _), (a1, b1, off1), (a2, b2, _), (a3, b3, off3), (a4, b4, _), _ = after
    assert 1.95 < b0 < 2.45 and a0 == 0                       # finished the first sentence
    assert off1 and abs(a1 - b0) < 0.01                        # the removed piece after it gives way
    assert 2.4 < a2 < 2.8 and b2 == 8                          # started where the sentence starts; 8 s is in a quiet
    assert abs(b1 - a2) < 0.01                                 # the removed piece before it gives way too
    assert 9.0 < a4 < 9.45 and 13.0 < b4 < 13.8                # both ends of the third
    assert off3 and abs(b3 - a4) < 0.01
    # the export plan sees the longer sections
    page.evaluate("() => saveNow()")
    page.wait_for_timeout(300)
    saved = [(p["start"], p["end"]) for p in live.call("GET", f"/api/projects/{pid}")["project"]["pieces"] if not p["off"]]
    assert abs(saved[0][1] - b0) < 1e-3 and abs(saved[2][0] - a4) < 1e-3
    # Ctrl + Z: as before
    page.keyboard.press("Control+z")
    assert pieces(page) == before
    assert page.errors == []


def test_only_the_ends_and_the_chosen_sections(live, page, talk_id):
    open_with_pieces(live, page, talk_id, "Talk ends")
    page.click("details[data-sec=talk] summary")
    page.click("#talkStarts button:has-text('Only the ends')")
    page.locator("#laneV .clipb").nth(2).click()                 # the third kept section only
    page.locator("#laneV .clipb").nth(2).click(button="right")
    page.click(".menu.ctx [role=menuitem]:has-text('Finish the sentence here')")
    page.wait_for_function("() => /made longer|No section/.test(document.getElementById('talkNote').textContent)", timeout=60000)
    (a0, b0, _), _, (a2, b2, _), _, (a4, b4, _), _ = pieces(page)
    assert (a0, b0) == (0, 1) and (a2, b2) == (3.5, 8)        # the others were not touched
    assert a4 == 10 and 13.0 < b4 < 13.8                       # only its end
    page.evaluate("() => { try { localStorage.removeItem('ef.talkStarts'); } catch (e) {} }")
    assert page.errors == []


def test_a_video_without_sound_says_so(live, page, tmp_path):
    from editforge.core.ffmpeg import get_tools
    p = tmp_path / "Silent.mp4"
    subprocess.run([get_tools().ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=320x180:r=25:d=4", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(p)], check=True)
    fid = live.upload(str(p))
    live.call("POST", "/api/projects", {"source": fid, "name": "Silent", "interval": 0})
    pid = live.call("POST", "/api/projects", {"source": fid, "name": "Silent", "interval": 0})["project"]["id"]
    page.goto(f"{live.base}/edit?p={pid}")
    page.wait_for_function("() => typeof S !== 'undefined' && S.proj && S.info && document.querySelector('#laneV > *')", timeout=30000)
    page.click("details[data-sec=talk] summary")
    page.click("#talkBtn")
    page.wait_for_selector(".toast:has-text('no sound')")
    assert page.errors == []
