"""Automation's readers: each looks at or listens to one picked part ("pick") in one way and puts what it found into it.

A pick is a dict: item (the video: file, path, info, probs, fine, db...), start, end (the video's seconds), cuts, feats, and
work (analysis.scan.Work: the small working copy every picture reader looks at; its own time starts at work.offset).
Every reader takes (pick, tick) and may raise: the caller says so in the step's note and goes on without it.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .core.errors import EditForgeError

Tick = Callable[[float], None]


def _in(q: Dict[str, Any]) -> Tuple[str, float, float, float]:
    """(the file to look at, start and end in ITS time, what to add to its times)."""
    w = q["work"]
    return w.path, max(0.0, q["start"] - w.offset), max(0.05, q["end"] - w.offset), w.offset


# ------------------------------------------------------------------------------------------------ sound
def talks(alone: List[float], whole: List[float]) -> List[float]:
    """How sure it is that someone talks: heard in the voices alone, or in the whole sound where that is very sure. The splitter
    takes part of the talk of an old or noisy film for noise: the voices alone gave 82 s of talk in five minutes of one,
    this gives 167 s. On a film with subtitles it hears 3.5 s more of the real talk and 0.2 s more beside it (of 40 s)."""
    return [max(a, b) if b > 0.8 else a for a, b in zip(alone, list(whole) + [0.0] * max(0, len(alone) - len(whole)))]


def split_voices(state: Any, q: Dict[str, Any], cancel: threading.Event, tick: Tick) -> None:
    """The part's sound split into voices, music and effects (kept: Final uses the same split). Then the voices alone say
    where someone talks, and the effects alone where something hits: music no longer hides or fakes either."""
    import numpy as np
    from .analysis import talk
    x = q["item"]
    if not x["info"].has_audio:
        return
    fp = state.fingerprint(x["path"])
    hit = state.splitter.store.find(fp, q["start"], q["end"])
    while hit is None:
        job = state.splitter.start(x["path"], q["start"], q["end"], "fast")
        mine = job.get("source") == x["path"] and abs(float(job.get("start") or 0) - q["start"]) < 0.05
        while job.get("state") in ("downloading", "running"):
            if cancel.is_set():
                if mine:
                    state.splitter.cancel()
                raise EditForgeError("Stopped.", "")
            if mine:
                tick(0.95 * float(job.get("progress") or 0))
            time.sleep(0.5)
            job = state.splitter.status()
        hit = state.splitter.store.find(fp, q["start"], q["end"])
        if hit is None and mine:                        # it was our turn and nothing came out (someone else's split: ours is next)
            raise EditForgeError(str(job.get("error") or "The sound could not be split."), "")
    q["split"] = hit["id"]
    q["stems"] = {"start": float(hit["start"]), "files": hit["files"]}
    a, n = q["start"] - float(hit["start"]), q["end"] - q["start"]
    voices = talk.read_audio(hit["files"]["voices"], a, n)
    lis = talk.Listener()
    q["probs"] = talks(lis.probs(voices), lis.probs(talk.read_audio(x["path"], q["start"], n)))        # from q["start"], talk.STEP each
    fx = talk.read_audio(hit["files"]["effects"], a, n)
    per = int(round(0.05 * talk.SR))
    use = len(fx) // per * per
    if use:
        q["fx"] = (20 * np.log10(np.maximum(np.sqrt((fx[:use].astype(np.float64).reshape(-1, per) ** 2).mean(axis=1)), 1e-5))).tolist()
    tick(1.0)


def sound_of(q: Dict[str, Any]) -> Tuple[Any, int, bool]:
    """The pick's sound for finding the pauses between words: (samples from q["start"], rate, are they the voices alone)."""
    from .analysis import talk
    x, n = q["item"], q["end"] - q["start"]
    if not x["info"].has_audio:
        return None, talk.SR, False
    st = q.get("stems")
    if st and lost_talk(x["path"], st["files"]["voices"], st["start"], [(q["start"], q["end"])]) < 0.1:    # (else a lost word would look like a pause)
        return talk.read_audio(st["files"]["voices"], q["start"] - st["start"], n), talk.SR, True
    return talk.read_audio(x["path"], q["start"], n), talk.SR, False


