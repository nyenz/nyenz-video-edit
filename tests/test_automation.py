"""Automation: choosing the best parts of a movie and 'making it make sense' after the Edit buttons."""

from __future__ import annotations

from editforge import automation as A
from editforge import project as P


def judged(n, talk=(), loud=()):
    """n HOP steps; talk / loud: (from, to) seconds where someone talks / it is loud."""
    sp = [0.0] * n
    ld = [0.0] * n
    for a, b in talk:
        for i in range(int(a / A.HOP), int(b / A.HOP)):
            sp[i] = 0.95
    for a, b in loud:
        for i in range(int(a / A.HOP), int(b / A.HOP)):
            ld[i] = 1.2
    return A.Judged(sp, ld, [0.0] * n, [])


def test_settings_are_cleaned():
    c = A.clean_settings({"shorts": 99, "lmin": 200, "lmax": 120, "versions": "x"})
    assert (c["shorts"], c["lmin"], c["lmax"], c["versions"], c["mode"]) == (A.MAX_SHORTS, 120, 120, "both", "movie")
    old = A.clean_settings({"shorts": "2", "length": "100", "versions": "odd"})          # a run from 1.41: one exact length
    assert (old["lmin"], old["lmax"], old["versions"]) == (90, 100, "odd")
    assert A.clean_settings(None)["shorts"] == 3 and A.clean_settings({"mode": "clips"})["mode"] == "clips"


def test_the_best_parts_are_chosen_and_never_overlap():
    j = judged(2400, talk=[(300, 400), (900, 1000)], loud=[(600, 640)])          # a 20-minute movie
    picks = A.choose_clips(j, 1200, 3, 100, cuts=[298.0, 902.5])
    assert len(picks) == 3
    for (a, b, _), (c, d, _) in zip(picks, picks[1:]):
        assert b <= c                                                            # in movie order, apart
    starts = sorted(a for a, _, _ in picks)
    assert any(abs(a - 298.0) < 1e-6 for a in starts)                            # the talking part, snapped onto its scene cut
    assert any(abs(a - 902.5) < 1e-6 or 890 <= a <= 910 for a in starts)
    assert all(b <= 1200 * (1 - A.END_SKIP) + 8 for _, b, _ in picks)            # end credits are left out


def test_make_sense_puts_back_talking_drops_quiet_and_fits_the_length():
    j = judged(240, talk=[(0, 40)])                                              # talking first, then 80 s of nothing
    odd, _even = P.odd_even([{"start": 0.0, "end": 120.0}])
    thinned = P.thin_pieces(odd)
    fixed, notes = A.make_sense(thinned, j, 120.0, target=20.0)
    assert notes["back"] > 0                                                     # a 4th second inside the talking came back
    kept = [p for p in fixed if not p["off"]]
    assert all(p["start"] < 42 for p in kept)                                    # nothing of the quiet part is left
    assert abs(P.step_length(fixed) - 20.0) <= 1.5
    for a in kept:                                                               # no footage plays twice
        for b in kept:
            assert a is b or a["end"] <= b["start"] + 1e-6 or b["end"] <= a["start"] + 1e-6


def test_make_sense_fills_a_short_version_with_the_best_removed_seconds():
    j = judged(120, talk=[(0, 60)])
    odd, _ = P.odd_even([{"start": 0.0, "end": 60.0}])
    thinned = P.thin_pieces(odd)
    fixed, notes = A.make_sense(thinned, j, 60.0, target=29.0)
    assert P.step_length(fixed) >= 29.0 * 0.95


def test_a_short_version_is_never_filled_with_dull_parts():
    j = judged(240, talk=[(0, 30)])                                              # 30 s of talking, then quiet
    odd, _ = P.odd_even([{"start": 0.0, "end": 120.0}])
    fixed, _ = A.make_sense(P.thin_pieces(odd), j, 120.0, target=60.0)          # wants more than the talking gives
    assert all(p["start"] < 32 for p in fixed if not p["off"])


def test_a_save_blocked_for_a_moment_is_tried_again(tmp_path, monkeypatch):
    """Windows: saving a file that another thread is reading fails with 'Access is denied' for a moment."""
    import os
    from editforge.core import cache
    real, calls = os.replace, {"n": 0}

    def flaky(a, b):
        calls["n"] += 1
        if calls["n"] <= 3:
            raise PermissionError(5, "Access is denied")
        return real(a, b)
    monkeypatch.setattr(cache.os, "replace", flaky)
    cache.atomic_write_json(tmp_path / "x.json", {"a": 1})
    assert (tmp_path / "x.json").read_text().count('"a"') == 1 and calls["n"] == 4


def test_a_run_goes_on_when_progress_cannot_be_saved(tmp_path, monkeypatch):
    """A progress save that keeps failing never stops the run: the page reads the run from memory."""
    from editforge.core import cache

    class St:
        home = tmp_path
    runs = A.Runs(St())
    d = {"id": "abcdef123456", "name": "x", "state": "running", "created": 1, "shorts": [],
         "steps": [{"key": k, "name": n, "state": "waiting", "progress": 0.0, "note": ""} for k, n, _w in A.STEPS["movie"]]}
    runs._write(d)

    def denied(*a, **k):
        raise PermissionError(5, "Access is denied")
    monkeypatch.setattr(cache, "atomic_write_json", denied)
    runs._step("abcdef123456", "scenes", progress=0.5)                     # no error
    step = {x["key"]: x for x in runs.load("abcdef123456")["steps"]}["scenes"]
    assert step["progress"] == 0.5                                         # the page sees it
    assert runs.all()[0]["id"] == "abcdef123456"


