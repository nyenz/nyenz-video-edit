"""The director: chooses the whole edit at once.

Taking the least good bit out again and again until the length fits (what the app did before) never looks at the edit as a
whole: it can leave a strong scene without its end, or keep ten half-good seconds instead of five great ones. An editor
weighs the whole piece. This does the same with exact arithmetic (dynamic programming, as research on video summaries does:
knapsack selection with transition costs): of ALL the ways to pick pieces in time order that fit the length, it finds the
one with the highest score.

What is picked from: "atoms". A sentence, a question with its answer, a hit with its run-up: one atom each, all or nothing.
The rest of each shot is cut at the shot changes and at the pattern's own cut points.

What scores:
    + what a second is worth: what is said (how much of the story it carries), what happens, who is seen, what faces show
    + the pattern's own seconds (Odd stays Odd, Even stays Even)
    + a strong first 3 seconds; an end that lands (a finished line, a hit, a reaction)
    - looking at the same shot for too long; seconds weaker than the clip's usual
    - a jump inside one shot, a run too short to take in, a flash of a shot at a cut, coming into a scene without seeing where
Your must-keep parts are always in, your skipped scenes never.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import story as S

Span = Tuple[float, float]
STEP = 0.1                  # seconds per length step
CHUNK = 1.5                 # the longest free atom
RUN_MIN = 0.8               # a run shorter than this cannot be taken in
RUN_OK = 1.3
FLASH = 0.5
MAX_GROUP = 14.0            # sentences and answers chained longer than this are let go one by one
JUMP = 0.30                 # a jump inside one shot
STUTTER = 1.2               # ... of less than half a second: it looks like the video stuck
SHORT_RUN = 0.9
FLASH_COST = 0.8
NO_OPENING = 0.25
PATTERN = 0.30              # worth per second of being in the pattern
OTHER = -0.20               # per second of the other version's seconds
AVOID = 0.6                 # ... of a second the other version of the same clip already uses (two versions must be two videos)
MUST = 500.0


@dataclass
class Atom:
    span: Span
    worth: float            # for all of it
    kind: str               # "free", or what it holds: "sentence", "exchange", "beat"
    weight: float = 0.0     # the strongest thing said or hit in it
    shot_a: int = 0
    shot_b: int = 0
    must: bool = False
    tail_ok: bool = True    # a run may end here (not in the middle of a hit's run-up)
    size: float = field(init=False)

    def __post_init__(self) -> None:
        self.size = self.span[1] - self.span[0]


def groups(units: Sequence[S.Unit]) -> List[Tuple[Span, str, float]]:
    """Units that overlap are one thing: [(span, kind, strongest weight)]. A chain longer than MAX_GROUP is taken apart
    into its sentences (a question and answer are then two atoms)."""
    def join(us: Sequence[S.Unit]) -> List[List[Any]]:
        out: List[List[Any]] = []
        for u in sorted(us, key=lambda u: u.span):
            if out and u.span[0] < out[-1][1] - 0.02:
                out[-1][1] = max(out[-1][1], u.span[1])
                out[-1][2].append(u)
            else:
                out.append([u.span[0], u.span[1], [u]])
        return out
    res: List[Tuple[Span, str, float]] = []
    for a, b, us in join(units):
        parts = [(a, b, us)] if b - a <= MAX_GROUP else [tuple(x) for x in join([u for u in us if u.kind != "exchange"])]
        for x, y, inside in parts:
            kinds = {u.kind for u in inside}
            kind = "exchange" if "exchange" in kinds else "sentence" if "sentence" in kinds else "beat"
            res.append(((x, y), kind, max(u.weight for u in inside)))
    return res


def rate_of(r: S.Reading, a: float, b: float) -> float:
    """What a free second is worth here (about 0..1.6): the shot's importance and what happens in this very bit of it."""
    sh = r.shot_at((a + b) / 2)
    imp = sh.importance if sh else 0.0
    act = r.activity(a, b) if r.act else min(1.0, r.score(a, b))
    return 0.9 * imp + 0.6 * act


