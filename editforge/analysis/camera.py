"""The camera operator: where the tall window looks inside a wide movie.

A window that chases every small move is tiring to watch; one that never moves loses the subject. A good operator (and
Google's AutoFlip, which this follows) picks ONE way for each stretch of a shot:

    still    the subject stays about where it is: the window does not move at all
    pan      it crosses the picture steadily: the window glides at one speed
    follow   it moves about: the window follows, slowly and late, only as far as needed

Who it looks at, best first: the face that is talking (lips matched to the sound), the face that talks next or just talked, the
biggest person or thing in the shot. When the talk goes from one face to another that does not fit in the same window,
the window CUTS to the other face, as an editor would; it does not swing across. No look is shorter than HOLD.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

Point = Tuple[float, float]             # (time, centre 0..1 of the wide picture's width)
Aim = Tuple[float, float, str]          # (time, centre, who)

STEP = 0.1
HOLD = 0.9                              # the shortest look at one face
KEEP = 1.2                              # a face is held this long after it stops talking
SOON = 1.5                              # ... and looked at this long before it starts
STILL = 0.24                            # moves less than this share of the window: the window stays still
STEADY = 0.09                           # off a straight line by less than this share of the window: one glide
FAST = 0.9                              # windows a second: the fastest the window ever glides


def aims(a: float, b: float, talk: Any = None, other: Sequence[Point] = ()) -> List[Aim]:
    """Where to look, every STEP seconds of a..b. ``talk``: speaker.Talk; ``other``: the path of the shot's main subject."""
    n = max(1, int(round((b - a) / STEP)))
    ts = [a + (i + 0.5) * STEP for i in range(n)]
    ts = [t for t in ts if t < b] or [(a + b) / 2]
    said: List[Optional[Tuple[int, float]]] = []
    where: Dict[int, Dict[int, float]] = {}
    if talk is not None:
        for k, f in enumerate(talk.faces):
            where[k] = {fr: bx[0] + bx[2] / 2 for fr, bx in zip(f.frames, f.boxes)}
    for t in ts:
        i = int(round((t - talk.start) * 25)) if talk is not None else -1
        k = talk.talker[i] if talk is not None and 0 <= i < len(talk.talker) else -1
        said.append((k, where[k].get(i, 0.5)) if k >= 0 else None)
    # single wrong frames go: the most frequent talker of the half second around each step
    clean: List[int] = []
    for i in range(len(ts)):
        near = [x[0] for x in said[max(0, i - 3):i + 4] if x]
        clean.append(max(set(near), key=near.count) if len(near) >= 3 else -1)
    held = list(clean)
    last, since = -1, 1e9
    for i in range(len(ts)):                             # held a moment after the line
        if clean[i] >= 0:
            last, since = clean[i], 0.0
        else:
            since += STEP
            if last >= 0 and since <= KEEP:
                held[i] = last
    nxt, until = -1, 1e9
    for i in range(len(ts) - 1, -1, -1):                 # and looked at a moment before it
        if clean[i] >= 0:
            nxt, until = clean[i], 0.0
        else:
            until += STEP
            if held[i] < 0 and nxt >= 0 and until <= SOON:
                held[i] = nxt
    out: List[Aim] = []
    for t, k in zip(ts, held):
        cx = None
        if k >= 0:
            i = int(round((t - talk.start) * 25))
            near = min(where[k], key=lambda fr: abs(fr - i))
            if abs(near - i) <= 25:
                cx = where[k][near]
        if cx is not None:
            out.append((t, cx, f"face{k}"))
        else:
            v = at(other, t)
            if v is not None:
                out.append((t, v, "subject"))
    return out


def at(path: Sequence[Point], t: float) -> Optional[float]:
    if not path:
        return None
    if t <= path[0][0]:
        return path[0][1]
    for (t0, v0), (t1, v1) in zip(path, path[1:]):
        if t0 <= t <= t1:
            return v0 + (v1 - v0) * (t - t0) / (t1 - t0) if t1 > t0 else v1
    return path[-1][1]