def test_titles_are_read_from_movie_file_names():
    from editforge.analysis import movietype as M
    assert M.parse_title("Civil.War.2024.1080p.BluRay.DDP5.1.x265.10bit-LAMA") == ("Civil War", 2024)
    assert M.parse_title("2012.2009.720p.mkv") == ("2012", 2009)
    assert M.parse_title("The Dark Knight (2008) [1080p]") == ("The Dark Knight", 2008)
    assert M.parse_title("Heat 1080p x264")[0] == "Heat"


def test_the_movie_type_from_wikipedia_text():
    from editforge.analysis import movietype as M
    pages = [
        {"index": 1, "title": "Civil War", "extract": "A civil war is a war between organized groups within the same state."},
        {"index": 2, "title": "Civil War (film)", "extract": "Civil War is a 2024 dystopian action film written and directed by Alex Garland. It stars Kirsten Dunst.",
         "categories": [{"title": "Category:2024 action thriller films"}, {"title": "Category:American war films"}]},
    ]
    page = M.pick_page(pages, "Civil War", 2024)
    assert page["title"] == "Civil War (film)"                      # the film, not the war
    assert M.type_from_text(page["extract"].split(". ")[0], ["2024 action thriller films"]) == "action"
    assert M.type_from_text("Notting Hill is a 1999 romantic comedy film", []) == "comedy"
    assert M.type_from_text("Hereditary is a 2018 American supernatural horror film", []) == "horror"
    assert M.type_from_text("Moonlight is a 2016 American coming-of-age drama film", []) == "drama"


def test_without_internet_the_type_is_guessed_from_the_sound(monkeypatch):
    from editforge.analysis import movietype as M

    def offline(*a, **k):
        raise OSError("no internet")
    monkeypatch.setattr(M.urllib.request, "urlopen", offline)
    assert M.from_wikipedia("Civil War", 2024) is None
    loud = M.from_sound([0.1] * 100, [-30.0] * 90 + [-5.0] * 10)
    talky = M.from_sound([0.9] * 60 + [0.0] * 40, [-30.0] * 100)
    assert loud["type"] == "action" and talky["type"] == "drama" and loud["how"] == "sound"


def test_overall_progress_and_time_left():
    import time
    d = {"state": "running", "started": time.time() - 60,
         "steps": [{"weight": 0.5, "state": "done"}, {"weight": 0.5, "state": "running", "progress": 0.5}]}
    f, eta = A.Runs.progress(d)
    assert abs(f - 0.75) < 1e-6 and 15 <= eta <= 25                 # 60 s for 75 %: about 20 s to go
    assert A.Runs.progress(dict(d, started=time.time() - 1))[1] is None     # too early to tell


def test_a_range_keeps_anything_inside_it():
    j = judged(240, talk=[(0, 120)])
    odd, _ = P.odd_even([{"start": 0.0, "end": 120.0}])
    fixed, notes = A.make_sense(P.thin_pieces(odd), j, 120.0, 60.0, 30.0)   # 30..60 s
    assert 30.0 - 1 <= P.step_length(fixed) <= 60.0 + 0.01


def test_a_light_copy_can_be_paused_from_activity(tmp_path):
    """Stopping a light copy is not a failure: it is gone from the list, and it is made again (from its kept parts) later."""
    import subprocess
    import time
    from editforge.core.ffmpeg import get_tools
    from editforge.web.preview import PreviewMaker
    v = tmp_path / "v.mp4"
    subprocess.run([get_tools().ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=40", "-c:v", "libx264",
                    "-preset", "ultrafast", str(v)], check=True)
    pm = PreviewMaker(tmp_path / "prev")
    pm.start(str(v))
    key = pm.running()[0][0]
    assert pm.stop(key)
    for _ in range(100):
        if not any(k == key for k, _ in pm.running()):
            break
        time.sleep(0.05)
    time.sleep(1.0)                                                  # the ffmpeg it ran is ended
    assert pm.status(str(v))["state"] == "none"                     # not 'failed'
    assert not any(k == key for k, _ in pm.running())
    pm.start(str(v))                                                 # starts again
    assert pm.status(str(v))["state"] in ("running", "ready")
    pm.shutdown()


def test_a_light_copy_that_crashes_shows_as_failed(tmp_path, monkeypatch):
    import subprocess
    import time
    from editforge.core.ffmpeg import get_tools
    from editforge.web.preview import PreviewMaker
    v = tmp_path / "v.mp4"
    subprocess.run([get_tools().ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=2", "-c:v", "libx264",
                    "-preset", "ultrafast", str(v)], check=True)
    pm = PreviewMaker(tmp_path / "prev")

    def boom(*a, **k):
        raise RuntimeError("broken")
    monkeypatch.setattr(pm, "_make", boom)
    pm.start(str(v))
    for _ in range(100):
        if pm.status(str(v))["state"] != "running":
            break
        time.sleep(0.05)
    assert pm.status(str(v))["state"] == "failed" and "broken" in pm.status(str(v))["error"]


def test_a_film_is_only_recognised_when_its_title_matches():
    from editforge.analysis import movietype as M
    pages = [{"index": 0, "title": "Muen and Rid", "extract": "Muen and Rid is a 1994 Thai drama film."}]
    assert M.pick_page(pages, "rid", None) is None                      # a word of the title is not the title
    lotr = [{"index": 0, "title": "The Lord of the Rings: The Return of the King", "extract": "The Lord of the Rings: The Return of the King is a 2003 epic fantasy adventure film."}]
    assert M.pick_page(lotr, "The Lord of the Rings The Return of the The Lord of the Rings The R", None)["index"] == 0
    assert M.pick_page([{"index": 0, "title": "Riddick (film)", "extract": "Riddick is a 2013 science fiction action film."}], "Riddick", 2013)
