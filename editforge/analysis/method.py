"""The owner's way of making a short, kept to from the first cut to the last.

    1. sections    the clip is cut into 2-second sections: odd ones make Odd, even ones make Even. Where the first section
                   starts is free (by tenths of a second): many starts are tried to the very end, the best one is used
    2. extend      a section grows only when it is needed: a line that is said is finished, or left out as a whole; a hit is
                   seen landing. The version that holds most of a line gets it, so Odd and Even stay two videos
    3. too long    nothing runs on for more than 2.5 s (3 at the very most), also when the movie itself changes shot inside
                   it. Talk gets micro cuts in its pauses (or loses an "um"); the rest gets a real cut, best on a shot change
    4. 4th second  the version is one video again; one second in every four goes. The cut slides a little, off a word or a
                   hit and onto the weakest moment near it; what one group of four cannot give, the next ones do
    5. too long    looked at again
    6. length      whole pieces go, the weakest first (a line never in part), until the length fits. A short clip is filled up
                   from what is left of it, the best first and tight: its own sections, then pieces made a little longer into the
                   moment beside them, then some of the 4th seconds - never dead air, never a piece over 2.5 s
``rules`` then measures the result. Nothing after this may choose sections again.

Times are the video's own seconds. Everything is arithmetic on what the readers found (story.Reading) and on the sound itself.
"""

from __future__ import annotations

import bisect
import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import story as S

Span = Tuple[float, float]

SECTION = 2.0
LONG = 2.5                  # the longest a piece should run on
HARD = 3.0                  # ... at the very most
GROUP = 4.0                 # one second in every four goes
DT = 0.02                   # seconds per step of the maps
SHIFTS = 20                 # starts tried: every tenth of a second of the first section
SLIDE = 0.25                # a section's edge may move this far, off a word or onto a shot change
BIT = 0.4                   # a piece without words shorter than this is a flash
MICRO = 0.08                # the smallest cut (two frames)
BREATH = 0.03               # of a pause stays at each side of a micro cut
PAUSE = 0.12                # quiet this long between two words is a micro pause
FAR = 0.28                  # at most this share of an edit may come from outside its own sections
FILLERS = {"um", "uh", "erm", "er", "ah", "uhm", "hmm", "mm", "mhm"}
PHRASES = (("you", "know"), ("i", "mean"), ("you", "see"), ("sort", "of"), ("kind", "of"))


# ------------------------------------------------------------------------------------------------ the sound: pauses
def envelope(pcm: Any, sr: int = 16000) -> Any:
    """Loudness (dB) every 10 ms, a little smoothed."""
    import numpy as np
    per = sr // 100
    n = len(pcm) // per
    if n == 0:
        return np.zeros(0, np.float32)
    e = (np.asarray(pcm[:n * per], np.float32).reshape(n, per) ** 2).mean(axis=1)
    e = np.convolve(e, np.ones(3, np.float32) / 3, "same")
    return 10 * np.log10(np.maximum(e, 1e-10))


@dataclass
class Word:
    text: str
    a: float
    b: float
    say: int = 0            # which Say it belongs to


@dataclass
class Say:
    """A sentence (or a part of one between two long pauses): kept whole, but for its pauses and fillers, or left out."""
    a: float
    b: float
    weight: float
    text: str = ""
    w0: int = 0             # its words: words[w0:w1]
    w1: int = 0
    pair: int = -1          # the answer to this question (index), or the question of this answer


def says_of(r: S.Reading) -> Tuple[List[Say], List[Word]]:
    """What is said, sentence by sentence. A line without word times gets them shared out by length."""
    weights = [(u.core or u.span, u.weight) for u in r.units if u.kind == "sentence"]

    def weight_at(a: float, b: float) -> float:
        best, w = 0.0, 0.6
        for (x, y), v in weights:
            got = min(b, y) - max(a, x)
            if got > best:
                best, w = got, v
        return w
    lo, hi = r.span
    says: List[Say] = []
    words: List[Word] = []
    for ln in sorted(r.lines, key=lambda x: x.start):
        ws = [(str(t), float(x), float(y)) for t, x, y in (ln.words or [])]
        if not ws:
            parts = ln.text.split()
            size = sum(len(p) + 1 for p in parts) or 1
            at = ln.start
            for p in parts:
                d = (ln.end - ln.start) * (len(p) + 1) / size
                ws.append((p, at, at + d))
                at += d
        ws = [(t, max(lo, x), min(hi, max(y, x + 0.04))) for t, x, y in ws if y > lo + 0.02 and x < hi - 0.02]
        group: List[Tuple[str, float, float]] = []
        for i, w in enumerate(ws):
            if words and not group and w[1] < words[-1].b:            # lines that overlap a little (two subtitle files, two voices)
                w = (w[0], min(words[-1].b, w[2] - 0.02), w[2])
            if w[2] - w[1] < 0.015:
                continue
            group.append(w)
            last = i == len(ws) - 1
            ends = bool(re.search(r"[.?!…][\"']?$", w[0])) and len(group) >= 1
            if last or ends or ws[i + 1][1] - w[2] >= 0.7:
                w0 = len(words)
                words += [Word(t, x, y, len(says)) for t, x, y in group]
                a, b = group[0][1], group[-1][2]
                says.append(Say(a, b, weight_at(a, b), " ".join(g[0] for g in group), w0, len(words)))
                group = []
    if says:                                             # talk no line covers: kept whole or left out, like a line
        known = [(s.a - 0.3, s.b + 0.3) for s in says]
        extra = [u for u in r.units if u.kind == "sentence" and S.covered(known, u.span) < 0.3 * (u.span[1] - u.span[0])]
    else:
        extra = [u for u in r.units if u.kind == "sentence"]
    for u in extra:
        x, y = u.core or u.span
        if y - x > 0.1:
            says.append(Say(max(lo, x), min(hi, y), u.weight * 0.9, "", 0, 0))
    order = sorted(range(len(says)), key=lambda i: says[i].a)
    back = {old: new for new, old in enumerate(order)}
    says = [says[i] for i in order]
    for w in words:
        w.say = back[w.say]
    for u in r.units:                                    # a question and its answer
        if u.kind != "exchange" or not u.core:
            continue
        inside = [i for i, s in enumerate(says) if s.a >= u.core[0] - 0.3 and s.b <= u.core[1] + 0.3 and s.text]
        q = [i for i in inside if says[i].text.rstrip("\"' ").endswith("?")]
        if q and inside[-1] > q[-1]:
            says[q[-1]].pair, says[q[-1] + 1].pair = q[-1] + 1, q[-1]
    return says, words


