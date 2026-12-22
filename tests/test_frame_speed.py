"""The quick way of building a framed picture (small blurred copy, only the masked part blended) gives the same picture as
the plain way, for every mask shape, also when the picture is moved, turned or enlarged."""

from __future__ import annotations

import subprocess
from fractions import Fraction
from types import SimpleNamespace

import pytest

from editforge.render import filters as M


def graph(fr, place, name, plain, monkeypatch):
    W, H = 540, 960
    with monkeypatch.context() as mp:
        if plain:
            mp.setattr(M.ItemBuilder, "_mask_box", staticmethod(lambda m, W, H, rect, e: (0, 0, W, H)))
            mp.setattr(M.ItemBuilder, "_blurred", staticmethod(lambda bw, bh, W, H, s: f"scale={bw}:{bh},crop={W}:{H},gblur=sigma={s:.2f}:steps=2"))
        b = M.ItemBuilder.__new__(M.ItemBuilder)
        b.out, b.F, b.Ff = SimpleNamespace(frame=fr, width=W, height=H), Fraction(24), 24.0
        g = M.Graph(name)
        top, _ = b._frame(g, "in" + name, M.Dims(640, 270), 2, place)
        return g.text() + f";[{top}]null[out{name}]"


@pytest.mark.parametrize("shape", ["strip", "rect", "circle", "vstrip", "split", "all"])
@pytest.mark.parametrize("extra", [{}, {"feather": 40}, {"feather": 15, "invert": True}, {"x": 0.3, "y": 0.25, "feather": 60}])
@pytest.mark.parametrize("place", [{"scale": 1.9}, {"scale": 2.6, "x": 0.2, "y": -0.3}])
def test_same_picture_as_the_plain_way(shape, extra, place, monkeypatch):
    from editforge.core.ffmpeg import get_tools
    fr = {"bg": "blur", "blur": 80, "edge": 30 if extra.get("x") else 0, "mask": dict({"shape": shape, "w": 0.7, "h": 0.4}, **extra)}
    f = f"[0:v]split=2[inq][inn];{graph(fr, place, 'q', False, monkeypatch)};{graph(fr, place, 'n', True, monkeypatch)};[outq][outn]psnr"
    r = subprocess.run([get_tools().ffmpeg, "-hide_banner", "-f", "lavfi", "-i", "testsrc2=s=640x270:r=24:d=1", "-frames:v", "2", "-lavfi", f, "-f", "null", "-"],
                       capture_output=True, text=True)
    got = [x for x in r.stderr.splitlines() if "average:" in x]
    assert got, r.stderr[-600:]
    v = got[-1].split("average:")[1].split()[0]
    assert v == "inf" or float(v) > 42, v