def lost_talk(whole: str, voices: str, zero: float, ranges: Sequence[Tuple[float, float]]) -> float:
    """The share of the talk (surely heard in the whole sound) that is missing from the split-off voices, 0..1."""
    from .analysis import talk
    lis = talk.Listener()
    said = gone = 0
    for a, b in ranges:
        x, y = talk.read_audio(whole, a, b - a), talk.read_audio(voices, a - zero, b - a)
        if not len(x) or not len(y):
            continue
        p, q = lis.probs(x), lis.probs(y)
        for i, v in enumerate(p):
            if v > 0.8:
                said += 1
                gone += max(q[max(0, i - 3):i + 4] or [0.0]) < 0.5
    return gone / said if said * talk.STEP >= 3.0 else 0.0


def whisper_for(q: Dict[str, Any], cancel: threading.Event) -> Optional[Callable[[str, float, float], List[Any]]]:
    """Speech to text for a pick. When the sound was split, both the whole sound and the voices alone are read, and stretch by
    stretch the surer reading is kept (word mistakes on a real film: 0.29 and 0.30 alone, 0.22 together; on an old noisy film
    the voices alone lost half of the talk). None when Whisper is not on this computer."""
    from .analysis import speech
    if not speech.whisper_available():
        return None

    def run(path: str, a: float, b: float) -> List[Any]:
        whole = speech.listen_part(path, a, b, cancel=cancel)
        st = q.get("stems")
        if not st:
            return whole
        t0 = st["start"]
        return speech.best_of(whole, speech.listen_part(st["files"]["voices"], a - t0, b - t0, move=t0, cancel=cancel, gentle=False))
    return run


def meaning(q: Dict[str, Any], plot: str, cancel: threading.Event, tick: Tick) -> None:
    from .analysis import meaning as M
    lines = q.get("lines") or []
    q["worth"] = M.weigh([l.text for l in lines], plot, cancel) if len(lines) >= 2 else None
    tick(1.0)


def hear(q: Dict[str, Any], cancel: threading.Event, tick: Tick) -> None:
    from .analysis import hear as H
    q["heard"] = H.listen(q["item"]["path"], q["start"], q["end"], cancel, tick)


# ------------------------------------------------------------------------------------------------ pictures
def shots_of(q: Dict[str, Any]) -> List[Tuple[float, float]]:
    edges = [q["start"]] + [c for c in q["cuts"] if q["start"] + 0.05 < c < q["end"] - 0.05] + [q["end"]]
    return list(zip(edges, edges[1:]))


def looks(q: Dict[str, Any], every: float, most: int) -> List[float]:
    """Moments to look at: the middle of short shots, evenly spread over longer ones."""
    out = []
    for a, b in shots_of(q):
        if b - a < 0.2:
            continue
        k = max(1, min(most, int((b - a) / every)))
        out += [a + (b - a) * (i + 0.5) / k for i in range(k)]
    return out


def people(q: Dict[str, Any], home: Any, cancel: threading.Event, tick: Tick) -> None:
    from .analysis import people as P
    path, _a, _b, off = _in(q)
    q["looks"] = {round(t + off, 3): v for t, v in P.look(path, [t - off for t in looks(q, 2.0, 3)], cancel, tick, home).items()}


def who(q: Dict[str, Any], cancel: threading.Event, tick: Tick) -> None:
    from .analysis import whois
    path, _a, _b, off = _in(q)
    c = whois.look(path, [t - off for t in looks(q, 1.5, 4)], cancel, tick)
    if c is not None:
        for f in c.faces:
            f.t = round(f.t + off, 3)
    q["cast"] = c


