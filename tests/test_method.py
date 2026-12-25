"""The owner's way of cutting (analysis/method.py): Odd / Even, extend, too long, every 4th second, too long, length."""

from __future__ import annotations

import random

import pytest

np = pytest.importorskip("numpy")

from editforge.analysis import method as M, story as S, words as W

SR = 16000


def clip(length=300.0, seed=1, talk=0.5, shot=(2.0, 7.0), hits=10, fillers=False, banned=(), protect=()):
    """A made-up clip: shots, sentences of words with real quiet between them, and hits."""
    rng = random.Random(seed)
    r = S.Reading(span=(0.0, length), score=lambda a, b: 0.3 + 0.2 * ((int(a) * 7919) % 5) / 5)
    t = 0.0
    while t < length:
        e = min(length, t + rng.uniform(*shot))
        r.shots.append(S.Shot(span=(t, e), importance=rng.random(), act=rng.random(), opening=t == 0))
        t = e
    r.cuts = [s.span[0] for s in r.shots[1:]]
    pcm = np.random.default_rng(seed).normal(0, 0.0004, int(length * SR)).astype(np.float32)
    t = 2.0
    while t < length - 12:
        if rng.random() > talk:
            t += rng.uniform(2, 6)
            continue
        ws = []
        for k in range(rng.randint(2, 22)):
            d = rng.uniform(0.12, 0.5)
            text = "um" if fillers and rng.random() < 0.15 else f"w{k}"
            ws.append((text, t, t + d))
            i0, i1 = int(t * SR), int((t + d) * SR)
            pcm[i0:i1] += 0.2 * np.sin(np.arange(i1 - i0) * 0.15).astype(np.float32)
            t += d + rng.choice([0.0, 0.0, 0.02, 0.06, 0.15, 0.3])
        ws[-1] = (ws[-1][0] + rng.choice([".", "?", "."]), *ws[-1][1:])
        ln = W.Line(ws[0][1], ws[-1][2], " ".join(w[0] for w in ws), ws)
        r.lines.append(ln)
        r.units.append(S.Unit("sentence", (ln.start - 0.08, ln.end + 0.15), rng.uniform(0.4, 1.0), core=(ln.start, ln.end)))
        t += rng.uniform(0.3, 2.0)
    for _ in range(hits):
        at = rng.uniform(1, length - 1)
        if not any(l.start - 0.6 < at < l.end + 0.6 for l in r.lines):
            r.units.append(S.Unit("beat", (at - 0.9, at + 0.7), 0.7, at=at, core=(at - 0.3, at + 0.25)))
    return M.Clip(r, banned, protect, pcm)


@pytest.mark.parametrize("seed", range(8))
def test_the_rules_are_kept_on_every_kind_of_clip(seed):
    talk = [0.0, 0.3, 0.6, 0.95][seed % 4]
    c = clip(320, seed, talk, shot=(0.6, 3.0) if seed % 3 == 0 else (2.0, 12.0), fillers=seed % 2 == 1)
    got, info = M.make(c, 90, 100)
    assert set(got) == {"odd", "even"} and info["tried"] == M.SHIFTS
    for v in got.values():
        n = v.notes
        assert n["longest"] <= M.HARD + 0.02, n                                      # nothing runs on
        assert n["broken"] == 0, n                                                   # no line in part
        assert n["length"] <= 100.5
        assert n["own"] >= 0.55, n                                                   # Odd stays Odd, Even stays Even
        assert 0.12 <= n["taken"] <= 0.32, n                                         # about one second in every four
        assert all(a >= c.a - 1e-6 and b <= c.b + 1e-6 for a, b in v.kept) and v.kept == S.norm(v.kept)
        assert min(b - a for a, b in v.kept) > 0.05
    assert S.total(S.inter(got["odd"].kept, got["even"].kept)) < 0.5 * S.total(got["odd"].kept)


def test_odd_and_even_share_the_clip_between_them():
    c = clip(60, talk=0.4)
    secs = M.sections(c, 0.7)
    assert secs[0][0] == 0 and secs[-1][1] == 60 and all(a[1] == b[0] for a, b in zip(secs, secs[1:]))
    assert all(M.SECTION - 2 * M.SLIDE - 0.01 <= b - a <= M.SECTION + 2 * M.SLIDE + 0.01 for a, b in secs[1:-1])


def test_a_clip_that_is_too_short_gives_a_shorter_short_and_says_so():
    c = clip(120, 3, 0.4)
    got, _ = M.make(c, 90, 100)
    v = got["odd"]
    assert v.notes["short"] and 25 < v.notes["length"] < 60
    assert v.notes["own"] >= 0.6                                                     # filled up mostly from its own sections
    assert any("shorter than the 1:30 you asked" in x for x in M.issues(c, v, 90, 100))


def test_talk_that_runs_on_is_cut_only_between_words():
    c = clip(60, 5, 1.0, hits=0)
    parts = M.shorten(c, c.says[0].a, c.says[0].a + 9.0)
    assert max(b - a for a, b in parts) <= M.HARD + 1e-6
    for x in [p[1] for p in parts[:-1]] + [p[0] for p in parts[1:]]:
        assert not any(w.a + 0.05 < x < w.b - 0.05 for w in c.words), x


def test_skipped_scenes_never_come_back_and_must_keeps_stay():
    c = clip(320, 4, 0.5, banned=[(40, 60)], protect=[(200, 206)])
    got, _ = M.make(c, 60, 70)
    for v in got.values():
        assert S.covered(v.kept, (40.4, 59.6)) < 0.3
        assert S.covered(v.kept, (200, 206)) > 1.0


def test_no_words_no_sound_still_works():
    r = S.Reading(span=(10.0, 250.0), score=lambda a, b: 0.4)
    r.shots = [S.Shot(span=(10.0 + i * 8, 18.0 + i * 8), importance=0.5, act=0.5) for i in range(30)]
    r.cuts = [s.span[0] for s in r.shots[1:]]
    c = M.Clip(r)
    v = M.make(c, 60, 80, both=False)[0]["odd"]
    assert v.notes["longest"] <= M.HARD and v.notes["in_range"] and v.notes["own"] > 0.85 and 0.2 <= v.notes["taken"] <= 0.3


def test_micro_pauses_go_and_every_word_stays():
    c = clip(60, 7, 1.0, hits=0, fillers=True)
    a, b = c.says[0].a, c.says[3].b
    parts, n = M.no_pauses(c, a, b)
    assert n["pauses"] >= 1 and S.total(parts) < b - a - 0.1
    for w in c.words:
        if a <= w.a and w.b <= b:
            got = M.inside(parts, [(w.a, w.b)])
            if w.text.strip(".?") == "um":
                assert got < 0.05
            else:
                assert got > (w.b - w.a) - 0.06, w


def test_you_know_is_only_dropped_when_it_means_nothing():
    def of(text):
        ws = [(t, i * 0.3, i * 0.3 + 0.25) for i, t in enumerate(text.split())]
        r = S.Reading(span=(0.0, 10.0), lines=[W.Line(0, ws[-1][2], text, ws)], score=lambda a, b: 0.5)
        c = M.Clip(r)
        return [(round(a, 2), round(b, 2)) for (a, b), _v in M.spare_words(c, 0, len(c.words))]
    assert of("Do you know him?") == []
    assert len(of("It was, you know, too late.")) == 1
    assert len(of("Um, get down.")) == 1 and len(of("The the door.")) == 1