# ------------------------------------------------------------------------------------------------ everything looked up once
class Clip:
    """A clip's maps, made once and used by every try."""

    def __init__(self, r: S.Reading, banned: Sequence[Span] = (), protect: Sequence[Span] = (), pcm: Any = None, sr: int = 16000,
                 voices: bool = False, air: Sequence[Span] = (), must: Sequence[Span] = ()):
        """``pcm``: the clip's sound from r.span[0] (the voices alone when ``voices``)."""
        import numpy as np
        self.r, self.span = r, r.span
        self.a, self.b = r.span
        self.n = int(math.ceil((self.b - self.a) / DT)) + 1
        self.must = S.sub(must, S.norm(banned)) if must else []         # what every version has: remembered lines, the plot's clearest moments
        self.banned, self.protect = S.norm(banned), S.norm(list(protect) + self.must)
        self.says, self.words = says_of(r)
        self.env = envelope(pcm, sr) if pcm is not None and len(pcm) else None
        self.voices = voices
        self.cuts = sorted(c for c in r.cuts if self.a < c < self.b)
        self._words()
        for s in self.says:                                  # a sentence is where its words are
            if s.w1:
                s.a, s.b = self.words[s.w0].a, self.words[s.w1 - 1].b
        self.hits = [(u.at, u.weight) for u in r.units if u.kind == "beat"]
        gone = [sh.span for sh in r.shots if sh.dead or sh.credits] + list(air)
        self.out = S.norm(list(self.banned) + S.sub(gone, [(w.a, w.b) for w in self.words] + list(self.protect)))
        self._maps(np)
        self._memo: Dict[Any, Any] = {}

    # ---- the words' edges, moved onto the quietest moment near them; the pauses between them
    def level(self, a: float, b: float) -> Tuple[float, float]:
        """(how quiet the quietest 10 ms in a..b is, when)."""
        i0 = max(0, int((a - self.a) * 100))
        i1 = max(i0 + 1, int(math.ceil((b - self.a) * 100)))
        part = self.env[i0:i1]
        if not len(part):
            return -90.0, (a + b) / 2
        k = int(part.argmin())
        return float(part[k]), self.a + (i0 + k + 0.5) / 100

    def _words(self) -> None:
        import numpy as np
        ws = self.words
        self.pauses: List[Span] = []
        for i, w in enumerate(ws[:-1]):
            nx = ws[i + 1]
            if nx.a < w.b:
                nx.a = w.b = (nx.a + w.b) / 2
            if self.env is not None and nx.a - w.b < 0.1:    # speech to text is a little off: the real joint is where it is quiet
                lo, hi = max(w.a + 0.04, w.b - 0.1), min(nx.b - 0.04, nx.a + 0.1)
                if hi - lo > 0.03:
                    _v, t = self.level(lo, hi)
                    w.b = nx.a = t
        if self.env is None or not len(self.env):
            for w, nx in zip(ws, ws[1:]):
                if nx.a - w.b >= PAUSE:
                    self.pauses.append((w.b, nx.a))
            return
        for s in self.says:
            i0, i1 = int((s.a - self.a) * 100), int((s.b - self.a) * 100)
            part = self.env[max(0, i0):max(i0 + 1, i1)]
            if len(part) < 8:
                continue
            ref = float(np.percentile(part, 90))
            low = part < ref - (20.0 if self.voices else 15.0)
            joints = [w.b for w in ws[s.w0:s.w1 - 1]] + [w.a for w in ws[s.w0 + 1:s.w1]]
            k = 0
            while k < len(low):
                if not low[k]:
                    k += 1
                    continue
                m = k
                while m < len(low) and low[m]:
                    m += 1
                x, y = self.a + (max(0, i0) + k) / 100, self.a + (max(0, i0) + m) / 100
                near = not joints or any(x - 0.12 <= j <= y + 0.12 for j in joints)
                # a stop inside a word ("sto-p") is quiet too, but short: only a long quiet counts away from a joint
                if (near and y - x >= PAUSE / 2 and joints) or y - x >= 0.18:
                    self.pauses.append((round(x, 3), round(y, 3)))
                k = m
        for w, nx in zip(ws, ws[1:]):                        # between two sentences: whatever is there, nobody says a word
            if w.say != nx.say and nx.a - w.b >= PAUSE:
                self.pauses.append((w.b, nx.a))
        self.pauses = S.norm(self.pauses)
        for i, w in enumerate(ws[:-1]):                      # a pause at a joint takes the joint with it
            nx = ws[i + 1]
            for x, y in self.pauses[max(0, bisect.bisect_left(self.pauses, (w.b - 0.5, 0.0)) - 1):]:
                if x > nx.a + 0.12:
                    break
                if y >= w.b - 0.12 and x <= nx.a + 0.12 and x > w.a + 0.03 and y < nx.b - 0.03:
                    w.b, nx.a = min(max(w.b, w.a + 0.03), x), max(nx.a, y)
                    break

    def ix(self, t: float) -> int:
        return max(0, min(self.n - 1, int(round((t - self.a) / DT))))

    def _maps(self, np: Any) -> None:
        r, n = self.r, self.n
        at = self.a + np.arange(n) * DT
        worth = np.zeros(n, np.float64)
        for sh in r.shots:
            i0, i1 = self.ix(sh.span[0]), self.ix(sh.span[1])
            worth[i0:i1] = 0.55 * sh.importance + 0.25 * sh.act + 0.35 * sh.key
        for i in range(0, n, 25):                            # half a second at a time: how the clip was judged
            worth[i:i + 25] += 0.30 * min(1.2, max(0.0, r.score(float(at[i]), float(at[min(n - 1, i + 24)]) + DT)))
        for t, w in self.hits:
            worth[self.ix(t - 0.4):self.ix(t + 0.6)] += 0.5 * w
        self.say_at = np.full(n, -1, np.int32)
        self.word_at = np.full(n, -1, np.int32)
        for i, s in enumerate(self.says):
            i0, i1 = self.ix(s.a), self.ix(s.b) + 1
            self.say_at[i0:i1] = i
            worth[i0:i1] += 0.6 * s.weight
        for i, w in enumerate(self.words):
            i0, i1 = self.ix(w.a), max(self.ix(w.a) + 1, self.ix(w.b))
            self.word_at[i0:i1] = i
        for a, b in self.protect:
            worth[self.ix(a):self.ix(b)] += 0.8
        mid = float(np.median(worth[worth > 0])) if (worth > 0).any() else 1.0
        worth = worth / max(1e-6, mid)                       # 1.0: a usual second of this clip
        for a, b in self.out:
            worth[self.ix(a):self.ix(b)] = 0.0
        self.worth = worth
        self.sum = np.concatenate([[0.0], np.cumsum(worth) * DT])
        # what an edge costs at every moment: in a word never; in a sentence a little; a pause nothing; a shot change is best
        cost = np.full(n, 0.25)
        for s in self.says:
            i0, i1 = self.ix(s.a), self.ix(s.b) + 1
            cost[i0:i1] = 0.6
            if not s.text:                                   # talk without words: any moment in it may be in a word
                cost[i0 + 2:max(i0 + 2, i1 - 2)] = 3.0
        for w in self.words:
            i0, i1 = self.ix(w.a) + 1, self.ix(w.b)
            if i1 > i0:
                cost[i0:i1] = 6.0
        for a, b in self.pauses:
            i0, i1 = self.ix(a), self.ix(b) + 1
            inside = self.word_at[i0:i1] < 0
            cost[i0:i1] = np.where(inside, 0.2, cost[i0:i1])
        for t, w in self.hits:
            i0, i1 = self.ix(t - 0.3), self.ix(t + 0.3)
            cost[i0:i1] = np.maximum(cost[i0:i1], 1.2 + w)
        for c in self.cuts:                                  # near a shot change but not on it: a flash of a shot
            i0, i1 = self.ix(c - BIT), self.ix(c + BIT)
            cost[i0:i1] += 0.4
            k = self.ix(c)
            spare = cost[max(0, k - 1):k + 2]
            cost[max(0, k - 1):k + 2] = np.where(spare < 3.0, np.minimum(spare, 0.0), spare)
        self.cost = cost

    def value(self, a: float, b: float) -> float:
        return float(self.sum[self.ix(b)] - self.sum[self.ix(a)])

    def edge(self, t: float) -> float:
        return float(self.cost[self.ix(t)])

    def heard(self, w: Any) -> List[Span]:
        """The part of a word's written time where there is a voice."""
        i = max(0, bisect.bisect_left(self.pauses, (w.a, 0.0)) - 1)
        near = []
        while i < len(self.pauses) and self.pauses[i][0] < w.b:
            near.append(self.pauses[i])
            i += 1
        return S.sub([(w.a, w.b)], near) if near else [(w.a, w.b)]

    def mute(self, a: float, b: float) -> bool:
        """Is no word said in a..b?"""
        i0, i1 = self.ix(a), max(self.ix(a) + 1, self.ix(b))
        return not bool((self.word_at[i0:i1] >= 0).any())

    def sent(self, k: Sequence[Span], i: int) -> Tuple[float, float]:
        """(seconds of sentence i's words that are in, seconds of them)."""
        s = self.says[i]
        parts = [(w.a, w.b) for w in self.words[s.w0:s.w1]] or [(s.a, s.b)]
        return inside(k, parts), sum(b - a for a, b in parts)