def onscreen(q: Dict[str, Any], cancel: threading.Event, tick: Tick) -> None:
    from .analysis import onscreen as O
    path, _a, _b, off = _in(q)
    ts = looks(q, 2.5, 3)
    res = O.look(path, [t - off for t in ts], cancel, tick) or []
    q["seen"] = list(zip(ts, res))


def moves(q: Dict[str, Any], cancel: threading.Event, tick: Tick) -> None:
    from .analysis import moves as M
    path, a, b, off = _in(q)
    m = M.look(path, a, b, [c - off for c in q["cuts"]], cancel, tick)
    if m is not None:
        m.start += off
    q["moved"] = m


def talk_spans(q: Dict[str, Any]) -> List[Tuple[float, float]]:
    """Where speech is heard in the pick, short pauses closed."""
    from .analysis import talk
    if q.get("probs"):
        probs, zero = q["probs"], q["start"]
    else:
        probs, zero = q["item"]["probs"], 0.0
    i0, i1 = int((q["start"] - zero) / talk.STEP), min(len(probs), int((q["end"] - zero) / talk.STEP) + 1)
    out: List[List[float]] = []
    for i in range(max(0, i0), i1):
        if probs[i] > 0.5:
            t = zero + i * talk.STEP
            if out and t - out[-1][1] <= 1.0:
                out[-1][1] = t + talk.STEP
            else:
                out.append([t, t + talk.STEP])
    return [(max(q["start"], a - 0.3), min(q["end"], b + 0.3)) for a, b in out if b - a >= 0.3]


def speech_in(listener: Any, voices: str, zero: float, a: float, b: float) -> List[Tuple[float, float]]:
    """Where someone talks in a..b, heard in a voices layer whose time 0 is the video's second ``zero``."""
    from .analysis import talk
    out: List[List[float]] = []
    for i, v in enumerate(listener.probs(talk.read_audio(voices, max(0.0, a - zero), b - a))):
        if v > 0.5:
            t = a + i * talk.STEP
            if out and t - out[-1][1] < 0.1:
                out[-1][1] = t + talk.STEP
            else:
                out.append([t, t + talk.STEP])
    return [(x, min(b, y)) for x, y in out if y - x >= 0.2]


def speakers(q: Dict[str, Any], cancel: threading.Event, tick: Tick) -> None:
    from .analysis import speaker as SP
    path, _a, _b, off = _in(q)
    spans = talk_spans(q)
    need = sum(b - a for a, b in spans) or 1.0
    q["talkers"], done = [], 0.0
    st = q.get("stems")
    for a, b in spans:
        tk = SP.find(path, a - off, b - off, [c - off for c in q["cuts"]], cancel, lambda f, d=done, n=b - a: tick((d + f * n) / need),
                     sound=q["item"]["path"], sound_shift=off, voices=(st["files"]["voices"], off - st["start"]) if st else None)
        if cancel.is_set():
            raise EditForgeError("Stopped.", "")
        if tk is not None:
            tk.start += off
            q["talkers"].append(tk)
        done += b - a


