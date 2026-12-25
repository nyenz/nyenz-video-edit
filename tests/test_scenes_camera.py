"""Scenes by what they show, the camera operator, and the small rules around them."""

from __future__ import annotations

import math

import pytest

np = pytest.importorskip("numpy")

from editforge import automation as A
from editforge.analysis import camera, meaning, speaker, story as S, words as W


def reading(length=120.0, shot=5.0, units=(), strong=(), scene_of=None):
    """A clip of even shots; ``strong``: indexes of shots that matter; ``units``: (kind, a, b, weight)."""
    r = S.Reading(span=(0.0, length), score=lambda a, b: 0.3)
    n = int(length / shot)
    for i in range(n):
        r.shots.append(S.Shot(span=(i * shot, (i + 1) * shot), importance=0.9 if i in strong else 0.25, scene=scene_of(i) if scene_of else 0, opening=i == 0))
    r.cuts = [i * shot for i in range(1, n)]
    r.act = [0.9 if int(k * S.GRID / shot) in strong else 0.4 for k in range(int(length / S.GRID))]
    r.units = [S.Unit(k, (a, b), w, at=(a + b) / 2, core=(a + 0.05, b - 0.05)) for k, a, b, w in units]
    r.scenes = 1
    return r


def test_no_stutter_inside_a_shot():
    r = reading(length=60, shot=20)
    assert S.fill_glitches(r, [(0, 5), (5.3, 9), (12, 15)]) == [(0, 9), (12, 15)]


def test_a_talk_that_cuts_back_and_forth_is_one_scene():
    a, b, c = (np.eye(8, dtype=np.float32)[i] for i in (0, 1, 2))
    r = reading(length=50)
    for sh, v in zip(r.shots, [a, b, a, b, a, c, c, c, c, c]):
        sh.vec = v
    S.group_scenes(r)
    assert [s.scene for s in r.shots] == [0] * 5 + [1] * 5 and r.scenes == 2
    r.shots[7].credits = True
    S.group_scenes(r)
    assert r.shots[8].scene != r.shots[6].scene


def test_must_keep_never_makes_the_short_too_long():
    r = reading(length=600, units=[("sentence", i * 5.0 + 1, i * 5.0 + 4, 0.5 + (i % 10) / 20) for i in range(120)])
    spans, over = A.fit_protect(r, [(0, 600)], [], 110)
    assert over and S.total(spans) <= 0.8 * 110 + 1e-6
    spans, over = A.fit_protect(r, [(10, 40)], r.units, 110)
    assert not over and S.covered(spans, (10, 40)) == pytest.approx(30) and S.total(spans) <= 0.4 * 110 + 1e-6


def test_credits_are_only_feared_at_the_ends():
    n = 1000
    j = A.Judged([0.5] * n, [0.5] * n, [0.5] * n, [])
    flat = {k: [0.0] * n for k in ("action", "feeling", "talk", "view", "empty", "hits", "cries")}
    A.blend(j, dict(flat, text=[1.0] * n))
    assert j.score[5] < j.score[500] - 1


# ------------------------------------------------------------------ the camera
def _face(cx, f0, f1):
    return speaker.Face(frames=list(range(f0, f1)), boxes=[(cx - 0.05, 0.2, 0.1, 0.3)] * (f1 - f0))


def test_the_camera_cuts_between_two_speakers_and_holds_still():
    tk = speaker.Talk(0, [_face(0.2, 0, 250), _face(0.8, 0, 250)], [0] * 100 + [-1] * 10 + [1] * 140)
    path, how = camera.plan(0, 10, 0.3, tk)
    assert how == ["still", "still"]
    assert path[0][1] == pytest.approx(0.2) and path[-1][1] == pytest.approx(0.8)
    jump = [q[0] - p[0] for p, q in zip(path, path[1:]) if abs(q[1] - p[1]) > 0.3]
    assert len(jump) == 1 and jump[0] <= 0.01                   # it cuts, it does not swing across


def test_the_camera_pans_follows_and_ignores_jitter():
    assert camera.plan(0, 4, 0.3, None, [(0, 0.2), (4, 0.7)])[1] == ["pan"]
    assert camera.plan(0, 6, 0.3, None, [(i * 0.2, 0.5 + 0.25 * math.sin(i * 0.4)) for i in range(31)])[1] == ["follow"]
    path, how = camera.plan(0, 4, 0.3, None, [(i * 0.2, 0.5 + 0.01 * (-1) ** i) for i in range(21)])
    assert how == ["still"] and len({c for _t, c in path}) == 1
    assert camera.plan(0, 4, 0.3)[0] == []
    path, _ = camera.plan(0, 4, 0.3, None, [(0, 0.0), (4, 0.02)])
    assert all(0.15 - 1e-6 <= c <= 0.85 for _t, c in path)      # never past the edge of the picture


def test_a_very_short_look_keeps_the_window_where_it_was():
    tk = speaker.Talk(0, [_face(0.2, 0, 250), _face(0.8, 0, 250)], [0] * 120 + [1] * 10 + [0] * 120)
    path, _ = camera.plan(0, 10, 0.3, tk)
    assert max(c for _t, c in path) < 0.3


