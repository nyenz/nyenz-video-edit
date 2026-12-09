"""1.39, Final in a real browser: tracking in a tall shape (Format: Tracking) and with a frame (Picture: Track every
section). A stop sign moves from left to right; the detector knows stop signs, so the view must follow it."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from editforge.analysis import subjects as SU

MODEL = Path.home() / ".editforge" / "models" / SU.MODEL["name"]
pytestmark = pytest.mark.skipif(not MODEL.is_file(), reason="the tracking model is not on this computer")


@pytest.fixture(scope="module")
def stop_id(live, tmp_path_factory):
    pytest.importorskip("PIL.Image")
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from test_tracking import _stop_sign_video
    models = Path(live.state.home) / "models"
    models.mkdir(parents=True, exist_ok=True)
    if not (models / SU.MODEL["name"]).exists():
        shutil.copyfile(MODEL, models / SU.MODEL["name"])
    p = tmp_path_factory.mktemp("stop") / "Moving stop sign.mp4"
    _stop_sign_video(p)
    return live.upload(str(p))


def open_final(live, page, fid, name):
    pid = live.call("POST", "/api/projects", {"source": fid, "name": name, "stage": "final", "interval": 0})["project"]["id"]
    page.goto(f"{live.base}/final?p={pid}")
    page.wait_for_function("() => typeof S !== 'undefined' && S.proj && S.info && document.querySelector('#laneV .clipb')", timeout=30000)
    return pid


def test_a_tracking_shape_follows_in_the_player(live, page, stop_id):
    pid = open_final(live, page, stop_id, "Track shape")
    page.click(".ftabs button[data-panel=frame]")
    page.evaluate("() => { document.getElementById('shapeCards').closest('details').open = true; setShape('vertical', 'follow'); }")
    page.wait_for_selector("#shapeFill .follow-box")
    assert "Tracking is on in the shape below" in page.inner_text("#trackPanel")
    page.wait_for_function("() => S.subj && S.subj.state === 'done'", timeout=120000)
    assert "Ready" in page.inner_text("#followNote")
    path = page.evaluate("() => S.subj.paths[0]")
    assert path[0][1] < 0.35 and path[-1][1] > 0.6
    # the player's view slides with it
    page.evaluate("() => { seek(0.3); }")
    page.wait_for_timeout(300)
    page.evaluate("() => followView(active(), V.seg.p)")
    left = float(page.evaluate("() => parseFloat(active().style.objectPosition)"))
    page.evaluate("() => { seek(5.6); }")
    page.wait_for_timeout(300)
    page.evaluate("() => { active().currentTime = 5.6; followView(active(), V.seg.p); }")
    right = float(page.evaluate("() => parseFloat(active().style.objectPosition)"))
    assert left < 30 and right > 60, (left, right)
    page.click("#shapeFill .follow-box .seg button:has-text('Lively')")
    page.evaluate("() => saveNow()")
    st = live.call("GET", f"/api/projects/{pid}")["project"]["settings"]
    assert st["shape"] == "vertical_follow" and st["follow_feel"] == "lively"
    assert page.errors == []


def test_track_every_section_with_a_frame(live, page, stop_id):
    pid = open_final(live, page, stop_id, "Track frame")
    page.click(".ftabs button[data-panel=frame]")
    page.click("#trackPanel button:has-text('Make it 9:16 and track')")
    page.wait_for_function("() => kept()[0].place && kept()[0].place.track && kept()[0].place.track.auto", timeout=120000)
    tr = page.evaluate("() => kept()[0].place.track")
    assert tr["path"][0][1] > 0.5 and tr["path"][-1][1] < -0.5        # the picture moves right, then left, so the sign stays in the middle
    assert page.evaluate("() => Frame.full(S.proj.settings.frame).scale") > 3   # zoomed to fill the tall frame
    page.evaluate("() => saveNow()")
    saved = live.call("GET", f"/api/projects/{pid}")["project"]["pieces"][0]["place"]["track"]
    assert saved["auto"] is True and len(saved["path"]) >= 2
    page.wait_for_selector("#trackPanel .follow-box button:has-text('Track again')")
    assert "1 of 1" in page.inner_text("#trackPanel .follow-box")
    assert page.errors == []


def test_tracking_off_per_section_and_your_own_shift(live, page, stop_id):
    """1.40.7: a section can have tracking off (Track every section leaves it), Track here again turns it back on, and
    a drag after tracking stays as your own shift when you track again. Where you put the frame is sent along."""
    open_final(live, page, stop_id, "Track off")
    page.click(".ftabs button[data-panel=frame]")
    page.click("#trackPanel button:has-text('Make it 9:16 and track')")
    page.wait_for_function("() => kept()[0].place && kept()[0].place.track && kept()[0].place.track.auto", timeout=120000)
    first = page.evaluate("() => kept()[0].place.track.path")
    # your own shift: drag the frame a little, track again: the path is the same, your shift stays
    page.evaluate("() => { change(() => { kept()[0].place = Object.assign({}, kept()[0].place, { x: kept()[0].place.x + 0.1 }); }, { keepVideo: true }); }")
    page.evaluate("async () => { await autoTrackFrame(); }")
    page.wait_for_timeout(500)
    again = page.evaluate("() => kept()[0].place")
    assert abs(again["track"]["path"][0][1] - first[0][1]) < 0.02
    assert abs(again["x"] - again["track"]["base"] - 0.1) < 0.01
    page.evaluate("() => saveNow()")
    page.wait_for_timeout(300)
    saved = live.call("GET", f"/api/projects/{page.evaluate('() => S.id')}")["project"]["pieces"][0]["place"]
    assert abs(saved["track"]["base"] - again["track"]["base"]) < 1e-3
    # the frame's place is sent to the server
    hints = page.evaluate("() => trackHints()")
    assert hints[0] is not None and 0 <= hints[0] <= 1
    # tracking off for this section: kept where it is, and Track every section leaves it
    page.locator("#laneV .clipb").first.click(button="right")
    page.click(".menu.ctx [role=menuitem]:has-text('Tracking off for this section')")
    pl = page.evaluate("() => kept()[0].place")
    assert pl.get("notrack") is True and "track" not in pl
    page.evaluate("async () => { await autoTrackFrame(); }")
    page.wait_for_timeout(500)
    assert "track" not in page.evaluate("() => kept()[0].place")
    assert "1 off" in page.inner_text("#trackPanel .follow-box")
    # and back on
    page.locator("#laneV .clipb").first.click(button="right")
    page.click(".menu.ctx [role=menuitem]:has-text('Track here again')")
    page.wait_for_function("() => kept()[0].place.track && kept()[0].place.track.auto", timeout=60000)
    assert not page.evaluate("() => kept()[0].place.notrack")
    assert page.errors == []


def _two_signs_video(path, seconds=6):
    """A big stop sign standing still on the right, a small one walking right on the left."""
    import math
    import subprocess
    from PIL import Image, ImageDraw
    from editforge.core.ffmpeg import get_tools
    W, H = 640, 360
    d = Path(path).parent / "frames2"
    d.mkdir(exist_ok=True)
    small = []
    for i in range(int(seconds * 10)):
        img = Image.new("RGB", (W, H), (120, 160, 200))
        g = ImageDraw.Draw(img)
        for cx, cy, r in ((520, 170, 85), (70 + 160 * i / (seconds * 10 - 1), 200, 45)):
            g.polygon([(cx + r * math.cos(math.radians(22.5 + 45 * k)), cy + r * math.sin(math.radians(22.5 + 45 * k))) for k in range(8)], fill=(200, 20, 30))
            g.rectangle((cx - r * 0.66, cy - r * 0.16, cx + r * 0.66, cy + r * 0.16), fill=(255, 255, 255))
            g.rectangle((cx - 5, cy + r, cx + 5, H), fill=(90, 90, 90))
        small.append((70 + 160 * i / (seconds * 10 - 1)) / W)
        img.save(d / f"{i:04d}.png")
    subprocess.run([get_tools().ffmpeg, "-v", "error", "-y", "-framerate", "10", "-i", str(d / "%04d.png"), "-r", "25", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return small


def test_tracking_follows_the_one_you_put_the_frame_on(live, page, tmp_path, stop_id):
    """1.40.7, the real case: the 9:16 frame is moved onto the small sign on the left, then Track every section. Before,
    it jumped to the big sign (the one that stands out most), so moving the frame first was useless."""
    src = tmp_path / "Two signs.mp4"
    small = _two_signs_video(src)
    fid = live.upload(str(src))
    open_final(live, page, fid, "Two signs")
    page.click(".ftabs button[data-panel=frame]")
    # 9:16, filled, moved onto the small sign (like you do by hand)
    page.evaluate("""() => { const va = S.info.width / S.info.height, w = va / (9 / 16);
        change(() => { S.proj.settings.frame = Object.assign({}, S.proj.settings.frame || {}, { ratio: "9:16", scale: +w.toFixed(4), x: +((0.5 - 0.12) * 2 * w).toFixed(4) }); }, { keepVideo: true });
        Frame.refresh && Frame.refresh(); renderTrackPanel(); }""")
    page.evaluate("async () => { await autoTrackFrame(); }")
    page.wait_for_function("() => kept()[0].place && kept()[0].place.track && kept()[0].place.track.auto", timeout=120000)
    centres = page.evaluate("""() => { const p = kept()[0], pl = p.place, fr = Frame.full(S.proj.settings.frame), w = pictureShare(fr).w;
        return [1, 3, 5].map((t) => 0.5 - (pl.x + trackOffset(pl, t)[0]) / (2 * w)); }""")
    for t, c in zip((1, 3, 5), centres):
        assert abs(c - small[t * 10]) < 0.1, (t, c, small[t * 10])            # on the small sign, not the big one (0.81)
    assert page.evaluate("() => Frame.full(S.proj.settings.frame).scale") < 3.2   # no extra zoom
    # the export shows the same: the small sign in the middle of the tall picture, the big one out of it
    import subprocess
    import time
    import numpy as np
    from editforge.core.ffmpeg import get_tools
    page.evaluate("() => saveNow()")
    page.wait_for_timeout(300)
    j = live.call("POST", f"/api/projects/{page.evaluate('() => S.id')}/render", {"preview": True})
    end = time.time() + 240
    while time.time() < end:
        job = live.call("GET", f"/api/jobs/{j['id']}")
        if job["status"] in ("done", "failed"):
            break
        time.sleep(0.5)
    assert job["status"] == "done", job
    out = job.get("output_path") or job.get("output")
    for t in (1.0, 3.0, 5.0):
        raw = subprocess.run([get_tools().ffmpeg, "-v", "error", "-ss", str(t), "-i", out, "-frames:v", "1", "-vf", "scale=90:160",
                              "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
        a = np.frombuffer(raw, dtype=np.uint8).reshape(160, 90, 3).astype(int)
        red = (a[:, :, 0] > 150) & (a[:, :, 1] < 80) & (a[:, :, 2] < 90)
        xs = np.nonzero(red)[1]
        assert len(xs) > 20 and 0.3 < xs.mean() / 90 < 0.7, (t, len(xs), xs.mean() / 90 if len(xs) else None)
    assert page.errors == []
