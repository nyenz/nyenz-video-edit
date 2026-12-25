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
GLITCH = 0.6                # a gap this short inside one shot is a stutter on screen, not a cut: it is filled
OPENING = 1.2               # seconds of a scene's opening shot given back
SCENE_COLOURS = 0.27        # colours differ this much: another place (the same test as Separate scenes)
LINK = 0.84                 # two shots whose pictures are this alike (CLIP, cosine) show the same place
LINK_REACH = (25.0, 10)     # ... looked for this many seconds and shots ahead (a talk cuts back and forth: A B A B)
CLOSE_UP = 0.22             # the biggest person covers this share of the picture: a close-up
# Walter Murch's 'Rule of Six' (In the Blink of an Eye): emotion 51 %, story 23 %, rhythm 10 % (the rest is the eye and
# space, which a cut list cannot see). A shot's importance follows it: what it makes you feel, what it tells, its pace.
MURCH = (0.51, 0.23, 0.10)
DARK = 0.05
# Dead air (what a pro editor trims first, the "first pass"): a stretch where nobody talks, nothing is heard happening,
# nothing moves in the picture (the camera's own move does not count) and nobody reacts.
GRID = 0.25                 # seconds per step of the activity reading
LIVE = 0.35                 # activity below this: nothing happens
AIR_MIN = 0.8               # nothing happens for this long at a shot's start or end: dead air
AIR_KEEP = (0.3, 0.5)       # kept before something starts / after it ends (the breath; auto-editor's margin is 0.2 s)
AIR_LONG = 2.5             # nothing happens this long in the middle of a shot: cut out too (a pro cuts away)
MOVE_FLOOR = 0.08           # the least "usual" subject motion (picture widths a second): below it, the picture is still
EDGE = 0.75                 # a blip of life this close to a shot's edge is the cut found a little late
# A quiet shot is not a dead shot: a viewer needs time to take in a new picture (editors hold a wide new place longest, a
# picture seen before shortest). Only what is held longer than that, with nothing happening, is dead air.
HOLD_NEW, HOLD_FACE, HOLD_SEEN = 2.2, 1.8, 1.0
AGAIN = 0.92                # a picture this alike one shown before in this clip was seen already
REACT = 2.0                 # a face seen within this many seconds after a line: a reaction (Murch: emotion)
ACTION_ON = 0.3             # a named action sound (gunshot, crash, scream...) at least this sure: a hit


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
    people: int = 0         # how many people are seen
    close: float = 0.0      # how big the biggest one is (a share of the picture)
    importance: float = 0.0
    act: float = 0.0        # how much happens (0..1): talk, named sounds, things moving, reactions
    subject: float = 0.0    # things moving in the picture, against the clip's usual (1 = usual), the camera not counted
    action: float = 0.0     # the strongest named action sound (gunshot, explosion, crash, scream...)
    feeling: float = 0.0    # laughter, crying, gasps
    reaction: bool = False  # a face, silent, right after a line: someone reacting
    seen_talk: float = -1.0 # how much of the shot someone is seen talking (lips matching the sound); -1: not known
    seen: Dict[str, float] = field(default_factory=dict)   # what is on screen (CLIP groups: action, feeling, talk, ...)
    kind: str = ""          # the most likely kind of scene ("a gunfight", "two people talking", ...)
    credits: bool = False   # credits, a logo, a title card: never part of a short
    vec: Any = field(default=None, repr=False)   # CLIP's numbers for the picture (how alike two shots are)
    main: float = 0.0       # how much a main character is seen (1: the most seen person)
    face: str = ""          # the strongest feeling on a face ("angry", "fearful", ...), "" when none
    face_sure: float = 0.0
    again: bool = False     # the same picture was shown before in this clip
    key: float = 0.0        # a moment the film's plot is about is shown here (0..1: how clearly)
    key_text: str = ""      # ... which one
    names: List[str] = field(default_factory=list)       # who is seen (when their faces are known)


@dataclass
class Place:
    """A scene (shots in one place), as shown in the review: what the app suggests and why."""
    index: int
    span: Span
    importance: float
    suggest: str            # "must", "keep" or "skip"
    sure: bool
    why: str
    lines: List[str] = field(default_factory=list)


