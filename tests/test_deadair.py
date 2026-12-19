"""Hear what happens (YAMNet), see what moves (optical flow), and the dead air an editor trims first."""

from __future__ import annotations

import math
import subprocess

import pytest

from editforge.analysis import hear, moves
from editforge.analysis import story as S
from editforge.analysis import talk

STEP = talk.STEP


class FakeMoves:
    """Subject motion: busy (1.0) everywhere except the ``still`` spans (0.0)."""
    def __init__(self, still, length):
        self.subject = [1.0]
        self.still, self.length = still, length

    def mean(self, which, a, b):
        return 0.0 if any(x <= a + 1e-6 and b <= y + 1e-6 for x, y in self.still) else 1.0


def reading(length, cuts, talking, still, heard=None):
    n = int(length / STEP) + 1
    probs = [0.95 if any(a <= i * STEP < b for a, b in talking) else 0.02 for i in range(n)]
    fine = [-40.0] * int(length / S.FINE + 2)

    def hop(name, a, b):
        return {"talk": 0.0, "loud": 0.3, "motion": 0.5, "score": 0.5, "mraw": 10.0, "db": -25.0}[name]
    return S.read_clip((0.0, length), list(cuts), probs, STEP, fine, hop, None, -15.0, S.STILL, -60.0,
                       moved=FakeMoves(still, length), heard=heard)


def test_dead_air_at_the_end_of_a_shot_is_found_and_what_happens_stays():
    # a shot 0..12: talking 1..4, then a still, silent hold 4..12; the next shot 12..20 is busy
    r = reading(20, [12], [(1, 4)], [(4, 12)])
    assert r.air, r.air
    a, b = r.air[0]
    assert 4.2 <= a <= 5.5 and b == pytest.approx(12, abs=0.3)      # the line and a breath after it stay
    assert not any(a < 4.0 for a, _ in r.air)


def test_a_reaction_right_after_a_line_is_not_dead():
    r = reading(20, [6, 12], [(1, 5.8)], [(6, 12)])
    r.shots[1].people, r.shots[1].close = 1, 0.3
    S.read_activity(r, [0.95 if 1 <= i * STEP < 5.8 else 0.02 for i in range(int(20 / STEP) + 1)], STEP,
                    lambda n, a, b: 10.0, None, FakeMoves([(6, 12)], 20))
    assert r.shots[1].reaction
    assert all(a >= 6 + S.REACT for a, _ in r.air if 6 <= a < 12)


def test_a_long_dead_stretch_in_the_middle_of_a_shot_goes_and_short_pauses_stay():
    r = reading(30, [], [(1, 5), (14, 18), (19, 22)], [(5, 14), (18, 19)])
    mids = [sp for sp in r.air if 5 < sp[0] < 14]
    assert mids and mids[0][1] - mids[0][0] > 5                         # 9 s of nothing in the middle: out
    assert not any(18 <= a <= 19 or 18 <= b <= 19 for a, b in r.air)    # a 1 s pause between lines stays


def test_a_scene_opening_keeps_its_first_seconds():
    r = reading(20, [10], [(6, 9)], [(0, 6)])
    assert all(a >= S.OPENING - 1e-6 for a, _ in r.air)


def test_the_plan_never_keeps_dead_air():
    r = reading(40, [12, 25], [(1, 4), (13, 24), (26, 39)], [(4, 12)])
    kept, _ = S.plan(r, [(0, 40)], [], 20, 40, (), list(r.air))
    assert S.total(S.inter(kept, r.air)) < 0.05


def test_yamnet_features_and_names(tmp_path):
    import numpy as np
    sr = hear.SR
    t = np.arange(int(sr * 3)) / sr
    p = hear.patches(0.3 * np.sin(2 * np.pi * 440 * t))
    assert p.shape[1:] == (96, 64) and len(p) == 1 + (len(t) // 160 - 96 + 1) // 48 or len(p) >= 4
    m = hear._mel()
    assert m.shape == (257, 64) and float(m[0].sum()) == 0.0
    if not hear.available():
        pytest.skip("onnxruntime not here")
    wav = tmp_path / "boom.wav"
    from editforge.core.ffmpeg import get_tools
    # one second of silence, a burst of noise like an explosion, then silence
    subprocess.run([get_tools().ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i",
                    "aevalsrc='if(between(t,1,1.6),0.9*(random(0)*2-1)*exp(-3*(t-1)),0)':s=16000:d=3", str(wav)], check=True)
    h = hear.listen(str(wav), 0.0, 3.0)
    assert h is not None and len(h.top) >= 5
    assert set(h.groups) == set(hear.GROUPS)
    assert max(h.groups["action"] + h.groups["empty"]) > 0.05


def test_optical_flow_tells_a_moving_thing_from_a_still_picture(tmp_path):
    if not moves.available():
        pytest.skip("OpenCV not here")
    from editforge.core.ffmpeg import get_tools
    v = tmp_path / "m.mp4"
    # a still picture for 2 s, then a white box running across it for 2 s
    subprocess.run([get_tools().ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=4",
                    "-vf", "geq=lum='if(lt(T,2),128,if(between(X,mod(T*200,320),mod(T*200,320)+40)*between(Y,60,120),250,128))':cb=128:cr=128",
                    "-pix_fmt", "yuv420p", str(v)], check=True)
    m = moves.look(str(v), 0.0, 4.0)
    assert m is not None
    assert m.mean("subject", 0.3, 1.8) < 0.01 < m.mean("subject", 2.3, 3.8)


def test_a_named_action_sound_is_a_hit_even_with_subtitles():
    from editforge.analysis import words as W
    h = hear.Heard(start=0.0, groups={g: [0.0] * 40 for g in hear.GROUPS})
    h.groups["action"][20] = 0.8                       # a gunshot at 0.48 + 20 * 0.48 = 10.08 s, not loud in dB
    lines = [W.Line(1.0, 3.0, "Where is Riddick?")]
    n = int(20 / STEP) + 1
    r = S.read_clip((0.0, 20.0), [], [0.95 if 1 <= i * STEP < 3 else 0.02 for i in range(n)], STEP, [-40.0] * 402,
                    lambda name, a, b: 10.0 if name == "mraw" else 0.3, None, -15.0, lines=lines, heard=h,
                    moved=FakeMoves([], 20))
    assert any(u.kind == "beat" and abs(u.at - 10.08) < 0.1 for u in r.units)
    assert r.shots[0].action == pytest.approx(0.8)