def inside(k: Sequence[Span], parts: Sequence[Span]) -> float:
    """Seconds of ``parts`` that lie in ``k`` (both in time order)."""
    got = 0.0
    starts = [s[0] for s in k]
    for a, b in parts:
        i = max(0, bisect.bisect_right(starts, a) - 1)
        while i < len(k) and k[i][0] < b:
            got += max(0.0, min(b, k[i][1]) - max(a, k[i][0]))
            i += 1
    return got


# ------------------------------------------------------------------------------------------------ 1. sections
def sections(c: Clip, shift: float) -> List[Span]:
    """The clip in 2-second sections, the first one ``shift`` long (0: 2 s). Each edge stands on the best moment near it."""
    edges = [c.a]
    t = c.a + (shift if shift > 0.05 else SECTION)
    while t < c.b - 0.5:
        i0, i1 = c.ix(t - SLIDE), c.ix(t + SLIDE)
        best, bt = 1e9, t
        for i in range(i0, i1 + 1):
            x = c.a + i * DT
            v = float(c.cost[i]) + 0.6 * abs(x - t)
            if v < best - 1e-9:
                best, bt = v, x
        edges.append(round(bt, 3))
        t += SECTION
    edges.append(c.b)
    return [(x, y) for x, y in zip(edges, edges[1:]) if y > x]


# ------------------------------------------------------------------------------------------------ 2. extend
def around(c: Clip, s: Say) -> Span:
    """A sentence with a breath at each side (never into another word, a skipped scene or another shot for less than a flash)."""
    prev = max((w.b for w in c.words[max(0, s.w0 - 1):s.w0]), default=c.a) if s.w1 else c.a
    nxt = min((w.a for w in c.words[s.w1:s.w1 + 1]), default=c.b) if s.w1 else c.b
    a, b = max(c.a, prev, s.a - 0.08), min(c.b, max(s.b, min(nxt, s.b + 0.15)))
    for cut in c.cuts:
        if a < cut < s.a:
            a = cut
        if s.b <= cut < b:
            b = cut
    return a, b


def extend(c: Clip, own: Sequence[Span]) -> Tuple[List[Span], Dict[str, int], List[Span]]:
    """Lines finished or left out, hits seen landing. Returns (spans, counts, own sections)."""
    k = S.sub(own, c.out)
    notes = {"finished": 0, "left_out": 0, "hits": 0}
    size = max(1.0, S.total(k))
    asks = []
    for i, s in enumerate(c.says):
        got, whole = c.sent(k, i)
        if whole <= 0 or got >= whole - 0.03:
            continue
        if S.covered(c.banned, (s.a, s.b)) > 0.3 * (s.b - s.a):
            asks.append((-9.0, i, 0.0))
            continue
        share, need = got / whole, whole - got
        if c.must and S.covered(c.must, (s.a, s.b)) > 0.5 * (s.b - s.a):      # everybody waits for this line: in, in every version
            asks.append((9.0, i, need))
            continue
        loved = 0.3 if S.covered(c.protect, (s.a, s.b)) > 0.5 * (s.b - s.a) else 0.0
        if share < 0.05 and s.weight + loved < 0.97:
            if got > 0:
                asks.append((-9.0, i, 0.0))
            continue
        good = s.weight + loved + 1.5 * (share - 0.5) - 0.07 * need       # held by the other version for the most part: its line
        asks.append((good, i, need))
    asks.sort(key=lambda x: -x[0])
    done = set()
    mine = S.sub(own, c.out)
    away = lambda x: S.total(x) - inside(x, mine)            # seconds that are not from its own sections
    for good, i, need in asks:
        if i in done:
            continue
        s = c.says[i]
        new = S.add(k, S.sub([around(c, s)], c.banned)) if good >= 0.42 else k
        if good >= 9.0 or (good >= 0.42 and away(new) <= FAR * size):
            k = new
            notes["finished"] += 1
            done.add(i)
            j = s.pair                                   # a question wants its answer
            if j >= 0 and j not in done:
                o = c.says[j]
                got, whole = c.sent(k, j)
                new = S.add(k, [around(c, o)])
                if whole - got <= 2.5 and away(new) <= FAR * size and not S.inter([(o.a, o.b)], c.banned):
                    k = new
                    done.add(j)
        else:
            a, b = (s.a, s.b)
            lo = max((w.b for w in c.words[max(0, s.w0 - 1):s.w0]), default=c.a) if s.w1 else c.a
            hi = min((w.a for w in c.words[s.w1:s.w1 + 1]), default=c.b) if s.w1 else c.b
            k = S.sub(k, [(max(lo, a - 0.05), min(hi, b + 0.05))])
            notes["left_out"] += 1
            done.add(i)
    for a, b in c.must:                                  # a moment without words: its middle is seen
        size_ = min(1.6, b - a)
        want = ((a + b - size_) / 2, (a + b + size_) / 2)
        if inside(k, [(a, b)]) < 0.5 * size_ and c.mute(*want):
            k = S.add(k, S.sub([want], c.out))
    for t, w in c.hits:                                  # a hit half seen: the moment before and after it
        if inside(k, [(t - 0.15, t + 0.25)]) >= 0.1:
            want = (max(c.a, t - 0.35), min(c.b, t + 0.55))
            if inside(k, [want]) < want[1] - want[0] - 0.02 and c.mute(*want) and not S.inter([want], c.out):
                k = S.add(k, [want])
                notes["hits"] += 1
    return clean(c, k), notes, S.norm(own)


