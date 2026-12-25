"""What the app reads about a movie, and the story plan made of it. No internet: the pages are small samples."""

from __future__ import annotations

import threading
from types import SimpleNamespace as NS

import pytest

from editforge import automation as A, autoread as R, project as P
from editforge.analysis import clipwords, knowledge as K, method, movietype, story as S, storyplan as SP

PAGE = """{{Infobox film}}
'''Iron Gate''' is a 2006 war film directed by [[Ann Bell]].

==Plot==
King [[Leo]] trains his men in the hills. A messenger demands earth and water, and Leo kicks him into a well.
Queen Mara begs the council for help. The first wave of soldiers attacks the narrow pass. Leo kills a giant with a spear.
A traitor shows the enemy a hidden path. Leo and his men die under a rain of arrows. Mara tells the story to the council.

==Cast==
* [[Gerard Hill]] as King Leo: ruler of the city
* [[Lena Hart]] as Queen Mara, his wife
* [[Tom Reed]] as the Messenger

==Reception==
Critics praised the first battle and its slow motion.

[[Category:2006 films]]
[[Category:War films]]
"""


def movie(**kw):
    m = K.Movie("Iron Gate", 2006, plot=K.sentences(K.plain(K.sections(PAGE)["plot"])),
                people=[K.Person("Leo", "Gerard Hill", 0, "m", told=1.0, places=["Wikipedia"]), K.Person("Mara", "Lena Hart", 1, "f", told=0.5, places=["Wikipedia"])],
                quotes=[K.Quote("Tonight we eat with the ghosts of our fathers!", "Leo")], places=[{"name": "Wikipedia", "ok": True, "note": "plot", "url": ""}])
    for k, v in kw.items():
        setattr(m, k, v)
    return m


def line(a, b, text):
    return NS(start=a, end=b, text=text)


def test_a_page_is_read_into_plot_and_cast():
    secs = K.sections(PAGE)
    plot = K.sentences(K.plain(secs["plot"]))
    assert plot[0] == "King Leo trains his men in the hills." and len(plot) == 8
    cast = K.cast_lines(secs["cast"])
    assert [c[0] for c in cast] == ["Gerard Hill", "Lena Hart", "Tom Reed"] and "Leo" in cast[0][1]


def test_the_same_person_from_two_places_is_one():
    got = K.merge_people([[K.Person("Leo", "Gerard Hill", 0, places=["Wikipedia"])], [K.Person("King Leo", "Gerard Hill", 0, "m", places=["Wikidata"])]])
    assert len(got) == 1 and got[0].places == ["Wikipedia", "Wikidata"] and got[0].sex == "m"


def test_an_episode_is_known_by_its_file_name():
    assert K.episode_of("Dark.Harbor.S02E05.1080p.mkv")[1] == (2, 5)
    got = R.series(["Dark.Harbor.S02E05.1080p.mkv"])
    assert got["how"] == "tvmaze" and got["episode"] == [2, 5]
    assert R.series(["Iron Gate (2006).mp4"]) is None


def test_a_busy_search_falls_back_to_the_page_itself(monkeypatch):
    monkeypatch.setattr(movietype, "_get", lambda *a, **k: (_ for _ in ()).throw(OSError("429")))
    monkeypatch.setattr(K, "raw_page", lambda place, page: PAGE if page == "Iron Gate" else "")
    got = movietype.lookup("iron gate", 2006)
    assert got["page"] == "Iron Gate" and got["type"] == "action"
    # the year stands only in the page's categories, a year later than the festival's
    monkeypatch.setattr(K, "raw_page", lambda place, page: PAGE.replace("a 2006 war", "a war") if page == "Iron Gate" else "")
    assert movietype.lookup("Iron Gate", 2005)["page"] == "Iron Gate"
    with pytest.raises(OSError):                                        # another film of that name: not taken for this one, and the failure is not hidden
        movietype.lookup("Iron Gate", 1950)


def test_a_place_that_does_not_answer_is_said(monkeypatch, tmp_path):
    def raw(place, page):
        if place == K.QUOTE:
            raise OSError("no answer")
        return PAGE if "Iron" in page else ""
    monkeypatch.setattr(K, "raw_page", raw)
    monkeypatch.setattr(K, "fetch", lambda *a, **k: (_ for _ in ()).throw(OSError("no answer")))
    m = K.find(page="Iron Gate", cache=tmp_path)
    ok = {p["name"]: p["ok"] for p in m.places}
    assert ok["Wikipedia"] and not ok["Wikidata"] and not ok["Wikiquote"]
    assert m.known() and all(p["note"] for p in m.places if not p["ok"])
    assert A.know_view(m)["plot"][0].startswith("King Leo")


def test_sentences_become_pictures():
    got = SP.seen_as("Leo kills a giant with a spear, and Mara begs the council.", movie().people)
    assert "a man kills a giant with a spear" in got and all("leo" not in g and "mara" not in g for g in got)


def test_remembered_lines_are_found_though_heard_a_little_wrong():
    lines = [line(0, 2, "Hold the line."), line(3, 6, "Tonight we eat with the ghosts of our father."), line(7, 9, "Move!")]
    got = SP.remembered(movie(), lines)
    assert len(got) == 1 and got[0].span == (3, 6) and got[0].who == "Leo" and got[0].famous


