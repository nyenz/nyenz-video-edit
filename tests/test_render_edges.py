"""1.40.6: render bugs found by the setting fuzzer (tests/fuzz/fuzz_render.py), each checked on a real export."""
from __future__ import annotations

import subprocess

import numpy as np
import pytest

from editforge.core import ffmpeg as ff
from test_v16 import web, film, export, decode, level  # noqa: F401  (fixtures)

FFMPEG = ff.find_executable("ffmpeg")


def brightness(path, times):
    out = []
    for t in times:
        raw = subprocess.run([FFMPEG, "-v", "error", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1", "-vf", "scale=32:18",
                              "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
        out.append(float(np.frombuffer(raw, np.uint8).mean()))
    return out


def test_a_fade_over_many_pieces_and_longer_than_the_video_exports_and_is_smooth(web, film):
    c, state = web
    pieces = [{"start": i * 0.5, "end": i * 0.5 + 0.5} for i in range(12)]          # 6 s in 12 pieces
    job = export(c, film, {"fade_in": 3.0, "fade_out": 10.0}, pieces=pieces, preview=False)
    assert job["status"] == "done", job                        # it stopped with "st out of range" before
    b = brightness(job["output_path"], [0.0, 0.9, 1.4, 2.6])
    assert b[0] < 25 and b[0] < b[1] < b[2] < b[3] + 40, b       # dark at the start, then brighter across the pieces


def test_a_muted_piece_of_a_split_video_exports(web, film):
    c, state = web
    pieces = [{"start": 0, "end": 2}, {"start": 2, "end": 4, "mute": True}, {"start": 4, "end": 6}]
    for preview in (True, False):
        job = export(c, film, {"mix_split": film["split"], "mix_music": 0.4}, pieces=pieces, preview=preview)
        assert job["status"] == "done", job                    # "unconnected output" before
        y = decode(job["output_path"])
        assert level(y[int(2.2 * 44100): int(3.8 * 44100)], 1000) < 0.002     # the muted piece is quiet
        assert level(y[: int(1.8 * 44100)], 1000) > 0.01


def test_the_last_half_second_of_a_split_video_is_heard(web, film):
    c, state = web
    pieces = [{"start": 5.3, "end": 5.6}, {"start": 5.6, "end": 5.98}]           # the very end of the 6 s film
    job = export(c, film, {"mix_split": film["split"]}, pieces=pieces, preview=False)
    assert job["status"] == "done", job                        # "Invalid data" or silence before
    y = decode(job["output_path"])
    assert level(y, 3000) > 0.02 and level(y, 1000) > 0.02, (level(y, 3000), level(y, 1000))
    assert not np.isnan(y).any()


def test_reading_the_end_of_a_flac_layer_gives_sound(film):
    from editforge.splitter import _Reader
    r = _Reader(str(film["folder"] / "effects.flac"), 5.5, 0.4)
    data = r.read(int(0.4 * 44100))
    r.close()
    x = np.frombuffer(data, np.float32)
    assert len(x) >= 2 * int(0.38 * 44100) and float(np.abs(x).max()) > 0.02


def frame(path, t, size="64x36"):
    raw = subprocess.run([FFMPEG, "-v", "error", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1", "-vf", f"scale={size}",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).astype(float)


def test_a_long_reversed_piece_is_made_in_steps_and_plays_backwards_smoothly(web, film):
    from editforge.render import pieces as PC
    c, state = web
    job = export(c, film, {"export_size": "4k"}, pieces=[{"start": 0.5, "end": 5.5, "reverse": True}], preview=False)
    assert job["status"] == "done", job
    out = job["output_path"]
    for t in (0.2, 1.1, 2.3, 3.9, 4.7):                         # every output moment shows the source 5.5 - t
        got, want = frame(out, t), frame(film["clip"], 5.5 - t - 0.04)
        alt = frame(film["clip"], 5.5 - t)
        assert min(np.abs(got - want).mean(), np.abs(got - alt).mean()) < 12, t
    assert "reverse" in open(PC.__file__).read() and "rev_step" in open(PC.__file__).read()


def test_a_request_body_nobody_reads_does_not_break_the_next_request(web):
    """'Show in folder', 'Try again' and others get '{}' they do not need; it stayed in the connection and the next
    request on it failed (501)."""
    import http.client
    c, state = web
    conn = http.client.HTTPConnection("127.0.0.1", state.port, timeout=10)
    hdr = {"Content-Type": "application/json", "X-EditForge-Token": state.token, "Origin": f"http://127.0.0.1:{state.port}"}
    for path in ("/api/jobs/000000000000/reveal", "/api/jobs/000000000000/resume", "/api/update/check"):
        conn.request("POST", path, body=b'{"some": "thing"}', headers=hdr)
        r = conn.getresponse(); r.read()
        conn.request("GET", "/api/jobs", headers=hdr)
        r2 = conn.getresponse(); body = r2.read()
        assert r2.status == 200, (path, r2.status, body[:120])


def test_a_piece_that_runs_out_of_memory_is_made_again_on_its_own(web, film, monkeypatch):
    from editforge.core.ffmpeg import RunResult
    from editforge.render import engine
    c, state = web
    real, hit = engine.run_ffmpeg, {"n": 0}

    def flaky(args, *a, **k):
        if any(str(x).endswith(".ts.part") for x in args) and hit["n"] == 0:
            hit["n"] += 1
            return RunResult(137, "Killed", 0.1)               # what the system does when memory runs out
        return real(args, *a, **k)

    monkeypatch.setattr(engine, "run_ffmpeg", flaky)
    pieces = [{"start": i * 0.5, "end": i * 0.5 + 0.5, "reverse": i % 2 == 0} for i in range(10)]
    job = export(c, film, {"export_size": "source"}, pieces=pieces, preview=False)
    assert hit["n"] == 1 and job["status"] == "done", job


def test_a_few_black_frames_can_be_a_piece(web, film):
    c, state = web
    pieces = [{"start": 1.0, "end": 1.08, "color": {"brightness": -1}}, {"start": 2.0, "end": 3.0}]
    job = export(c, film, {"export_size": "source"}, pieces=pieces, preview=False)
    assert job["status"] == "done", job                     # "0:v:0 matches no streams" before
    from editforge.render.pieces import pad_tiny_ts
    import tempfile, os
    p = os.path.join(tempfile.mkdtemp(), "t.ts")
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=black:size=320x180:rate=25", "-frames:v", "2", "-c:v", "libx264",
                    "-bf", "0", "-f", "mpegts", p], check=True)
    pad_tiny_ts(p)
    fmt = subprocess.run([ff.find_executable("ffprobe"), "-v", "error", "-show_entries", "format=format_name", "-of", "csv=p=0", p],
                         capture_output=True, text=True).stdout.strip()
    assert fmt == "mpegts"


@pytest.mark.parametrize("fr", [
    {"ratio": "16:9", "scale": 4.0, "x": 0.3, "y": -0.2, "rotate": 0},
    {"ratio": "9:16", "scale": 3.0, "x": -0.5, "y": 0.4, "rotate": 180},
    {"ratio": "1:1", "scale": 2.5, "x": 0.1, "y": 0.1, "rotate": 30},
    {"ratio": "4:5", "scale": 4.0, "x": -2, "y": 0, "rotate": -75, "mask": {"shape": "circle", "w": 0.6, "h": 0.6, "feather": 20}},
    {"ratio": "16:9", "scale": 1.6, "x": 0.0, "y": 0.0, "rotate": 10, "edge": 30},
])
def test_a_big_framed_picture_looks_the_same_when_only_its_visible_part_is_scaled(web, film, monkeypatch, fr):
    from editforge.render import filters as F
    c, state = web
    st = {"frame": dict({"bg": "black"}, **fr), "export_size": "1080"}
    pieces = [{"start": 1.0, "end": 2.0}]
    monkeypatch.setattr(F, "FRAME_CUT", False)
    a = export(c, film, st, pieces=pieces, preview=False)
    monkeypatch.setattr(F, "FRAME_CUT", True)
    b = export(c, film, dict(st, quality="high"), pieces=pieces, preview=False)       # (another quality: not the same file again)
    assert a["status"] == "done" and b["status"] == "done", (a, b)
    for t in (0.1, 0.6):
        fa, fb = frame(a["output_path"], t, "192x108"), frame(b["output_path"], t, "192x108")
        assert np.abs(fa - fb).mean() < 4, (t, np.abs(fa - fb).mean())


@pytest.mark.parametrize("rot", [0, 90, -30])
def test_a_tracked_big_picture_looks_the_same_when_only_its_visible_part_is_scaled(web, film, monkeypatch, rot):
    from editforge.render import filters as F
    c, state = web
    path = [[round(t * 0.1, 2), round(0.4 * np.sin(t * 0.3), 4), round(0.3 * np.cos(t * 0.2), 4)] for t in range(60)]
    pieces = [{"start": 1.0, "end": 3.0, "place": {"x": 0.1, "y": -0.1, "scale": 3.0, "rotate": rot,
                                                   "track": {"path": path, "found": 1, "axes": "xy"}}}]
    st = {"shape": "vertical", "export_size": "1080"}
    monkeypatch.setattr(F, "FRAME_CUT", False)
    a = export(c, film, st, pieces=pieces, preview=False)
    monkeypatch.setattr(F, "FRAME_CUT", True)
    b = export(c, film, dict(st, quality="high"), pieces=pieces, preview=False)
    assert a["status"] == "done" and b["status"] == "done", (a, b)
    for t in (0.1, 0.9, 1.7):
        fa, fb = frame(a["output_path"], t, "108x192"), frame(b["output_path"], t, "108x192")
        assert np.abs(fa - fb).mean() < 4, (t, np.abs(fa - fb).mean())


def test_a_gif_with_a_speed_ramp_and_a_freeze_has_its_planned_length(web, film):
    c, state = web
    script = "speed_ramp 1 to 3 from 1 to 4\nfreeze at=5 duration=1\n"
    st, j = c.json("POST", "/api/jobs", {"script": script, "input": film["fid"], "options": {"preset": "gif"}})
    assert st == 201, j
    job = c.wait_jobs([j["id"]], 300)[0]
    assert job["status"] == "done", job                          # "The length is ... but the plan said ..." before