def mend(k: Sequence[Span]) -> List[Span]:
    """A scrap left beside a micro cut goes back to its neighbour, when the two together are not too long."""
    k = S.norm(k)
    i = 0
    while i < len(k) - 1:
        (a, b), (x, y) = k[i], k[i + 1]
        if x - b <= 0.35 and min(b - a, y - x) < 0.6 and y - a <= HARD:
            k[i:i + 2] = [(a, y)]
        else:
            i += 1
    return k


def clean(c: Clip, k: Sequence[Span]) -> List[Span]:
    """Bits too short to see go (never a bit with a word in it); a flash of a shot at a piece's edge goes too."""
    out: List[Span] = []
    for a, b in S.norm(k):
        i = bisect.bisect_right(c.cuts, a + 1e-6)
        if i < len(c.cuts) and c.cuts[i] - a < BIT and c.cuts[i] < b - BIT and c.mute(a, c.cuts[i]):
            a = c.cuts[i]
        i = bisect.bisect_left(c.cuts, b - 1e-6) - 1
        if i >= 0 and b - c.cuts[i] < BIT and c.cuts[i] > a + BIT and c.mute(c.cuts[i], b):
            b = c.cuts[i]
        if b - a >= BIT or (b - a > 0.05 and not c.mute(a, b)):
            out.append((a, b))
    return S.norm(out)


# ------------------------------------------------------------------------------------------------ 3. too long
def spare_words(c: Clip, i0: int, i1: int) -> List[Tuple[Span, float]]:
    """Words of words[i0:i1] a sentence can do without: um, uh, "you know", a word said twice. [(span, cost)]."""
    out: List[Tuple[Span, float]] = []
    low = [re.sub(r"[^\w']", "", w.text.lower()) for w in c.words[i0:i1]]
    for k, t in enumerate(low):
        w = c.words[i0 + k]
        if t in FILLERS:
            out.append(((w.a, w.b), 0.05))
        elif k + 1 < len(low) and t and t == low[k + 1] and c.words[i0 + k + 1].say == w.say:
            out.append(((w.a, c.words[i0 + k + 1].a), 0.30))
        elif k + 1 < len(low) and (t, low[k + 1]) in PHRASES and c.words[i0 + k + 1].say == w.say:
            nx = c.words[i0 + k + 1]
            free = (k == 0 or c.words[i0 + k - 1].text.endswith(",") or c.words[i0 + k - 1].say != w.say) and nx.text.endswith(",")
            if free:                                     # ", you know," - never "do you know him"
                out.append(((w.a, nx.b), 0.25))
    return out


def _gaps(c: Clip, a: float, b: float) -> List[Tuple[float, float, float]]:
    """Every cut that could be made inside a..b: (from, to, what it costs)."""
    out: List[Tuple[float, float, float]] = []
    i0 = bisect.bisect_left([p[1] for p in c.pauses], a)
    for x, y in c.pauses[i0:]:
        if x >= b:
            break
        lo, hi = x + BREATH, y - BREATH
        if hi - lo < MICRO:
            m = (x + y) / 2
            lo, hi = m - MICRO / 2, m + MICRO / 2
        if lo > a + 0.2 and hi < b - 0.2:
            out.append((lo, hi, 0.15 if y - x >= PAUSE else 0.35))
    ws = c.words
    j0 = bisect.bisect_left([w.a for w in ws], a)
    j1 = bisect.bisect_left([w.a for w in ws], b)
    for j in range(max(0, j0 - 1), min(len(ws) - 1, j1)):     # no pause between two words: two frames at the quietest point
        t = (ws[j].b + ws[j + 1].a) / 2
        if a + 0.2 < t < b - 0.2 and ws[j + 1].a - ws[j].b < PAUSE:
            out.append((t - MICRO / 2, t + MICRO / 2, 0.9))
    for (x, y), v in spare_words(c, max(0, j0), j1):
        if x > a + 0.2 and y < b - 0.2:
            out.append((x, y, v))
    for cut in c.cuts:                                       # around a shot change: the viewer sees the movie's own cut
        if not a + 0.3 < cut < b - 0.3:
            continue
        left = next((g for g in (0.5, 0.3, 0.15, 0.0) if cut - g > a + 0.3 and c.mute(cut - g, cut)), 0.0)
        right = next((g for g in (0.5, 0.3, 0.15, 0.0) if cut + g < b - 0.3 and c.mute(cut, cut + g)), 0.0)
        if left + right >= MICRO:
            x, y = cut - left, cut + right
            hit = any(x - 0.25 < t < y + 0.1 for t, _ in c.hits)
            out.append((x, y, c.value(x, y) * 0.5 + (0.8 if hit else 0.0) - 0.1))
    t = a + 0.4
    while t < b - 0.5:                                       # anywhere nobody talks: a real cut
        for g in (0.4, 0.7, 1.1):
            if t + g < b - 0.35 and c.mute(t, t + g):
                e = c.edge(t) + c.edge(t + g)
                if e < 2.0:
                    out.append((t, t + g, 0.35 + 0.5 * c.value(t, t + g) + 0.5 * e))
        t += 0.2
    out.sort()
    return out


