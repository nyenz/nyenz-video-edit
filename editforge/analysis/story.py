"""Understanding a clip the way an editor does, then making an edit that makes sense.

Units an editor never breaks:
    sentence   someone talks: kept whole or left out whole (never cut in the middle)
    beat       an action hit (a gunshot, a punch, a crash): kept with the moment before it (the aim, the swing) and the
               moment after it (the reaction)
Shots and scenes:
    shot       the picture between two cuts
    scene      shots in one place (their colours stay alike); the first shot of a scene shows where we are, so when
               a scene is used its opening shot is given back (a moment of it) if the cuts had removed it
    dead shot  nobody talks, little moves, it is quiet (or it is black): left out
The rules of 'make it make sense' (``plan``), in order:
    1. a sentence or beat the cuts touched is made whole again
    2. dead shots go
    3. a scene that is used gets its opening shot back (if it was cut away)
    4. cut points move onto the real shot changes nearby; slivers of a shot (under half a second) go
    5. tiny gaps inside one shot (a glitch, not a cut) are filled; lone bits under half a second go
    6. the length is fitted into the range with whole pieces only: the least important go first, a sentence never
       in part; when it is too short, the best removed seconds and units come back
    7. check: sentences cut, flash cuts, length - what can be fixed is fixed, the rest is reported
Everything is on this computer. Times are the video's own seconds.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

Span = Tuple[float, float]

FINE = 0.05                 # seconds per step of the fine loudness (for hits)
SENT_ON, SENT_OFF = 0.5, 0.35
SENT_JOIN = 0.45            # talking with a shorter pause than this is one sentence
SENT_MIN = 0.2
SENT_PAD = (0.08, 0.15)     # breath before, tail after
BEAT_RISE = 10.0            # dB above the moment before: a hit
BEAT_GAP = 0.6
BEAT_BEFORE, BEAT_AFTER = 0.9, 0.7
SNAP = 0.35                 # a cut point this close to a shot change moves onto it
SLIVER = 0.5                # a bit of a shot shorter than this is a flash: it goes
GLITCH = 0.35               # a gap this short inside one shot is filled
OPENING = 1.2               # seconds of a scene's opening shot given back
SCENE_COLOURS = 0.27        # colours differ this much: another place (the same test as Separate scenes)
DARK = 0.05


# ------------------------------------------------------------------------------------------------ spans
def norm(spans: Sequence[Span], eps: float = 1e-4) -> List[Span]:
    out: List[List[float]] = []
    for a, b in sorted((float(a), float(b)) for a, b in spans if b - a > eps):
        if out and a <= out[-1][1] + eps:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(round(a, 4), round(b, 4)) for a, b in out]


def add(k: Sequence[Span], s: Sequence[Span]) -> List[Span]:
    return norm(list(k) + list(s))


def sub(k: Sequence[Span], s: Sequence[Span]) -> List[Span]:
    out: List[Span] = []
    s = norm(s)
    for a, b in norm(k):
        cur = [(a, b)]
        for x, y in s:
            nxt = []
            for p, q in cur:
                if y <= p or x >= q:
                    nxt.append((p, q))
                    continue
                if x > p:
                    nxt.append((p, x))
                if y < q:
                    nxt.append((y, q))
            cur = nxt
        out.extend(cur)
    return norm(out)


def inter(k: Sequence[Span], s: Sequence[Span]) -> List[Span]:
    out = []
    for a, b in norm(k):
        for x, y in norm(s):
            lo, hi = max(a, x), min(b, y)
            if hi > lo:
                out.append((lo, hi))
    return norm(out)


def total(k: Sequence[Span]) -> float:
    return sum(b - a for a, b in norm(k))


def covered(k: Sequence[Span], u: Span) -> float:
    return total(inter(k, [u]))


# ------------------------------------------------------------------------------------------------ what is in a clip
@dataclass
class Unit:
    kind: str               # "sentence" or "beat"
    span: Span
    weight: float
    at: float = 0.0         # a beat: the moment of the hit
    core: Optional[Span] = None   # what must be seen and heard (without the breath / the run-up)


@dataclass
class Shot:
    span: Span
    scene: int = 0
    talk: float = 0.0
    loud: float = 0.0
    motion: float = 0.0
    bright: float = 0.5
    dead: bool = False
    opening: bool = False   # the first shot of its scene


@dataclass
class Reading:
    """Everything known about one clip (a part of a video)."""
    span: Span
    shots: List[Shot] = field(default_factory=list)
    units: List[Unit] = field(default_factory=list)
    cuts: List[float] = field(default_factory=list)
    scenes: int = 0
    score: Any = None       # callable (a, b) -> how good that time is (0..~1.5)

    def counts(self) -> Dict[str, int]:
        return {"shots": len(self.shots), "scenes": self.scenes, "sentences": sum(1 for u in self.units if u.kind == "sentence"),
                "beats": sum(1 for u in self.units if u.kind == "beat"), "dead": sum(1 for s in self.shots if s.dead)}

    def shot_at(self, t: float) -> Optional[Shot]:
        for s in self.shots:
            if s.span[0] - 1e-6 <= t < s.span[1] - 1e-6:
                return s
        return self.shots[-1] if self.shots and abs(t - self.shots[-1].span[1]) < 1e-6 else None


def sentences(probs: Sequence[float], step: float, a: float, b: float) -> List[Span]:
    """Whole sentences inside a..b (Silero's probabilities, ``step`` seconds each, from time 0)."""
    i0, i1 = max(0, int(a / step)), min(len(probs), int(math.ceil(b / step)))
    segs: List[List[float]] = []
    on = None
    for i in range(i0, i1):
        v, t = probs[i], i * step
        if on is None and v >= SENT_ON:
            on = t
        elif on is not None and v < SENT_OFF:
            segs.append([on, t])
            on = None
    if on is not None:
        segs.append([on, i1 * step])
    joined: List[List[float]] = []
    for s in segs:
        if joined and s[0] - joined[-1][1] < SENT_JOIN:
            joined[-1][1] = s[1]
        else:
            joined.append(s)
    return [(round(max(a, x - SENT_PAD[0]), 3), round(min(b, y + SENT_PAD[1]), 3)) for x, y in joined if y - x >= SENT_MIN]


def _core(span: Span) -> Span:
    return (round(span[0] + SENT_PAD[0], 3), round(span[1] - SENT_PAD[1], 3))


def beats(db_fine: Sequence[float], a: float, b: float, floor: float) -> List[float]:
    """Moments of a hit: the sound jumps BEAT_RISE dB above the half second before it, and is loud for this video."""
    out: List[float] = []
    i0, i1 = max(5, int(a / FINE)), min(len(db_fine) - 1, int(b / FINE))
    for i in range(i0, i1):
        v = db_fine[i]
        if v < floor or v < db_fine[i - 1] or v < db_fine[i + 1]:
            continue
        before = sorted(db_fine[max(0, i - 12):i - 2])
        if not before:
            continue
        if v - before[len(before) // 2] >= BEAT_RISE:
            t = round(i * FINE, 3)
            if not out or t - out[-1] >= BEAT_GAP:
                out.append(t)
    return out


STILL = 2.5                 # the picture changes less than this (0..255 per tiny pixel, per frame): frozen
SILENT = -50.0              # dB: below this it is silence, whatever the clip is like


def read_clip(span: Span, cuts: Sequence[float], probs: Sequence[float], step: float, db_fine: Sequence[float],
              hop_mean: Any, feats: Any, loud_floor: float, still: float = STILL, quiet: float = -200.0) -> Reading:
    """Shots, scenes, sentences, beats and dead shots of the clip ``span``.
    hop_mean(name, a, b) -> mean of 'talk' / 'loud' / 'motion' / 'score' / 'mraw' (picture change) / 'db' over a..b.
    A dead shot: nobody talks, no hit, and it is black, or both frozen (mraw < still) and quiet (db < quiet).
    A quiet, slow build-up is NOT dead: something still moves in it."""
    a, b = span
    a, b = float(a), float(b)
    edges = [a] + sorted(float(c) for c in cuts if a + 0.05 < float(c) < b - 0.05) + [b]
    r = Reading(span=span, cuts=edges[1:-1], score=lambda x, y: hop_mean("score", x, y))
    hists = []
    raw: Dict[Tuple[float, float], Tuple[float, float]] = {}
    for x, y in zip(edges, edges[1:]):
        sh = Shot(span=(round(x, 4), round(y, 4)), talk=hop_mean("talk", x, y), loud=hop_mean("loud", x, y),
                  motion=hop_mean("motion", x, y))
        try:
            raw[sh.span] = (hop_mean("mraw", x, y), hop_mean("db", x, y))
        except (KeyError, TypeError):
            raw[sh.span] = (99.0, 0.0)
        h = None
        if feats is not None and len(feats):
            i0, i1 = feats.at(x + 0.05), feats.at(y - 0.05)
            i1 = max(i0 + 1, i1)
            th = feats.thumbs[i0:i1]
            if len(th):
                sh.bright = float(th.mean()) / 255.0
                h = feats.hist[i0:i1].mean(axis=0)
        hists.append(h)
        r.shots.append(sh)
    # scenes: a shot whose colours differ from the shot before (and the scene so far) starts a new place
    scene, ref = 0, None
    from .shots import _hist_dist
    for k, (sh, h) in enumerate(zip(r.shots, hists)):
        if k == 0:
            sh.opening, ref = True, h
        elif h is not None and ref is not None and float(_hist_dist(h, hists[k - 1])) >= SCENE_COLOURS \
                and float(_hist_dist(h, ref)) >= SCENE_COLOURS:
            scene += 1
            sh.opening, ref = True, h
        elif h is not None and ref is not None:
            ref = ref * 0.7 + h * 0.3
        sh.scene = scene
    r.scenes = scene + 1
    for x, y in sentences(probs, step, a, b):
        r.units.append(Unit("sentence", (x, y), 0.6 + 0.4 * min(1.0, hop_mean("loud", x, y)), core=_core((x, y))))
    for t in beats(db_fine, a, b, loud_floor):
        if any(u.kind == "sentence" and u.span[0] <= t <= u.span[1] for u in r.units):
            continue                                   # a shout inside a sentence: the sentence covers it
        sp = (round(max(a, t - BEAT_BEFORE), 3), round(min(b, t + BEAT_AFTER), 3))
        r.units.append(Unit("beat", sp, 0.5 + 0.3 * min(1.0, hop_mean("motion", sp[0], sp[1])), at=t,
                            core=(round(max(a, t - 0.3), 3), round(min(b, t + 0.25), 3))))
    for sh in r.shots:
        talking = any(u.kind == "sentence" and covered([sh.span], u.span) > 0.2 for u in r.units)
        hit = any(u.kind == "beat" and sh.span[0] <= u.at <= sh.span[1] for u in r.units)
        mraw, db = raw.get(sh.span, (99.0, 0.0))
        is_quiet = db <= quiet + 1.0 or db < SILENT
        sh.dead = not talking and not hit and sh.talk < 0.1 and (sh.bright < DARK or (mraw < still and is_quiet))
    r.units.sort(key=lambda u: u.span)
    return r


# ------------------------------------------------------------------------------------------------ the edit
def _snap_edges(k: List[Span], cuts: Sequence[float], keep: Sequence[Span]) -> List[Span]:
    """Move each cut point onto a shot change within SNAP, unless that would break a sentence or beat."""
    out = []
    for a, b in k:
        na, nb = a, b
        for c in cuts:
            if abs(c - a) <= SNAP and not any(u[0] < c < u[1] and u[0] < a + 1e-6 for u in keep if covered([(a, b)], u) > 0):
                na = c
            if abs(c - b) <= SNAP and not any(u[0] < c < u[1] for u in keep if covered([(a, b)], u) > 0):
                nb = c
        if nb - na > 0.05:
            out.append((na, nb))
    return norm(out)


def _slivers(k: List[Span], r: "Reading", cores: Sequence[Span]) -> Tuple[List[Span], int]:
    """A kept span that starts or ends with a bit of a shot shorter than SLIVER shows a flash of that shot. When the bit
    holds something that must be seen or heard (a sentence, a hit), a little more of that shot is taken; else it goes.
    Short shots inside a span are the movie's own fast cutting and stay."""
    out: List[Span] = []
    n = 0
    for a, b in k:
        edges = [a] + [c for c in r.cuts if a < c < b] + [b]
        if len(edges) < 3:
            out.append((a, b))
            continue
        na, nb = a, b
        if edges[1] - edges[0] < SLIVER:
            if any(covered([(edges[0], edges[1])], c) > 0.02 for c in cores):
                sh = r.shot_at(a + 1e-3)
                na = max(sh.span[0] if sh else a, edges[1] - SLIVER)
            else:
                na = edges[1]
            n += 1
        if edges[-1] - edges[-2] < SLIVER:
            if any(covered([(edges[-2], edges[-1])], c) > 0.02 for c in cores):
                sh = r.shot_at(b - 1e-3)
                nb = min(sh.span[1] if sh else b, edges[-2] + SLIVER)
            else:
                nb = edges[-2]
            n += 1
        if nb - na > 0.05:
            out.append((na, nb))
    return norm(out), n


def _blocks(k: List[Span], r: Reading, units: Sequence[Unit]) -> List[Tuple[float, Span, str]]:
    """The kept time cut into whole pieces for fitting: each unit, and the rest split at the shot changes."""
    out: List[Tuple[float, Span, str]] = []
    unit_spans = []
    for u in units:
        part = inter(k, [u.span])
        if part and total(part) > 0.6 * (u.span[1] - u.span[0]):
            span = (part[0][0], part[-1][1])
            unit_spans.append(span)
            out.append((u.weight + (0.5 if u.kind == "sentence" else 0.25), span, u.kind))
    rest = sub(k, unit_spans)
    for a, b in rest:
        edges = [a] + [c for c in r.cuts if a < c < b] + [b]
        for x, y in zip(edges, edges[1:]):
            sh = r.shot_at((x + y) / 2)
            w = r.score(x, y) + (0.15 if sh and sh.opening else 0.0)
            out.append((w, (x, y), "shot"))
    return out


def plan(r: Reading, kept: Sequence[Span], removed: Sequence[Span], lmin: float, lmax: float) -> Tuple[List[Span], Dict[str, Any]]:
    """The kept time of one version after the pattern (``kept``; ``removed`` = the seconds the pattern took out of it)
    made into an edit that makes sense. Returns (kept spans, notes)."""
    notes: Dict[str, Any] = {"finished": 0, "beats": 0, "dead": 0, "openings": 0, "snapped": 0, "flashes": 0,
                             "fit_out": 0, "fit_in": 0, "cut_sentences": 0, "short": False}
    k = norm(kept)
    units = list(r.units)
    # 1. whole sentences and beats
    for u in units:
        have = covered(k, u.span)
        size = u.span[1] - u.span[0]
        if 0 < have < size - 0.02 and have >= min(0.25, 0.3 * size):
            k = add(k, [u.span])
            notes["finished" if u.kind == "sentence" else "beats"] += 1
    unit_spans = [u.span for u in units]
    # 2. dead shots go (what is in a sentence or beat stays)
    for sh in r.shots:
        if sh.dead and covered(k, sh.span) > 0:
            k = sub(k, sub([sh.span], unit_spans))
            notes["dead"] += 1
    # 3. a scene that is used gets its opening shot back
    for scene in range(r.scenes):
        shots = [s for s in r.shots if s.scene == scene]
        if not shots or shots[0].dead:
            continue
        first = shots[0]
        used = sum(covered(k, s.span) for s in shots)
        if used >= 2.0 and covered(k, first.span) < 0.3:
            a = first.span[0]
            k = add(k, [(a, min(first.span[1], a + OPENING))])
            notes["openings"] += 1
    # 4. cut points onto shot changes; flashes go
    before = k
    k = _snap_edges(k, r.cuts, unit_spans)
    notes["snapped"] = sum(1 for x, y in zip(before, k) if x != y)
    cores = [u.core or u.span for u in units]
    k, notes["flashes"] = _slivers(k, r, cores)
    # 5. glitches filled, lone bits gone
    filled = []
    for (a, b), (c, d) in zip(k, k[1:]):
        if c - b < GLITCH and r.shot_at(b - 1e-3) is r.shot_at(c + 1e-3):
            filled.append((b, c))
    k = add(k, filled)
    k = [s for s in k if s[1] - s[0] >= SLIVER or any(covered([s], u) > 0.02 for u in unit_spans)]
    # 6. fit the length, with whole pieces only
    length = total(k)
    if length > lmax:
        blocks = sorted(_blocks(k, r, units), key=lambda x: (x[2] == "sentence", x[0]))
        for w, span, kind in blocks:
            if length <= lmax:
                break
            if total(k) - (span[1] - span[0]) < min(lmin, 1.0):
                continue
            k = sub(k, [span])
            length = total(k)
            notes["fit_out"] += 1
    if length < lmin:
        cands: List[Tuple[float, Span]] = []
        for a, b in norm(removed):                       # the pattern's removed seconds first, then whole units
            sh = r.shot_at((a + b) / 2)
            if sh is not None and sh.dead:
                continue
            cands.append((r.score(a, b) + 0.1, (a, b)))
        for u in units:
            if covered(k, u.span) < 0.05:
                cands.append((u.weight, u.span))
        for w, span in sorted(cands, key=lambda x: -x[0]):
            if length >= lmin:
                break
            if covered(k, span) > 0.5 * (span[1] - span[0]):
                continue
            new = add(k, [span])
            if total(new) > lmax:
                continue
            k = new
            length = total(k)
            notes["fit_in"] += 1
    # 7. check: no sentence left in part (made whole, or taken out when there is no room)
    for u in units:
        have = covered(k, u.span)
        size = u.span[1] - u.span[0]
        if 0.02 < have < size - 0.02:
            if total(add(k, [u.span])) <= lmax + 0.5:
                k = add(k, [u.span])
            else:
                k = sub(k, [u.span])
            notes["finished" if u.kind == "sentence" else "beats"] += 1
    k, more = _slivers(norm(k), r, cores)
    notes["flashes"] += more
    k = [s for s in norm(k) if s[1] - s[0] >= 0.25]
    notes.update(check(r, k, lmin, lmax))
    return k, notes


def check(r: Reading, k: Sequence[Span], lmin: float, lmax: float) -> Dict[str, Any]:
    """What a viewer would notice: sentences cut in the middle, flash cuts, the length."""
    cut = 0
    for u in r.units:
        if u.kind != "sentence":
            continue
        have = covered(k, u.span)
        if 0.05 < have < (u.span[1] - u.span[0]) - 0.05:
            cut += 1
    flashes = 0                              # a flash of a shot at a cut we made (the movie's own short shots are fine)
    for a, b in k:
        edges = [a] + [c for c in r.cuts if a < c < b] + [b]
        if len(edges) >= 3:
            flashes += int(edges[1] - edges[0] < 0.25) + int(edges[-1] - edges[-2] < 0.25)
        elif b - a < 0.25:
            flashes += 1
    length = total(k)
    return {"cut_sentences": int(cut), "flash_cuts": int(flashes), "length": round(float(length), 2),
            "in_range": bool(lmin - 0.5 <= length <= lmax + 0.5), "short": bool(length < lmin - 0.5)}


def to_pieces(k: Sequence[Span], removed: Sequence[Span], cuts: Sequence[float]) -> List[Dict[str, Any]]:
    """Sections for the Edit page: the kept time (on) and the pattern's removed seconds that stayed out (off, so they
    can be put back by hand), split at every shot change, in time order."""
    on = norm(k)
    off = sub(removed, on)
    out = []
    for spans, is_off in ((on, False), (off, True)):
        for a, b in spans:
            edges = [a] + [c for c in cuts if a + 0.05 < c < b - 0.05] + [b]
            for x, y in zip(edges, edges[1:]):
                if y - x > 0.04:
                    out.append({"start": round(x, 4), "end": round(y, 4), "off": is_off})
    out.sort(key=lambda p: p["start"])
    return out
