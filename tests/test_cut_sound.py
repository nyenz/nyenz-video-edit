"""The sound at a cut: no click where two far-apart moments meet, nothing changed where the video simply goes on."""

from __future__ import annotations

import subprocess

import pytest

np = pytest.importorskip("numpy")


def ff():
    from editforge.core.ffmpeg import get_tools
    return get_tools().ffmpeg


def test_no_click_at_a_cut_and_nothing_where_it_goes_on(tmp_path):
    import time
    from types import SimpleNamespace
    from editforge.web.server import Handler, make_server
    v = tmp_path / "tone.mp4"
    subprocess.run([ff(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=12", "-f", "lavfi", "-i", "sine=f=97.37:d=12",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", str(v)], check=True)
    srv, st = make_server("127.0.0.1", 0, home=tmp_path / "home")
    try:
        p = st.save_project("aaaaaaaaaaaa", {"name": "t", "source": st.link_file(str(v)), "stage": "edit", "settings": {},
                                             "pieces": [{"start": 1.0, "end": 3.0}, {"start": 3.0, "end": 5.0}, {"start": 8.0, "end": 10.0}]})
        j = Handler._render_project(SimpleNamespace(state=st), p["id"], False)
        for _ in range(240):
            if (st.store.get(j) or {}).get("status") in ("done", "failed", "cancelled"):
                break
            time.sleep(0.25)
        job = st.store.get(j)
        assert job["status"] == "done", job.get("error")
        raw = subprocess.run([ff(), "-v", "error", "-i", job["output_path"], "-ac", "1", "-ar", "48000", "-f", "f32le", "-"], capture_output=True).stdout
    finally:
        st.manager.shutdown()
        srv.server_close()
    x = np.frombuffer(raw, np.float32)
    rough = np.abs(np.diff(x, 2))
    at = lambda t: float(rough[int((t - 0.03) * 48000):int((t + 0.03) * 48000)].max())
    usual = float(np.median([rough[i:i + 480].max() for i in range(4800, 90000, 4800)]))
    assert at(4.0) < 12 * usual                                  # the cut (it was over 1000 times the usual step)
    level = lambda t: float(np.sqrt((x[int((t - 0.003) * 48000):int((t + 0.003) * 48000)] ** 2).mean()))
    assert at(2.0) < 4 * usual
    assert max(np.abs(x[int(1.98 * 48000):int(2.02 * 48000)])) > 0.8 * max(np.abs(x[48000:52000]))      # no dip where it goes on
    assert level(4.0) < level(2.5) + 1