def test_an_edit_with_small_cuts_is_one_scene_for_the_camera():
    pieces = [{"start": a, "end": b} for a, b in [(0, 1.5), (1.6, 3), (4, 5), (5.1, 6), (20, 21)]]
    groups = camera.joined(pieces, [3.5])                       # the movie changes shot at 3.5
    assert groups == [[0, 1], [2, 3], [4]]
    path, _ = camera.plan(0, 3, 0.3, None, [(0, 0.2), (3, 0.7)])
    one, two = camera.part(path, 0, 1.5), camera.part(path, 1.6, 3)
    assert one[0][0] == 0 and one[-1][0] == 1.5 and two[0][0] == 1.6 and two[-1][0] == 3
    assert 0 <= two[0][1] - one[-1][1] < 0.03                   # it goes on where it was (0.1 s later), it does not start again


def test_a_jump_to_another_face_is_never_a_flash():
    path = [(0, 0.2), (2, 0.2), (2.002, 0.8), (5, 0.8)]
    assert {c for _t, c in camera.part(path, 1.8, 4)} == {0.8} and {c for _t, c in camera.part(path, 0.5, 2.2)} == {0.2}
    assert len({c for _t, c in camera.part(path, 1, 3)}) == 2


# ------------------------------------------------------------------ words
def test_captions_go_on_over_small_cuts_and_lose_only_what_is_gone():
    ln = W.Line(0, 3, "one two three", [("one", 0, 0.9), ("two", 1, 1.9), ("three", 2, 3)])
    assert W.still_said([ln], [(0, 0.95), (1.0, 1.95), (2.0, 3.0)])[0].text == "one two three"
    assert W.still_said([ln], [(0, 0.95), (2.0, 3.0)])[0].text == "one three"
    assert W.still_said([ln], [(5, 6)]) == [] and W.still_said([W.Line(0, 2, "no times")], [(0, 0.9), (1, 2)])


def test_captions_are_short_and_keep_the_words_own_times():
    ws = [W.Line(0, 0, "")] and [type("w", (), dict(text=t, start=i * 0.4, end=i * 0.4 + 0.3))() for i, t in enumerate("We should have about ten minutes, so follow me now.".split())]
    line = W.from_words(ws)[0]
    cues = W.chunks(line)
    assert " ".join(c[2] for c in cues) == line.text
    assert all(len(c[2].split()) <= 6 for c in cues) and len(cues[-1][2].split()) > 1
    assert cues[0][0] == 0 and all(a[1] <= b[0] + 0.01 for a, b in zip(cues, cues[1:]))
    assert " ".join(c[2] for c in W.chunks(W.Line(5, 9, "one two three four five six seven eight nine"))) == "one two three four five six seven eight nine"


def test_what_carries_the_story_weighs_more_than_small_talk():
    if not meaning.available():
        pytest.skip("onnxruntime not here")
    v = meaning.weigh(["Yeah.", "The robots will destroy the city unless we stop them tonight.", "Okay.", "We have one night to stop the robots.", "What?"])
    assert min(v[1], v[3]) > max(v[0], v[2], v[4])
    assert meaning.weigh(["Je ne sais pas quoi faire maintenant", "Nous devons partir avant la nuit"]) is None


def test_whisper_is_given_sound_not_a_file_and_long_words_are_cut(monkeypatch):
    """faster-whisper's own file reader broke with a newer PyAV; every transcript failed and nothing said so."""
    from pathlib import Path
    from editforge.analysis import speech
    seen = {}

    class Seg:
        words = [type("w", (), dict(word=" Hello", start=1.0, end=80.0))(), type("w", (), dict(word=" there", start=80.1, end=80.4))()]

    class Model:
        def transcribe(self, sound, **kw):
            seen["sound"] = sound
            return [Seg()], type("i", (), {"language": "en"})()
    monkeypatch.setattr(speech, "whisper_available", lambda: True)
    monkeypatch.setattr(speech, "_whisper_model", lambda model, dev: Model())
    got, lang = speech.transcribe(str(Path(__file__).parent / "data" / "speech_silero.flac"), start=2.0, length=3.0)
    assert isinstance(seen["sound"], np.ndarray) and abs(len(seen["sound"]) / 16000 - 3.0) < 0.1
    assert lang == "en" and got[0].end - got[0].start <= speech.WORD_MAX + 1e-6


def test_a_failing_whisper_is_not_called_no_words():
    def broken(path, a, b):
        raise RuntimeError("no model")
    with pytest.raises(RuntimeError):
        W.get_lines("/nowhere.mp4", 0, 10, whisper=broken)


def test_two_readings_keep_the_surer_one_stretch_by_stretch():
    from editforge.analysis.speech import Word, best_of
    whole = [Word("mumble", 1, 1.4, 0.2), Word("we", 10, 10.2, 0.9), Word("must", 10.2, 10.5, 0.9), Word("go", 10.5, 10.8, 0.9)]
    alone = [Word("hello", 1, 1.3, 0.9), Word("there", 1.3, 1.7, 0.9), Word("go", 10.5, 10.8, 0.8), Word("now", 20, 20.4, 0.7)]
    assert [w.text for w in best_of(whole, alone)] == ["hello", "there", "we", "must", "go", "now"]
    assert best_of([], alone) == alone and best_of(whole, []) == whole


def test_a_caption_never_runs_from_one_sentence_into_the_next():
    from editforge.planner.captions import group_lines
    ws = [(t, i * 0.45, i * 0.45 + 0.42) for i, t in enumerate("these are the facts as we know them. There is an epidemic of mass murder".split())]
    cues = [ln.text for ln in group_lines(ws)]
    assert not any("them. There" in c for c in cues) and " ".join(cues) == " ".join(w[0] for w in ws)