@dataclass
class Reading:
    """Everything known about one clip (a part of a video)."""
    span: Span
    shots: List[Shot] = field(default_factory=list)
    units: List[Unit] = field(default_factory=list)
    cuts: List[float] = field(default_factory=list)
    scenes: int = 0
    score: Any = None       # callable (a, b) -> how good that time is (0..~1.5)
    lines: List[Any] = field(default_factory=list)      # words.Line (what is said, with times)
    names: List[str] = field(default_factory=list)      # the story's people and things (Wikipedia's plot)
    places: List[Place] = field(default_factory=list)
    act: List[float] = field(default_factory=list)      # activity every GRID seconds from span[0]
    air: List[Span] = field(default_factory=list)       # dead air: shot starts and ends where nothing happens

    def activity(self, a: float, b: float) -> float:
        i0 = max(0, int((a - self.span[0]) / GRID))
        part = self.act[i0:max(i0 + 1, int((b - self.span[0]) / GRID))]
        return sum(part) / len(part) if part else 1.0

    def counts(self) -> Dict[str, int]:
        return {"shots": len(self.shots), "scenes": self.scenes, "sentences": sum(1 for u in self.units if u.kind == "sentence"),
                "beats": sum(1 for u in self.units if u.kind == "beat"), "dead": sum(1 for s in self.shots if s.dead),
                "exchanges": sum(1 for u in self.units if u.kind == "exchange"), "lines": len(self.lines),
                "close": sum(1 for s in self.shots if s.close >= CLOSE_UP)}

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
              hop_mean: Any, feats: Any, loud_floor: float, still: float = STILL, quiet: float = -200.0,
              lines: Optional[Sequence[Any]] = None, names: Sequence[str] = (), people: Any = None,
              heard: Any = None, moved: Any = None, talkers: Sequence[Any] = (), seen: Sequence[Any] = (),
              cast: Any = None, line_worth: Optional[Sequence[float]] = None) -> Reading:
    """Shots, scenes, sentences, beats and dead shots of the clip ``span``.
    hop_mean(name, a, b) -> mean of 'talk' / 'loud' / 'motion' / 'score' / 'mraw' (picture change) / 'db' over a..b.
    A dead shot: nobody talks, no hit, and it is black, or both frozen (mraw < still) and quiet (db < quiet).
    A quiet, slow build-up is NOT dead: something still moves in it."""
    a, b = span
    a, b = float(a), float(b)
    edges = [a] + sorted(float(c) for c in cuts if a + 0.05 < float(c) < b - 0.05) + [b]
    r = Reading(span=span, cuts=edges[1:-1], score=lambda x, y: hop_mean("score", x, y), lines=list(lines or []), names=list(names))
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
    for t, res in seen or ():                          # what is on screen (one or more pictures a shot, averaged)
        sh = r.shot_at(t)
        if sh is None or not res:
            continue
        n_ = sh.seen.get("_n", 0.0)
        for g, v in res["groups"].items():
            sh.seen[g] = round((sh.seen.get(g, 0.0) * n_ + v) / (n_ + 1), 3)
        if res.get("vec") is not None:
            sh.vec = res["vec"] if sh.vec is None else (sh.vec * n_ + res["vec"]) / (n_ + 1)
        sh.seen["_n"] = n_ + 1
        if not sh.kind or res["groups"].get(r_group(res["kind"]), 0) > 0.5:
            sh.kind = res["kind"]
    for sh in r.shots:
        sh.seen.pop("_n", None)
        sh.credits = sh.seen.get("text", 0.0) >= 0.6
        if sh.vec is not None:
            sh.vec = sh.vec / max(1e-6, float((sh.vec ** 2).sum()) ** 0.5)
        if cast is not None:
            sh.main = round(cast.main(*sh.span), 3)
            sh.face, sh.face_sure = cast.feeling(*sh.span)
            sh.names = cast.named(*sh.span)
    if any(sh.vec is not None for sh in r.shots):
        group_scenes(r)
    vad = sentences(probs, step, a, b)
    if r.lines:                                        # the lines said: a sentence ends where its line ends
        from .words import exchanges, weight

        def line_weight(i: int, ln: Any) -> float:      # what the line tells (its meaning, when it could be read; a name, a question)
            plain = 0.5 + 0.5 * weight(ln, r.names)
            if line_worth is None or i >= len(line_worth):
                return plain
            return round(0.7 * line_worth[i] + 0.3 * plain, 3)
        for ln_i, ln in enumerate(r.lines):
            x, y = max(a, ln.start - SENT_PAD[0]), min(b, ln.end + SENT_PAD[1])
            for vx, vy in vad:                         # subtitle times can be a little off: take in the speech it overlaps
                if vx < y and vy > x and (vy - vx) < (y - x) + 2.0:
                    x, y = min(x, vx), max(y, vy)
            r.units.append(Unit("sentence", (round(x, 3), round(y, 3)), line_weight(ln_i, ln), core=(ln.start, ln.end)))
        for qa in exchanges(r.lines):
            sq, sa = r.shot_at(max(a, qa[0])), r.shot_at(min(b - 1e-3, qa[1] - 0.05))
            if sq is not None and sa is not None and sq.vec is not None and sq.scene != sa.scene:
                continue                               # the next line is said in another scene: it answers nothing
            both = [u.weight for u in r.units if u.core and u.core[0] >= qa[0] - 0.01 and u.core[1] <= qa[1] + 0.01]
            r.units.append(Unit("exchange", (round(max(a, qa[0] - SENT_PAD[0]), 3), round(min(b, qa[1] + SENT_PAD[1]), 3)),
                                0.9 if line_worth is None or not both else min(1.0, max(both) + 0.1), core=qa))
        said = [u.span for u in r.units]
        for x, y in vad:                               # talking that no line covers (subtitles skip some): still a sentence
            if covered(said, (x, y)) < 0.3 * (y - x):
                r.units.append(Unit("sentence", (x, y), 0.55, core=_core((x, y))))
    else:
        for x, y in vad:
            r.units.append(Unit("sentence", (x, y), 0.6 + 0.4 * min(1.0, hop_mean("loud", x, y)), core=_core((x, y))))
    hits = beats(db_fine, a, b, loud_floor)
    if heard is not None:                              # named hits: a gunshot, a crash, a scream (loud or not)
        from .hear import HOP
        g = heard.groups.get("action") or []
        for i, v in enumerate(g):
            t = round(heard.start + i * HOP + 0.48, 3)
            if a <= t <= b and v >= ACTION_ON and (i == 0 or v >= g[i - 1]) and (i + 1 >= len(g) or v >= g[i + 1]) \
                    and not any(abs(t - h) < BEAT_GAP for h in hits):
                hits.append(t)
        hits.sort()
    for t in hits:
        if any(u.kind == "sentence" and u.span[0] <= t <= u.span[1] for u in r.units):
            continue                                   # a shout inside a sentence: the sentence covers it
        sp = (round(max(a, t - BEAT_BEFORE), 3), round(min(b, t + BEAT_AFTER), 3))
        r.units.append(Unit("beat", sp, 0.5 + 0.3 * min(1.0, hop_mean("motion", sp[0], sp[1])), at=t,
                            core=(round(max(a, t - 0.3), 3), round(min(b, t + 0.25), 3))))
    if people is not None:
        from .people import per_shot
        for sh, (n, big) in zip(r.shots, per_shot(people, [s.span for s in r.shots])):
            sh.people, sh.close = n, big
    for sh in r.shots:
        talking = any(u.kind == "sentence" and covered([sh.span], u.span) > 0.2 for u in r.units)
        hit = any(u.kind == "beat" and sh.span[0] <= u.at <= sh.span[1] for u in r.units)
        mraw, db = raw.get(sh.span, (99.0, 0.0))
        is_quiet = db <= quiet + 1.0 or db < SILENT
        sh.dead = not talking and not hit and sh.talk < 0.1 and (sh.bright < DARK or (mraw < still and is_quiet))
        if sh.seen and sh.bright >= DARK:              # the picture was looked at: quiet is not dead (see read_activity)
            sh.dead = False
    r.units.sort(key=lambda u: u.span)
    if talkers:                                        # who is seen talking, shot by shot
        for sh in r.shots:
            parts = [(max(sh.span[0], tk.start), min(sh.span[1], tk.start + len(tk.talker) / 25.0), tk) for tk in talkers]
            parts = [(x, y, tk) for x, y, tk in parts if y > x and any(
                x <= tk.start + f.frames[0] / 25.0 + 0.2 and tk.start + f.frames[-1] / 25.0 - 0.2 <= y or
                (tk.start + f.frames[0] / 25.0 < y and tk.start + f.frames[-1] / 25.0 > x) for f in tk.faces)]
            if parts:                                  # only where a face was really seen (else: not known)
                seen = sum(tk.share(x, y) * (y - x) for x, y, tk in parts)
                sh.seen_talk = round(seen / max(0.01, sh.span[1] - sh.span[0]), 3)
    read_activity(r, probs, step, hop_mean, heard, moved, still)
    rate(r)
    return r


