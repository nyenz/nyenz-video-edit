"""1.40.5: the song was silent in previews and exports when two 'goes down' moments were less than half a millisecond
apart: the volume formula divided by 0.000, FFmpeg made 'not a number' of it and the whole song went quiet."""
from __future__ import annotations

import random
import re
import subprocess

import numpy as np

from editforge.analysis.evenout import filters
from editforge.core import ffmpeg as ff


def through(chain, dur=10):
    raw = subprocess.run([ff.find_executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=5000:duration={dur}",
                          "-af", ",".join(chain) or "anull", "-f", "f32le", "-ac", "1", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def test_two_moments_closer_than_a_millisecond_do_not_silence_the_song():
    pts = [[0, 0.0], [2.0, -9.0], [2.0004, -9.0], [4, 0.0], [10, 0.0]]
    y = through(filters(pts, 0, 10))
    assert not np.isnan(y).any() and np.abs(y).max() > 0.1
    assert np.abs(y[: 44100]).max() > 0.1 and np.abs(y[-44100:]).max() > 0.1


def test_no_formula_ever_divides_by_zero():
    rnd = random.Random(7)
    for _ in range(300):
        t, pts = 0.0, []
        for _ in range(rnd.randint(2, 120)):
            t += rnd.choice([0.0, 0.0001, 0.0004, 0.0006, 0.002, 0.3, 1.7])
            pts.append([t, rnd.uniform(-30, 6)])
        for f in filters(pts, 0, t + 1, offset=rnd.choice([0.0, 1.2345, -0.0004])):
            for d in re.findall(r"\)/(-?[0-9.]+)\)", f):
                assert float(d) > 0, f