def _run_cost(d: float) -> float:
    if d <= 0.08:
        return 50.0
    if d > HARD + 1e-6:
        return 200.0 + 50.0 * (d - HARD)
    over = 1.2 * (d - LONG) / (HARD - LONG) if d > LONG else 0.0
    return over + (1.5 * (0.7 - d) if d < 0.7 else 0.0)


def shorten(c: Clip, a: float, b: float) -> List[Span]:
    """a..b, which runs on for too long, in pieces that do not: the cheapest set of cuts."""
    key = (round(a, 2), round(b, 2))
    if key in c._memo:
        return c._memo[key]
    gaps = _gaps(c, a, b)
    n = len(gaps)
    best = [1e9] * (n + 1)
    prev = [-1] * (n + 1)
    ends = [g[1] for g in gaps]
    for i, (x, _y, v) in enumerate(gaps):
        best[i] = _run_cost(x - a) + v
        for j in range(i - 1, -1, -1):
            if ends[j] > x - 0.08:
                continue
            if x - ends[j] > HARD + 1.5 and x - gaps[j][0] > HARD + 4:
                break
            w = best[j] + _run_cost(x - ends[j]) + v
            if w < best[i]:
                best[i], prev[i] = w, j
    best[n] = _run_cost(b - a)
    for j in range(n):
        if ends[j] < b - 0.08:
            w = best[j] + _run_cost(b - ends[j])
            if w < best[n]:
                best[n], prev[n] = w, j
    chosen = []
    j = prev[n]
    while j >= 0:
        chosen.append(gaps[j][:2])
        j = prev[j]
    out = S.sub([(a, b)], chosen)
    c._memo[key] = out
    return out


def too_long(c: Clip, k: Sequence[Span]) -> Tuple[List[Span], Dict[str, int]]:
    """No piece runs on for more than LONG (HARD at the very most)."""
    out: List[Span] = []
    notes = {"long": 0, "micro": 0, "cuts": 0}
    for a, b in S.norm(k):
        if b - a <= LONG + 0.02:
            out.append((a, b))
            continue
        parts = shorten(c, a, b)
        notes["long"] += int(b - a > HARD or len(parts) > 1)
        for p, q in zip(parts, parts[1:]):
            notes["micro" if q[0] - p[1] <= 0.35 else "cuts"] += 1
        out += parts
    return S.norm(out), notes