def atoms(r: S.Reading, kept: Sequence[Span], removed: Sequence[Span], protect: Sequence[Span], banned: Sequence[Span],
          avoid: Sequence[Span] = ()) -> List[Atom]:
    banned = S.widen_banned(r, banned)
    dead = [sh.span for sh in r.shots if sh.dead]
    gs = groups(S.live_units(r, banned))
    held = [g[0] for g in gs]
    avail = S.sub([r.span], banned)
    free = S.sub(S.sub(avail, S.sub(dead, protect)), held)
    pattern = S.norm(kept)
    mine = S.norm(list(kept) + list(removed))
    idx = {id(s): i for i, s in enumerate(r.shots)}
    at = lambda t: idx.get(id(r.shot_at(t)), 0)
    typical = sorted(rate_of(r, *s.span) for s in r.shots if not s.dead) or [0.5]
    base = 0.55 * typical[len(typical) // 2]             # a second weaker than this is only taken to reach the length
    out: List[Atom] = []

    def flavour(a: float, b: float) -> float:
        inside = S.covered(pattern, (a, b))
        return PATTERN * inside + OTHER * ((b - a) - S.covered(mine, (a, b))) - (AVOID * S.covered(avoid, (a, b)) if avoid else 0.0)
    for (a, b), kind, w in gs:
        a, b = max(a, r.span[0]), min(b, r.span[1])
        if b - a < 0.05:
            continue
        size = b - a
        rate = 0.35 + 1.25 * w + 0.35 * rate_of(r, a, b)
        out.append(Atom((a, b), size * (rate - base) + flavour(a, b), kind, w, at(a + 1e-3), at(b - 1e-3), bool(S.inter([(a, b)], protect))))
    edges = {round(x, 4) for s in pattern for x in s} | {round(c, 4) for c in r.cuts} | {round(x, 4) for s in protect for x in s}
    for a, b in free:
        cuts = [a] + sorted(c for c in edges if a + 0.05 < c < b - 0.05) + [b]
        for x, y in zip(cuts, cuts[1:]):
            n = max(1, int((y - x) / CHUNK + 0.999))
            for k in range(n):
                p, q = x + (y - x) * k / n, x + (y - x) * (k + 1) / n
                if q - p < 0.02:
                    continue
                sh = r.shot_at((p + q) / 2)
                into = (p + q) / 2 - (sh.span[0] if sh else p)      # how long this shot has been seen already
                tired = 1.0 if into <= 3.0 else 0.7 if into <= 6.0 else 0.45
                rate = rate_of(r, p, q) * (tired if (r.activity(p, q) if r.act else 1.0) < 0.85 else max(tired, 0.8))
                out.append(Atom((p, q), (q - p) * (rate - base) + flavour(p, q), "free", 0.0, at(p + 1e-3), at(q - 1e-3), bool(S.inter([(p, q)], protect))))
    out.sort(key=lambda x: x.span)
    return out


def _start_bonus(r: S.Reading, at: Sequence[Atom], i: int) -> float:
    """How well the first three seconds from atom i hold a viewer."""
    a = at[i].span[0]
    got = t = 0.0
    for x in at[i:]:
        if x.span[0] > a + S.HOOK or t >= S.HOOK:
            break
        w = max(rate_of(r, *x.span), 0.4 + x.weight if x.kind != "free" else 0.0)
        d = min(x.size, S.HOOK - t)
        got += w * d
        t += d
    hook = 1.6 * got / S.HOOK
    if at[i].kind == "free" and rate_of(r, *at[i].span) < 0.45:
        hook -= 0.8                                      # it opens on nothing
    return hook


def _end_bonus(r: S.Reading, at: Sequence[Atom], j: int) -> float:
    """How well the edit lands when atom j is the last thing seen."""
    x = at[j]
    late = (x.span[1] - r.span[0]) / max(1e-6, r.span[1] - r.span[0])       # the end of the clip is where things are settled
    v = 0.6 * late
    if x.kind == "exchange":
        v += 1.3 * x.weight
    elif x.kind == "sentence":
        v += 1.1 * x.weight
    elif x.kind == "beat":
        v += 0.7
    else:
        sh = r.shots[x.shot_b] if r.shots else None
        v += 0.9 if sh and sh.reaction else 0.6 * min(1.0, rate_of(r, *x.span)) - 0.7      # it just stops
    return v


def direct(r: S.Reading, kept: Sequence[Span], removed: Sequence[Span], lmin: float, lmax: float, best: Span = (90.0, 110.0),
           protect: Sequence[Span] = (), banned: Sequence[Span] = (), avoid: Sequence[Span] = ()) -> Tuple[List[Span], Dict[str, Any]]:
    """The best edit of this clip for this version. ``avoid``: what the other version uses. Returns (kept spans, {"score", "atoms", "picked"}); ([], ...) when
    there is nothing to pick from."""
    import numpy as np
    at = atoms(r, kept, removed, protect, banned, S.norm(avoid))
    n = len(at)
    if not n:
        return [], {"score": 0.0, "atoms": 0, "picked": 0}
    L = int(round(lmax / STEP)) + 2
    size, so_far = [], 0.0                               # whole steps, the rounding carried on (so long edits stay exact)
    for x in at:
        size.append(int(round((so_far + x.size) / STEP)) - int(round(so_far / STEP)))
        so_far += x.size
    worth = [x.worth + (MUST if x.must else 0.0) for x in at]
    first = {}                                           # the first atom of every shot
    for i, x in enumerate(at):
        first.setdefault(x.shot_a, i)
    opening = {i for i, sh in enumerate(r.shots) if sh.opening}
    NEG = -1e9
    dp = np.full((n, L), NEG)                            # the best score of an edit whose last atom is j, of length l
    back = np.full((n, L, 2), -1, np.int32)              # (first atom of the last run, last atom of the run before)
    pref = np.full((n + 1, L), NEG)                      # the best over all ends before i
    pref_k = np.full((n + 1, L), -1, np.int32)
    cols = np.arange(L)
    starts = [_start_bonus(r, at, i) for i in range(n)]
    ends = [1.5 * _end_bonus(r, at, j) for j in range(n)]
    for i in range(n):                                   # a new run begins at atom i
        x = at[i]
        # before it: nothing (the edit starts here), or any earlier run
        base = np.full(L, NEG)
        who = np.full(L, -1, np.int32)
        base[0] = starts[i]
        fs = min(first.get(x.shot_a, i), i)
        better = pref[fs] > base                         # the run before ended in another shot
        base = np.where(better, pref[fs], base)
        who = np.where(better, pref_k[fs], who)
        for k in range(max(fs, 0), i):                   # the run before ended in this same shot: a jump
            if k == i - 1 and at[i].span[0] - at[k].span[1] <= 0.02:
                break                                    # nothing between them: that is one run, not two
            v = dp[k] - JUMP - (STUTTER if x.span[0] - at[k].span[1] < S.GLITCH else 0.0)
            better = v > base
            base = np.where(better, v, base)
            who = np.where(better, k, who)
        sc = r.shots[x.shot_a].scene if r.shots else 0
        cost = 0.0
        if x.shot_a not in opening and i > 0 and r.shots[at[i - 1].shot_b].scene == sc and i != first.get(x.shot_a, i):
            cost += NO_OPENING * 0.5
        run_w, run_l, run_s = 0.0, 0, 0.0
        for j in range(i, min(n, i + 80)):               # the run goes on to atom j
            if j > i and at[j].span[0] - at[j - 1].span[1] > 0.02:
                break
            run_w += worth[j]
            run_l += size[j]
            run_s += at[j].size
            if run_l >= L:
                break
            c = cost
            if run_s < RUN_MIN:
                c += SHORT_RUN
            elif run_s < RUN_OK:
                c += SHORT_RUN * 0.25
            sa, sb = r.shots[x.shot_a].span, r.shots[at[j].shot_b].span
            if x.shot_a != at[j].shot_b:                 # a flash of a shot at either end of the run
                if sa[1] - x.span[0] < FLASH and x.span[0] - sa[0] > 0.05:
                    c += FLASH_COST
                if at[j].span[1] - sb[0] < FLASH and sb[1] - at[j].span[1] > 0.05:
                    c += FLASH_COST
            cand = np.full(L, NEG)
            cand[run_l:] = base[:L - run_l] + run_w - c
            better = cand > dp[j]
            if better.any():
                dp[j] = np.where(better, cand, dp[j])
                src = np.full(L, -1, np.int32)
                src[run_l:] = who[:L - run_l]
                back[j, :, 0] = np.where(better, i, back[j, :, 0])
                back[j, :, 1] = np.where(better, src, back[j, :, 1])
        better = dp[i] > pref[i]                         # ends up to and including atom i (every run ending at i has begun by now)
        pref[i + 1] = np.where(better, dp[i], pref[i])
        pref_k[i + 1] = np.where(better, i, pref_k[i])
    secs = cols * STEP
    fit = np.zeros(L)
    lo, hi = max(lmin, best[0]), min(lmax, best[1])
    if lo > hi:
        lo, hi = lmin, lmax
    fit -= np.where(secs < lmin, 3.0 + (lmin - secs) * 1.5, 0.0)
    fit -= np.where(secs > lmax, 50.0, 0.0)
    fit -= np.where((secs >= lmin) & (secs < lo), (lo - secs) * 0.04, 0.0)
    fit -= np.where((secs <= lmax) & (secs > hi), (secs - hi) * 0.04, 0.0)
    total = dp + fit[None, :] + np.asarray(ends)[:, None]
    j, l = np.unravel_index(int(total.argmax()), total.shape)
    score = float(total[j, l])
    if score < NEG / 2:
        return [], {"score": 0.0, "atoms": n, "picked": 0}
    spans: List[Span] = []
    picked = 0
    while j >= 0:
        i, k = int(back[j, l, 0]), int(back[j, l, 1])
        if i < 0:
            break
        spans.append((at[i].span[0], at[j].span[1]))
        picked += j - i + 1
        l = l - sum(size[i:j + 1])
        j = k
    musts = sum(1 for x in at if x.must)
    spans, _n = S._slivers(S.norm(spans, 1e-4), r, [u.core or u.span for u in r.units])
    out = S.fill_glitches(r, spans, S.widen_banned(r, banned), max(0.0, lmax - S.total(spans)))
    return out, {"score": round(score - MUST * musts, 3), "atoms": n, "picked": picked}


# ------------------------------------------------------------------------------------------------ the timing of each cut
BREATH = 0.35               # a face is held this long after its line (when the shot goes on)
QUIET = 0.25                # a cut inside a shot moves at most this far, to the quietest moment


def time_cuts(r: S.Reading, k: Sequence[Span], db_fine: Sequence[float], lmax: float, banned: Sequence[Span] = ()) -> Tuple[List[Span], Dict[str, int]]:
    """Where exactly each cut falls. A line gets its breath (the face a moment longer); a cut in the middle of a shot moves to
    the quietest moment close by, so no sound is chopped. Never into something said, never past a shot change, never longer than
    ``lmax``, never into the next piece."""
    notes = {"breath": 0, "quiet": 0}
    k = S.norm(k)
    ends = {round((u.core or u.span)[1], 2): u for u in r.units if u.kind in ("sentence", "exchange")}
    said = [(u.core or u.span) for u in r.units if u.kind in ("sentence", "exchange")]
    banned = S.norm(banned)
    out: List[Span] = []
    room = lmax - S.total(k)
    at = lambda t: db_fine[max(0, min(len(db_fine) - 1, int(t / S.FINE)))] if db_fine else -40.0

    def quietest(t: float, lo: float, hi: float) -> float:
        best, bt = at(t) - 3.0, t                        # it must be clearly quieter (3 dB) to be worth moving
        x = lo
        while x <= hi + 1e-6:
            if at(x) < best and not any(a < x < b for a, b in said):
                best, bt = at(x), x
            x += S.FINE
        return bt
    for n, (a, b) in enumerate(k):
        nxt = k[n + 1][0] if n + 1 < len(k) else r.span[1]
        prev = out[-1][1] if out else r.span[0]
        on_cut = lambda t: any(abs(t - c) < 0.05 for c in r.cuts) or abs(t - r.span[0]) < 0.05 or abs(t - r.span[1]) < 0.05
        sh_b, sh_a = r.shot_at(b - 1e-3), r.shot_at(a + 1e-3)
        nb, na = b, a
        if sh_b and not on_cut(b):
            line_ended = any(-0.05 <= b - e <= 0.4 for e in ends)
            limit = min(sh_b.span[1], nxt - 0.02 if nxt > b + 0.02 else b, b + BREATH)
            for x, y in said + list(banned):
                if x >= b - 0.02:
                    limit = min(limit, x - 0.05)
            if line_ended and (sh_b.people or sh_b.close >= S.CLOSE_UP) and limit - b >= 0.12 and room >= limit - b:
                nb = limit
                notes["breath"] += 1
            elif not any(x - 0.02 <= b <= y + 0.02 for x, y in said):
                q = quietest(b, max(a + 0.6, sh_b.span[0] + FLASH, b - QUIET), min(limit, b + QUIET))
                if abs(q - b) >= S.FINE and q - b <= room:
                    nb = q
                    notes["quiet"] += 1
        if sh_a and not on_cut(a) and a - prev > 0.05 and not any(x - 0.02 <= a <= y + 0.02 for x, y in said):
            lo = max(sh_a.span[0], prev + 0.02, a - QUIET, max([y for x, y in banned if y <= a + 0.02] or [0.0]))
            q = quietest(a, lo, min(nb - 0.6, a + QUIET))
            if abs(q - a) >= S.FINE and a - q <= room:
                na = q
                notes["quiet"] += 1
        room -= (nb - na) - (b - a)
        out.append((round(na, 4), round(nb, 4)))
    return S.fill_glitches(r, out, banned, max(0.0, room)), notes


# ------------------------------------------------------------------------------------------------ how good is an edit
def judge(r: S.Reading, k: Sequence[Span], lmin: float, lmax: float, best: Span = (90.0, 110.0)) -> Dict[str, Any]:
    """An honest mark out of 100 for one edit, and what it is made of (each 0..1): how strong its seconds are, how much of
    the story's lines it tells, whole lines, the start, the end, the pace, the length."""
    k = S.norm(k)
    size = S.total(k)
    if size <= 0:
        return {"mark": 0, "parts": {}}
    grid = [(a + i * 0.5, min(b, a + (i + 1) * 0.5)) for a, b in k for i in range(int((b - a) / 0.5) + 1) if a + i * 0.5 < b - 0.05]
    worth = sum(rate_of(r, *g) * (g[1] - g[0]) for g in grid) / size
    allg = [rate_of(r, *s.span) for s in r.shots for _ in range(max(1, int(s.span[1] - s.span[0])))]
    allg.sort()
    top = sum(allg[-max(1, int(size)):]) / max(1, len(allg[-max(1, int(size)):]))       # the best this clip could give
    strong = min(1.0, worth / max(1e-6, top))
    lines = [u for u in r.units if u.kind == "sentence"]
    told = sum(u.weight ** 2 for u in lines if S.covered(k, u.core or u.span) > 0.9 * ((u.core or u.span)[1] - (u.core or u.span)[0]))
    can = 0.0
    left = size * 0.7
    for u in sorted(lines, key=lambda u: -u.weight):
        d = u.span[1] - u.span[0]
        if left - d < 0:
            break
        left -= d
        can += u.weight ** 2
    told = min(1.0, told / can) if can else 1.0
    c = S.check(r, k, lmin, lmax)
    whole = max(0.0, 1.0 - 0.34 * c["cut_sentences"] - 0.2 * c["flash_cuts"])
    at = atoms(r, k, [], (), ())
    i0 = next((i for i, x in enumerate(at) if x.span[0] >= k[0][0] - 0.03), 0)
    j0 = max((i for i, x in enumerate(at) if x.span[1] <= k[-1][1] + 0.4), default=len(at) - 1)
    start = max(0.0, min(1.0, _start_bonus(r, at, i0) / 1.6)) if at else 0.0
    end = max(0.0, min(1.0, _end_bonus(r, at, j0) / 1.3)) if at else 0.0
    stutter = sum(1 for (_, b), (c, _d) in zip(k, k[1:]) if c - b < S.GLITCH and r.shot_at(b - 1e-3) is r.shot_at(c + 1e-3))
    jumps = sum(1 for (_, b), (c, _d) in zip(k, k[1:]) if r.shot_at(b - 1e-3) is r.shot_at(c + 1e-3)) - stutter
    brief = sum(1 for a, b in k if b - a < RUN_MIN)
    pace = max(0.0, 1.0 - (3.0 * stutter + 2.0 * brief + 0.5 * jumps) / max(4, len(k)))
    fits = 1.0 if best[0] - 1 <= size <= best[1] + 1 or not (lmin <= best[0] and lmax >= best[1]) and lmin - 1 <= size <= lmax + 1 else \
        0.8 if lmin - 1 <= size <= lmax + 1 else 0.3
    parts = {"strong": strong, "story": told, "whole": whole, "start": start, "end": end, "pace": pace, "length": fits}
    w = {"strong": 0.28, "story": 0.24, "whole": 0.14, "start": 0.09, "end": 0.07, "pace": 0.12, "length": 0.06}
    return {"mark": int(round(100 * sum(w[p] * v for p, v in parts.items()))), "parts": {p: round(v, 2) for p, v in parts.items()}}
