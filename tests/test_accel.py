"""The fast engine (accel.py): the same answers, the next way takes over when one fails, and the graphics chip is only used
after a check in a program of its own. No graphics chip is needed here: a pretend one is used."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("onnxruntime")

from editforge import accel as A

MODELS = Path(A.__file__).resolve().parent / "models"
SFACE = MODELS / "sface.onnx"
X = {"data": np.random.default_rng(3).random((1, 3, 112, 112), dtype=np.float32) * 255}
needs_ov = pytest.mark.skipif(A.core() is None, reason="OpenVINO is not here")


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "_folder", lambda: tmp_path)
    return tmp_path


@needs_ov
@pytest.mark.parametrize("name,feed", [("sface.onnx", X), ("expression.onnx", X),
                                       ("lrasd_visual_frontend.onnx", {"visual_feature": np.random.default_rng(4).random((1, 30, 112, 112), dtype=np.float32) * 255})])
def test_same_answers_as_before(name, feed):
    new, old = A.Session(MODELS / name, static=name != "lrasd_visual_frontend.onnx"), A._ort(MODELS / name)
    feed = {old.get_inputs()[0].name: next(iter(feed.values()))}
    assert new.where == "processor"
    a, b = new.run(None, feed)[0], old.run(None, feed)[0]
    assert np.abs(a - b).max() <= 1e-3 * np.abs(b).max()
    assert [i.name for i in new.get_inputs()] == [i.name for i in old.get_inputs()][:len(new.get_inputs())]
    assert [o.name for o in new.get_outputs()] == [o.name for o in old.get_outputs()]


def test_without_openvino_it_works_as_before(monkeypatch):
    monkeypatch.setattr(A, "core", lambda: None)
    s = A.Session(SFACE, static=True)
    assert "onnxruntime" in s.where and s.run(None, X)[0].shape == (1, 128)


@needs_ov
def test_a_way_that_fails_while_working_hands_over(monkeypatch):
    s = A.Session(SFACE, static=True)
    monkeypatch.setattr(s._s, "run", lambda *a: (_ for _ in ()).throw(RuntimeError("the chip went away")))
    s.where = "graphics chip"
    assert s.run(None, X)[0].shape == (1, 128) and "onnxruntime" in s.where
    assert A._load()["models"]["sface.onnx"]["use"] is False                      # and it is not tried again next time


@needs_ov
def test_the_chip_is_used_only_when_the_check_said_so(monkeypatch, home):
    monkeypatch.setattr(A, "chip", lambda: "Pretend chip")
    asked = []

    def pretend(path):
        asked.append(path.name)
        d = A._load()
        d["models"][path.name] = {"use": True, "times": 3.0}
        A._save(d)
    monkeypatch.setattr(A, "_check_in_own_program", pretend)
    m = Path("/x/transnetv2.onnx")
    assert A.use_chip(m) and A.use_chip(m) and asked == ["transnetv2.onnx"]       # checked once
    assert not A.use_chip(SFACE)                                                   # not one of the big ones: never
    monkeypatch.setattr(A, "chip", lambda: "Pretend chip, new driver")
    assert A.use_chip(m) and len(asked) == 2                                       # another driver: checked again
    for _ in range(2):                                                             # the app died twice while the chip worked
        (home / "accel.busy").write_text("999999", encoding="utf-8")
        A.use_chip(m)
    assert not A.use_chip(m)


@needs_ov
def test_a_check_that_crashes_only_means_no_chip(monkeypatch, home):
    monkeypatch.setattr(A, "chip", lambda: "Pretend chip")
    monkeypatch.setenv("EDITFORGE_HOME", str(home))
    assert not A.use_chip(Path("/nowhere/transnetv2.onnx"))                        # (its own program cannot even open the file)
    assert A._load()["models"]["transnetv2.onnx"]["use"] is False


@needs_ov
def test_the_check_wants_the_same_answer_and_a_real_win(monkeypatch):
    monkeypatch.setattr(A, "GPU_MODELS", {"sface.onnx": (1, 3, 112, 112)})
    real = A._Ov.run
    monkeypatch.setattr(A, "FASTER", 0.0)
    assert A.check(SFACE, "CPU")["use"] is True                                    # (the processor against itself: equal)
    n = [0]

    def off(self, names, feed):
        n[0] += 1
        return [v * (1.01 if n[0] > 3 else 1.0) for v in real(self, names, feed)]
    monkeypatch.setattr(A._Ov, "run", off)
    monkeypatch.setattr(A, "FASTER", 0.0)
    got = A.check(SFACE, "CPU")
    assert got["use"] is False and "differ" in got["why"]


def test_faces_are_found_as_opencv_finds_them():
    cv2 = pytest.importorskip("cv2")
    if A.core() is None:
        pytest.skip("OpenVINO is not here")
    from editforge.analysis import yunet
    from test_beats_faces import _face_photo
    photo = _face_photo()
    if not photo:
        pytest.skip("no sample face")
    img = cv2.resize(cv2.imread(photo), (500, 380))
    fast, old = yunet.finder((500, 380)), yunet._opencv((500, 380), 0.7, 0.3, 50)
    assert type(fast).__name__ == "_Fast"
    a, b = fast.detect(img)[1], old.detect(img)[1]
    assert a is not None and a.shape == b.shape and np.abs(a - b).max() < 0.05
    fast.s = None                                                                  # the engine is gone: OpenCV goes on
    assert np.abs(fast.detect(img)[1] - b).max() < 1e-6


def test_side_by_side_keeps_the_order_and_shows_errors():
    import time
    from editforge.core.pool import ahead, in_order
    assert list(in_order(lambda k: (time.sleep(0.002 * (5 - k % 5)), k)[1], range(40), 4)) == list(range(40))
    got = []
    with pytest.raises(ZeroDivisionError):
        for v in in_order(lambda k: 1 // (3 - k), range(9), 3):
            got.append(v)
    assert len(got) == 3
    assert list(ahead(iter(range(30)), 4)) == list(range(30)) and list(ahead(iter([]))) == []

    def bad():
        yield 1
        raise ValueError("broken")
    it = ahead(bad())
    assert next(it) == 1
    with pytest.raises(ValueError):
        next(it)


def test_several_stretches_are_heard_exactly_as_one_by_one():
    from editforge.analysis import talk
    wav = talk.read_audio(str(Path(__file__).parent / "data" / "speech_silero.flac"), 0, 24)
    parts = [wav[i * 96000:(i + 1) * 96000] for i in range(4)]
    lis = talk.Listener()
    a, b = lis.probs_of(parts), [lis.probs(p) for p in parts]
    assert np.abs(np.array(a) - np.array(b)).max() < 1e-5
    assert lis.probs_of([parts[0], parts[1][:50000]]) == [lis.probs(parts[0]), lis.probs(parts[1][:50000])]


def test_a_full_computer_gets_the_small_engine(monkeypatch):
    from editforge.core import resources
    monkeypatch.setattr(resources, "available_memory_mb", lambda: 2000.0)
    assert not A._room(Path("sound-split-1.onnx")) and A._room(SFACE)


def test_talk_the_splitter_lost_is_still_heard():
    from editforge import autoread as R
    from editforge.analysis import speaker
    assert R.talks([0.9, 0.1, 0.1, 0.6], [0.2, 0.95, 0.6]) == [0.9, 0.95, 0.1, 0.6]
    from editforge.analysis.talk import read_audio
    wav = read_audio(str(Path(__file__).parent / "data" / "speech_silero.flac"), 0, 12)
    half = wav.copy()
    half[6 * 16000:] = 0                                                           # the "voices" lost the second half
    use = speaker._where_voices(half, wav, 300)
    assert use[:130].mean() > 0.9 and use[170:].mean() < 0.5                       # there the whole sound is listened to
