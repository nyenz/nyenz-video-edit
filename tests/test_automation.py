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
    assert A.clean_settings({"shorts": 99, "length": 7, "versions": "x"}) == {"shorts": A.MAX_SHORTS, "length": 100, "versions": "both"}
    assert A.clean_settings({"shorts": "2", "length": "60", "versions": "odd"}) == {"shorts": 2, "length": 60, "versions": "odd"}
    assert A.clean_settings(None)["shorts"] == 3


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
         "steps": [{"key": k, "name": n, "state": "waiting", "progress": 0.0, "note": ""} for k, n in A.STEPS]}
    runs._write(d)

    def denied(*a, **k):
        raise PermissionError(5, "Access is denied")
    monkeypatch.setattr(cache, "atomic_write_json", denied)
    runs._step("abcdef123456", "scenes", progress=0.5)                     # no error
    assert runs.load("abcdef123456")["steps"][1]["progress"] == 0.5        # the page sees it
    assert runs.all()[0]["id"] == "abcdef123456"