# ------------------------------------------------------------------------------------------------ 4. every 4th second
def fourth(c: Clip, k: Sequence[Span]) -> Tuple[List[Span], List[Span], Dict[str, float]]:
    """One second in every four of the joined version goes. Returns (kept, taken out, {"taken", "groups", "slid"})."""
    k = S.norm(k)
    at = [0.0]
    for a, b in k:
        at.append(at[-1] + b - a)
    size = at[-1]

    def film(e0: float, e1: float) -> List[Span]:
        """The film's own times of e0..e1 of the joined version."""
        out = []
        i = max(0, bisect.bisect_right(at, e0 + 1e-6) - 1)
        while i < len(k) and at[i] < e1 - 1e-6:
            x, y = max(e0, at[i]), min(e1, at[i + 1])
            if y - x > 1e-6:
                out.append((k[i][0] + x - at[i], k[i][0] + y - at[i]))
            i += 1
        return out

    def join_near(e: float) -> bool:
        i = bisect.bisect_left(at, e - 0.03)
        return i < len(at) and abs(at[i] - e) <= 0.03

    def snap_join(e: float) -> float:
        i = bisect.bisect_left(at, e - 0.09)
        return at[i] if i < len(at) and abs(at[i] - e) <= 0.09 else e
    ends_at = [a for a, _b in k]

    def when(t: float) -> Optional[float]:
        """Where a moment of the film is in the joined version (None: not in it)."""
        i = bisect.bisect_right(ends_at, t + 1e-6) - 1
        return at[i] + t - k[i][0] if i >= 0 and t <= k[i][1] + 1e-6 else None
    lines: List[Tuple[float, float]] = []                # the sentences that are in, in the joined version's time
    for i, s_ in enumerate(c.says):
        if c.sent(k, i)[0] > 0.1:
            parts = S.inter(k, [around(c, s_)])
            e0, e1 = when(parts[0][0]) if parts else None, when(parts[-1][1] - 1e-3) if parts else None
            if e0 is not None and e1 is not None:
                lines.append((round(e0, 3), round(e1 + 1e-3, 3)))
    gone: List[Span] = []
    owed = 0.0
    last = 0.0
    groups = int(size // GROUP)
    slid = 0
    for g in range(groups):
        nominal = g * GROUP + GROUP - 1
        want = 1.0 + min(1.5, owed)
        best, pick = 1e9, None
        starts = sorted({round(snap_join(nominal + d / 10), 3) for d in range(-17, 7)})
        widths = sorted({round(want * f, 2) for f in (0.6, 0.8, 1.0, 1.2)} | {1.0, 1.4, 1.8})
        tries = [(s, snap_join(min(size, s + w))) for s in starts for w in widths]
        tries += [(a, b) for a, b in lines if nominal - 2.5 <= a <= nominal + 1.0 and b - a <= 1.6 * want + 0.8]     # a whole weak sentence
        for s, e in tries:
            if s < last + 0.8 or s >= size - 0.3:
                continue
            for _once in (0,):
                if e - s < 0.5 or e > (g + 2) * GROUP - 1.0:
                    continue
                spans = film(s, e)
                key = ("4", round(spans[0][0], 2), round(spans[-1][1], 2), len(spans))
                v = 0.55 * sum(c.value(x, y) for x, y in spans)
                v += 0.0 if join_near(s) else 0.6 * c.edge(spans[0][0])
                v += 0.0 if join_near(e) else 0.6 * c.edge(spans[-1][1])
                v += c._memo.get(key) if key in c._memo else c._memo.setdefault(key, _breaks(c, k, spans))
                for x in (s, e):                         # a bit left over beside a join
                    i = bisect.bisect_left(at, x)
                    for q in (at[i - 1] if i else 0.0, at[min(i, len(at) - 1)]):
                        if 0.03 < abs(q - x) < BIT:
                            v += 0.7
                v += 0.22 * abs(s + (e - s) / 2 - nominal - 0.5) + 0.45 * abs((e - s) - want)
                if v < best:
                    best, pick = v, (s, e, spans)
        if pick is None or best > 6.0:                   # this group is all said: the next ones give more
            owed += 1.0
            continue
        s, e, spans = pick
        gone += spans
        owed = max(-1.0, owed + 1.0 - (e - s))
        slid += int(abs(s - nominal) > 0.15)
        last = e
    gone = S.norm(gone)
    return clean(c, S.sub(k, gone)), gone, {"taken": round(S.total(gone), 2), "groups": groups, "slid": slid, "of": round(size, 2)}


def _breaks(c: Clip, k: Sequence[Span], spans: Sequence[Span]) -> float:
    """What taking these spans out breaks: a sentence left in part (dear), a sentence gone as a whole (its worth), a hit."""
    v = 0.0
    seen = set()
    for a, b in spans:
        for i in set(c.say_at[c.ix(a):c.ix(b) + 1].tolist()):
            if i < 0 or i in seen:
                continue
            seen.add(i)
            had, _w = c.sent(k, i)
            s = c.says[i]
            lost = inside(spans, [(w.a, w.b) for w in c.words[s.w0:s.w1]] or [(s.a, s.b)])
            if lost < 0.03 or had < 0.05:
                continue
            if lost >= had - 0.04:
                v += 1.2 * s.weight ** 2 + (0.8 if s.pair >= 0 else 0.0) + (2.0 if S.covered(c.protect, (s.a, s.b)) > 0.3 else 0.0)
            else:
                v += 20.0
    for t, w in c.hits:
        if inside(spans, [(t - 0.15, t + 0.2)]) > 0.05:
            v += 1.0 + w
    return v


# ------------------------------------------------------------------------------------------------ 6. length
@dataclass
class Block:
    spans: List[Span]
    size: float
    rate: float             # worth a second
    say: int = -1
    keep: bool = False


def blocks(c: Clip, k: Sequence[Span]) -> List[Block]:
    """The edit in whole pieces: each sentence with all its bits, and every piece without words."""
    k = S.norm(k)
    out: List[Block] = []
    talk: List[Span] = []
    for i, s in enumerate(c.says):
        got, whole = c.sent(k, i)
        if got < 0.05:
            continue
        spans = S.inter(k, [around(c, s)])
        talk += spans
        size = S.total(spans)
        out.append(Block(spans, size, sum(c.value(a, b) for a, b in spans) / max(0.05, size), i,
                         S.covered(c.protect, (s.a, s.b)) > 0.5 * (s.b - s.a)))
    for a, b in S.sub(k, talk):
        size = b - a
        out.append(Block([(a, b)], size, c.value(a, b) / max(0.05, size), -1, S.covered(c.protect, (a, b)) > 0.5 * size))
    out.sort(key=lambda x: x.spans[0])
    return out


def lone_questions(c: Clip, k: Sequence[Span], lmin: float) -> List[Span]:
    """A question whose answer is not in leaves the viewer waiting: it goes, while there is enough without it."""
    k = S.norm(k)
    for i, s in sorted(enumerate(c.says), key=lambda x: x[1].weight):
        if s.pair > i and c.sent(k, i)[0] > 0.05 and c.sent(k, s.pair)[0] < 0.05 and not S.covered(c.protect, (s.a, s.b)) > 0.3:
            new = S.sub(k, [around(c, s)])
            if S.total(new) >= lmin:
                k = new
    return k


def fit(c: Clip, k: Sequence[Span], lmin: float, lmax: float, own: Sequence[Span] = ()) -> Tuple[List[Span], Dict[str, int]]:
    """A strong start and end, then the weakest pieces go until the length fits."""
    notes = {"fit": 0, "start": 0, "end": 0}
    k = lone_questions(c, k, lmin)
    bl = blocks(c, k)
    if not bl:
        return k, notes
    rates = sorted(b.rate for b in bl)
    weak = 0.75 * rates[len(rates) // 2]
    length = S.total(k)
    for order, key in ((bl, "start"), (bl[::-1], "end")):
        lost = 0.0
        for b in order:
            if b.keep or b.say >= 0 or b.rate >= weak or lost + b.size > S.TRIM_MAX or length - b.size < lmin:
                break
            k = S.sub(k, b.spans)
            length = S.total(k)
            lost += b.size
            notes[key] += 1
    if length > lmax:
        bl = blocks(c, k)
        # what stands next to something strong is worth a little more: the story goes on instead of jumping about
        near = [0.75 * b.rate + 0.25 * max([bl[j].rate for j in (i - 1, i + 1) if 0 <= j < len(bl)
                                            and abs(bl[j].spans[0][0] - b.spans[0][0]) < 6.0] or [b.rate]) for i, b in enumerate(bl)]
        mine = [inside(b.spans, own) / max(0.05, b.size) if own else 1.0 for b in bl]
        worth = {i: near[i] + (5.0 if bl[i].keep else 0.0) + (0.3 if i in (0, len(bl) - 1) else 0.0) + 0.9 * mine[i] for i in range(len(bl))}
        for i, b in enumerate(bl):
            if b.say >= 0 and c.says[b.say].pair >= 0:
                worth[i] += 0.2
        of = {b.say: i for i, b in enumerate(bl) if b.say >= 0}
        for i, b in enumerate(bl):                       # a question and its answer stay or go together
            j = of.get(c.says[b.say].pair, -1) if b.say >= 0 else -1
            if j > i:
                worth[i] = worth[j] = max(worth[i], worth[j]) * 0.5 + 0.5 * (worth[i] * b.size + worth[j] * bl[j].size) / max(0.1, b.size + bl[j].size)
        for i in sorted(worth, key=lambda i: worth[i]):
            if length <= lmax:
                break
            j = of.get(c.says[bl[i].say].pair, -1) if bl[i].say >= 0 else -1
            new = S.sub(k, bl[i].spans + (bl[j].spans if j >= 0 else []))
            if S.total(new) < lmin:
                continue
            k = new
            length = S.total(k)
            notes["fit"] += 1
        k = clean(c, lone_questions(c, k, lmin))
    return k, notes


OWN_LEAST = 0.62            # a filled-up version still comes from its own sections for at least this share
TAKEN_LEAST = 0.12          # ... and at least this share of it was taken out by the 4th second
TIGHT = 0.43                # a short is at most this share of its clip (4:00 can give 1:40, 3:00 gives 1:17): more would not be an edit


def fill(c: Clip, k: Sequence[Span], own: Sequence[Span], gone: Sequence[Span], of: float, lmin: float) -> Tuple[List[Span], Dict[str, float]]:
    """Too short: the best of what is left comes in, a little at a time, until ``lmin``. A bit never makes a piece longer than
    LONG, never holds half a word or half a line, and is never dead air."""
    notes = {"fill_own": 0.0, "fill_more": 0.0, "fill_4th": 0.0}
    k = S.norm(k)
    lmin = min(lmin + 0.4, TIGHT * (c.b - c.a))
    length = S.total(k)
    if length >= lmin or not k:
        return k, notes
    mine = S.sub(own, c.out)
    free = S.sub(S.sub([c.span], c.out), k)
    gone = S.norm(gone)
    taken = S.total(gone)
    in_ = [i for i in range(len(c.says)) if c.sent(k, i)[0] > 0.05]
    cands: List[Tuple[float, Span, str]] = []

    def offer(a: float, b: float, extra: float = 0.0) -> None:
        for x, y in S.inter([(a, b)], free):
            if y - x < 0.25:
                continue
            lines = set(c.say_at[c.ix(x):c.ix(y) + 1].tolist()) - {-1}
            for i in lines:                              # a line comes in whole (its pauses may stay out), or not at all
                s_ = c.says[i]
                got = inside([(x, y)], [(w.a, w.b) for w in c.words[s_.w0:s_.w1]] or [(s_.a, s_.b)])
                if got > 0.02 and (i in in_ or got < c.sent([c.span], i)[1] - 0.05):
                    return
            back = inside(gone, [(x, y)]) > 0.5 * (y - x)
            home = inside(mine, [(x, y)]) > 0.5 * (y - x)
            kind = "fill_4th" if back else "fill_own" if home else "fill_more"
            rate = c.value(x, y) / (y - x) - 0.35 * (min(1.5, c.edge(x)) + min(1.5, c.edge(y))) / 2
            cands.append((rate + extra + (0.35 if home and not back else 0.0) - (0.15 if back else 0.0), (x, y), kind))
    for a, b in mine:                                    # its own sections that were left out, or cut short
        offer(a, b)
    for s in c.says:                                     # whole lines of its own
        a, b = around(c, s)
        if b - a <= HARD:
            offer(a, b, 0.2)
    for a, b in k:                                       # pieces made longer, to either side
        for d in (0.3, 0.5, 0.8, 1.2, 1.6):
            offer(b, min(c.b, b + d), 0.15)
            offer(max(c.a, a - d), a, 0.10)
    for a, b in gone:
        offer(a, b)
    for _pass in range(3):
        n = 0
        for _rate, (x, y), kind in sorted(cands, key=lambda q: -q[0]):
            if length >= lmin:
                break
            if inside(k, [(x, y)]) > 0.02 or (kind == "fill_4th" and taken - (y - x) < TAKEN_LEAST * of):
                continue
            new = S.add(k, [(x, y)])
            i = bisect.bisect_right([q[0] for q in new], x + 1e-6) - 1
            if new[i][1] - new[i][0] > LONG + 0.02:      # it would run on: a little less of it, or not at all
                over = new[i][1] - new[i][0] - LONG
                if y - x - over < 0.25 or over > 0.6 * (y - x) or not c.mute(x, y):
                    continue
                x, y = (x, y - over) if abs(new[i][0] - x) > 1e-3 or inside(k, [(new[i][0], x)]) > 0 else (x + over, y)
                new = S.add(k, [(x, y)])
                if max(b - a for a, b in new) > max(HARD, max(b - a for a, b in k)) + 1e-6:
                    continue
            if kind == "fill_more" and inside(new, mine) < OWN_LEAST * S.total(new):
                continue
            k = new
            n += 1
            notes[kind] += y - x
            if kind == "fill_4th":
                taken -= y - x
            length = S.total(k)
        if not n or length >= lmin:
            break
    return k, {a: round(b, 2) for a, b in notes.items()}


# ------------------------------------------------------------------------------------------------ the whole way
@dataclass
class Version:
    kept: List[Span]
    own: List[Span]                 # its own sections (what the Edit page shows as step 1)
    gone: List[Span]                # what the 4th second took
    before: List[Span]              # as it was before the length was fitted
    notes: Dict[str, Any] = field(default_factory=dict)
    score: float = 0.0


def one(c: Clip, own: Sequence[Span], lmin: float, lmax: float) -> Version:
    k, n1, own_ = extend(c, own)
    k, t1 = too_long(c, k)
    k, gone, f = fourth(c, k)
    k = whole_lines(c, k)
    k, t2 = too_long(c, k)
    before = k
    k, n6 = fit(c, k, lmin, lmax, own_)
    k = whole_lines(c, k)
    k, t3 = too_long(c, mend(k))
    k, n7 = fill(c, k, own_, gone, f["of"], lmin)
    k = mend(whole_lines(c, k))
    f = dict(f, taken=round(S.total(S.sub(gone, k)), 2))
    v = Version(k, own_, S.sub(gone, k), before, dict(n1, **n6, **n7, long1=t1["long"], micro1=t1["micro"], cuts1=t1["cuts"],
                                              long2=t2["long"] + t3["long"], micro2=t2["micro"] + t3["micro"], cuts2=t2["cuts"] + t3["cuts"], fourth=f))
    v.notes.update(rules(c, v, lmin, lmax))
    v.score = score(c, v, lmin, lmax)
    return v


def whole_lines(c: Clip, k: Sequence[Span]) -> List[Span]:
    """A last look: a sentence that lost words it needs goes as a whole (its pauses and fillers do not count)."""
    k = S.norm(k)
    for i, s in enumerate(c.says):
        got, whole = c.sent(k, i)
        if 0.02 < got < whole and lost_words(c, k, i):
            k = S.sub(k, [(s.a, s.b)])
    return clean(c, k)


def lost_words(c: Clip, k: Sequence[Span], i: int) -> int:
    s = c.says[i]
    if not s.w1:
        got, whole = c.sent(k, i)
        return int(got < whole * 0.75 - 0.05)
    spare = [sp for sp, _v in spare_words(c, s.w0, s.w1)]
    n = 0
    for w in c.words[s.w0:s.w1]:
        heard = c.heard(w)                                # (its written time often runs on over a pause: losing quiet loses nothing)
        d = S.total(heard)
        if d > 0.04 and inside(k, heard) < d - max(MICRO + 0.01, 0.3 * d) and not any(x - 0.02 <= w.a and w.b <= y + 0.02 for x, y in spare):
            n += 1
    return n


def rules(c: Clip, v: Version, lmin: float, lmax: float) -> Dict[str, Any]:
    """Were the rules kept? longest: the longest piece; own: the share from its own sections; broken: sentences in part."""
    k = v.kept
    length = S.total(k)
    broken = whole = 0
    for i in range(len(c.says)):
        got, _w = c.sent(k, i)
        if got > 0.05:
            if lost_words(c, k, i):
                broken += 1
            else:
                whole += 1
    f = v.notes.get("fourth") or {}
    return {"length": round(length, 2), "longest": round(max([b - a for a, b in k] or [0.0]), 2),
            "over": sum(1 for a, b in k if b - a > LONG + 0.02), "pieces": len(k),
            "own": round(inside(k, v.own) / max(0.1, length), 3), "broken": broken, "lines": whole,
            "taken": round((f.get("taken") or 0.0) / max(1.0, (f.get("of") or 1.0)), 3),
            "short": bool(length < lmin - 0.5), "in_range": bool(lmin - 0.5 <= length <= lmax + 0.5)}


def _m(t: float) -> str:
    return f"{int(round(t)) // 60}:{int(round(t)) % 60:02d}"


def filled(v: Version) -> str:
    """What was done to reach the length, in plain words ('' when nothing)."""
    n = v.notes
    parts = [f"{n[k]:.0f} s {t}" for k, t in (("fill_own", "more of its own sections"), ("fill_more", "from pieces made a little longer"),
                                              ("fill_4th", "of the 4th seconds back")) if n.get(k, 0) >= 0.5]
    return ", ".join(parts)


def expect(clip: float, lmin: float, lmax: float) -> Tuple[float, float]:
    """About how long the short of a clip this long will be: (from, to), before anything is looked at."""
    low = min(lmin, 0.36 * clip)
    return low, max(low, min(lmax, TIGHT * clip))


def issues(c: Clip, v: Version, lmin: float, lmax: float) -> List[str]:
    """What is still to look at, in plain words (empty: nothing)."""
    n = v.notes
    out = []
    if n["broken"]:
        out.append(f"{n['broken']} line{'s' if n['broken'] != 1 else ''} not whole")
    if n["longest"] > HARD + 0.05:
        out.append(f"a piece of {n['longest']:.1f} s")
    if n["own"] < 0.6:
        out.append(f"only {round(100 * n['own'])} % from its own sections")
    if n["short"]:
        out.append(f"{_m(n['length'])} long, shorter than the {_m(lmin)} you asked: a {_m(c.b - c.a)} clip has no more to give while it stays tight")
    for i, s in enumerate(c.says):
        if s.pair > i and c.sent(v.kept, i)[0] > 0.1 and c.sent(v.kept, s.pair)[0] < 0.05:
            out.append("a question without its answer")
            break
    first, got = 0.0, 0.0
    for a, b in v.kept:
        d = min(b - a, S.HOOK - got)
        first, got = first + c.value(a, a + d), got + d
        if got >= S.HOOK - 1e-6:
            break
    if v.kept and first / S.HOOK < 0.55:
        out.append("a slow start (first 3 s)")
    return out


def score(c: Clip, v: Version, lmin: float, lmax: float) -> float:
    """How good an edit is, for choosing between tries: what is seen and said a second, its start and end, the rules kept."""
    k, n = v.kept, v.notes
    length = max(0.1, S.total(k))
    if not k:
        return -99.0
    avg = sum(c.value(a, b) for a, b in k) / length
    first, got = 0.0, 0.0
    for a, b in k:
        d = min(b - a, S.HOOK - got)
        first += c.value(a, a + d)
        got += d
        if got >= S.HOOK - 1e-6:
            break
    last = k[-1]
    said = [s.weight for i, s in enumerate(c.says) if s.b <= last[1] + 0.2 and c.sent(k, i)[0] > 0.1 and last[1] - s.b < 1.5]
    ends = 0.25 * max(said, default=0.0) + 0.1 * min(2.0, c.value(max(last[0], last[1] - 1.5), last[1]))
    edges = sum(min(1.0, c.edge(x)) for a, b in k for x in (a, b)) / (2 * len(k))
    pairs = sum(1 for i, s in enumerate(c.says) if s.pair > i and (c.sent(k, i)[0] > 0.1) != (c.sent(k, s.pair)[0] > 0.1))
    return (avg + 0.25 * first / S.HOOK + ends - 0.35 * edges - 0.15 * pairs / max(1, len(k)) * 10 - 0.6 * max(0.0, 0.8 - n["own"])
            - 0.25 * n["over"] / len(k) - 0.5 * n["broken"] - (0.8 * (lmin - length) / lmin if length < lmin else 0.0)
            - (1.0 if n["longest"] > HARD + 0.05 else 0.0))


def make(c: Clip, lmin: float, lmax: float, both: bool = True, cancelled: Any = None, tick: Any = None) -> Tuple[Dict[str, Version], Dict[str, Any]]:
    """Odd (and Even), each made to the end from many starts; the start whose versions are the best is used for both."""
    if S.total(S.sub([c.span], c.out)) < 0.25 * (c.b - c.a):       # nearly all of it is quiet: then quiet is what it is about
        import numpy as np
        c.out = list(c.banned)
        c._maps(np)
    best: Optional[Tuple[float, float, Dict[str, Version]]] = None
    tried = []
    for i in range(SHIFTS):
        if cancelled is not None and cancelled():
            break
        shift = round(i * SECTION / SHIFTS, 3)
        secs = sections(c, shift)
        got = {"odd": one(c, secs[0::2], lmin, lmax)}
        if both and len(secs) > 1:
            got["even"] = one(c, secs[1::2], lmin, lmax)
        total = sum(v.score for v in got.values()) / len(got)
        tried.append(round(total, 3))
        if best is None or total > best[0] + 1e-9:
            best = (total, shift, got)
        if tick is not None:
            tick((i + 1) / SHIFTS)
    if best is None:
        return {}, {"shift": 0.0, "tried": 0}
    return best[2], {"shift": best[1], "tried": len(tried), "scores": tried}


# ------------------------------------------------------------------------------------------------ by hand: Remove micro pauses
TALKING = 1.5               # a longer quiet than this is not a pause in the talk: something is shown there


def no_pauses(c: Clip, a: float, b: float) -> Tuple[List[Span], Dict[str, int]]:
    """a..b without the tiny silences between words (a breath stays at each side) and without um, uh and doubled words."""
    ends = [s.b for s in c.says]
    cut: List[Span] = []
    pauses = 0
    for x, y in c.pauses:
        x0, y0 = max(a, x), min(b, y)
        if y0 - x0 < PAUSE or y - x > TALKING or not any(s.a - 0.5 < y and s.b + 0.5 > x for s in c.says):
            continue
        between = any(x - 0.15 <= e <= y + 0.15 for e in ends)     # after a sentence a little more air stays
        lead, tail = (0.10, 0.08) if between else (0.04, 0.04)
        lo, hi = (x0 if x0 > x + 1e-6 or x0 == a else x + lead), (y0 if y0 < y - 1e-6 or y0 == b else y - tail)
        if hi - lo >= MICRO:
            cut.append((lo, hi))
            pauses += 1
    fill = [sp for sp, _v in spare_words(c, 0, len(c.words)) if sp[0] >= a - 0.02 and sp[1] <= b + 0.02]
    left = [s for s in S.sub([(a, b)], S.norm(cut + fill)) if s[1] - s[0] >= 0.06]
    return left, {"pauses": pauses, "fillers": len(fill)}
