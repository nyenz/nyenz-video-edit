"""'Understand the scenes' and 'Make it make sense': the editor's rules, on clips where the right answer is known."""

from __future__ import annotations

from editforge.analysis import story as S
from editforge.analysis import talk

STEP = talk.STEP


def probs_with(talking, length):
    """Silero-like probabilities: 0.95 inside each (from, to) of ``talking``, else 0.02."""
    n = int(length / STEP) + 1
    return [0.95 if any(a <= i * STEP < b for a, b in talking) else 0.02 for i in range(n)]


def clip(length=30.0, cuts=(), talking=(), hits=(), still=(), quiet_db=-40.0, loud_db=-10.0):
    """A clip: shots between ``cuts``, someone talks in ``talking``, hits at ``hits``, ``still`` = frozen quiet spans."""
    probs = probs_with(talking, length)
    fine = [quiet_db] * int(length / S.FINE + 2)
    for t in hits:
        for i in range(int(t / S.FINE), int(t / S.FINE) + 3):
            fine[i] = loud_db

    def hop(name, a, b):
        frozen = any(x <= a + 0.01 and b <= y + 0.01 for x, y in still)
        talk_share = sum(1 for i in range(int(a / STEP), int(b / STEP)) if i < len(probs) and probs[i] > 0.5) / max(1, int((b - a) / STEP))
        return {"talk": talk_share, "loud": 0.0 if frozen else 0.5, "motion": 0.0 if frozen else 0.6, "score": 0.1 if frozen else 0.5,
                "mraw": 0.5 if frozen else 12.0, "db": -40.0 if frozen else -20.0}[name]
    return S.read_clip((0.0, length), list(cuts), probs, STEP, fine, hop, None, -15.0, S.STILL, -30.0)


def test_spans():
    assert S.norm([(3, 4), (0, 1), (0.5, 2)]) == [(0.0, 2.0), (3.0, 4.0)]
    assert S.sub([(0, 10)], [(2, 3), (5, 6)]) == [(0.0, 2.0), (3.0, 5.0), (6.0, 10.0)]
    assert S.inter([(0, 5)], [(4, 8)]) == [(4.0, 5.0)] and S.total([(0, 1), (2, 4)]) == 3


def test_reading_finds_sentences_hits_scenes_and_dead_shots():
    r = clip(30, cuts=[10, 20], talking=[(1, 3), (3.3, 5)], hits=[15], still=[(20, 30)])
    sents = [u for u in r.units if u.kind == "sentence"]
    assert len(sents) == 1 and sents[0].span[0] < 1.0 and sents[0].span[1] > 5.0      # a short pause: one sentence
    assert [round(u.at, 1) for u in r.units if u.kind == "beat"] == [15.0]
    assert [s.dead for s in r.shots] == [False, False, True]                              # only the frozen, quiet, silent shot


def test_a_quiet_build_up_that_still_moves_is_not_dead():
    r = clip(20, cuts=[10], talking=[])                                                   # quiet, nobody talks, but it moves
    assert not any(s.dead for s in r.shots)


def test_a_cut_sentence_is_finished_and_a_hit_gets_its_run_up():
    r = clip(30, cuts=[], talking=[(2, 6)], hits=[20])
    kept = [(0, 3), (19.9, 21)]                                     # the pattern cut the sentence and the swing before the hit
    k, notes = S.plan(r, kept, [], 1, 60)
    sent = next(u for u in r.units if u.kind == "sentence")
    assert S.covered(k, sent.span) >= sent.span[1] - sent.span[0] - 0.01
    assert S.covered(k, (19.1, 20.7)) > 1.5                         # the aim before the hit and the reaction after it
    assert notes["finished"] >= 1 and notes["beats"] >= 1 and notes["cut_sentences"] == 0


def test_dead_shots_go_and_a_used_scene_gets_its_opening_back():
    r = clip(40, cuts=[10, 20, 30], still=[(20, 30)])
    for k_, sh in enumerate(r.shots):                               # place 0: shot 0; place 1: shots 1..3 (opens with shot 1)
        sh.scene = 0 if k_ == 0 else 1
        sh.opening = k_ in (0, 1)
    r.scenes = 2
    kept = [(0, 5), (21, 29), (31, 39)]                             # the opening shot of place 1 was cut away
    k, notes = S.plan(r, kept, [], 1, 60)
    assert S.covered(k, (20, 30)) == 0 and notes["dead"] == 1      # the frozen, silent shot is gone
    assert S.covered(k, (10, 11.2)) > 1.0 and notes["openings"] == 1


def test_no_flash_of_a_shot_at_a_cut():
    r = clip(20, cuts=[5.0, 10.0])
    k, notes = S.plan(r, [(0.0, 2.0), (4.8, 9.0)], [], 1, 60)       # 0.2 s of the shot before the cut: a flash
    assert S.covered(k, (4.8, 5.0)) == 0 and S.covered(k, (5.0, 9.0)) == 4.0 and S.check(r, k, 1, 60)["flash_cuts"] == 0


