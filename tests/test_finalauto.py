"""Automation's Final: defaults, the song and its part, the levels, the last look at the video; and the project list kept in memory."""

from __future__ import annotations

import json
import subprocess

import pytest

np = pytest.importorskip("numpy")

from editforge import finalauto as F


def ff():
    from editforge.core.ffmpeg import get_tools
    return get_tools().ffmpeg


def test_defaults_are_cleaned_and_kept(tmp_path):
    d = F.Defaults(tmp_path)
    first = d.load()
    assert first["current"] in first["presets"] and first["factory"]["duck"] is False          # lowering the song is off until you ask
    mine = dict(first["presets"][first["current"]], voices=99, strip="x", caption_style="nonsense", duck=True)
    d.save({"current": "Mine", "presets": {"Mine": mine}})
    got = F.Defaults(tmp_path).current()
    assert 0 < got["voices"] <= 3 and got["strip"] == first["factory"]["strip"] and got["caption_style"] == first["factory"]["caption_style"] and got["duck"] is True
    (tmp_path / next(p.name for p in tmp_path.glob("*.json"))).write_text("{broken", encoding="utf-8")
    assert F.Defaults(tmp_path).load()["presets"]                                               # a broken file never stops a Final


def test_the_strongest_part_of_a_song_is_offered():
    song = {"duration": 100.0, "energy": [-30.0] * 80 + [-10.0] * 60 + [-30.0] * 60, "hop": 0.5, "bars": [i * 2.0 for i in range(50)]}
    a, b = F.best_part(song, 25)
    assert b - a == pytest.approx(25) and 38 <= a <= 47 and a % 2 == 0                        # it starts on a bar
    assert F.best_part(dict(song, duration=20.0), 25) == [0.0, 20.0]                          # a short song is used whole
    assert F.snap_part(song, 10.6, 35.4) == (10.0, 36.0) or F.snap_part(song, 10.6, 35.4) == (10.0, 34.0)


def test_the_music_steps_back_only_when_it_drowns_the_voices():
    assert F.balance(-20.0, [-30.0]) == (pytest.approx(10.0), 1.0)
    gap, times = F.balance(-20.0, [-23.0])
    assert gap == pytest.approx(3.0) and 20 * np.log10(times) == pytest.approx(-6.0, abs=0.01)
    assert F.balance(-40.0, [-10.0])[1] == 0.34                                               # never under a third of what you chose
    assert F.balance(-80.0, [-20.0])[1] == 1.0                                                # nobody talks


def test_captions_file():
    srt = F.to_srt([(0.0, 1.5, "Hello."), (3661.25, 3662.0, "Later")])
    assert "00:00:00,000 --> 00:00:01,500" in srt and "01:01:01,250" in srt


def test_the_last_look_finds_black_and_silence(tmp_path):
    good, bad = tmp_path / "g.mp4", tmp_path / "b.mp4"
    subprocess.run([ff(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=360x640:r=25:d=8", "-f", "lavfi", "-i", "sine=f=300:d=8", "-af", "volume=8dB", "-pix_fmt", "yuv420p", str(good)], check=True)
    subprocess.run([ff(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=black:s=360x640:r=25:d=8", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "8", "-pix_fmt", "yuv420p", str(bad)], check=True)
    assert F.inspect(str(good), 8.0) == []
    assert len(F.inspect(str(bad), 8.0)) >= 2
    assert F.inspect(str(good), 20.0)                                                          # not as long as it should be


# ------------------------------------------------------------------ projects kept in memory
@pytest.fixture()
def st(tmp_path):
    from editforge.web.server import make_server
    srv, st = make_server("127.0.0.1", 0, home=tmp_path / "home")
    yield st
    st.manager.shutdown()
    srv.server_close()


def test_the_project_list_is_always_up_to_date(st, tmp_path):
    v = tmp_path / "x.mp4"
    subprocess.run([ff(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=25:d=6", "-pix_fmt", "yuv420p", str(v)], check=True)
    src = st.link_file(str(v))

    def save(pid, name):
        return st.save_project(pid, {"name": name, "source": src, "stage": "edit", "settings": {}, "pieces": [{"start": 0, "end": 5}]})
    save("aaaaaaaaaaaa", "One")
    assert [d["name"] for d in st.all_projects()] == ["One"]
    save("aaaaaaaaaaaa", "Two")                                                                # saved: seen at once
    assert [d["name"] for d in st.all_projects()] == ["Two"]
    st.all_projects()[0]["name"] = "changed by a reader"                                       # a reader cannot spoil it
    assert st.all_projects()[0]["name"] == "Two"
    f = st.projects / "aaaaaaaaaaaa.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    f.write_text(json.dumps(dict(d, name="From outside, longer")), encoding="utf-8")           # changed by something else
    assert st.all_projects()[0]["name"] == "From outside, longer"
    f.write_text("{half", encoding="utf-8")
    assert st.all_projects() == []
    f.unlink()
    save("bbbbbbbbbbbb", "Three")
    assert [d["name"] for d in st.all_projects()] == ["Three"]


def test_a_final_cut_off_by_closing_the_app_can_be_made_again(tmp_path):
    from editforge.web.server import make_server
    folder = tmp_path / "home" / "automation"
    folder.mkdir(parents=True)
    rec = {"id": "cccccccccccc", "state": "done", "name": "Film", "created": 1.0, "settings": {}, "steps": [], "shorts": [],
           "finals": {"dddddddddddd": {"state": "running", "steps": [], "project": ""}}}
    (folder / "cccccccccccc.json").write_text(json.dumps(rec), encoding="utf-8")
    srv, st = make_server("127.0.0.1", 0, home=tmp_path / "home")
    try:
        f = next(r for r in st.auto.view() if r["id"] == "cccccccccccc")["finals"]["dddddddddddd"]
        assert f["state"] == "stopped" and "closed" in f["error"]
    finally:
        st.manager.shutdown()
        srv.server_close()
