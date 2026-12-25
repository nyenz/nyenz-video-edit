"""The story plan of a clip: where in the film's plot it is, who matters in it, which lines people remember, and the moments
the plot is about - found in the clip, to the shot. Everything the editor does after this looks at the plan.

    where      every sentence of the plot is held against what is said in the clip (its meaning), what is shown (CLIP: the
               sentence against the pictures), who is named, and how far into the film the clip is (when that is known). The
               stretch of the plot that fits best is where the clip is. Not sure: said so, and nothing is built on it
    who        the film's cast against the faces of the clip (a photo of the actor, SFace) and the names said
    lines      what is said against the lines people remember
    moments    each thing that happens in that stretch of the plot, in the shot that shows it best
Nothing here cuts anything: it only says what is worth more.
"""

from __future__ import annotations

import difflib
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import knowledge as K

Span = Tuple[float, float]
SURE = 2.4                  # the best stretch must stand this far (in usual differences) above the plot's average
MAYBE = 1.5                 # this far: shown as a guess, and nothing is changed by it until you say it is right
SHOWN = 1.7                 # a shot shows a moment when it fits it this much better than the clip's other shots do
SAME_FACE = 0.34            # SFace: this alike to the actor's photo (years apart, other hair) and clearly more than to anyone else
FACE_GAP = 0.06
MOMENTS = 8


@dataclass
class Moment:
    text: str                       # what happens, from the plot
    span: Span                      # the shot that shows it
    score: float                    # how clearly
    heard: bool = False             # found by what is said, not by the picture
    on: bool = True                 # you can switch it off
    places: int = 1                 # how many places tell about it


@dataclass
class Who:
    name: str
    actor: str = ""
    told: float = 0.0               # how much of the film is about this one
    face: int = -1                  # the clip's person (whois) this is, -1: not seen for sure
    how: str = ""                   # "face", "named", "plot"
    main: bool = False
    places: int = 1
    pic: str = ""                   # a small picture of the face, for the page
    seen: float = 0.0               # share of the looks this one is in


@dataclass
class Known:
    text: str                       # the line, as people remember it
    who: str
    span: Span                      # where it is said
    famous: bool = False            # one of a few (a whole scene written out says who speaks, not what is famous)
    on: bool = True


@dataclass
class Plan:
    title: str = ""
    where: Tuple[int, int] = (-1, -1)       # plot sentences first..last
    sure: float = 0.0
    passage: List[str] = field(default_factory=list)
    before: str = ""                        # the plot's sentence just before
    after: str = ""
    who: List[Who] = field(default_factory=list)
    lines: List[Known] = field(default_factory=list)
    moments: List[Moment] = field(default_factory=list)
    note: str = ""
    guess: bool = False                     # "where" is a guess
    lined: bool = False                     # "where" was found by lining up the whole film with the plot


# ------------------------------------------------------------------------------------------------ sentences as pictures
_LINK = re.compile(r"\s*(?:;|,?\s+(?:and then|and|but|while|as|when|where|after which|before|until|then|who then|who)\s+|,\s+)", re.I)


def seen_as(sentence: str, people: Sequence[K.Person], last: str = "") -> List[str]:
    """What a sentence of the plot would look like: 'Ben boards the windows, and Barbra cries' -> ['a man boards the windows',
    'a woman cries']. Names say nothing to the picture model: they become a man, a woman."""
    t = re.sub(r"\([^)]*\)", " ", sentence)
    names = sorted(((w, p) for p in people for w in p.words()), key=lambda x: -len(x[0]))
    for w, p in names:
        t = re.sub(r"(?<!\w)" + re.escape(w) + r"(?!\w)", {"m": "a man", "f": "a woman"}.get(p.sex, "someone"), t, flags=re.I)
    t = re.sub(r"\b(?:he|him)\b", "a man", t, flags=re.I)
    t = re.sub(r"\b(?:she|her(?= [a-z]+(?:ly)?[.,;]?$))\b", "a woman", t, flags=re.I)
    out = []
    subject = ""
    for part in _LINK.split(t):
        ws = part.split()
        if len(ws) < 3:
            continue
        m = re.match(r"(a man|a woman|someone|the \w+|\w+s)\b", part, re.I)
        if m:
            subject = m.group(1)
        elif subject and re.match(r"[a-z]+(?:s|es)\b", part):       # 'boards the windows': who does it was said before
            part = subject + " " + part
        t_ = " ".join(part.split()).strip(" .,;:").lower()
        if not re.fullmatch(r"\w+ (?:a man|a woman|someone)", t_):       # 'siblings a woman': names in a row, nothing happens
            out.append(t_)
    return list(dict.fromkeys(out))[:4] or [" ".join(t.split()).lower()[:200]]