@pytest.mark.skipif(not clipwords.available(), reason="the word half of CLIP is not here")
def test_words_and_pictures_speak_the_same_numbers():
    v = clipwords.embed(["a man fighting with a sword", "a sword fight between two men", "a bowl of fruit on a table"])
    assert v.shape == (3, 512) and float(v[0] @ v[1]) > float(v[0] @ v[2]) + 0.05


def reading(cast=None):
    shots = [S.Shot((float(i * 4), float(i * 4 + 4)), scene=i) for i in range(5)]
    for s in shots:
        s.importance = 0.4
    units = [S.Unit("sentence", (4.5, 6.5), 0.8), S.Unit("beat", (9.0, 9.6), 0.7, at=9.3)]
    return NS(shots=shots, units=units, lines=[line(4.5, 6.5, "We hold here.")], span=(0.0, 20.0), cuts=[4.0, 8.0, 12.0, 16.0], air=[])


def test_every_piece_gets_a_job_and_a_reason():
    plan = SP.Plan(moments=[SP.Moment("a man kills a giant with a spear", (12.0, 16.0), 2.8, places=2)], lines=[])
    kept = [(0.0, 2.0), (4.5, 6.5), (8.8, 10.4), (13.0, 15.0), (16.5, 18.0)]
    got = SP.why(reading(), kept, kept, plan)
    assert [g[2] for g in got] == ["opening", "story", "clash", "epic moment", "ending"]
    assert "We hold here" in got[1][3] and "told in 2 places" in got[3][3] and all(g[3] for g in got)
    assert SP.left_out(reading(), [(0.0, 2.0)], plan) == ["a man kills a giant with a spear"]


def test_reasons_are_kept_with_the_project():
    kept = P.clean_project({"pieces": [{"start": 0, "end": 2}], "version": "odd", "why": [[0, 2, "opening", "x" * 900], ["a", 2, "", ""], [5, 3, "", ""]]}, 20.0)
    assert kept["why"] == [[0.0, 2.0, "opening", "x" * 240]] and "why" in P.META_KEYS


def picked(plan):
    return {"plan": plan, "plan_tables": {}, "reading": reading(), "start": 0.0, "end": 20.0, "item": {"file": "f"}}


def test_the_plan_locks_in_only_a_quarter_of_the_short():
    plan = SP.Plan(moments=[SP.Moment(f"m{i}", (i * 10.0, i * 10.0 + 6.0), 3.0) for i in range(20)],
                   lines=[SP.Known("a line", "", (300.0, 303.0), famous=True), SP.Known("another", "", (310.0, 312.0), famous=True, on=False)])
    got = R.must_stay(picked(plan), 100.0)
    assert S.total(got) <= 25.0 and S.covered(got, (300.0, 303.0)) == pytest.approx(3.0) and S.covered(got, (310.0, 312.0)) == 0


def test_your_changes_to_a_plan():
    m = movie()
    q = picked(SP.Plan(where=(1, 2), guess=True, passage=m.plot[1:3], who=[SP.Who("Leo", main=True), SP.Who("Mara")],
                       moments=[SP.Moment("x", (0, 4), 2.0, on=False)], lines=[SP.Known("l", "", (1, 2), famous=True)]))
    assert R.change_plan(q, m, {"who": {"Mara": True, "Leo": False}, "moments": {"0": True}, "lines": {"0": False}})
    p = q["plan"]
    assert [w.main for w in p.who] == [False, True] and p.moments[0].on and not p.guess and not p.lines[0].on
    assert R.change_plan(q, m, {"from": 4}) and p.passage[0] == m.plot[4] and p.before == m.plot[3]
    assert not R.change_plan(q, m, {"from": 999}) and not R.change_plan(q, m, {})


def test_changes_are_cleaned_and_merged():
    dirty = {"1": {"from": 3, "who": {"Leo": 1}, "bad": 2}, "x": {"from": 1}, "2": "no", "3": {"from": True}}
    assert A.clean_changes(dirty) == {"1": {"from": 3, "who": {"Leo": True}}}
    old = {"1": {"moments": {"0": False}, "who": {"Leo": False}}}
    assert A.merge_changes(old, {"1": {"from": 2, "who": {"Mara": True}}}) == {"1": {"who": {"Leo": False, "Mara": True}, "from": 2}}


def test_an_unknown_movie_still_gets_a_plan():
    cast = NS(faces=[], share={0: 0.6, 1: 0.2}, order=[0, 1])
    p, _t = SP.make(K.Movie(""), [], [], cast, cancel=threading.Event())
    assert p.where == (-1, -1) and [w.name for w in p.who] == ["Person 1", "Person 2"] and p.who[0].main and "not known" in p.note


def test_how_long_a_short_will_be():
    lo, hi = method.expect(240, 90, 100)
    assert 80 <= lo <= 90 <= hi <= 105
    lo, hi = method.expect(150, 90, 100)
    assert 50 <= lo < hi < 70
    assert method.expect(600, 90, 100) == (90, 100)


def test_yes_it_is_here_turns_a_guess_into_the_place():
    m = movie()
    q = picked(SP.Plan(where=(1, 2), guess=True, passage=m.plot[1:3], moments=[SP.Moment("x", (0, 4), 2.0, on=False)]))
    assert R.change_plan(q, m, {"from": 1})
    assert not q["plan"].guess and q["plan"].where[0] == 1 and all(x.on for x in q["plan"].moments)
