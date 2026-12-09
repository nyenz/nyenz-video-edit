"""1.40.7 Finish the sentences: the speech model (Silero VAD, inside the app) hears where talking stops near the ends of
sections, on real speech."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("numpy")
pytest.importorskip("onnxruntime")
from editforge.analysis import talk as T  # noqa: E402

SPEECH = str(Path(__file__).parent / "data" / "speech_silero.flac")
# where talking is in it (seconds): 0-1.95, 2.72-4.61, 4.99-6.82, 9.34-10.27, 10.40-11.39, 11.46-13.28, 13.57-14.27 ...
# and 20.38-26.34 without a pause


def test_the_model_ships_inside_the_app_and_hears_real_speech():
    assert T.MODEL.is_file() and T.MODEL.stat().st_size > 1_000_000
    assert (T.MODEL.parent / "silero_vad.LICENSE").is_file()
    p = T.Listener().probs(T.read_audio(SPEECH, 0, 9))
    talk = [i * T.STEP for i, x in enumerate(p) if x > 0.5]
    assert any(t < 1.9 for t in talk) and not any(7.2 < t < 9.0 for t in talk)      # talking, then a quiet


def test_where_to_end_and_start():
    e = T.sentence_edges(SPEECH, [(0.0, 1.0), (3.5, 8.0), (10.0, 12.0), (21.0, 23.0), (0.0, 30.0)], 30.0)
    assert 1.95 < e[0]["end"] < 2.4 and e[0]["end_why"] == ""           # cut at 1.0 in the middle of a sentence: to its end
    assert e[0]["start"] is None                                        # starts at 0: nothing before
    assert e[1]["end"] is None and e[1]["end_why"] == "quiet"           # ends in a quiet: left as it is
    assert 2.4 < e[1]["start"] < 2.75 and e[1]["start_why"] == ""      # started mid-sentence: to where it starts
    assert 13.0 < e[2]["end"] < 13.8 and 9.0 < e[2]["start"] < 9.4
    assert e[3]["end"] is None and e[3]["end_why"] == "long"            # 6 s of talking without a pause: left as it is
    assert e[4]["end"] is None and e[4]["start"] is None                 # the whole file: nothing to do
    # a smaller limit: the same place is too far (or a breath is used)
    e2 = T.sentence_edges(SPEECH, [(10.0, 12.0)], 30.0, max_end=0.6, starts=False)
    assert e2[0]["end_why"] in ("long", "breath") and e2[0]["start"] is None
    if e2[0]["end"] is not None:
        assert 12.0 < e2[0]["end"] <= 12.75


def test_many_short_sections_are_heard_in_one_go():
    import time
    t = time.time()
    e = T.sentence_edges(SPEECH, [(i * 1.0, i * 1.0 + 0.5) for i in range(28)], 30.0)
    assert len(e) == 28 and time.time() - t < 20
    assert sum(1 for x in e if x["end"]) >= 10


def test_the_server_checks_what_it_is_given(tmp_path):
    from editforge.core.errors import EditForgeError
    from editforge.web import server as SV

    class Fake:
        def resolve_input(self, x):
            return SPEECH
    h = SV.Handler.__new__(SV.Handler) if hasattr(SV, "Handler") else None
    if h is None:
        pytest.skip("no handler class")
    h.state = Fake()
    with pytest.raises(EditForgeError):
        h._sentences({"input": "x", "ranges": []})
    with pytest.raises(EditForgeError):
        h._sentences({"input": "x", "ranges": [[3, 1]]})
    with pytest.raises(EditForgeError):
        h._sentences({"input": "x", "ranges": [["a", 1]]})
    r = h._sentences({"input": "x", "ranges": [[0, 1.0]], "max_end": 99})
    assert 1.95 < r["edges"][0]["end"] < 2.4