def _median(v: Sequence[float]) -> float:
    s = sorted(v)
    return s[len(s) // 2]


def looks(a: float, b: float, aim: Sequence[Aim], window: float) -> List[Tuple[float, float, List[Aim]]]:
    """The stretches in which one thing is looked at: [(from, to, its aims)]. Two faces that fit in one window are one
    look; a look shorter than HOLD goes to its neighbour."""
    runs: List[List[Aim]] = []
    for x in aim:
        if runs and runs[-1][-1][2] == x[2]:
            runs[-1].append(x)
        else:
            runs.append([x])

    def close(p: List[Aim], q: List[Aim]) -> bool:
        return abs(_median([x[1] for x in p]) - _median([x[1] for x in q])) < 0.35 * window
    changed = True
    while changed and len(runs) > 1:
        changed = False
        for i in range(len(runs) - 1):                   # near each other: one look
            if close(runs[i], runs[i + 1]):
                runs[i:i + 2] = [runs[i] + runs[i + 1]]
                changed = True
                break
        if changed:
            continue
        i = min(range(len(runs)), key=lambda k: len(runs[k]))
        if len(runs[i]) * STEP < HOLD:                   # too short to look at: the longer neighbour keeps the window
            j = i - 1 if i and (i + 1 == len(runs) or len(runs[i - 1]) >= len(runs[i + 1])) else i + 1
            stay = _median([x[1] for x in runs[j]][-5:] if j < i else [x[1] for x in runs[j]][:5])
            runs[i] = [(t, stay, runs[j][0][2]) for t, _c, _w in runs[i]]
            lo, hi = min(i, j), max(i, j)
            runs[lo:hi + 1] = [runs[lo] + runs[hi]]
            changed = True
    out = []
    for i, r in enumerate(runs):
        lo = a if i == 0 else (runs[i - 1][-1][0] + r[0][0]) / 2
        hi = b if i + 1 == len(runs) else (r[-1][0] + runs[i + 1][0][0]) / 2
        out.append((lo, hi, r))
    return out


def move(lo: float, hi: float, aim: Sequence[Aim], window: float) -> Tuple[List[Point], str]:
    """The window's path for one look, and which way of moving was picked."""
    ts = [x[0] for x in aim]
    raw = [x[1] for x in aim]
    v = [_median(raw[max(0, i - 2):i + 3]) for i in range(len(raw))]          # one odd find does not jerk the window
    s = sorted(v)
    p5, p95 = s[int(0.05 * (len(s) - 1))], s[int(math.ceil(0.95 * (len(s) - 1)))]
    if len(v) < 4 or p95 - p5 <= STILL * window:
        c = _median(v)
        return [(lo, c), (hi, c)], "still"
    n = len(v)
    mt, mv = sum(ts) / n, sum(v) / n
    den = sum((t - mt) ** 2 for t in ts) or 1.0
    k = sum((t - mt) * (y - mv) for t, y in zip(ts, v)) / den
    off = sorted(abs(mv + k * (t - mt) - y) for t, y in zip(ts, v))
    if off[int(0.9 * (n - 1))] <= STEADY * window and abs(k) <= FAST * window:
        return [(lo, mv + k * (lo - mt)), (hi, mv + k * (hi - mt))], "pan"
    # follow: smoothed over about a second, then only as far as needed (the subject may roam a little in the window)
    w = 6
    sm = []
    for i in range(n):
        part = [(math.exp(-0.5 * ((j - i) / 4.0) ** 2), v[j]) for j in range(max(0, i - 2 * w), min(n, i + 2 * w + 1))]
        sm.append(sum(g * y for g, y in part) / sum(g for g, _ in part))
    slack = 0.07 * window
    cur = sm[0]
    path: List[Point] = [(lo, cur)]
    for t, y in zip(ts, sm):
        want = cur
        if y > cur + slack:
            want = y - slack
        elif y < cur - slack:
            want = y + slack
        cur += max(-FAST * window * STEP, min(FAST * window * STEP, want - cur))
        path.append((t, cur))
    path.append((hi, cur))
    keep = [path[0]]                                     # points on a straight line are not needed
    for p, q in zip(path[1:], path[2:]):
        g = keep[-1]
        if q[0] <= g[0]:
            continue
        line = g[1] + (q[1] - g[1]) * (p[0] - g[0]) / (q[0] - g[0])
        if abs(line - p[1]) > 0.002 and p[0] > g[0] + 0.05:
            keep.append(p)
    keep.append(path[-1])
    return keep, "follow"


def plan(a: float, b: float, window: float, talk: Any = None, other: Sequence[Point] = ()) -> Tuple[List[Point], List[str]]:
    """The window's centre through a..b (``window``: how much of the picture's width it shows, 0..1) and how it moves in
    each look. Between two looks it jumps in one step (a cut). Empty: nothing to look at."""
    aim = aims(a, b, talk, other)
    if not aim:
        return [], []
    half = min(0.5, window / 2)
    fit = lambda c: max(half, min(1 - half, c))
    path: List[Point] = []
    how: List[str] = []
    for lo, hi, r in looks(a, b, aim, window):
        pts, kind = move(lo, hi, r, window)
        if path:
            path[-1] = (max(path[-2][0] if len(path) > 1 else a, lo - 0.002), path[-1][1])
            pts = [(max(lo, t), c) for t, c in pts]
        path += pts
        how.append(kind)
    return [(round(t, 4), round(fit(c), 5)) for t, c in path], how


# ------------------------------------------------------------------------------------------------ an edit with small cuts
SAME_REACH = 8.0            # pieces of one shot further apart than this are looked at by themselves


def joined(pieces: Sequence[Dict[str, Any]], cuts: Sequence[float]) -> List[List[int]]:
    """The edit's pieces (in the movie's own time) put back together: those that come from ONE shot of the movie are one
    scene, however many small cuts were made in it. The camera is planned once for each, so it does not jump or start again
    at a micro cut. [[piece numbers]]."""
    out: List[List[int]] = []
    for i, p in enumerate(pieces):
        if out:
            q = pieces[out[-1][-1]]
            gap = p["start"] - q["end"]
            same = -0.05 <= gap <= SAME_REACH and p.get("speed", 1.0) == q.get("speed", 1.0) \
                and not any(q["end"] - 0.04 <= c <= p["start"] + 0.04 for c in cuts)
            if same:
                out[-1].append(i)
                continue
        out.append([i])
    return out


def part(path: Sequence[Point], a: float, b: float) -> List[Point]:
    """The piece a..b of a scene's camera path. A jump to another face right after its start (or right before its end) would
    be a flash of the first look: the piece then keeps the look it holds for longer."""
    if not path:
        return []
    jumps = [(p[0], q[0]) for p, q in zip(path, path[1:]) if q[0] - p[0] <= 0.004 and abs(q[1] - p[1]) > 0.02]
    lo, hi = a, b
    for x, y in jumps:
        if a < y <= a + 0.4 and b - y > y - a:
            lo = max(lo, y)
        elif b - 0.4 <= x < b and x - a > b - x:
            hi = min(hi, x)
    inner = [(t, c) for t, c in path if lo + 1e-6 < t < hi - 1e-6]
    first, last = at(path, lo + (1e-4 if lo > a else 0.0)), at(path, hi - (1e-4 if hi < b else 0.0))
    first = path[0][1] if first is None else first
    last = path[-1][1] if last is None else last
    pts = [(a, first)] + inner + [(b, last)]
    return [(round(t, 4), round(c, 5)) for t, c in pts]