# ------------------------------------------------------------------------------------------------ the whole movie at a glance
def skim(x: Dict[str, Any], cancel: threading.Event, tick: Tick) -> Dict[str, List[float]]:
    """What the whole movie shows and sounds like, one value every HOP seconds: 'action', 'feeling', 'talk', 'view' (big
    pictures), 'empty', 'text' (credits, title cards) from its key pictures; 'hits' and 'cries' from its named sounds."""
    from .analysis import hear as H, onscreen as O, scan
    from .automation import HOP
    n = max(1, len(x["speech"]))
    out: Dict[str, List[float]] = {k: [0.0] * n for k in ("action", "feeling", "talk", "view", "empty", "text", "hits", "cries")}
    dur = x["info"].duration
    if x["info"].has_audio and H.available():
        h = H.listen(x["path"], 0.0, dur, cancel, lambda f: tick(0.5 * f))
        for i in range(n if h else 0):
            t = (i + 0.5) * HOP
            out["hits"][i] = min(1.0, h.at("action", t) / 0.3)
            out["cries"][i] = min(1.0, h.at("feeling", t) / 0.3)
    if O.available() and x["info"].has_video:
        pics: List[Any] = []
        times: List[float] = []
        jobs: List[Any] = []
        with ThreadPoolExecutor(max_workers=1) as judge:                  # reading goes on while the pictures are judged
            def flush() -> None:
                if pics:
                    jobs.append(judge.submit(O.judge, list(pics)))
                    pics.clear()
                if len(jobs) > 3:
                    jobs[-4].result()                                     # never more than a few batches behind

            def on(t: float, pic: Any) -> None:
                pics.append(pic.copy())
                times.append(t)
                if len(pics) >= 16:
                    flush()
            scan.skim(x["path"], dur, every=max(3.0, dur / 1200.0), cancel=cancel, progress=lambda f: tick(0.5 + 0.5 * f), on=on)
            flush()
        found: List[Dict[str, Any]] = [r for j in jobs for r in j.result()]
        names = {"action": "action", "feeling": "feeling", "talk": "talk", "spectacle": "view", "empty": "empty", "text": "text"}
        for k, (t, res) in enumerate(zip(times, found)):
            a = (times[k - 1] + t) / 2 if k else 0.0
            b = (t + times[k + 1]) / 2 if k + 1 < len(times) else dur
            for i in range(int(a / HOP), min(n, int(b / HOP) + 1)):
                for g, key in names.items():
                    out[key][i] = res["groups"][g]
        if found:                                                        # the pictures' numbers: the plot is lined up with them
            x["glance"] = (list(times[:len(found)]), [r["vec"] for r in found], [r["groups"].get("text", 0.0) for r in found])
    if cancel.is_set():
        raise EditForgeError("Stopped.", "")
    return out


# ------------------------------------------------------------------------------------------------ the story
def know(d: Dict[str, Any], kind: Dict[str, Any], cache: Path, cancel: threading.Event, tick: Tick) -> Any:
    """Read up on the movie in several free places (analysis/knowledge.py), or None when nobody knows which movie it is."""
    from .analysis import knowledge as K
    if kind.get("how") == "wikipedia" and kind.get("page"):
        return K.find(page=str(kind["page"]), cache=cache, tick=tick, cancel=cancel)
    if kind.get("how") == "tvmaze" and kind.get("page"):
        return K.find(title=str(kind.get("series") or kind["page"]), episode=tuple(kind["episode"]) if kind.get("episode") else None, cache=cache, tick=tick, cancel=cancel)
    return None


def series(names: Sequence[str]) -> Optional[Dict[str, Any]]:
    """A file called 'Show.S02E05...' is an episode: {'page', 'series', 'episode'}."""
    from .analysis import knowledge as K
    for n in names:
        title, ep = K.episode_of(n)
        if title and ep:
            return {"how": "tvmaze", "page": f"{title} S{ep[0]:02d}E{ep[1]:02d}", "series": title, "episode": list(ep), "line": ""}
    return None


def glance(path: str, duration: float, keep: Path, cancel: threading.Event, tick: Tick) -> Any:
    """The whole film's pictures as numbers (times, vectors, how much each is a title card): read once per film, then kept."""
    import numpy as np
    from .analysis import onscreen as O, scan
    try:
        with np.load(keep) as z:
            return list(z["t"]), list(z["v"].astype(np.float32)), list(z["x"])
    except (OSError, ValueError, KeyError):
        pass
    if not O.available():
        return None
    pics: List[Any] = []
    times: List[float] = []
    found: List[Dict[str, Any]] = []

    def on(t: float, pic: Any) -> None:
        pics.append(pic.copy())
        times.append(t)
        if len(pics) >= 16:
            found.extend(O.judge(pics))
            pics.clear()
    scan.skim(path, duration, every=max(3.0, duration / 1200.0), cancel=cancel, progress=tick, on=on)
    if pics:
        found.extend(O.judge(pics))
    if cancel.is_set() or not found:
        return None
    got = (times[:len(found)], [r["vec"] for r in found], [float(r["groups"].get("text", 0.0)) for r in found])
    save_glance(got, keep)
    return got