def test_the_length_is_fitted_with_whole_pieces_and_never_half_a_sentence():
    r = clip(60, cuts=[10, 20, 30, 40, 50], talking=[(12, 18), (42, 47)])
    k, notes = S.plan(r, [(0, 60)], [], 20, 30)
    assert 20 - 0.5 <= S.total(k) <= 30 + 0.5
    for u in r.units:
        have = S.covered(k, u.span)
        assert have < 0.05 or have > u.span[1] - u.span[0] - 0.05     # whole or not at all
    assert S.covered(k, (12, 18)) > 5.9 and S.covered(k, (42, 47)) > 4.9   # the talking is what stays


def test_too_short_is_filled_with_good_removed_seconds_not_dead_ones():
    r = clip(40, cuts=[20], still=[(20, 40)])
    removed = [(i, i + 1) for i in range(3, 40, 4)]
    kept = S.sub([(0, 40)], removed)
    k, notes = S.plan(r, S.inter(kept, [(0, 8)]), removed, 15, 20)
    assert S.covered(k, (20, 40)) == 0                               # nothing from the dead shot
    assert notes["short"] or S.total(k) >= 15 - 0.5


def test_sections_for_the_edit_page_keep_the_removed_seconds_as_off():
    pieces = S.to_pieces([(0, 3), (4, 8)], [(3, 4), (7, 8)], [6.0])
    assert [(p["start"], p["end"], p["off"]) for p in pieces] == [(0, 3, False), (3, 4, True), (4, 6, False), (6, 8, False)]


def lined(length, cuts, lines, still=()):
    """A clip with these lines said (Line objects); the speech finder hears them too."""
    from editforge.analysis import words as W
    r0 = clip(length, cuts=cuts, talking=[(l.start, l.end) for l in lines], still=still)
    return S.read_clip((0.0, length), list(cuts), probs_with([(l.start, l.end) for l in lines], length), STEP,
                       [-40.0] * int(length / S.FINE + 2), lambda n, a, b: 0.5 if n != "mraw" else 12.0, None, -15.0,
                       lines=lines, names=["Riddick"]), r0


def test_a_question_and_its_answer_are_kept_together():
    from editforge.analysis import words as W
    r, _ = lined(30, [], [W.Line(2, 3.5, "Where is Riddick?"), W.Line(4, 5, "Gone.")])
    assert any(u.kind == "exchange" for u in r.units)
    k, notes = S.plan(r, [(0, 3)], [], 1, 60)                              # the cuts kept only the question
    assert S.covered(k, (4, 5)) > 0.9 and notes["exchanges"] >= 1
    assert "a question without its answer" not in S.viewer(r, k, 1, 60)


def test_your_must_keep_stays_and_your_skip_takes_whole_sentences():
    from editforge.analysis import words as W
    r, _ = lined(40, [10, 20, 30], [W.Line(9, 11.5, "This crosses the cut.")])
    k, notes = S.plan(r, [(0, 40)], [], 5, 12, protect=[(30, 40)], banned=[(0, 10)])
    assert S.covered(k, (30, 40)) == 10                                      # must keep: in, even past the length
    assert S.covered(k, (0, 10)) == 0 and S.covered(k, (9, 11.5)) == 0       # the skipped scene and the whole sentence across it


def test_the_app_asks_only_when_unsure_and_suggests_must_keep_for_the_story():
    from editforge.analysis import words as W
    r, _ = lined(40, [10, 20, 30], [W.Line(12, 13, "Where is Riddick?"), W.Line(13.5, 15, "Dead.")], still=[(30, 40)])
    sug = {p.index: (p.suggest, p.sure) for p in r.places}
    assert any(s == "must" for s, _ in sug.values())                         # the question and answer
    assert r.places and all(isinstance(p.why, str) and p.why for p in r.places)


def test_a_weak_start_is_cut_for_a_strong_hook():
    r = clip(40, cuts=[4, 8], talking=[(9, 20)])
    for sh in r.shots[:2]:                                                   # two dull shots first
        sh.importance = 0.0
    r.score = lambda a, b: 0.1 if b <= 8.01 else 0.8
    k, notes = S.plan(r, [(0, 30)], [], 10, 40)
    assert notes["hook"] >= 1 and k[0][0] >= 4.0


def test_improve_options_on_selected_sections():
    from editforge.analysis import words as W
    r, _ = lined(40, [10, 20, 30], [W.Line(12, 14, "Where is he?"), W.Line(14.4, 15.5, "Gone.")], still=[(20, 30)])
    win = (0.0, 40.0)
    r.shots[2].dead = True                                                      # 20..30: nothing happens
    k, rem, msg = S.improve(r, [(12.5, 13.5)], [], "words", win)               # half a question: finished with its answer
    assert S.covered(k, (12, 15.5)) > 3.3 and "finished" in msg
    k, rem, msg = S.improve(r, [(0, 40)], [], "tighten", win)                   # the dead shot goes, every word stays
    assert S.covered(k, (21, 29)) == 0 and S.covered(k, (12, 15.5)) > 3.4
    assert S.covered(rem, (21, 29)) > 7                                         # what went is kept, switched off
    k, rem, msg = S.improve(r, [(0, 8)], [], "breathe", win)
    assert S.total(k) > 8.3
    k, rem, msg = S.improve(r, [(0, 40)], [], "fit", win, seconds=12)
    assert S.total(k) <= 12.01 and S.covered(k, (12, 15.5)) in (0, pytest_approx(3.5))


def pytest_approx(v):
    import pytest
    return pytest.approx(v, abs=0.2)