def read_activity(r: Reading, probs: Sequence[float], step: float, hop_mean: Any, heard: Any = None, moved: Any = None,
                  still: float = STILL) -> None:
    """How much happens every GRID seconds (0..1), each shot's share of it, reactions, dead shots, and the dead air."""
    a, b = r.span
    n = max(1, int(math.ceil((b - a) / GRID)))
    # things moving, against what is usual in this clip (a calm drama and an action film are each judged on their own)
    if moved is not None and moved.subject:
        vals = sorted(moved.mean("subject", a + i * GRID, a + (i + 1) * GRID) for i in range(n))
        usual = max(MOVE_FLOOR, vals[len(vals) // 2])   # a clip where nothing moves: noise is not motion
        subj = [moved.mean("subject", a + i * GRID, a + (i + 1) * GRID) / usual for i in range(n)]
    else:                                              # no optical flow here: the picture difference
        try:
            vals = [hop_mean("mraw", a + i * GRID, a + (i + 1) * GRID) for i in range(n)]
        except (KeyError, TypeError):
            vals = [1.0] * n
        usual = max(still, sorted(vals)[len(vals) // 2])
        subj = [v / usual for v in vals]
    lines = [(u.core or u.span) for u in r.units if u.kind in ("sentence", "exchange")]
    hits = [u.at for u in r.units if u.kind == "beat"]
    for k, sh in enumerate(r.shots):                    # was this very picture shown before?
        sh.again = sh.vec is not None and any(q.vec is not None and float(q.vec @ sh.vec) >= AGAIN for q in r.shots[:k])
    ends = sorted(sp[1] for sp in lines)
    act: List[float] = []
    for i in range(n):
        t0, t1 = a + i * GRID, a + (i + 1) * GRID
        tm = (t0 + t1) / 2
        k = int(tm / step) if step else 0
        talk = max(probs[k] if 0 <= k < len(probs) else 0.0, 1.0 if any(x <= tm <= y for x, y in lines) else 0.0)
        hit = 1.0 if any(abs(tm - h) <= 0.5 for h in hits) else 0.0
        action = feeling = music = 0.0
        if heard is not None:
            talk = max(talk, heard.at("talk", tm) if heard.at("talk", tm) >= 0.5 else 0.0)
            action = min(1.0, heard.at("action", tm) / ACTION_ON) if heard.at("action", tm) >= 0.15 else 0.0
            feeling = min(1.0, heard.at("feeling", tm) / 0.3) if heard.at("feeling", tm) >= 0.1 else 0.0
            music = heard.at("music", tm)
        motion = max(0.0, min(1.0, (subj[i] - 0.5) / 0.7))          # half the usual: still; 1.2x the usual: busy
        sh = r.shot_at(tm)
        react = 0.0
        if sh is not None and (sh.people or sh.close >= CLOSE_UP):   # a face, right after a line: a reaction
            last = max([e for e in ends if e <= tm] or [-99.0])
            if 0 <= tm - last <= REACT and last >= sh.span[0] - REACT:
                react = 0.7 if sh.close >= CLOSE_UP else 0.5
        if sh is not None and sh.seen.get("empty", 0.0) >= 0.6:
            motion *= 0.6                              # moving, but nothing worth watching (an empty room, a blur)
        v = max(talk, hit, action, feeling, motion, react) + 0.25 * music
        if sh is not None and sh.seen and not sh.credits and sh.bright >= DARK and sh.seen.get("empty", 0.0) < 0.6:
            if tm - sh.span[0] < hold_of(sh):              # a viewer is still taking the picture in
                v = max(v, 0.40 if sh.again else 0.55)
        if sh is not None and sh.bright < DARK:
            v = min(v, max(talk, hit, action))             # a black picture: only what is heard counts
        act.append(round(min(1.0, v), 3))
    r.act = act
    for sh in r.shots:
        i0, i1 = int((sh.span[0] - a) / GRID), max(int((sh.span[0] - a) / GRID) + 1, int(math.ceil((sh.span[1] - a) / GRID)))
        part = act[i0:i1] or [1.0]
        sh.act = round(sum(part) / len(part), 3)
        sh.subject = round(sum(subj[i0:i1]) / max(1, len(subj[i0:i1])), 3)
        if heard is not None:
            sh.action = round(heard.peak("action", *sh.span), 3)
            sh.feeling = round(heard.peak("feeling", *sh.span), 3)
        talking = any(covered([sh.span], sp) > 0.1 for sp in lines)
        sh.reaction = not talking and (sh.people > 0 or sh.close >= CLOSE_UP) and any(0 <= sh.span[0] - e <= REACT for e in ends)
        if not sh.reaction and talking and sh.seen_talk == 0.0 and (sh.people > 0 or sh.close >= CLOSE_UP):
            sh.reaction = True                         # a face listening while someone else (off screen) talks
        j0, j1 = int(round((sh.span[0] + EDGE - a) / GRID)), int((sh.span[1] - EDGE - a) / GRID)
        inner = act[j0:j1] if j1 > j0 else part      # what spills over a cut (a word, a sound) is not this shot's own
        if sh.dead and sh.bright >= DARK and sum(1 for v in inner if v >= LIVE) * GRID >= 0.75 and (sh.span[1] - sh.span[0]) >= 2 * AIR_MIN:
            sh.dead = False                            # mostly still, but something happens in it: that part stays, the rest is air
        if not sh.dead and max(inner) < LIVE and not sh.reaction and (sh.span[1] - sh.span[0]) >= AIR_MIN \
                and not any(covered([(sh.span[0] + EDGE, sh.span[1] - EDGE)], sp) > 0.1 for sp in lines):
            sh.dead = True                             # nothing happens in the whole shot
    r.air = dead_air(r)


def dead_air(r: Reading) -> List[Span]:
    """Where nothing happens for AIR_MIN or more at a shot's start or end, or for AIR_LONG in its middle (what stays:
    AIR_KEEP around what happens). Never inside what is said or hit, never a scene's first OPENING seconds (that shows the
    place). A blip of life within EDGE of a shot's edge does not count (a cut found a few frames late)."""
    a = r.span[0]
    keep = [u.span for u in r.units]
    out: List[Span] = []
    for sh in r.shots:
        x, y = sh.span
        if y - x < AIR_MIN or sh.dead:
            continue                                   # a dead shot goes whole (the plan does that)
        lo = x + (OPENING if sh.opening else 0.0)
        i0, i1 = int(round((x - a) / GRID)), min(len(r.act), int(math.ceil((y - a) / GRID)))
        runs: List[List[float]] = []
        for i in range(i0, i1):
            t = a + i * GRID
            if r.act[i] < LIVE:
                if runs and abs(runs[-1][1] - t) < 1e-6:
                    runs[-1][1] = t + GRID
                else:
                    runs.append([t, t + GRID])
        for s0, e0 in runs:
            s0, e0 = max(x, s0), min(y, e0)
            head = s0 - x <= EDGE
            tail = y - e0 <= EDGE
            if head and tail:
                continue                               # the whole shot: the dead-shot rule decides
            if head:
                sp = (max(lo, x), e0 - AIR_KEEP[0])
            elif tail:
                sp = (s0 + AIR_KEEP[1], y)
            elif e0 - s0 >= AIR_LONG:
                sp = (max(lo, s0 + AIR_KEEP[1]), e0 - AIR_KEEP[0])
            else:
                continue
            if sp[1] - sp[0] >= AIR_MIN * (0.5 if tail or head else 1.0):
                out.append((round(sp[0], 3), round(sp[1], 3)))
    return [sp for sp in norm(sub(out, keep)) if sp[1] - sp[0] >= AIR_MIN * 0.5]


def rate(r: Reading) -> None:
    """Every shot's importance (Murch: emotion, story, rhythm), then every place's suggestion for the review."""
    e_w, s_w, r_w = MURCH
    for sh in r.shots:
        hits = sum(1 for u in r.units if u.kind == "beat" and sh.span[0] <= u.at <= sh.span[1])
        close = 1.0 if sh.close >= CLOSE_UP else (0.5 if sh.people else 0.0)
        if sh.main:                                    # one of the story's main people
            close = max(close, 0.45 + 0.45 * sh.main)
        felt = max(0.9 * sh.face_sure, min(1.0, hits), min(1.0, sh.action / ACTION_ON), min(1.0, sh.feeling / 0.3), 0.8 if sh.reaction else 0.0)
        if sh.seen:                                    # what is on screen: a fight, a kiss, crying
            felt = max(felt, min(1.0, (sh.seen.get("action", 0.0) + sh.seen.get("feeling", 0.0)) / 0.6))
        felt = max(felt, sh.key)
        if sh.seen:                                    # loud music is not emotion: faces and what happens count more
            emotion = 0.20 * min(1.0, sh.loud) + 0.40 * close + 0.40 * felt
        else:
            emotion = 0.40 * min(1.0, sh.loud) + 0.30 * close + 0.30 * felt
        story = max([u.weight for u in r.units if u.kind in ("sentence", "exchange") and covered([sh.span], u.span) > 0.2] or
                    [0.0])
        rhythm = min(1.0, max(sh.motion if not r.act else 0.0, (sh.subject - 0.5) / 0.7 if r.act else 0.0,
                              sh.seen.get("spectacle", 0.0) * 0.8))
        if sh.seen.get("empty", 0.0) >= 0.6:
            rhythm *= 0.5
        sh.importance = 0.0 if sh.dead else round((e_w * emotion + s_w * story + r_w * rhythm) / sum(MURCH), 4)
        if sh.key and not sh.dead:                     # what the story is about, shown: among the best of the clip
            sh.importance = round(min(1.0, max(sh.importance + 0.25 * sh.key, 0.55 + 0.35 * sh.key)), 4)
    r.places = []
    for scene in range(r.scenes):
        shots = [s for s in r.shots if s.scene == scene]
        if not shots:
            continue
        span = (shots[0].span[0], shots[-1].span[1])
        size = span[1] - span[0]
        imp = sum(s.importance * (s.span[1] - s.span[0]) for s in shots) / max(1e-6, size)
        inside = [u for u in r.units if covered([span], u.span) > 0.5 * (u.span[1] - u.span[0])]
        lines = [l.text for l in r.lines if span[0] - 0.1 <= l.start < span[1]]
        hits = sum(1 for u in inside if u.kind == "beat")
        qa = sum(1 for u in inside if u.kind == "exchange")
        named = [n for n in r.names if any(n.lower() in t.lower() for t in lines)]
        dead = all(s.dead for s in shots)
        close = sum(1 for s in shots if s.close >= CLOSE_UP)
        why = []
        if lines:
            why.append(f"{len(lines)} line{'s' if len(lines) != 1 else ''}" + (f" (names {', '.join(named[:2])})" if named else ""))
        elif any(u.kind == "sentence" for u in inside):
            why.append("someone talks")
        if qa:
            why.append(f"{qa} question{'s' if qa != 1 else ''} answered")
        if hits:
            why.append(f"{hits} action hit{'s' if hits != 1 else ''}")
        if close:
            why.append("close-up" if close == 1 else f"{close} close-ups")
        keys = [s.key_text for s in shots if s.key_text]
        if keys:
            why.insert(0, "key moment: " + keys[0])
        known = list(dict.fromkeys(n for s in shots for n in s.names))
        if known:
            why.append(", ".join(known[:3]))
        elif any(s.main >= 0.5 for s in shots):
            why.append("a main character")
        felt = [s.face for s in shots if s.face_sure >= 0.5 and s.face]
        if felt:
            why.append(f"a face: {max(set(felt), key=felt.count)}")
        kinds = [s.kind for s in shots if s.kind and r_group(s.kind) in ("action", "feeling", "spectacle")]
        if kinds:
            why.append(max(set(kinds), key=kinds.count).replace("a ", "", 1).replace("an ", "", 1))
        if any(s.credits for s in shots):
            why.append("credits")
        reacts = sum(1 for s in shots if s.reaction)
        if reacts:
            why.append("a reaction" if reacts == 1 else f"{reacts} reactions")
        if dead:
            why.append(f"nothing happens for {round(size, 1)} s")
        r.places.append(Place(scene, span, round(imp, 4), "keep", True, ", ".join(why) or "quiet, something moves", lines[:3]))
    if not r.places:
        return
    imps = sorted(p.importance for p in r.places)
    lo, mid_lo, mid_hi, hi = (imps[int(q * (len(imps) - 1))] for q in (0.25, 0.35, 0.6, 0.75))
    for p in r.places:
        inside = [u for u in r.units if covered([p.span], u.span) > 0.5 * (u.span[1] - u.span[0])]
        story = any(u.kind == "exchange" or (u.kind == "sentence" and u.weight >= 0.8) for u in inside)
        hits = sum(1 for u in inside if u.kind == "beat")
        size = p.span[1] - p.span[0]
        touches = any(covered([p.span], u.core or u.span) > 0.05 for u in r.units)    # something said or hit in it
        first = p.span[0] <= r.span[0] + 1e-3                                         # the clip's opening: shows the place
        if all(s.dead for s in r.shots if s.scene == p.index) and not touches:
            p.suggest, p.sure = "skip", True
        elif (story or hits >= 2 or any(s.key >= 0.6 for s in r.shots if s.scene == p.index)) and p.importance >= mid_hi:
            p.suggest, p.sure = "must", p.importance >= hi
        elif p.importance < lo and not touches and not first:
            p.suggest, p.sure = "skip", False          # quiet: maybe a build-up; ask (when deciding alone, it stays)
        else:
            p.suggest, p.sure = "keep", not (mid_lo <= p.importance <= mid_hi and size >= 2.0)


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
            w = r.score(x, y) + (0.4 * r.activity(x, y) if r.act else 0.0) + (0.15 if sh and sh.opening else 0.0)
            out.append((w, (x, y), "shot"))
    return out


KIND_NOTE = {"sentence": "finished", "beat": "beats", "exchange": "exchanges"}
HOOK = 3.0                  # the first seconds decide whether a viewer stays (most who leave, leave here)
TRIM_MAX = 6.0              # the most a weak start or a weak end loses


def _lost(u: Unit, banned: Sequence[Span]) -> bool:
    """Is a real part of what is said (or hit) inside a skipped stretch? (A line's last breath over a title card is not.)"""
    x, y = u.core or u.span
    return covered(banned, (x, y)) > min(0.35, 0.2 * (y - x)) + 1e-6


def live_units(r: Reading, banned: Sequence[Span]) -> List[Unit]:
    """The units that can still be used, with whatever little of them lies in a skipped stretch cut off."""
    out = []
    for u in r.units:
        if not banned or not inter([u.span], banned):
            out.append(u)
        elif not _lost(u, banned):
            left = max(sub([u.span], banned) or [(0.0, 0.0)], key=lambda s: s[1] - s[0])
            if left[1] - left[0] > 0.1:
                x, y = u.core or u.span
                out.append(Unit(u.kind, left, u.weight, u.at, (max(x, left[0]), min(y, left[1]))))
    return out


def widen_banned(r: Reading, banned: Sequence[Span]) -> List[Span]:
    """A skipped scene takes with it whatever is said or hit across its edge (never half a sentence)."""
    out = norm(banned)
    for _ in range(3):
        grown = out
        for u in r.units:
            if u.kind != "exchange" and _lost(u, out) and covered(out, u.span) < (u.span[1] - u.span[0]) - 1e-3:
                grown = add(grown, [u.span])
        if grown == out:
            break
        out = grown
    return out


def sense_one(r: Reading, kept: Sequence[Span], protect: Sequence[Span] = (), banned: Sequence[Span] = ()) -> Tuple[List[Span], Dict[str, int]]:
    """The first 'make it make sense', right after Odd / Even: what the 2-second split broke is mended (a sentence, a
    question and its answer, a hit), your must-keep parts are in, your skipped scenes are out."""
    notes = {"finished": 0, "beats": 0, "exchanges": 0, "kept": 0, "skipped": 0}
    banned = widen_banned(r, banned)
    k = norm(kept)
    for u in sorted(r.units, key=lambda u: u.kind != "exchange"):
        have = covered(k, u.span)
        size = u.span[1] - u.span[0]
        if 0 < have < size - 0.02 and have >= min(0.25, 0.3 * size) and not inter([u.span], banned):
            k = add(k, [u.span])
            notes[KIND_NOTE[u.kind]] += 1
    if protect:
        before = total(k)
        k = add(k, protect)
        notes["kept"] = int(total(k) - before > 0.05)
    if banned:
        before = total(k)
        k = sub(k, banned)
        notes["skipped"] = int(before - total(k) > 0.05)
    return k, notes


def plan(r: Reading, kept: Sequence[Span], removed: Sequence[Span], lmin: float, lmax: float,
         protect: Sequence[Span] = (), banned: Sequence[Span] = (), story: bool = True) -> Tuple[List[Span], Dict[str, Any]]:
    """The kept time of one version after the pattern (``kept``; ``removed`` = the seconds the pattern took out of it)
    made into an edit that makes sense. ``protect``: your must-keep parts (never removed); ``banned``: your skipped
    scenes (never put back). ``story``: also the story pass (a strong start, a strong end). Returns (kept spans, notes)."""
    notes: Dict[str, Any] = {"finished": 0, "beats": 0, "exchanges": 0, "dead": 0, "openings": 0, "snapped": 0, "flashes": 0,
                             "fit_out": 0, "fit_in": 0, "cut_sentences": 0, "short": False, "hook": 0, "ending": 0}
    banned = widen_banned(r, banned)
    k = sub(norm(kept), banned)
    removed = sub(removed, banned)
    units = live_units(r, banned)
    # 1. whole sentences and beats
    for u in sorted(units, key=lambda u: u.kind != "exchange"):
        have = covered(k, u.span)
        size = u.span[1] - u.span[0]
        if 0 < have < size - 0.02 and have >= min(0.25, 0.3 * size):
            k = add(k, [u.span])
            notes[KIND_NOTE[u.kind]] += 1
    k = add(k, protect)
    unit_spans = [u.span for u in units] + list(protect)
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
        if used >= 2.0 and covered(k, first.span) < 0.3 and not inter([first.span], banned):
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
    k = fill_glitches(r, k, banned)
    k = [s for s in k if s[1] - s[0] >= SLIVER or any(covered([s], u) > 0.02 for u in unit_spans)]
    # 6. the story: a strong start (the hook) and a strong end; weak blocks at either end go (never a protected part)
    start_at, end_at = (k[0][0] if k else 0.0), (k[-1][1] if k else 0.0)
    if story and k:
        blocks = sorted(_blocks(k, r, units), key=lambda x: x[1][0])
        weights = sorted(w for w, _, _ in blocks)
        weak = 0.6 * weights[len(weights) // 2] if weights else 0.0   # clearly weaker than the middle of the others
        lost = 0.0
        for w, span, kind in blocks:                    # the start
            if lost + (span[1] - span[0]) > TRIM_MAX or total(k) - (span[1] - span[0]) < lmin:
                break
            if kind != "shot" or w >= weak or inter([span], protect):
                break
            k = sub(k, [span])
            lost += span[1] - span[0]
            notes["hook"] += 1
        lost = 0.0
        for w, span, kind in reversed(blocks):           # the end
            if lost + (span[1] - span[0]) > TRIM_MAX or total(k) - (span[1] - span[0]) < lmin:
                break
            if kind != "shot" or w >= weak or inter([span], protect) or not inter(k, [span]):
                break
            k = sub(k, [span])
            lost += span[1] - span[0]
            notes["ending"] += 1
        if k:
            start_at, end_at = k[0][0], k[-1][1]
    # 7. fit the length, with whole pieces only (never a protected part)
    length = total(k)
    if length > lmax:
        blocks = sorted(_blocks(k, r, units), key=lambda x: (x[2] != "shot", x[2] == "exchange", x[2] == "sentence", x[0]))
        for w, span, kind in blocks:
            if length <= lmax:
                break
            if total(k) - (span[1] - span[0]) < min(lmin, 1.0) or inter([span], protect):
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
            if covered(k, span) > 0.5 * (span[1] - span[0]) or inter([span], banned):
                continue
            if story and (span[1] <= start_at - 0.01 or span[0] >= end_at + 0.01):
                continue                                 # never before the strong start or after the strong end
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
            elif not inter([u.span], protect):
                k = sub(k, [u.span])
            notes[KIND_NOTE[u.kind]] += 1
    k, more = _slivers(norm(k), r, cores)
    notes["flashes"] += more
    k = [s for s in norm(k) if s[1] - s[0] >= 0.25]
    notes.update(check(r, k, lmin, lmax))
    return k, notes


def viewer(r: Reading, k: Sequence[Span], lmin: float, lmax: float, best: Tuple[float, float] = (90.0, 110.0)) -> List[str]:
    """What a viewer would trip over, in plain words (empty: nothing)."""
    out = []
    c = check(r, k, lmin, lmax)
    if c["cut_sentences"]:
        out.append(f"{c['cut_sentences']} sentence(s) cut")
    if c["flash_cuts"]:
        out.append(f"{c['flash_cuts']} flash(es)")
    for u in r.units:
        if u.kind == "exchange" and 0.05 < covered(k, u.span) < (u.span[1] - u.span[0]) - 0.05:
            out.append("a question without its answer")
            break
    for u in r.units:
        if u.kind == "beat" and covered(k, (u.at - 0.2, u.at + 0.2)) > 0.3 and covered(k, (u.at, u.at + BEAT_AFTER)) < BEAT_AFTER * 0.5:
            out.append("a hit without its reaction")
            break
    kept = norm(k)
    if kept and r.shots:
        first = (kept[0][0], min(kept[0][0] + HOOK, kept[0][1]))
        avg = sum(s.importance for s in r.shots) / len(r.shots)
        if r.score(*first) < 0.6 * r.score(r.span[0], r.span[1]) and not any(covered([first], u.span) > 0.3 for u in r.units):
            out.append("a slow start (first 3 s)")
        last = (max(kept[-1][1] - HOOK, kept[-1][0]), kept[-1][1])
        if any(u.kind in ("sentence", "exchange") and u.span[0] < last[1] - 0.05 < u.span[1] - 0.05 for u in r.units):
            out.append("ends in the middle of a line")
        del avg
    if c["length"] < lmin - 0.5:
        out.append(f"short ({int(c['length'])} s): not enough good parts")
    elif not (best[0] - 0.5 <= c["length"] <= best[1] + 0.5) and lmin <= best[0] and lmax >= best[1]:
        out.append(f"{int(c['length'])} s: outside the best length {int(best[0] // 60)}:{int(best[0] % 60):02d}–{int(best[1] // 60)}:{int(best[1] % 60):02d}")
    return out


def check(r: Reading, k: Sequence[Span], lmin: float, lmax: float) -> Dict[str, Any]:
    """What a viewer would notice: sentences cut in the middle, flash cuts, the length."""
    cut = 0
    for u in r.units:
        if u.kind != "sentence":
            continue
        sp = u.core or u.span                         # the words themselves (the silent pad around them may go)
        have = covered(k, sp)
        if 0.05 < have < (sp[1] - sp[0]) - 0.05:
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


# ------------------------------------------------------------------------------------------------ Improve (Edit page)
IMPROVE = ("sense", "words", "smooth", "tighten", "breathe", "fit")
BREATHE = 0.5               # seconds a reaction is given (within its shot)
PAUSE = 0.4                 # a silent gap longer than this inside kept time is a pause (Tighten takes it out)


def improve(r: Reading, kept: Sequence[Span], removed: Sequence[Span], how: str, window: Span,
            seconds: Optional[float] = None) -> Tuple[List[Span], List[Span], str]:
    """One of the Improve options on selected sections. Returns (kept, removed, what was done, in plain words).
    Nothing goes outside ``window`` (between the sections you did not select)."""
    k = inter(norm(kept), [window])
    rem = inter(norm(removed), [window])
    unit_spans = [u.span for u in r.units]
    cores = [u.core or u.span for u in r.units]
    msg = ""
    if how == "sense":
        k2, n = plan(r, k, rem, 0.0, 1e9, story=False)
        msg = (f"{n['finished']} sentences and {n['exchanges']} answers finished, {n['beats']} hits given their run-up, "
               f"{n['dead']} dead shots and {n['flashes']} flashes out, {n['openings']} scene openings back.")
        k = k2
    elif how == "words":
        k, n = sense_one(r, k)
        msg = f"{n['finished']} sentences and {n['exchanges']} questions and answers finished."
    elif how == "smooth":
        before = len(norm(k))
        k = _snap_edges(norm(k), r.cuts, unit_spans)
        k, flashes = _slivers(k, r, cores)
        filled = [(b, c) for (_, b), (c, _) in zip(k, k[1:]) if c - b < GLITCH and r.shot_at(b - 1e-3) is r.shot_at(c + 1e-3)]
        k = add(k, filled)
        msg = f"Cuts put on the shot changes, {flashes} flashes and {len(filled)} glitches out ({before} pieces before, {len(norm(k))} now)."
    elif how == "tighten":
        before = total(k)
        for sh in r.shots:
            if sh.dead:
                k = sub(k, sub([sh.span], unit_spans))
        talk = [u.span for u in r.units]
        gaps = []
        for a, b in sub(k, talk):                          # time with nothing said or hit
            sh = r.shot_at((a + b) / 2)
            quiet = r.score(a, b) < 0.35
            if b - a > PAUSE and quiet and not (sh and sh.close >= CLOSE_UP):
                gaps.append((a + 0.1, b - 0.1))             # a breath stays at each side
        k = sub(k, gaps)
        k = [s for s in k if s[1] - s[0] >= 0.25]
        msg = f"{round(before - total(k), 1)} s of pauses and dead time taken out; every word stays."
    elif how == "breathe":
        before = total(k)
        out = []
        spans = norm(k)
        for i, (a, b) in enumerate(spans):
            sh = r.shot_at(b - 1e-3)
            nxt = spans[i + 1][0] if i + 1 < len(spans) else window[1]
            to = min(b + BREATHE, sh.span[1] if sh else b + BREATHE, nxt, window[1])
            out.append((a, max(b, to)))
        k = norm(out)
        msg = f"{round(total(k) - before, 1)} s of reactions given back."
    elif how == "fit" and seconds:
        k, n = plan(r, k, rem, max(0.5, seconds - 0.5), seconds, story=False)
        msg = f"Fitted to {round(total(k), 1)} s with whole pieces (no sentence cut)."
    k = inter(norm(k), [window])
    rem = sub(add(rem, sub(kept, k)), k)                   # what was taken out stays, switched off, to put back by hand
    return k, inter(rem, [window]), msg


def r_group(kind: str) -> str:
    """The group of a CLIP kind of scene (see analysis/onscreen.py)."""
    try:
        from .onscreen import _labels
        lab = _labels()
        return lab["groups"][lab["labels"].index(kind)]
    except Exception:  # noqa: BLE001
        return ""


def hold_of(sh: Shot) -> float:
    """How long a viewer needs to take this picture in."""
    if sh.again:
        return HOLD_SEEN
    return HOLD_FACE if sh.close >= CLOSE_UP or sh.main else HOLD_NEW


def group_scenes(r: Reading) -> None:
    """Which shots belong to one scene, by what the pictures show (overlapping links, Hanjalic et al.): when a shot a little
    later shows the same place or person as this one, everything between them is the same scene. A talk that cuts back and
    forth between two faces is one scene, however different the two pictures are. A title card always parts two scenes."""
    n = len(r.shots)
    reach = list(range(n))                              # how far the scene of shot k surely goes
    # in some films every picture is a little like every other (black and white, one house, one colour grade): "alike" is
    # then measured from there
    far = sorted(float(p.vec @ q.vec) for i, p in enumerate(r.shots) for q in r.shots[i + 8::5] if p.vec is not None and q.vec is not None)
    usual = far[len(far) // 2] if len(far) >= 8 else 0.0
    link = min(0.95, max(LINK, usual + 0.6 * (1 - usual)))
    for k, sh in enumerate(r.shots):
        if sh.vec is None or sh.credits:
            continue
        for m in range(k + 1, min(n, k + 1 + LINK_REACH[1])):
            q = r.shots[m]
            if q.credits or q.span[0] - sh.span[1] > LINK_REACH[0]:
                break
            if q.vec is not None and float(sh.vec @ q.vec) >= link:
                reach[k] = m
    scene, end = 0, 0
    for k, sh in enumerate(r.shots):
        sh.opening = False
        if k == 0:
            sh.opening, end = True, reach[0]
        elif k > end:
            scene += 1
            sh.opening, end = True, reach[k]
        else:
            end = max(end, reach[k])
        sh.scene = scene
    r.scenes = scene + 1


def fill_glitches(r: Reading, k: Sequence[Span], banned: Sequence[Span] = (), room: float = 1e9) -> List[Span]:
    """Half a second taken out of the middle of one shot looks like the video stuttered: it goes back (while there is room)."""
    k = norm(k)
    back = []
    for (_, b), (c, _d) in zip(k, k[1:]):
        if c - b < GLITCH and c - b <= room and r.shot_at(b - 1e-3) is r.shot_at(c + 1e-3) and not inter([(b, c)], banned):
            back.append((b, c))
            room -= c - b
    return add(k, back)