def save_glance(got: Any, keep: Path) -> None:
    import numpy as np
    try:
        keep.parent.mkdir(parents=True, exist_ok=True)
        tmp = keep.with_suffix(".tmp.npz")
        np.savez_compressed(tmp, t=np.asarray(got[0], np.float32), v=np.stack(got[1]).astype(np.float16), x=np.asarray(got[2], np.float32))
        tmp.replace(keep)
    except OSError:                                                       # a full disk: it is read again next time
        pass


def face_pics(q: Dict[str, Any]) -> None:
    """A small picture of everyone in the plan, out of the clip (so you see who is meant)."""
    import base64
    cast, work = q.get("cast"), q.get("work")
    if cast is None or work is None:
        return
    import cv2
    for w in q["plan"].who:
        looks = [f for f in cast.faces if f.person == w.face]
        if w.face < 0 or not looks:
            continue
        f = max(looks, key=lambda f: f.box[2] * f.box[3])
        cap = cv2.VideoCapture(str(work.path))
        try:
            cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, (f.t - work.offset) * 1000))
            ok, pic = cap.read()
        finally:
            cap.release()
        if not ok:
            continue
        H, W = pic.shape[:2]
        side = max(f.box[2] * W, f.box[3] * H) * 1.5
        cx, cy = (f.box[0] + f.box[2] / 2) * W, (f.box[1] + f.box[3] / 2) * H
        side = min(side, W, H)
        x, y = int(max(0, min(W - side, cx - side / 2))), int(max(0, min(H - side, cy - side / 2)))
        ok, jpg = cv2.imencode(".jpg", cv2.resize(pic[y:y + int(side), x:x + int(side)], (72, 72), interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 80])
        if ok:
            w.pic = "data:image/jpeg;base64," + base64.b64encode(jpg.tobytes()).decode()


def line_up(movie: Any, x: Dict[str, Any]) -> Optional[List[Tuple[float, float]]]:
    """When every sentence of the plot is shown in the film (start, end), from the glance at the whole film; None when unknown."""
    from .analysis import storyplan
    g = x.get("glance")
    return storyplan.line_up(movie, g[0], g[1], g[2], x["info"].duration) if g and movie is not None else None


def plan(q: Dict[str, Any], movie: Any, cancel: threading.Event, tick: Tick) -> None:
    """The clip's story plan (analysis/storyplan.py), and what it changes: who counts, which lines carry the story, which
    shots show what the plot is about."""
    from .analysis import storyplan as P
    r = q["reading"]
    from .analysis import knowledge as K
    q["plan"], q["plan_tables"] = P.make(movie or K.Movie(""), q.get("lines") or [], r.shots, q.get("cast"), q.get("plot_at"), q.get("film_share"), cancel, tick)
    try:
        face_pics(q)
    except Exception:  # noqa: BLE001 - the plan is as good without the little pictures
        pass
    use_plan(q)


