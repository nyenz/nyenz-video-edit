"""The models inside the app: TransNetV2 (cuts), YuNet + LR-ASD (who talks), CLIP (what is on screen), Real-ESRGAN
(sharpen). Each runs offline from editforge/models."""

from __future__ import annotations

import subprocess

import pytest

from editforge.analysis import cutfinder, onscreen, sharpen, speaker


def ff():
    from editforge.core.ffmpeg import get_tools
    return get_tools().ffmpeg


def test_cut_finder_finds_hard_cuts_and_merges_with_the_first_finder(tmp_path):
    if not cutfinder.available():
        pytest.skip("onnxruntime not here")
    v = tmp_path / "c.mp4"
    subprocess.run([ff(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=3", "-f", "lavfi", "-i",
                    "mandelbrot=s=320x180:r=25", "-filter_complex", "[1]trim=0:3,setpts=PTS-STARTPTS[b];[0][b]concat=n=2:v=1",
                    "-pix_fmt", "yuv420p", str(v)], check=True)
    cuts = cutfinder.find(str(v), 0.0, 6.0)
    assert cuts is not None and any(abs(c - 3.0) < 0.1 for c in cuts), cuts
    assert cutfinder.merge([3.0, 10.0], [3.04, 6.0]) == [3.0, 6.0, 10.0]


def test_mfcc_matches_python_speech_features_shape_and_scale():
    import numpy as np
    t = np.arange(16000) / 16000
    m = speaker.mfcc(0.3 * np.sin(2 * np.pi * 300 * t))
    assert m.shape == (99, 13) and np.isfinite(m).all()
    assert m[:, 0].mean() > 10                         # log energy of a 16-bit-scale signal


def test_who_is_talking_runs_and_finds_nobody_without_faces(tmp_path):
    if not speaker.available():
        pytest.skip("OpenCV / onnxruntime not here")
    v = tmp_path / "n.mp4"
    subprocess.run([ff(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=2", "-f", "lavfi", "-i",
                    "sine=f=300:d=2", "-pix_fmt", "yuv420p", "-shortest", str(v)], check=True)
    tk = speaker.find(str(v), 0.0, 2.0)
    assert tk is not None and tk.faces == [] and tk.share(0, 2) == 0.0 and tk.at(1.0) is None


def test_onscreen_knows_credits_from_a_picture():
    if not onscreen.available():
        pytest.skip("not here")
    import numpy as np
    import cv2
    img = np.zeros((360, 640, 3), np.uint8)
    for k, line in enumerate(("DIRECTED BY", "JOHN SMITH", "PRODUCED BY", "JANE DOE")):
        cv2.putText(img, line, (150, 110 + 50 * k), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (255, 255, 255), 2, cv2.LINE_AA)
    res = onscreen.judge([img])[0]
    assert set(res["groups"]) == set(onscreen.GROUPS)
    assert abs(sum(res["groups"].values()) - 1) < 0.01
    assert res["groups"]["text"] > 0.5, res


def test_sharpen_adds_detail_only_in_the_strip():
    if not sharpen.available():
        pytest.skip("not here")
    import numpy as np
    import cv2
    sharp = np.full((240, 136, 3), 200, np.uint8)       # edges and letters, enlarged from a small copy: soft
    for k in range(6):
        cv2.putText(sharp, "Ab", (8 + 20 * (k % 3), 90 + 30 * (k // 3)), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (30, 30, 30), 2)
    cv2.rectangle(sharp, (20, 140), (110, 170), (40, 60, 90), -1)
    base = cv2.resize(cv2.resize(sharp, (68, 120), interpolation=cv2.INTER_AREA), (136, 240), interpolation=cv2.INTER_CUBIC)
    out = sharpen.frame(base, (60, 180))
    assert out.shape == base.shape
    assert (out[:60] == base[:60]).all() and (out[180:] == base[180:]).all()
    d = lambda a: cv2.Laplacian(cv2.cvtColor(a, cv2.COLOR_RGB2GRAY), cv2.CV_64F).var()
    assert d(out[80:160]) > d(base[80:160])