def in_words(sentence: str, people: Sequence[K.Person], phrase: str) -> str:
    """The plot's own words for a phrase of seen_as (its names are back)."""
    for part in _LINK.split(re.sub(r"\s*\([^)]*\)", "", sentence)):
        part = " ".join(part.split()).strip(" .,;:")
        if len(part.split()) >= 3 and phrase in seen_as(part, people):
            return part
        tail = seen_as(part, people)[0] if len(part.split()) >= 3 else ""
        if tail and phrase.endswith(tail):                   # 'boards the windows': its subject stood in the part before
            return part
    return " ".join(sentence.split()) if len(sentence) <= 110 else sentence[:107].rsplit(" ", 1)[0] + "…"


def _z(row: Any) -> Any:
    import numpy as np
    s = float(np.std(row))
    return (row - np.mean(row)) / s if s > 1e-6 else np.zeros_like(row)


def _windows(lines: Sequence[Any], n: int = 3) -> List[Tuple[str, float, float]]:
    """A few lines at a time: one short line says little."""
    out = []
    for i in range(0, max(1, len(lines)), 2):
        part = lines[i:i + n]
        if part:
            out.append((" ".join(l.text for l in part), part[0].start, part[-1].end))
    return out


# ------------------------------------------------------------------------------------------------ where
def locate(movie: K.Movie, lines: Sequence[Any], shots: Sequence[Any], part: Optional[Tuple[float, float]] = None,
           size: Optional[float] = None) -> Tuple[Tuple[int, int], float, Dict[str, Any]]:
    """(first and last sentence of the plot that this clip shows, how sure, the tables). ``shots``: things with .span and .vec
    (picture numbers); ``part``: the plot sentences the clip stands at when the whole film was lined up (line_up); ``size``: the
    clip's share of the film."""
    import numpy as np
    from . import clipwords, meaning
    plot = movie.plot
    n = len(plot)
    if n < 3:
        return (-1, -1), 0.0, {}
    total = np.zeros(n)
    tables: Dict[str, Any] = {"sees": None, "says": None}
    weight = 0.0
    if len(lines) >= 4 and meaning.available() and meaning.english([l.text for l in lines]):
        wins = _windows(lines)
        E = meaning.embed([w[0] for w in wins])
        P = meaning.embed([re.sub(r"\([^)]*\)", "", s) for s in plot])
        M = P @ E.T
        M = M - M.mean(axis=0, keepdims=True) - 0.5 * (M.mean(axis=1, keepdims=True) - M.mean())      # what is said fits THIS sentence, not every one
        top = np.sort(M, axis=1)[:, ::-1][:, :max(2, len(wins) // 8)].mean(axis=1)
        tables["says"] = (M, wins)
        total += 1.0 * _z(top)
        weight += 1.0
        said = " " + " ".join(l.text.lower() for l in lines) + " "
        named = {id(p): sum(len(re.findall(r"(?<!\w)" + re.escape(w) + r"(?!\w)", said)) for w in p.words()[-2:]) for p in movie.people if p.name}
        if sum(1 for v in named.values() if v) >= 1:
            row = np.array([sum(min(3, named.get(id(p), 0)) for p in movie.people if p.name and any(re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", s, re.I) for w in p.words()))
                            for s in plot], float)
            total += 0.35 * _z(row)
    seen = [s for s in shots if getattr(s, "vec", None) is not None]
    if len(seen) >= 4 and clipwords.available():
        V = np.stack([s.vec for s in seen])
        Q, own = [], []
        for i, s in enumerate(plot):
            for q in seen_as(s, movie.people):
                Q.append("a scene of a film: " + q)
                own.append(i)
        S = clipwords.embed(Q) @ V.T
        S = S - S.mean(axis=0, keepdims=True)                # every picture is a little like every sentence
        S = S / max(1e-6, float(S.std()))
        best = np.sort(S, axis=1)[:, ::-1][:, :max(1, len(seen) // 14)].mean(axis=1)
        row = np.array([np.mean([best[k] for k in range(len(own)) if own[k] == i]) for i in range(n)])
        tables["sees"] = (S, own, Q, seen)
        total += 1.0 * _z(row)
        weight += 1.0
    if not weight:
        return (-1, -1), 0.0, tables
    plain_ = total.copy()
    if part is not None:                                     # the whole film was lined up with the plot: it is near there
        lo, hi = part
        off = np.maximum(0.0, np.maximum(lo - np.arange(n), np.arange(n) - hi))
        total = total - 1.2 * (off / max(1.0, 0.035 * n)) ** 2
    share = size
    want = max(2, min(8, round(share * n) + 1)) if share else max(2, min(6, round(n * 0.12)))
    best_s, at = -1e9, 0
    scores = []
    wide = want
    for w in range(max(2, want - 1), min(n, want + 2) + 1):
        for i in range(0, n - w + 1):
            v = float(total[i:i + w].sum()) / w ** 0.6
            scores.append(float(plain_[i:i + w].sum()) / w ** 0.6)
            if v > best_s:
                best_s, at, wide = v, i, w
    sure = (float(plain_[at:at + wide].sum()) / wide ** 0.6 - float(np.mean(scores))) / max(1e-6, float(np.std(scores)))      # by itself, without the place in the film
    tables["total"] = total
    return (at, at + wide - 1), round(sure, 2), tables


# ------------------------------------------------------------------------------------------------ moments
def moments_of(movie: K.Movie, where: Tuple[int, int], tables: Dict[str, Any], shots: Sequence[Any]) -> List[Moment]:
    """What happens in this stretch of the plot, each in the shot (or the lines) that shows it best."""
    import numpy as np
    out: List[Moment] = []
    if where[0] < 0:
        return out
    if tables.get("sees") is not None:
        S, own, Q, seen = tables["sees"]
        for k, i in enumerate(own):
            if not where[0] <= i <= where[1]:
                continue
            z = _z(S[k])
            j = int(np.argmax(z))
            if float(z[j]) >= SHOWN and not getattr(seen[j], "credits", False):
                out.append(Moment(in_words(movie.plot[i], movie.people, Q[k].replace("a scene of a film: ", "")), tuple(seen[j].span), round(float(z[j]), 2)))
    if tables.get("says") is not None:
        M, wins = tables["says"]
        for i in range(where[0], where[1] + 1):
            z = _z(M[i])
            j = int(np.argmax(z))
            if float(z[j]) >= SHOWN + 0.4 and float(M[i][j]) > 0.12:
                out.append(Moment(movie.plot[i], (wins[j][1], wins[j][2]), round(float(z[j]), 2), heard=True))
    out.sort(key=lambda m: -m.score)
    kept: List[Moment] = []
    for m in out:                                            # one moment a shot: the one it shows best
        if any(min(m.span[1], q.span[1]) - max(m.span[0], q.span[0]) > 0.3 * min(m.span[1] - m.span[0], q.span[1] - q.span[0]) for q in kept):
            continue
        kept.append(m)
        if len(kept) >= MOMENTS:
            break
    if movie.more and kept:                                  # told by the other plot too?
        from . import meaning
        if meaning.available():
            E = meaning.embed([m.text for m in kept]) @ meaning.embed(movie.more + movie.praise).T
            for m, row in zip(kept, E):
                m.places = 1 + int(float(row[:len(movie.more)].max()) >= 0.5) + int(len(movie.praise) > 0 and float(row[len(movie.more):].max()) >= 0.5)
    return sorted(kept, key=lambda m: m.span)


# ------------------------------------------------------------------------------------------------ lines people remember
def _norm(t: str) -> List[str]:
    return re.findall(r"[a-z0-9]+", t.lower().replace("'", "").replace("’", ""))


def remembered(movie: K.Movie, lines: Sequence[Any]) -> List[Known]:
    """The clip's lines that are on the list of lines people remember (speech to text is never exact: nearly the same is enough)."""
    words = [(w, i) for i, l in enumerate(lines) for w in _norm(l.text)]
    if not words:
        return []
    toks = [w for w, _ in words]
    where: Dict[str, List[int]] = {}
    for i, w in enumerate(toks):
        where.setdefault(w, []).append(i)
    out: List[Known] = []
    for q in movie.quotes:
        for sent in re.split(r"(?<=[.!?…])\s+", q.text):
            ws = _norm(sent)
            if len(ws) < 4:
                continue
            starts = {i - k for k, w in enumerate(ws[:6]) if len(w) > 3 for i in where.get(w, ())}
            best, at = 0.0, 0
            for s in starts:
                s = max(0, s)
                r = difflib.SequenceMatcher(None, ws, toks[s:s + len(ws)], autojunk=False).ratio()
                if r > best:
                    best, at = r, s
            if best >= (0.78 if len(ws) < 7 else 0.66):
                a, b = words[at][1], words[min(len(words) - 1, at + len(ws) - 1)][1]
                span = (lines[a].start, lines[b].end)
                if not any(min(span[1], k.span[1]) - max(span[0], k.span[0]) > 0.5 * (span[1] - span[0]) for k in out):
                    out.append(Known(sent.strip(), q.who, span))
    out.sort(key=lambda k: k.span)
    few = len(out) <= max(6, 0.15 * len(lines))              # half the clip is on the list: somebody wrote the whole scene out
    for k in out:
        k.famous = few or (k.text.endswith("!") and len(k.text.split()) >= 5 and sum(1 for q in out if q.text.endswith("!")) <= 6)
    return out


# ------------------------------------------------------------------------------------------------ who
def face_of(photo: bytes) -> Any:
    """SFace's numbers for the biggest face of a photo (only looked at in memory), or None."""
    import cv2
    import numpy as np
    from . import whois
    from .yunet import finder
    img = cv2.imdecode(np.frombuffer(photo, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return None
    k = 480 / max(img.shape[:2])
    img = cv2.resize(img, (max(32, round(img.shape[1] * k) // 2 * 2), max(32, round(img.shape[0] * k) // 2 * 2)))
    _ok, found = finder((img.shape[1], img.shape[0]), 0.7).detect(img)
    if found is None or not len(found):
        return None
    f = max(found, key=lambda x: float(x[2] * x[3]))
    vec, _f, _s = whois.read_face(img, np.asarray(f[4:14]).reshape(5, 2))
    return vec


_FACES: Dict[str, Any] = {}          # photo address -> its face's numbers, while the app is open (never saved)


def small_photo(url: str) -> str:
    """The address of a small copy (Wikimedia makes one of any size)."""
    return url + ("&" if "?" in url else "?") + "width=500" if "Special:FilePath" in url else url


def match_faces(movie: K.Movie, cast: Any, cancel: Optional[threading.Event] = None, get: Optional[Callable[[str], bytes]] = None) -> Dict[int, Tuple[K.Person, float]]:
    """{the clip's person: (character, how alike)}: each actor's photo against every person seen in the clip."""
    import numpy as np
    from . import whois
    if cast is None or not getattr(cast, "faces", None) or not whois.available():
        return {}
    groups: Dict[int, List[Any]] = {}
    for f in cast.faces:
        if f.vec is not None and f.person >= 0:
            groups.setdefault(f.person, []).append(f.vec)
    if not groups:
        return {}
    get = get or (lambda u: K.fetch(small_photo(u), tries=2))
    pairs: List[Tuple[float, int, int]] = []
    people = [p for p in movie.people if p.photo][:K.PHOTOS]
    table = []
    for k, p in enumerate(people):
        if cancel is not None and cancel.is_set():
            return {}
        try:
            if p.photo not in _FACES:
                _FACES[p.photo] = face_of(get(p.photo))
            v = _FACES[p.photo]
        except Exception:  # noqa: BLE001 - a photo that is gone or strange: this one is found by name only
            v = None
        row = {}
        for g, vecs in groups.items():
            row[g] = float(np.mean(sorted((float(v @ x) for x in vecs), reverse=True)[:3])) if v is not None else -1.0
        table.append(row)
    for k, row in enumerate(table):
        for g, s in row.items():
            rival = max([r[g] for j, r in enumerate(table) if j != k] or [-1.0])
            other = max([v for h, v in row.items() if h != g] or [-1.0])
            if s >= SAME_FACE and s - rival >= FACE_GAP and s >= other:
                pairs.append((s, k, g))
    out: Dict[int, Tuple[K.Person, float]] = {}
    used = set()
    for s, k, g in sorted(pairs, reverse=True):
        if g not in out and k not in used:
            out[g] = (people[k], round(s, 3))
            used.add(k)
    return out


def who_is_here(movie: K.Movie, passage: Sequence[str], lines: Sequence[Any], faces: Dict[int, Tuple[K.Person, float]], cast: Any) -> List[Who]:
    """The people of this clip, those that matter most first."""
    text, said = " ".join(passage), " ".join(l.text for l in lines)
    has = lambda p, t: any(re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", t, re.I) for w in p.words()) if p.name else False
    out: List[Who] = []
    share = getattr(cast, "share", None) or {}
    top = max(share.values(), default=1.0) or 1.0
    for p in movie.people:
        g = next((g for g, (q, _s) in faces.items() if q is p), -1)
        in_plot, named = has(p, text), has(p, said)
        if g < 0 and not in_plot and not named:
            continue
        v = 0.5 * p.told + (0.3 if in_plot else 0.0) + (0.35 * share.get(g, 0.0) / top if g >= 0 else 0.0)
        out.append(Who(p.name or p.actor, p.actor, round(v, 3), g, "face" if g >= 0 else "plot" if in_plot else "named", places=len(p.places), seen=round(share.get(g, 0.0), 3)))
    taken = {w.face for w in out}
    for n, (g, sh) in enumerate(sorted(share.items(), key=lambda kv: -kv[1])[:4], 1):      # faces nobody could name: still people of this clip
        if g not in taken and sh >= 0.15:
            out.append(Who(f"Person {n}", "", round(0.5 * sh / top, 3), g, "seen", seen=round(sh, 3)))
    out.sort(key=lambda w: -w.told)
    for i, w in enumerate(out):
        w.main = w.told >= 0.4 or (i < 2 and w.told >= 0.25)
    return out[:8]


# ------------------------------------------------------------------------------------------------ the plan
def make(movie: K.Movie, lines: Sequence[Any], shots: Sequence[Any], cast: Any = None, part: Optional[Tuple[float, float]] = None,
         size: Optional[float] = None, cancel: Optional[threading.Event] = None, tick: Optional[Callable[[float], None]] = None,
         get: Optional[Callable[[str], bytes]] = None) -> Tuple[Plan, Dict[str, Any]]:
    """The plan, and the tables it was made from (for ``place``)."""
    step = tick or (lambda f: None)
    p = Plan(title=movie.title)
    where, sure, tables = locate(movie, lines, shots, part, size)
    step(0.4)
    p.sure = sure
    p.lined = part is not None
    ok = where[0] >= 0 and (sure >= SURE or p.lined)
    if ok or (where[0] >= 0 and sure >= MAYBE):
        place(p, movie, where, tables, shots)
        p.guess = not ok
        for m in p.moments:
            m.on = ok
    step(0.6)
    p.lines = remembered(movie, lines)
    faces = match_faces(movie, cast, cancel, get)
    p.who = who_is_here(movie, p.passage, lines, faces, cast)
    step(1.0)
    p.note = ("" if ok else "This is a guess: choose the right place in the plot, and the moments of it are used." if p.guess else
              "Its plot was found, but not where this clip is in it. Choose the place, and its moments are used." if movie.plot else
              "The movie is not known: judged by who is seen most, what is said and what happens." if not movie.known() else "No plot was found.")
    return p, tables


def place(p: Plan, movie: K.Movie, where: Tuple[int, int], tables: Dict[str, Any], shots: Sequence[Any]) -> None:
    """The clip is at these sentences of the plot: what happens there, and where in the clip."""
    p.where = where
    p.passage = movie.plot[where[0]:where[1] + 1]
    p.before = movie.plot[where[0] - 1] if where[0] else ""
    p.after = movie.plot[where[1] + 1] if where[1] + 1 < len(movie.plot) else ""
    p.moments = moments_of(movie, where, tables, shots)
    p.note = ""
    p.guess = False


# ------------------------------------------------------------------------------------------------ the whole film
def line_up(movie: K.Movie, times: Sequence[float], vecs: Sequence[Any], text: Sequence[float], length: float) -> Optional[List[Span]]:
    """When each sentence of the plot is on the screen: the plot is told in the film's order, so every sentence gets a stretch
    of the film, one after the other, and all stretches together fit the pictures best (exact: dynamic programming)."""
    import numpy as np
    from . import clipwords
    n, T = len(movie.plot), len(times)
    if n < 6 or T < 4 * n or not clipwords.available():
        return None
    Q, own = [], []
    for i, s in enumerate(movie.plot):
        for q in seen_as(s, movie.people):
            Q.append("a scene of a film: " + q)
            own.append(i)
    S = clipwords.embed(Q) @ np.stack(vecs).T
    S = S - S.mean(axis=0, keepdims=True)
    S = S - S.mean(axis=1, keepdims=True)
    S = S / max(1e-6, float(S.std()))
    R = np.zeros((n, T))
    for i in range(n):
        R[i] = S[[k for k in range(len(own)) if own[k] == i]].mean(axis=0)
    R[:, np.asarray(text) > 0.5] = 0.0                       # credits show nothing
    w = max(1, round(20.0 * T / max(1.0, length)))
    R = np.stack([np.convolve(r, np.ones(w) / w, "same") for r in R])
    lens = T / n
    lo, hi = max(1, int(lens * 0.15)), max(2, int(lens * 4))
    cs = np.concatenate([np.zeros((n, 1)), np.cumsum(R, axis=1)], axis=1)
    D = np.full((n + 1, T + 1), -1e9)
    B = np.zeros((n + 1, T + 1), np.int32)
    D[0, 0] = 0.0
    for i in range(1, n + 1):
        for t in range(i * lo, T + 1):
            p = np.arange(max(0, t - hi), t - lo + 1)
            if not len(p):
                continue
            size = t - p
            v = D[i - 1, p] + (cs[i - 1, t] - cs[i - 1, p]) / np.sqrt(size) - 0.1 * np.abs(np.log(size / lens))
            k = int(v.argmax())
            D[i, t], B[i, t] = v[k], p[k]
    if D[n, T] < -1e8:
        return None
    out: List[Span] = []
    t = T
    for i in range(n, 0, -1):
        a = int(B[i, t])
        out.append((float(times[a]) if a else 0.0, float(times[t]) if t < T else length))
        t = a
    return out[::-1]


def stands_at(lined: Optional[Sequence[Span]], a: float, b: float) -> Optional[Tuple[int, int]]:
    """The plot sentences that are on the screen in a..b."""
    hit = [i for i, (x, y) in enumerate(lined or []) if min(b, y) - max(a, x) > 0.15 * (y - x)]
    return (hit[0], hit[-1]) if hit else None


# ------------------------------------------------------------------------------------------------ why a piece is there
def why(r: Any, kept: Sequence[Span], own: Sequence[Span], plan: Optional[Plan] = None) -> List[Tuple[float, float, str, str]]:
    """[(start, end, its job, the reason)] for every piece of an edit. Jobs: opening, build-up, epic moment, reaction, clash, story,
    ending."""
    from . import story as S
    out: List[Tuple[float, float, str, str]] = []
    kept = S.norm(kept)
    shots_of = lambda a, b: [s for s in r.shots if min(b, s.span[1]) - max(a, s.span[0]) > 0.15]
    keys = [m for m in (plan.moments if plan else []) if m.on]
    lines = [k for k in (plan.lines if plan else []) if k.on]
    meets = lambda a, b, sp, least=0.2: min(b, sp[1]) - max(a, sp[0]) > least
    for n, (a, b) in enumerate(kept):
        sh = shots_of(a, b)
        say = [u for u in r.units if u.kind == "sentence" and meets(a, b, u.core or u.span, 0.1)]
        hits = [u for u in r.units if u.kind == "beat" and a - 0.1 <= u.at <= b + 0.1]
        names = list(dict.fromkeys(x for s in sh for x in s.names))
        who = " and ".join(names[:2])
        parts: List[str] = []
        job = ""
        k = next((k for k in lines if k.famous and meets(a, b, k.span, 0.3)), None)
        m = next((m for m in keys if meets(a, b, m.span, 0.3)), None)
        nxt = next((x for x in keys if 0 < x.span[0] - b <= 8.0), None)
        past = next((x for x in keys if 0 <= a - x.span[1] <= 4.0), None)
        if k is not None:
            job = "epic moment"
            parts.append(f"a line people remember: “{k.text[:70]}”")
        if m is not None:
            job = "epic moment"
            parts.append(("looks like the plot's moment: " if not m.heard else "they talk about it: ") + m.text[:110] + (f" (told in {m.places} places)" if m.places > 1 else ""))
        if hits:
            job = job or "clash"
            parts.append("a hit lands")
        react = any(s.reaction for s in sh)
        if react and not say:
            job = job or "reaction"
            parts.append((f"{who} reacts" if who else "a face reacts") + (f" ({sh[0].face})" if sh and sh[0].face_sure >= 0.5 and sh[0].face not in ("", "neutral") else ""))
        if say:
            best = max(say, key=lambda u: u.weight)
            text = next((l.text for l in r.lines if l.start <= (best.core or best.span)[0] + 0.3 and l.end >= (best.core or best.span)[0] + 0.05), "")
            speaker = next((q.who for q in lines if q.who and meets(a, b, q.span, 0.2)), "")
            if k is None:
                parts.append(("carries the story" if best.weight >= 0.65 else "a line kept whole") + (f", {speaker} says" if speaker else "") + (f": “{text[:60]}{'…' if len(text) > 60 else ''}”" if text else ""))
            job = job or "story"
        if nxt is not None and not job:
            job = "build-up"
            parts.append("leads up to: " + nxt.text[:70])
        elif past is not None and not job:
            job = "reaction"
            parts.append("what follows it")
        if who and not any(who in p for p in parts):
            parts.append(who + " on screen")
        if not parts:
            kind = next((s.kind for s in sh if s.kind), "")
            parts.append(kind if kind else ("something moves" if any(s.subject > 1.0 for s in sh) else "keeps the pace"))
        if n == 0:
            job = "opening"
        elif n == len(kept) - 1:
            job = "ending"
        from_own = S.covered(own, (a, b)) >= 0.5 * (b - a)
        out.append((round(a, 3), round(b, 3), job or "pace", "; ".join(parts)[0].upper() + "; ".join(parts)[1:] + ("" if from_own else " (reached outside its own section for this)")))
    return out


def left_out(r: Any, kept: Sequence[Span], plan: Optional[Plan], most: int = 4) -> List[str]:
    """The strongest things that are not in, in plain words."""
    from . import story as S
    out = []
    for k in (plan.lines if plan else []):
        if k.famous and k.on and S.covered(kept, k.span) < 0.4 * (k.span[1] - k.span[0]):
            out.append(f"“{k.text[:60]}”")
    for m in sorted((plan.moments if plan else []), key=lambda m: -m.score):
        if m.on and S.covered(kept, m.span) < 0.3:
            out.append(m.text[:80])
    return out[:most]