def use_plan(q: Dict[str, Any]) -> None:
    """The plan (with your changes) worked into the clip's reading."""
    from .analysis import meaning as M, story as S
    from .automation import understand
    p = q["plan"]
    cast = q.get("cast")
    if cast is not None:
        cast.names = {w.face: w.name for w in p.who if w.face >= 0 and w.how != "seen"}
        top = max([w.told for w in p.who if w.main] or [1.0])
        cast.told = {w.face: (min(1.0, 0.6 + 0.4 * w.told / top) if w.main else 0.5 * w.seen / max(0.01, max(cast.share.values(), default=1.0)) if w.how == "seen" else 0.25)
                     for w in p.who if w.face >= 0}
    if p.passage and not p.guess and len(q.get("lines") or []) >= 2:         # a line that is about THIS part of the story carries it
        got = M.weigh([l.text for l in q["lines"]], " ".join([p.before] + p.passage + [p.after]))
        q["worth"] = got or q.get("worth")
    if q.get("worth"):
        q["worth"] = list(q["worth"])
        for i, l in enumerate(q["lines"]):
            if any(k.on and k.famous and min(k.span[1], l.end) - max(k.span[0], l.start) > 0.5 * (l.end - l.start) for k in p.lines):
                q["worth"][i] = 1.0
    r = q["reading"] = understand(q, q.get("names") or ())
    for m in p.moments:
        if not m.on:
            continue
        v = min(1.0, 0.35 + 0.2 * (m.score - 1.7) + 0.15 * (m.places - 1))
        for sh in r.shots:
            if min(sh.span[1], m.span[1]) - max(sh.span[0], m.span[0]) > 0.5 * min(sh.span[1] - sh.span[0], m.span[1] - m.span[0]):
                if v > sh.key:
                    sh.key, sh.key_text = round(v, 3), m.text
    S.rate(r)


MUST_SHARE = 0.25            # of the short's length: what the plan alone may lock in (the rest is for the pattern to choose)


def must_stay(q: Dict[str, Any], lmax: float) -> List[Tuple[float, float]]:
    """The lines people remember, then the clearest moments of the plot (the middle of a long shot): they are never cut away."""
    from .analysis import story as S
    p = q.get("plan")
    if p is None:
        return []
    want = [k.span for k in p.lines if k.famous and k.on]
    for m in sorted((m for m in p.moments if m.on and (m.score >= 2.4 or m.places > 1)), key=lambda m: -m.score):
        a, b = m.span
        if b - a > 2.4 and not m.heard:
            a, b = (a + b) / 2 - 1.2, (a + b) / 2 + 1.2
        want.append((a, b))
    out: List[Tuple[float, float]] = []
    for sp in want:
        new = S.add(out, [sp]) if out else [sp]
        if S.total(new) <= MUST_SHARE * lmax:
            out = new
    return out


def plan_view(q: Dict[str, Any]) -> Dict[str, Any]:
    """The plan for the page."""
    from dataclasses import asdict
    p = q["plan"]
    d = asdict(p)
    d["where"] = list(p.where)
    d["file"] = q["item"]["file"]
    d["at"] = [round(q["start"], 2), round(q["end"], 2)]
    d["lines"] = [x for x in d["lines"] if x["famous"]]
    return d


def change_plan(q: Dict[str, Any], movie: Any, ch: Dict[str, Any]) -> bool:
    """Your changes to a plan: {"who": {name: main?}, "moments": {number: on?}, "lines": {number: on?}, "from": plot sentence}."""
    from .analysis import storyplan as P
    p = q["plan"]
    done = False
    if isinstance(ch.get("from"), int) and movie is not None and 0 <= ch["from"] < len(movie.plot) and (ch["from"] != p.where[0] or p.guess):
        size = max(2, p.where[1] - p.where[0] + 1) if p.where[0] >= 0 else 3
        P.place(p, movie, (ch["from"], min(len(movie.plot) - 1, ch["from"] + size - 1)), q["plan_tables"], q["reading"].shots)
        done = True
    for key, on in (ch.get("moments") or {}).items():         # (of the place you chose, when you chose one)
        if str(key).isdigit() and int(key) < len(p.moments):
            p.moments[int(key)].on = bool(on)
            done = True
    if ch.get("moments") and p.guess:                         # you chose moments of it: the place is right
        p.guess, p.note, done = False, "", True
    famous = [k for k in p.lines if k.famous]
    for key, on in (ch.get("lines") or {}).items():
        if str(key).isdigit() and int(key) < len(famous):
            famous[int(key)].on = bool(on)
            done = True
    for w in p.who:
        if w.name in (ch.get("who") or {}):
            w.main = bool(ch["who"][w.name])
            done = True
    return done
