"""Automation: one button takes shorts out of a movie. It does the Clips and the Edit stage for you, and renders nothing.

For every short it makes the same projects you would make by hand, so each can be opened, played and changed:
    a clip project (the part of the movie)  ->  its Odd and Even versions (2 s sections)  ->  'remove every 4th second'
    ->  'make it make sense' (puts back what the cuts broke, drops what is dull, finishes sentences, fits the length)
    ->  separate scenes.

How a moment is judged, all on this computer (no outside service):
    talking   Silero VAD (the speech model already in the app)
    loudness  the sound level, against the movie's own usual level (shouting, gunshots, music hits)
    motion    how much the picture changes (fights, chases), from the scene finder's tiny frames
"""

from __future__ import annotations

import json
import os
import math
import re
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import project as project_mod
from .core.errors import EditForgeError

RUN_ID = r"[0-9a-f]{12}"
HOP = 0.5                       # seconds in one judged step
RANGES = ((60, 80), (80, 100), (90, 110), (100, 120), (120, 140))   # length of a short: anywhere inside the range (1:00 to 2:20)
PAD = 10.0                      # seconds looked at around a best part (its start and end move onto the nearest scene cut)
CANDIDATES = 2                  # best parts looked at (for scenes and motion) for every short wanted
MAX_SHORTS = 12
KEEP_SHARE = 0.5 * 0.75         # a version keeps half the clip (odd / even), then 3 of every 4 seconds
EXTRA = 1.2                     # take a little more than needed, so the dull parts can go
END_SKIP = 0.04                 # the last 4 % of a movie (end credits) is not used
FINISH_END, FINISH_START = 2.5, 1.0     # the most a sentence may add at a cut
DULL = 0.15                     # a score this low (nobody talks, it is quiet and still) is always dull


# ------------------------------------------------------------------------------------------------ judging the movie
class Judged:
    """What the movie is like at every HOP seconds: speech (0..1), loud (0..~1.5), motion (0..~1.5), and their score."""

    def __init__(self, speech: List[float], loud: List[float], motion: List[float], probs: List[float],
                 weights: Tuple[float, float, float, float] = (0.5, 0.3, 0.2, 0.2)):
        self.speech, self.loud, self.motion, self.probs = speech, loud, motion, probs
        n = len(speech)
        ws, wl, wm, we = weights
        self.score = [ws * speech[i] + wl * min(1.2, loud[i]) + wm * min(1.2, motion[i]) + we * speech[i] * min(1.0, loud[i])
                      for i in range(n)]

    def _rng(self, a: float, b: float) -> Tuple[int, int]:
        n = len(self.score)
        i0 = max(0, min(n - 1, int(a / HOP)))
        return i0, max(i0 + 1, min(n, int(math.ceil(b / HOP))))

    def mean(self, arr: Sequence[float], a: float, b: float) -> float:
        if not arr:
            return 0.0
        i0, i1 = self._rng(a, b)
        part = arr[i0:i1]
        return sum(part) / len(part) if part else 0.0

    def at(self, a: float, b: float) -> float:
        return self.mean(self.score, a, b)

    def talk(self, a: float, b: float) -> float:
        return self.mean(self.speech, a, b)


def _pct(vals: Sequence[float], q: float) -> float:
    s = sorted(vals)
    if not s:
        return 0.0
    return s[max(0, min(len(s) - 1, int(round(q * (len(s) - 1)))))]


def listen(path: str, duration: float, has_audio: bool, cancel: threading.Event,
           progress: Callable[[float], None]) -> Tuple[List[float], List[float], List[float]]:
    """Speech per HOP, loudness (dB) per HOP, and Silero's probabilities (32 ms steps) for the whole movie."""
    n = max(1, int(math.ceil(duration / HOP)))
    if not has_audio:
        return [0.0] * n, [-90.0] * n, [], []
    import numpy as np
    from .analysis import talk
    lis = talk.Listener()
    probs: List[float] = []
    db: List[float] = []
    chunk = 120.0                                        # small steps: the progress moves often and exactly
    t = 0.0
    per = int(round(HOP * talk.SR))
    fine_per = int(round(0.05 * talk.SR))
    fine: List[float] = []
    while t < duration - 1e-6:
        if cancel.is_set():
            raise EditForgeError("Stopped.", "")
        length = min(chunk, duration - t)
        wav = talk.read_audio(path, t, length)
        want = int(round(length * talk.SR))
        if len(wav) < want:                                  # a short read (the sound ends early): silence
            wav = np.concatenate([wav, np.zeros(want - len(wav), dtype=np.float32)])
        wav = wav[:want]
        probs.extend(lis.probs(wav))
        steps = max(1, int(math.ceil(len(wav) / per)))
        for k in range(steps):
            part = wav[k * per:(k + 1) * per]
            rms = float(np.sqrt(np.mean(part.astype(np.float64) ** 2))) if len(part) else 0.0
            db.append(20 * math.log10(max(rms, 1e-5)))
        usable = (len(wav) // fine_per) * fine_per
        if usable:
            blocks = wav[:usable].astype(np.float64).reshape(-1, fine_per)
            fine.extend((20 * np.log10(np.maximum(np.sqrt((blocks ** 2).mean(axis=1)), 1e-5))).tolist())
        t += chunk
        progress(min(1.0, t / duration))
    db = (db + [-90.0] * n)[:n]
    sp = []
    per_hop = HOP / talk.STEP
    for i in range(n):
        a, b = int(i * per_hop), int((i + 1) * per_hop)
        part = probs[a:b]
        sp.append(sum(part) / len(part) if part else 0.0)
    return sp, db, probs, fine


def motion_of(feats: Any, n: int, offset: float = 0.0) -> List[float]:
    """How much the picture changes in each HOP (0 when the scene finder gave nothing). ``offset``: where the frames of
    ``feats`` start in the video (a part of it)."""
    if feats is None or len(feats) < 2:
        return [0.0] * n
    import numpy as np
    th = feats.thumbs.astype(np.int16)
    d = np.abs(th[1:] - th[:-1]).mean(axis=1)
    out = [0.0] * n
    cnt = [0] * n
    for k, v in enumerate(d.tolist()):
        i = int(((k + 1) / feats.fps + offset) / HOP)
        if 0 <= i < n:
            out[i] += v
            cnt[i] += 1
    return [out[i] / cnt[i] if cnt[i] else 0.0 for i in range(n)]


def normalise(vals: List[float], floor_q: float = 0.5, top_q: float = 0.95) -> List[float]:
    lo, hi = _pct(vals, floor_q), _pct(vals, top_q)
    span = max(1e-6, hi - lo)
    return [max(0.0, min(1.5, (v - lo) / span)) for v in vals]


# ------------------------------------------------------------------------------------------------ choosing the clips
def snap(t: float, cuts: Sequence[float], radius: float) -> float:
    best = None
    for c in cuts:
        if abs(c - t) <= radius and (best is None or abs(c - t) < abs(best - t)):
            best = c
    return best if best is not None else t


def choose_clips(j: Judged, duration: float, count: int, length: float, cuts: Sequence[float]) -> List[Tuple[float, float, float]]:
    """The best parts of the movie, ``length`` seconds each, not overlapping: (start, end, score), in movie order."""
    usable = duration * (1 - END_SKIP) if duration > 600 else duration
    length = min(length, usable)
    if length < 6:
        return [(0.0, duration, j.at(0, duration))]
    step = max(1.0, length / 40)
    cands = []
    t = 0.0
    while t + length <= usable + 1e-6:
        cands.append((j.at(t, t + length), t))
        t += step
    if not cands:
        cands = [(j.at(0, usable), 0.0)]
    cands.sort(reverse=True)
    picked: List[Tuple[float, float, float]] = []
    gap = min(10.0, length * 0.1)
    for sc, a in cands:
        b = a + length
        if any(a < q[1] + gap and b > q[0] - gap for q in picked):
            continue
        a2 = max(0.0, snap(a, cuts, 8.0))
        b2 = min(duration, snap(b, cuts, 8.0))
        if b2 - a2 < length * 0.7:
            a2, b2 = a, b
        picked.append((round(a2, 3), round(b2, 3), sc))
        if len(picked) >= count:
            break
    return sorted(picked)


# ------------------------------------------------------------------------------------------------ making it make sense
def _key(p: Dict[str, Any]) -> Tuple[float, float]:
    return p["start"], p["end"]


def _overlaps_kept(pieces: Sequence[Dict[str, Any]], q: Dict[str, Any]) -> bool:
    return any(not p.get("off") and p is not q and p["start"] < q["end"] - 1e-6 and p["end"] > q["start"] + 1e-6 for p in pieces)


def make_sense(pieces: List[Dict[str, Any]], j: Judged, duration: float, target: float,
               lmin: Optional[float] = None) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """After 'remove every 4th second': put back removed seconds where someone talks or something big happens, drop
    kept seconds that are dull, finish sentences at the cuts, then fit the version into ``lmin``..``target`` seconds
    (a range: anywhere inside it is fine, so nothing good is cut and nothing dull is kept only to reach a number)."""
    top = target if lmin is not None else target * 1.03
    low = lmin if lmin is not None else target * 0.95
    from .analysis import talk
    ps = [dict(p) for p in pieces]
    notes = {"back": 0, "dropped": 0, "finished": 0, "fit_out": 0, "fit_in": 0}
    if not ps:
        return ps, notes
    scores = [j.at(p["start"], p["end"]) for p in ps]
    hi, lo = _pct(scores, 0.7), max(_pct(scores, 0.25), DULL)

    def dull(q: Dict[str, Any]) -> bool:
        return j.talk(q["start"], q["end"]) < 0.2 and j.at(q["start"], q["end"]) <= lo
    for p, sc in zip(ps, scores):                          # 1. put back what the cuts broke
        if p.get("off") and (j.talk(p["start"], p["end"]) >= 0.5 or sc >= hi) and not _overlaps_kept(ps, p):
            p["off"] = False
            notes["back"] += 1
    for p, sc in zip(ps, scores):                          # 2. drop what is dull (nobody talks, little happens)
        if not p.get("off") and dull(p):
            p["off"] = True
            notes["dropped"] += 1
    if j.probs:                                            # 3. finish the sentences at the cuts
        kept = [i for i, p in enumerate(ps) if not p.get("off")]
        for n, i in enumerate(kept):
            p = ps[i]
            nxt = ps[kept[n + 1]] if n + 1 < len(kept) else None
            prv = ps[kept[n - 1]] if n > 0 else None
            lo_lim, hi_lim = project_mod.extend_limits(ps, i, duration)
            if nxt is None or abs(nxt["start"] - p["end"]) > 1e-3:
                stop, why = talk.find_stop(j.probs, 0.0, p["end"], min(hi_lim, p["end"] + FINISH_END))
                if why == "long":
                    stop = talk.best_breath(j.probs, 0.0, p["end"] + 0.2, min(hi_lim, p["end"] + FINISH_END), True)
                if stop is not None:
                    new = round(min(hi_lim, max(p["end"], stop + talk.PAD_END)), 4)
                    if new > p["end"] + 0.05:
                        p["end"] = new
                        notes["finished"] += 1
            if prv is None or abs(prv["end"] - p["start"]) > 1e-3:
                begin, why = talk.find_begin(j.probs, 0.0, p["start"], max(lo_lim, p["start"] - FINISH_START))
                if why == "long":
                    begin = talk.best_breath(j.probs, 0.0, max(lo_lim, p["start"] - FINISH_START), p["start"] - 0.2, False)
                if begin is not None:
                    new = round(max(lo_lim, min(p["start"], begin - talk.PAD_START)), 4)
                    if new < p["start"] - 0.05:
                        p["start"] = new
                        notes["finished"] += 1
    length = project_mod.step_length(ps)
    if length > top:                                       # 4. too long: the dullest seconds go, talking last
        order = sorted((i for i, p in enumerate(ps) if not p.get("off")),
                       key=lambda i: (j.talk(ps[i]["start"], ps[i]["end"]) >= 0.5, j.at(ps[i]["start"], ps[i]["end"])))
        for i in order:
            if length <= target:
                break
            if sum(1 for p in ps if not p.get("off")) <= 1:
                break
            ps[i]["off"] = True
            length -= project_mod.out_len(ps[i])
            notes["fit_out"] += 1
    elif length < low:                                     # 5. too short: the best removed seconds come back
        order = sorted((i for i, p in enumerate(ps) if p.get("off")), key=lambda i: -j.at(ps[i]["start"], ps[i]["end"]))
        for i in order:
            if length >= (target if lmin is None else low):
                break
            if _overlaps_kept(ps, ps[i]):
                continue
            if dull(ps[i]):
                continue                                   # never dull parts: a shorter short is better
            ps[i]["off"] = False
            length += project_mod.out_len(ps[i])
            notes["fit_in"] += 1
    return ps, notes


# ------------------------------------------------------------------------------------------------ scenes in parts only
def read_part(path: str, start: float, length: float, cancel: threading.Event, progress: Callable[[float], None]) -> Any:
    """The scene finder's picture fingerprints (12 a second) of one part of a video only: a movie is never read whole.
    progress(seconds read). Returns Features whose ``at`` answers in the video's own time."""
    from .analysis import shots
    from .core.ffmpeg import get_tools
    import numpy as np
    span = ["-ss", f"{max(0.0, start):.3f}"] if start > 0 else []
    args = [get_tools().ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error"] + span + ["-t", f"{length:.3f}", "-i", path,
            "-map", "0:v:0", "-an", "-vf", f"fps={shots.FPS:g},scale={shots.W}:{shots.H}:flags=area,format=rgb24",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    thumbs, hists = [], []
    try:
        for block in shots._tiny_frames(args, int(length * shots.FPS), cancel, lambda n: progress(n / shots.FPS)):
            t, h = shots._summarise(block)
            thumbs.append(t)
            hists.append(h)
    except shots.Cancelled:
        raise EditForgeError("Stopped.", "")
    if not thumbs:
        return None
    return PartFeatures(shots.FPS, np.concatenate(thumbs), np.concatenate(hists), max(0.0, start))


def _part_class() -> Any:
    from dataclasses import dataclass
    from .analysis import shots

    @dataclass
    class _PF(shots.Features):
        offset: float = 0.0

        def at(self, t: float) -> int:                    # the video's own time -> a frame of this part
            return max(0, min(len(self) - 1, int(round((t - self.offset) * self.fps))))
    return _PF


def PartFeatures(fps: float, thumbs: Any, hist: Any, offset: float) -> Any:      # noqa: N802 - made on first use (numpy is optional)
    global _PF_CLASS
    if _PF_CLASS is None:
        _PF_CLASS = _part_class()
    return _PF_CLASS(fps, thumbs, hist, offset)


_PF_CLASS: Any = None


def part_cuts(feats: Any) -> List[Tuple[float, str]]:
    """The scene changes inside a part, in the video's own time: (time, kind)."""
    from .analysis import shots
    if feats is None or len(feats) < 3:
        return []
    off = getattr(feats, "offset", 0.0)
    base = shots.Features(feats.fps, feats.thumbs, feats.hist)          # find_cuts works in the part's own time
    return [(round(c.t + off, 4), c.kind) for c in shots.find_cuts(base, 1.0)]


def merge_parts(parts: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    out: List[List[float]] = []
    for a, b in sorted(parts):
        if out and a <= out[-1][1] + 1.0:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def best_window(j: Judged, a: float, b: float, length: float, cuts: Sequence[float]) -> Tuple[float, float, float]:
    """The best ``length`` seconds inside a..b, its ends moved onto scene cuts nearby."""
    if b - a <= length + 0.5:
        return a, b, j.at(a, b)
    best = (j.at(a, a + length), a)
    t = a
    while t + length <= b + 1e-6:
        sc = j.at(t, t + length)
        if sc > best[0]:
            best = (sc, t)
        t += 2.0
    s0, e0 = best[1], best[1] + length
    s1, e1 = snap(s0, cuts, 8.0), snap(e0, cuts, 8.0)
    if e1 - s1 < length * 0.7:
        s1, e1 = s0, e0
    return round(max(a, s1), 3), round(min(b, e1), 3), best[0]


BEST = (90.0, 110.0)            # the best length for a short: 1:30 to 1:50


def covered_by(outer: Tuple[float, float], inner: Tuple[float, float]) -> bool:
    return inner[0] >= outer[0] - 0.3 and inner[1] <= outer[1] + 0.3


def _whisper(cancel: threading.Event) -> Optional[Callable[[str, float, float], List[Any]]]:
    """Speech to text for a part of a video (Whisper, the captions model on this computer), or None when it is not there."""
    from .analysis import speech
    if not speech.whisper_available():
        return None

    def run(path: str, a: float, b: float) -> List[Any]:
        import tempfile
        import subprocess
        from .core.ffmpeg import get_tools
        with tempfile.TemporaryDirectory() as tmp:
            wav = str(Path(tmp) / "part.wav")
            subprocess.run([get_tools().ffmpeg, "-nostdin", "-v", "error", "-ss", f"{max(0.0, a):.3f}", "-t", f"{b - a:.3f}", "-i", path,
                            "-vn", "-ac", "1", "-ar", "16000", wav], check=True, timeout=900)
            words, _lang = speech.transcribe(wav, cancel=cancel)
        return [speech.Word(w.text, w.start + a, w.end + a) for w in words]
    return run


def _talk_step() -> float:
    from .analysis import talk
    return talk.STEP


def read_range(state: Any, file_id: str, a: float, b: float, cancel: Optional[threading.Event] = None) -> Any:
    """A story.Reading of a..b of a video (for Improve in the Edit page): only that part is listened to and looked at."""
    import numpy as np
    from .analysis import story, talk, words as words_mod
    from .core.media import probe_media
    cancel = cancel or threading.Event()
    path = state.resolve_input(file_id)
    info = probe_media(path)
    a, b = max(0.0, a), min(info.duration, b)
    n = max(1, int(math.ceil(info.duration / HOP)))
    speech, db, probs, fine = [0.0] * n, [-90.0] * n, [0.0] * int(a / talk.STEP), [-90.0] * int(a / 0.05)
    if info.has_audio:
        wav = talk.read_audio(path, a, b - a)
        probs += talk.Listener().probs(wav)
        per, fper = int(HOP * talk.SR), int(0.05 * talk.SR)
        for k in range(int(math.ceil(len(wav) / per))):
            part = wav[k * per:(k + 1) * per].astype(np.float64)
            i = int(a / HOP) + k
            if i < n and len(part):
                db[i] = 20 * math.log10(max(float(np.sqrt(np.mean(part ** 2))), 1e-5))
        usable = len(wav) // fper * fper
        if usable:
            blocks = wav[:usable].astype(np.float64).reshape(-1, fper)
            fine += (20 * np.log10(np.maximum(np.sqrt((blocks ** 2).mean(axis=1)), 1e-5))).tolist()
        per_hop = HOP / talk.STEP
        for i in range(int(a / HOP), min(n, int(math.ceil(b / HOP)))):
            seg = probs[int(i * per_hop):int((i + 1) * per_hop)]
            speech[i] = sum(seg) / len(seg) if seg else 0.0
    feats = read_part(path, a, b - a, cancel, lambda s: None)
    cuts = [t for t, _k in part_cuts(feats)]
    mraw = motion_of(feats, n, a)
    inside = [v for v in mraw if v]
    lo_m, hi_m = _pct(inside, 0.5), _pct(inside, 0.95)
    motion = [max(0.0, min(1.5, (v - lo_m) / max(1e-6, hi_m - lo_m))) if v else 0.0 for v in mraw]
    i0, i1 = int(a / HOP), max(int(a / HOP) + 1, int(b / HOP))
    part_db = db[i0:i1]
    lo, hi = _pct(part_db, 0.5), _pct(part_db, 0.95)
    loud = [max(0.0, min(1.5, (v - lo) / max(1e-6, hi - lo))) for v in db]
    j = Judged(speech, loud, motion, probs)
    arrs = {"talk": j.speech, "loud": j.loud, "motion": j.motion, "score": j.score, "mraw": mraw, "db": db}
    movie, parts = state.auto._origin(file_id)
    lines, _how = words_mod.get_lines(path, a, b, movie=movie, parts=parts, cache_dir=state.auto.folder / "cache",
                                      fingerprint=state.fingerprint)
    mr = [v for v in mraw[i0:i1] if v]
    return story.read_clip((a, b), cuts, probs, talk.STEP, fine, lambda name, x, y: j.mean(arrs[name], x, y), feats,
                           _pct(fine[int(a / 0.05):], 0.8) if fine else 0.0, max(story.STILL, _pct(mr, 0.1)) if mr else story.STILL,
                           _pct(part_db, 0.3) if part_db else -200.0, lines=lines, heard=_hear_safe(path, a, b),
                           moved=_moves_safe(path, a, b, cuts) if b - a <= 300 else None)


def _hear_safe(path: str, a: float, b: float) -> Any:
    from .analysis import hear
    try:
        return hear.listen(path, a, b)
    except Exception:  # noqa: BLE001 - judged by loudness instead (as before)
        return None


def _moves_safe(path: str, a: float, b: float, cuts: Sequence[float]) -> Any:
    from .analysis import moves
    try:
        return moves.look(path, a, b, cuts)
    except Exception:  # noqa: BLE001 - judged by picture change instead (as before)
        return None


# ------------------------------------------------------------------------------------------------ recognising the movie
def names_to_try(d: Dict[str, Any]) -> List[Tuple[str, Optional[int]]]:
    """Every name the movie may have: what you typed, the movie a made clip came from, the files' names."""
    from .analysis import movietype
    raw: List[str] = []
    if d.get("typed") or (d.get("settings") or {}).get("mode") != "clips":
        raw.append(f"{d.get('title') or ''} {d.get('year') or ''}")
    raw += [str(h) for h in d.get("hints") or []]
    raw += [Path(str(c.get("name") or "")).stem.split(" - ")[0] for c in d.get("clips") or []]
    out: List[Tuple[str, Optional[int]]] = []
    for r in raw:
        t, y = movietype.parse_title(r)
        if len(t) >= 2 and (t.lower(), y) not in [(o[0].lower(), o[1]) for o in out]:
            out.append((t, y))
    return out[:4]


def identify(d: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """Ask Wikipedia for each name until one is a film. Stops at the first error reaching it (no internet)."""
    from .analysis import movietype
    tried: List[str] = []
    for t, y in names_to_try(d):
        tried.append(f"{t} ({y})" if y else t)
        try:
            found = movietype.lookup(t, y)
        except Exception:  # noqa: BLE001 - no internet: the sound is used
            tried[-1] += " - no internet"
            break
        if found:
            return found, tried
    return None, tried


# ------------------------------------------------------------------------------------------------ the runs
def clean_settings(raw: Any) -> Dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    try:
        shorts = int(raw.get("shorts") or 3)
    except (TypeError, ValueError):
        shorts = 3
    try:
        lmax = float(raw.get("lmax") or 0)
        lmin = float(raw.get("lmin") or 0)
    except (TypeError, ValueError):
        lmax = lmin = 0.0
    if not lmax:                                        # an older run: one exact length
        try:
            length = float(raw.get("length") or 0)
        except (TypeError, ValueError):
            length = 0.0
        lmin, lmax = (round(length * 0.9), length) if length else (90.0, 110.0)
    lmax = max(15.0, min(600.0, lmax))
    lmin = max(10.0, min(lmax, lmin or lmax * 0.9))
    return {"shorts": max(1, min(MAX_SHORTS, shorts)), "lmin": round(lmin), "lmax": round(lmax),
            "versions": "odd" if raw.get("versions") == "odd" else "both", "mode": "clips" if raw.get("mode") == "clips" else "movie",
            "ask": raw.get("ask") if raw.get("ask") in ("unsure", "always", "never") else "unsure"}


_COMMON = (("words", "Read what is said", 0.06), ("people", "Find the people", 0.08), ("hear", "Hear what happens", 0.03), ("speakers", "Who is talking", 0.08),
           ("moves", "See what moves", 0.1), ("onscreen", "See what is on screen", 0.04), ("understand", "Understand the scenes", 0.03),
           ("review", "Your choices", 0.01), ("edit", "Odd / Even", 0.01), ("sense1", "Make sense 1: mend the split", 0.02),
           ("thin", "Every 4th second", 0.01), ("air", "Cut the dead air", 0.01), ("sense2", "Make sense 2: flow and story", 0.04),
           ("check", "Viewer check", 0.02))
STEPS = {
    "movie": (("listen", "Listen to the movie", 0.18), ("type", "Recognise the movie", 0.02),
              ("scenes", "Find the scenes in the best parts", 0.52)) + _COMMON,
    "clips": (("listen", "Listen to your clips", 0.2), ("type", "Recognise the movie", 0.02),
              ("scenes", "Find the scenes", 0.5)) + _COMMON,
}


class Runs:
    """Every automation run, one JSON file each in <home>/automation. One run works at a time; the others wait."""

    def __init__(self, state: Any):
        self.state = state
        self.folder = Path(state.home) / "automation"
        self.folder.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()                     # one run at a time (looking at a movie uses the whole computer)
        self._file_lock = threading.RLock()
        self._cancel: Dict[str, threading.Event] = {}
        self._review: Dict[str, Any] = {}              # a run waiting for your choices: its event (and then the choices)
        # Runs live in memory: the page reads them from here, never from the files while they are being saved
        # (on Windows, saving a file another thread is reading fails with 'Access is denied').
        self._mem: Dict[str, Dict[str, Any]] = {}
        for f in self.folder.glob("*.json"):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(d, dict) or not re.fullmatch(RUN_ID, str(d.get("id") or "")):
                continue
            self._mem[d["id"]] = d
            if d.get("state") in ("running", "waiting", "review"):          # the app was closed while it was working
                d.update(state="stopped", error="The app was closed while this was working. Press Run again.", ended=time.time())
                self._write(d, must=False)

    # -- files
    def path(self, rid: str) -> Path:
        if not re.fullmatch(RUN_ID, rid or ""):
            raise EditForgeError("That automation id is not valid.", "Open it from Home.")
        return self.folder / f"{rid}.json"

    def _write(self, d: Dict[str, Any], must: bool = True) -> None:
        """Keep it in memory, and save it. A save of progress only (must=False) that fails is tried again next time."""
        from .core.cache import atomic_write_json
        with self._file_lock:
            self._mem[d["id"]] = json.loads(json.dumps(d))
            try:
                atomic_write_json(self.path(d["id"]), d)
            except OSError:
                if must:
                    raise

    def load(self, rid: str) -> Dict[str, Any]:
        self.path(rid)                                   # checks the id
        with self._file_lock:
            d = self._mem.get(rid)
            if d is None:
                raise EditForgeError("I can't find that automation any more.", "Start a new one.")
            return json.loads(json.dumps(d))

    def _update(self, rid: str, **fields: Any) -> Dict[str, Any]:
        with self._file_lock:
            d = self.load(rid)
            d.update(fields)
            self._write(d)
            return d

    def _step(self, rid: str, key: str, **fields: Any) -> None:
        with self._file_lock:
            d = self.load(rid)
            for s in d["steps"]:
                if s["key"] == key:
                    if "state" in fields and fields["state"] == "running" and not s.get("since"):
                        s["since"] = time.time()
                    s.update(fields)
            self._write(d, must="state" in fields)

    def all(self) -> List[Dict[str, Any]]:
        with self._file_lock:
            out = [json.loads(json.dumps(d)) for d in self._mem.values()]
        return sorted(out, key=lambda d: d.get("created", 0), reverse=True)

    @staticmethod
    def progress(d: Dict[str, Any]) -> Tuple[float, Optional[float]]:
        """(how much of the whole run is done 0..1, seconds left or None while it is too early to tell)."""
        steps = d.get("steps") or []
        total = sum(float(s.get("weight") or 0.25) for s in steps) or 1.0
        done = sum(float(s.get("weight") or 0.25) * (1.0 if s.get("state") == "done" else float(s.get("progress") or 0)
                                                     if s.get("state") == "running" else 0.0) for s in steps)
        f = max(0.0, min(1.0, done / total))
        if d.get("state") == "done":
            return 1.0, 0.0
        if d.get("state") != "running" or not d.get("started"):
            return f, None
        spent = time.time() - float(d["started"])
        if f < 0.03 or spent < 4:
            return f, None
        return f, max(0.0, spent * (1 - f) / f)

    def view(self) -> List[Dict[str, Any]]:
        """The runs for Home, each with its shorts and their versions as they are now (renamed, trashed, changed)."""
        projs = {d["id"]: d for d in self.state.all_projects()}
        out = []
        for d in self.all():
            shorts = []
            for s in d.get("shorts") or []:
                clip = projs.get(s.get("clip") or "")
                vers = []
                for vid in s.get("versions") or []:
                    v = projs.get(vid)
                    if not v or (v.get("trashed") and not (d.get("trashed") and v.get("auto_trashed"))):
                        continue
                    pc = project_mod.clean_project(v, 1e9)["pieces"]
                    vers.append({"id": vid, "name": v.get("name"), "version": v.get("version") or "",
                                 "length": round(project_mod.step_length(pc), 2), "sections": sum(1 for p in pc if not p["off"])})
                if not clip and not vers:
                    continue
                shorts.append(dict(s, name=(clip or {}).get("name") or s.get("name"), versions=vers,
                                   clip_ok=bool(clip and (not clip.get("trashed") or (d.get("trashed") and clip.get("auto_trashed"))))))
            f, eta = self.progress(d)
            finals = {}
            for vid, rec in (d.get("finals") or {}).items():
                ff, fe = self.final.progress(rec) if getattr(self, "final", None) else (0.0, None)
                job = None
                for key in ("render", "preview"):
                    if rec.get(key):
                        j = self.state.store.get(rec[key]) or {}
                        rec = dict(rec, **{key + "_job": {"status": j.get("status"), "progress": j.get("progress"), "message": j.get("message")}})
                finals[vid] = dict(rec, overall=round(ff, 4), eta=None if fe is None else round(fe))
                del job
            out.append(dict(d, finals=finals, shorts=shorts, settings=clean_settings(d.get("settings")), overall=round(f, 4),
                            eta=None if eta is None else round(eta), now=time.time(), trashed=float(d.get("trashed") or 0)))
        return out

    # -- actions
    def start(self, source: str, settings: Any, name: str = "", sources: Optional[Sequence[str]] = None,
              hints: Optional[Sequence[str]] = None) -> Dict[str, Any]:
        """A movie (``source``), or your own clips (``sources``: made clips or videos from your computer)."""
        st = self.state
        from .core.media import probe_media
        from .analysis import movietype
        cfg = clean_settings(dict(settings if isinstance(settings, dict) else {}, mode="clips" if sources else "movie"))
        if sources:
            files = [str(x) for x in sources if str(x or "")][:40]
            if not files:
                raise EditForgeError("No clips were chosen.", "Choose at least one clip.")
            infos = []
            for f in files:
                info = probe_media(st.resolve_input(f))
                if not info.has_video:
                    raise EditForgeError(f"'{Path(st.resolve_input(f)).name}' has no picture.", "Choose videos only.")
                if info.duration < 3:
                    raise EditForgeError(f"'{Path(st.resolve_input(f)).name}' is too short (under 3 seconds).", "Leave it out.")
                infos.append((f, Path(st.resolve_input(f)).name, round(info.duration, 3)))
            source = files[0]
            title, year = movietype.parse_title(name) if name.strip() else (project_mod.nice_title(Path(infos[0][1]).stem), None)
            movie = f"{len(files)} clip{'s' if len(files) != 1 else ''}"
            duration = round(sum(x[2] for x in infos), 3)
            clips = [{"file": f, "name": n, "duration": du} for f, n, du in infos]
        else:
            src = st.resolve_input(source)
            info = probe_media(src)
            if info.duration < 10:
                raise EditForgeError("That video is too short to take shorts from.", "Choose a movie (a longer video).")
            if not info.has_video:
                raise EditForgeError("That file has no picture.", "Choose a video.")
            title, year = movietype.parse_title(name if name.strip() else Path(src).stem)
            movie, duration, clips = Path(src).name, round(info.duration, 3), []
        rid = uuid.uuid4().hex[:12]
        label = (f"{title} ({year})" if year else title)[:60] or "Movie"
        d = {"id": rid, "name": label, "title": title, "year": year, "typed": bool(name.strip()), "source": source,
             "sources": [c["file"] for c in clips], "clips": clips, "hints": [str(h)[:120] for h in (hints or []) if str(h or "").strip()][:10], "movie": movie, "duration": duration, "settings": cfg,
             "state": "waiting", "error": "", "created": time.time(), "ended": 0, "kind": None,
             "steps": [{"key": k, "name": n, "weight": w, "state": "waiting", "progress": 0.0, "note": ""} for k, n, w in STEPS[cfg["mode"]]],
             "shorts": []}
        self._write(d)
        self._cancel[rid] = threading.Event()
        threading.Thread(target=self._run, args=(rid,), name="editforge-auto", daemon=True).start()
        return d

    def choose(self, rid: str, choices: Any, decide: bool = False) -> Dict[str, Any]:
        """Your choices for the scenes shown (or 'decide for me': the app's suggestions). The run goes on."""
        d = self.load(rid)
        ev = self._review.get(rid)
        if d.get("state") != "review" or ev is None:
            raise EditForgeError("This automation is not waiting for your choices.", "")
        self._review[rid + ":choices"] = {} if decide or not isinstance(choices, dict) else {str(k)[:20]: str(v) for k, v in choices.items()}
        self._review.pop(rid, None)
        ev.set()
        return d

    def stop(self, rid: str) -> Dict[str, Any]:
        d = self.load(rid)
        ev = self._cancel.get(rid)
        if ev:
            ev.set()
        if d.get("state") in ("running", "waiting", "review"):
            d = self._update(rid, state="stopped", error="Stopped by you.", ended=time.time())
        return d

    def again(self, rid: str) -> Dict[str, Any]:
        d = self.load(rid)
        if d.get("state") in ("running", "waiting", "review"):
            raise EditForgeError("This one is still working.", "Wait for it, or press Stop.")
        name = d.get("name") if d.get("typed") or not d.get("sources") else ""
        return self.start(d["source"], d.get("settings"), str(name or ""), d.get("sources") or None, d.get("hints") or None)

    def identify(self, rid: str, name: str) -> Dict[str, Any]:
        """You give the movie's name: it is looked up now. Run again edits with it."""
        from .analysis import movietype
        d = self.load(rid)
        if d.get("state") in ("running", "waiting", "review"):
            raise EditForgeError("This one is still working.", "Wait for it, or press Stop.")
        title, year = movietype.parse_title(name)
        if len(title) < 2:
            raise EditForgeError("Type the movie's name.", "For example: Riddick 2013")
        try:
            found = movietype.lookup(title, year)
        except Exception:  # noqa: BLE001
            raise EditForgeError("Wikipedia could not be reached.", "Check the internet and try again.")
        label = (f"{title} ({year})" if year else title)[:60]
        if not found:
            return self._update(rid, name=label, title=title, year=year, typed=True,
                                kind=dict(d.get("kind") or {}, tried=[label], how=(d.get("kind") or {}).get("how") or "sound"))
        film = movietype.film_name(found["page"]) or title
        return self._update(rid, name=film[:60], title=title, year=year, typed=True, kind=found)

    def _projects_of(self, d: Dict[str, Any]) -> List[str]:
        return [x for s in d.get("shorts") or [] for x in [s.get("clip")] + list(s.get("versions") or []) if x]

    def delete(self, rid: str) -> bool:
        """Into the trash of Automation, with the projects it made (Restore brings both back). It is stopped first."""
        d = self.load(rid)
        if d.get("state") in ("running", "waiting", "review"):
            d = self.stop(rid)
        st = self.state
        from .core.cache import atomic_write_json
        when = time.time()
        for pid in self._projects_of(d):
            try:
                with st._task_lock:
                    p = st.load_project(pid)
                    if not p.get("trashed"):
                        p["trashed"] = when
                        p["auto_trashed"] = when          # trashed with the run: restored with it
                        atomic_write_json(st.project_path(pid), p)
            except EditForgeError:
                continue
        self._update(rid, trashed=when)
        return True

    def restore(self, rid: str) -> bool:
        """Out of the trash, with the projects that went with it (those you had trashed yourself stay in the trash)."""
        d = self.load(rid)
        st = self.state
        from .core.cache import atomic_write_json
        for pid in self._projects_of(d):
            try:
                with st._task_lock:
                    p = st.load_project(pid)
                    if p.get("auto_trashed"):
                        p["trashed"] = 0
                        p.pop("auto_trashed", None)
                        p["auto"] = rid
                        atomic_write_json(st.project_path(pid), p)
            except EditForgeError:
                continue
        self._update(rid, trashed=0)
        return True

    def purge(self, rid: str) -> bool:
        """Gone for good. Its projects stay in the trash of Edit, where they can still be restored."""
        d = self.load(rid)
        if d.get("state") in ("running", "waiting", "review"):
            self.stop(rid)
        st = self.state
        from .core.cache import atomic_write_json
        for pid in self._projects_of(d):
            try:
                with st._task_lock:
                    p = st.load_project(pid)
                    p.pop("auto", None)
                    p.pop("auto_trashed", None)
                    p["trashed"] = p.get("trashed") or time.time()
                    atomic_write_json(st.project_path(pid), p)
            except EditForgeError:
                continue
        with self._file_lock:
            self._mem.pop(rid, None)
            try:
                self.path(rid).unlink()
            except OSError:
                pass
        return True

    # -- the work
    def _run(self, rid: str) -> None:
        cancel = self._cancel[rid]
        with self._lock:
            if cancel.is_set():
                return
            self._update(rid, state="running", started=time.time())
            try:
                self._work(rid, cancel)
                if cancel.is_set():
                    return
                self._update(rid, state="done", ended=time.time())
            except Exception as exc:  # noqa: BLE001 - shown to the person, never hidden
                if cancel.is_set():
                    return
                d = self.load(rid)
                cur = next((s["key"] for s in d["steps"] if s["state"] == "running"), d["steps"][0]["key"])
                if isinstance(exc, EditForgeError):
                    msg = exc.message + ((" " + exc.fix) if getattr(exc, "fix", "") else "")
                else:
                    msg = "Something went wrong: " + str(exc)[:200]
                self._step(rid, cur, state="failed", note=msg[:300])
                extra = {} if isinstance(exc, EditForgeError) else {"trace": traceback.format_exc()[-2000:]}
                self._update(rid, state="failed", error=msg, ended=time.time(), **extra)
            finally:
                self._cancel.pop(rid, None)

    def _ticker(self, rid: str, key: str) -> Callable[[float], None]:
        """progress(0..1) for a step, saved at most every half second (and always at the end)."""
        last = [0.0]

        def tick(f: float) -> None:
            now = time.time()
            if now - last[0] >= 0.5 or f >= 1:
                last[0] = now
                self._step(rid, key, progress=round(max(0.0, min(1.0, f)), 4))
        return tick

    def _work(self, rid: str, cancel: threading.Event) -> None:
        from .analysis import movietype, shots
        from .core.media import probe_media
        st = self.state
        d = self.load(rid)
        cfg = clean_settings(d.get("settings"))
        if not shots.available():
            raise EditForgeError("Automation needs the 'numpy' add-on.", "Install the newest version of Nyenz Edit.")
        if cfg["mode"] == "clips":
            items = []
            for c in d["clips"]:
                path = st.resolve_input(c["file"])
                info = probe_media(path)
                items.append({"file": c["file"], "path": path, "info": info, "name": Path(c["name"]).stem})
        else:
            path = st.resolve_input(d["source"])
            items = [{"file": d["source"], "path": path, "info": probe_media(path), "name": d["name"]}]

        # 1. listen (every clip, or the whole movie): talking and loudness
        self._step(rid, "listen", state="running")
        tick = self._ticker(rid, "listen")
        total = sum(x["info"].duration for x in items) or 1.0
        done = 0.0
        for x in items:
            base = done
            x["speech"], x["db"], x["probs"], x["fine"] = listen(x["path"], x["info"].duration, x["info"].has_audio, cancel,
                                                      lambda f, b=base, du=x["info"].duration: tick((b + f * du) / total))
            done += x["info"].duration
        all_speech = [v for x in items for v in x["speech"]]
        all_db = [v for x in items for v in x["db"]]
        talk_share = sum(1 for s in all_speech if s >= 0.5) / max(1, len(all_speech))
        self._step(rid, "listen", state="done", progress=1.0,
                   note=(f"Someone talks in {round(talk_share * 100)} % of it." if any(x["info"].has_audio for x in items)
                         else "No sound: judged by the picture only."))

        # 2. the movie type: Wikipedia by its title, else a guess from the sound
        self._step(rid, "type", state="running", progress=0.1)
        kind, tried = identify(d)
        if kind is None:
            kind = movietype.from_sound(all_speech, all_db)
            kind["tried"] = tried
        weights = movietype.WEIGHTS[kind["type"]]
        label = movietype.NAMES[kind["type"]]
        if kind["how"] == "wikipedia":
            note = f"{movietype.film_name(kind['page']) or kind['page']}: {label.lower()}."
            film = movietype.film_name(kind["page"])
            if cfg["mode"] == "clips" and not d.get("typed") and film:
                self._update(rid, name=film[:60])
                d["name"] = film[:60]
        else:
            note = f"Not recognised. Type from the sound: {label.lower()}."
        self._update(rid, kind=kind)
        self._step(rid, "type", state="done", progress=1.0, note=note)
        if cancel.is_set():
            raise EditForgeError("Stopped.", "")

        # 3. scenes (and motion): only in the best parts of a movie; in every clip of your own
        self._step(rid, "scenes", state="running")
        tick = self._ticker(rid, "scenes")
        lmin, lmax = float(cfg["lmin"]), float(cfg["lmax"])
        picks: List[Dict[str, Any]] = []                  # {"item", "start", "end", "score", "feats", "cuts"}
        if cfg["mode"] == "movie":
            x = items[0]
            dur = x["info"].duration
            loud = normalise(x["db"])
            rough = Judged(x["speech"], loud, [0.0] * len(x["speech"]), x["probs"], weights)
            clip_len = min(dur, lmax / KEEP_SHARE * EXTRA)
            whole = st.scenes.status(x["path"])          # the whole movie was looked at before (Separate scenes): use it
            cands = choose_clips(rough, dur, cfg["shorts"] * CANDIDATES, clip_len, [])
            parts = merge_parts([(max(0.0, a - PAD), min(dur, b + PAD)) for a, b, _ in cands])
            if whole.get("state") == "ready" and st.scenes.features(x["path"]) is not None:
                feats_all = st.scenes.features(x["path"])
                cuts_all = [float(c) for c in whole.get("scenes") or []]
                x["mraw"] = motion_of(feats_all, len(x["speech"]))
                motion = normalise(x["mraw"])
                part_data = [(a, b, feats_all, [c for c in cuts_all if a <= c <= b]) for a, b in parts]
                how = "the movie's saved scenes"
                tick(1.0)
            else:
                need = sum(b - a for a, b in parts) or 1.0
                got = 0.0
                part_data = []
                mot = [0.0] * len(x["speech"])
                for a, b in parts:
                    g0 = got
                    pf = read_part(x["path"], a, b - a, cancel, lambda s, g=g0: tick(min(0.999, (g + s) / need)))
                    got += b - a
                    cuts = [t for t, _k in part_cuts(pf)]
                    m = motion_of(pf, len(mot), a)
                    for i in range(len(mot)):
                        if m[i]:
                            mot[i] = m[i]
                    part_data.append((a, b, pf, cuts))
                x["mraw"] = list(mot)
                inside = [v for v in mot if v]
                lo_m, hi_m = _pct(inside, 0.5), _pct(inside, 0.95)
                motion = [max(0.0, min(1.5, (v - lo_m) / max(1e-6, hi_m - lo_m))) if v else 0.0 for v in mot]
                how = f"{round(need / 60, 1)} of {round(dur / 60)} min looked at"
            j = Judged(x["speech"], loud, motion, x["probs"], weights)
            x["judged"] = j
            found = []
            for ca, cb, _ in cands:                       # each best part, inside the part of the movie that was read
                a0, b0 = max(0.0, ca - PAD), min(dur, cb + PAD)
                pa, pb, pf, cuts = next((p for p in part_data if p[0] <= a0 + 1e-6 and b0 <= p[1] + 1e-6), part_data[0])
                s, e, sc = best_window(j, a0, b0, clip_len, cuts)
                found.append({"item": x, "start": s, "end": e, "score": sc, "feats": pf, "cuts": cuts})
            found.sort(key=lambda q: -q["score"])
            for q in found:
                if any(q["start"] < p["end"] and q["end"] > p["start"] for p in picks):
                    continue
                picks.append(q)
                if len(picks) >= cfg["shorts"]:
                    break
            picks.sort(key=lambda q: q["start"])
            ncuts = sum(len([c for c in q["cuts"] if q["start"] < c < q["end"]]) for q in picks)
            note = (f"{len(picks)} part{'s' if len(picks) != 1 else ''} of about {round(clip_len / 60, 1)} min, {ncuts} scene changes "
                    f"({how}).") + ("" if len(picks) >= cfg["shorts"] else f" The movie only has room for {len(picks)}.")
        else:
            need = sum(x["info"].duration for x in items) or 1.0
            got = 0.0
            for x in items:
                g0 = got
                du = x["info"].duration
                pf = read_part(x["path"], 0.0, du, cancel, lambda s, g=g0: tick(min(0.999, (g + s) / need)))
                got += du
                cuts = [t for t, _k in part_cuts(pf)]
                x["mraw"] = motion_of(pf, len(x["speech"]))
                motion = normalise(x["mraw"])
                x["judged"] = Judged(x["speech"], normalise(x["db"]), motion, x["probs"], weights)
                picks.append({"item": x, "start": 0.0, "end": round(du, 3), "score": x["judged"].at(0, du), "feats": pf, "cuts": cuts})
            ncuts = sum(len(q["cuts"]) for q in picks)
            note = f"{ncuts + len(picks)} scenes in {len(picks)} clip{'s' if len(picks) != 1 else ''}."
        if not picks:
            raise EditForgeError("No good parts were found.", "Try a longer movie.")
        # every hard cut that will be used is put on its exact frame (the fingerprints are 12 a second)
        tick(0.999)
        for q in picks:
            exact = []
            for c in q["cuts"]:
                if q["start"] - 0.5 <= c <= q["end"] + 0.5:
                    if cancel.is_set():
                        raise EditForgeError("Stopped.", "")
                    try:
                        exact.append(shots.refine_cut(q["item"]["path"], c, radius=0.3))
                    except Exception:  # noqa: BLE001 - the rough time is kept
                        exact.append(c)
            q["cuts"] = sorted(exact)
        # every cut, also the soft ones (fades, dissolves) and fast ones: TransNetV2, in the app; both finders together
        from .analysis import cutfinder
        if cutfinder.available():
            added, failed = 0, ""
            need = sum(q["end"] - q["start"] for q in picks) or 1.0
            done_s = 0.0
            for q in picks:
                d0 = done_s
                try:
                    found_ai = cutfinder.find(q["item"]["path"], q["start"], q["end"], cancel,
                                              lambda f, d0=d0, q=q: self._step(rid, "scenes", progress=round(min(0.999, (d0 + f * (q["end"] - q["start"])) / need), 4)))
                except Exception as exc:  # noqa: BLE001 - said in the note; the first finder's cuts are used
                    found_ai, failed = None, str(exc)[:80]
                if cancel.is_set():
                    raise EditForgeError("Stopped.", "")
                if found_ai:
                    merged = cutfinder.merge(q["cuts"], [c for c in found_ai if q["start"] + 0.2 < c < q["end"] - 0.2])
                    added += len(merged) - len(q["cuts"])
                    q["cuts"] = merged
                done_s += q["end"] - q["start"]
            note += (f" The cut finder AI found {added} more cut{'s' if added != 1 else ''} (soft or fast ones)." if not failed else
                     f" The cut finder AI failed ({failed}): the first finder's cuts are used.")
        self._step(rid, "scenes", state="done", progress=1.0, note=note)

        # 4. what is said: the movie's subtitles, a subtitle file, or speech to text
        from .analysis import story, words as words_mod, people as people_mod
        self._step(rid, "words", state="running")
        tick = self._ticker(rid, "words")
        kind = self.load(rid).get("kind") or {}
        names: List[str] = []
        if kind.get("how") == "wikipedia":
            names = words_mod.key_names(movietype.plot(kind.get("page") or ""))
            if names:
                self._update(rid, kind=dict(kind, names=names[:12]))
        hows: Dict[str, int] = {}
        nlines = 0
        for n, q in enumerate(picks, 1):
            if cancel.is_set():
                raise EditForgeError("Stopped.", "")
            x = q["item"]
            movie, parts = self._origin(x["file"]) if cfg["mode"] == "clips" else (None, None)
            if cfg["mode"] == "clips" and movie is None:
                movie, parts, found = self._find_in_movies(x, d, cancel)
                if found:
                    hows["found"] = hows.get("found", 0) + 1
                    q["found"] = found
            q["lines"], how = words_mod.get_lines(x["path"], q["start"], q["end"], movie=movie, parts=parts,
                                                 cache_dir=self.folder / "cache", whisper=_whisper(cancel),
                                                 fingerprint=st.fingerprint)
            hows[how or "none"] = hows.get(how or "none", 0) + 1
            nlines += len(q["lines"])
            tick(n / len(picks))
        src_note = {"subtitles": "from the movie's subtitles", "subtitle file": "from a subtitle file",
                    "speech to text": "by speech to text", "none": "", "found": ""}
        located = [q["found"] for q in picks if q.get("found")]
        where = ", ".join(src_note[h] for h in hows if src_note.get(h))
        self._step(rid, "words", state="done", progress=1.0,
                   note=(f"{nlines} lines read {where}." if nlines else "No words found (no subtitles, no speech to text): judged by the sound.")
                        + (f" Found in {located[0]}." if located else "")
                        + (f" Story names: {', '.join(names[:4])}." if names else ""))

        # 5. who is on screen: people and close-ups (emotion, Murch's first rule)
        self._step(rid, "people", state="running")
        tick = self._ticker(rid, "people")
        need = sum(q["end"] - q["start"] for q in picks) or 1.0
        done_s = 0.0
        found_any = False
        for q in picks:
            d0 = done_s
            q["looks"] = people_mod.look(q["item"]["path"], q["start"], q["end"], cancel,
                                         lambda f, d0=d0, q=q: tick((d0 + f * (q["end"] - q["start"])) / need), st.home)
            found_any = found_any or bool(q["looks"])
            done_s += q["end"] - q["start"]
        if cancel.is_set():
            raise EditForgeError("Stopped.", "")
        self._step(rid, "people", state="done", progress=1.0,
                   note="People and close-ups found." if found_any else "The person finder is not on this computer yet (it needs internet once): skipped.")

        # 5b. hear what happens: speech, music, gunshots, crashes, screams, laughter, silence (YAMNet, in the app)
        from .analysis import hear as hear_mod, moves as moves_mod
        self._step(rid, "hear", state="running")
        tick = self._ticker(rid, "hear")
        heard_n: Dict[str, int] = {}
        if hear_mod.available():
            for n, q in enumerate(picks, 1):
                try:
                    q["heard"] = hear_mod.listen(q["item"]["path"], q["start"], q["end"], cancel,
                                                 lambda f, n=n: tick((n - 1 + f) / len(picks)))
                except Exception as exc:  # noqa: BLE001 - said in the note, judged by loudness instead
                    q["heard"], heard_n["failed"] = None, 1
                    heard_n["why"] = str(exc)[:80]
                if cancel.is_set():
                    raise EditForgeError("Stopped.", "")
                for g, vals in (q["heard"].groups.items() if q["heard"] else []):
                    if g in ("action", "feeling", "music"):
                        heard_n[g] = heard_n.get(g, 0) + sum(1 for v in vals if v >= (0.3 if g != "music" else 0.5))
            self._step(rid, "hear", state="done", progress=1.0,
                       note=("The sound namer failed (" + str(heard_n.get("why")) + "): judged by loudness. " if heard_n.get("failed") else "")
                            + f"Named the sounds: {heard_n.get('action', 0)} moments of action (gunshots, crashes, screams...), "
                            f"{heard_n.get('feeling', 0)} of feeling (laughter, crying, gasps), music in {round(heard_n.get('music', 0) * 0.48)} s.")
        else:
            self._step(rid, "hear", state="done", progress=1.0, note="The sound namer could not run here: judged by loudness.")

        # 5b2. who is talking: faces followed, lips matched to the sound (LR-ASD, in the app); only where someone talks
        from .analysis import speaker as speaker_mod
        self._step(rid, "speakers", state="running")
        tick = self._ticker(rid, "speakers")
        if speaker_mod.available():
            seen_n, faces_n, sp_fail = 0, 0, ""
            spans_all = []
            for q in picks:
                x = q["item"]
                talk_spans = story.norm([(max(q["start"], a_ - 0.3), min(q["end"], b_ + 0.3))
                                         for a_, b_ in _talk_spans(x["probs"], _talk_step(), q["start"], q["end"])])
                merged: List[Tuple[float, float]] = []
                for a_, b_ in talk_spans:
                    if merged and a_ - merged[-1][1] < 1.0:
                        merged[-1] = (merged[-1][0], b_)
                    else:
                        merged.append((a_, b_))
                spans_all.append((q, merged))
            need = sum(b_ - a_ for _q, m in spans_all for a_, b_ in m) or 1.0
            done_s = 0.0
            for q, merged in spans_all:
                q["talkers"] = []
                for a_, b_ in merged:
                    d0 = done_s
                    try:
                        tk = speaker_mod.find(q["item"]["path"], a_, b_, q["cuts"], cancel,
                                              lambda f, d0=d0, a_=a_, b_=b_: tick((d0 + f * (b_ - a_)) / need))
                    except Exception as exc:  # noqa: BLE001 - said in the note
                        tk, sp_fail = None, str(exc)[:80]
                    if cancel.is_set():
                        raise EditForgeError("Stopped.", "")
                    if tk is not None:
                        q["talkers"].append(tk)
                        faces_n += len(tk.faces)
                        seen_n += sum(1 for v in tk.talker if v >= 0)
                    done_s += b_ - a_
            self._step(rid, "speakers", state="done", progress=1.0,
                       note=(f"Who is talking failed ({sp_fail}). " if sp_fail else "")
                            + f"{faces_n} faces followed; someone is seen talking for {round(seen_n / 25)} s (the rest: voices off screen).")
        else:
            self._step(rid, "speakers", state="done", progress=1.0, note="The face finder is not on this computer: who talks is not known.")

        # 5c. see what moves: optical flow, the camera's own move taken out (a pan over an empty room is not action)
        self._step(rid, "moves", state="running")
        tick = self._ticker(rid, "moves")
        if moves_mod.available():
            need = sum(q["end"] - q["start"] for q in picks) or 1.0
            done_s = 0.0
            moved_fail = ""
            for q in picks:
                d0 = done_s
                try:
                    q["moved"] = moves_mod.look(q["item"]["path"], q["start"], q["end"], q["cuts"], cancel,
                                                lambda f, d0=d0, q=q: tick((d0 + f * (q["end"] - q["start"])) / need))
                except Exception as exc:  # noqa: BLE001 - said in the note, judged by picture change instead
                    q["moved"] = None
                    moved_fail = str(exc)[:80]
                if cancel.is_set():
                    raise EditForgeError("Stopped.", "")
                done_s += q["end"] - q["start"]
            self._step(rid, "moves", state="done", progress=1.0,
                       note=("Optical flow failed (" + moved_fail + "): judged by picture change." if moved_fail else
                             "What moves in the picture found (the camera's own move left out)."))
        else:
            self._step(rid, "moves", state="done", progress=1.0, note="Optical flow is not on this computer: judged by picture change.")

        # 5d. what is on screen: CLIP on one picture a shot (two for long shots): a fight, a kiss, talk, credits...
        from .analysis import onscreen as onscreen_mod
        self._step(rid, "onscreen", state="running")
        tick = self._ticker(rid, "onscreen")
        if onscreen_mod.available():
            kinds: Dict[str, int] = {}
            fail = ""
            for n, q in enumerate(picks, 1):
                edges = [q["start"]] + [c for c in q["cuts"] if q["start"] < c < q["end"]] + [q["end"]]
                times = []
                for a_, b_ in zip(edges, edges[1:]):
                    if b_ - a_ < 0.3:
                        continue
                    times += [a_ + (b_ - a_) / 2] if b_ - a_ < 4 else [a_ + (b_ - a_) / 3, a_ + 2 * (b_ - a_) / 3]
                try:
                    res = onscreen_mod.look(q["item"]["path"], times, cancel, lambda f, n=n: tick((n - 1 + f) / len(picks))) or []
                except Exception as exc:  # noqa: BLE001 - said in the note
                    res, fail = [], str(exc)[:80]
                if cancel.is_set():
                    raise EditForgeError("Stopped.", "")
                q["seen"] = list(zip(times, res))
                for x_ in res:
                    g = max(x_["groups"], key=x_["groups"].get)
                    kinds[g] = kinds.get(g, 0) + 1
            words_ = {"action": "action", "feeling": "feeling", "talk": "talking", "spectacle": "big views", "empty": "empty", "text": "credits or logos"}
            self._step(rid, "onscreen", state="done", progress=1.0,
                       note=(f"Seeing failed ({fail}). " if fail else "") + "Pictures: " +
                            ", ".join(f"{v} {words_[k]}" for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])) + ".")
        else:
            self._step(rid, "onscreen", state="done", progress=1.0, note="The picture reader is not on this computer.")

        # 6. understand the scenes: shots, places, lines, questions and answers, hits, dead shots, importance
        self._step(rid, "understand", state="running")
        tick = self._ticker(rid, "understand")
        tot: Dict[str, int] = {}
        for n, q in enumerate(picks, 1):
            x, j = q["item"], q["item"]["judged"]
            arrs = {"talk": j.speech, "loud": j.loud, "motion": j.motion, "score": j.score, "mraw": x.get("mraw") or [99.0] * len(j.speech),
                    "db": x["db"]}
            fine = x.get("fine") or []
            floor = _pct(fine, 0.8) if fine else 0.0
            i0, i1 = int(q["start"] / HOP), max(int(q["start"] / HOP) + 1, int(q["end"] / HOP))
            mr = [v for v in arrs["mraw"][i0:i1] if v]
            still = max(story.STILL, _pct(mr, 0.1)) if mr else story.STILL
            quiet = _pct(x["db"][i0:i1], 0.3) if x["db"][i0:i1] else -200.0
            q["reading"] = story.read_clip((q["start"], q["end"]), q["cuts"], x["probs"], _talk_step(), fine,
                                           lambda name, a, b, arrs=arrs, j=j: j.mean(arrs[name], a, b), q["feats"], floor, still, quiet,
                                           lines=q["lines"], names=names, people=q["looks"] or None,
                                           heard=q.get("heard"), moved=q.get("moved"), talkers=q.get("talkers") or (), seen=q.get("seen") or ())
            for key, v in q["reading"].counts().items():
                tot[key] = tot.get(key, 0) + v
            tick(n / len(picks))
        if os.environ.get("EDITFORGE_DEBUG_READING"):          # for checking the app's judgement (tests, support)
            dump = [{"span": q["reading"].span, "air": q["reading"].air, "act": q["reading"].act,
                     "units": [[u.kind, u.span, u.core] for u in q["reading"].units],
                     "shots": [{k: getattr(sh, k) for k in ("span", "scene", "dead", "act", "subject", "action", "reaction", "people",
                                                             "close", "importance", "opening", "seen_talk", "kind", "credits")} for sh in q["reading"].shots]} for q in picks]
            (self.folder / f"{rid}.reading.json").write_text(json.dumps(dump), encoding="utf-8")
        air_s = sum(e - s_ for q in picks for s_, e in q["reading"].air)
        reacts = sum(1 for q in picks for sh in q["reading"].shots if sh.reaction)
        self._step(rid, "understand", state="done", progress=1.0,
                   note=f"{tot.get('scenes', 0)} scenes, {tot.get('shots', 0)} shots, {tot.get('sentences', 0)} sentences, "
                        f"{tot.get('exchanges', 0)} questions answered, {tot.get('beats', 0)} hits, {tot.get('close', 0)} close-ups, "
                        f"{reacts} reactions, {tot.get('dead', 0)} dead shots, {round(air_s, 1)} s of dead air.")

        # 7. your choices: the scenes the app is unsure of (or all, or none) are shown to you
        self._step(rid, "review", state="running")
        rows = []
        for k, q in enumerate(picks, 1):
            for pl in q["reading"].places:
                rows.append({"id": f"{k}-{pl.index}", "short": k, "file": q["item"]["file"], "start": round(pl.span[0], 3),
                             "end": round(pl.span[1], 3), "suggest": pl.suggest, "sure": pl.sure, "why": pl.why,
                             "lines": pl.lines, "importance": pl.importance})
        ask = cfg.get("ask", "unsure")
        unsure = [r_ for r_ in rows if not r_["sure"]]
        choices: Dict[str, str] = {r_["id"]: r_["suggest"] for r_ in rows}
        plan_note = self._length_plan(picks, lmin, lmax)
        if rows and (ask == "always" or (ask == "unsure" and unsure)):
            ev = threading.Event()
            self._review[rid] = ev
            self._update(rid, state="review", review={"rows": rows, "plan": plan_note, "asked": len(rows if ask == "always" else unsure)})
            self._step(rid, "review", note=f"Waiting for you: {len(unsure)} scene(s) the app is not sure of." if ask == "unsure"
                       else f"Waiting for you: {len(rows)} scenes.")
            while not ev.wait(0.5):
                if cancel.is_set():
                    raise EditForgeError("Stopped.", "")
            got = self._review.pop(rid + ":choices", None) or {}
            for key, v in (got.items() if isinstance(got, dict) else []):
                if key in choices and v in ("must", "keep", "skip"):
                    choices[key] = v
            self._update(rid, state="running", review=dict(self.load(rid).get("review") or {}, choices=choices))
            how = "your choices"
        else:
            how = "decided by the app" + (" (it was sure of every scene)" if rows and ask == "unsure" else "")
            self._update(rid, review={"rows": rows, "plan": plan_note, "choices": choices, "asked": 0})
        if how != "your choices":                        # deciding alone: only sure skips; an unsure one stays
            for r_ in rows:
                if choices[r_["id"]] == "skip" and not r_["sure"]:
                    choices[r_["id"]] = "keep"
        counts = {v: list(choices.values()).count(v) for v in ("must", "keep", "skip")}
        for k, q in enumerate(picks, 1):
            r_ = q["reading"]
            q["protect"], q["banned"] = [], []
            for pl in r_.places:
                c = choices.get(f"{k}-{pl.index}", pl.suggest)
                if c == "skip":
                    q["banned"].append(pl.span)
                elif c == "must":
                    if how == "your choices":            # you said so: the whole scene
                        q["protect"].append(pl.span)
                    else:                                # the app thinks so: what is said and the hits in it
                        q["protect"] += [u.span for u in r_.units if covered_by(pl.span, u.span) and u.kind in ("exchange", "sentence", "beat")]
            q["banned"] += [sh.span for sh in r_.shots if sh.credits]   # credits, logos: never (with the words under them)
        self._step(rid, "review", state="done", progress=1.0,
                   note=f"{counts['must']} must keep, {counts['keep']} keep, {counts['skip']} skip ({how}). {plan_note}")

        # 8. the pattern, with 'make it make sense' after each cutting step
        self._step(rid, "edit", state="running")
        work = []
        for k, q in enumerate(picks, 1):
            if cancel.is_set():
                raise EditForgeError("Stopped.", "")
            x, a, b = q["item"], q["start"], q["end"]
            dur = x["info"].duration
            base = (f"{d['name']} - Short {k}" if cfg["mode"] == "movie" else x["name"])[:68]
            clip = st.save_project(uuid.uuid4().hex[:12], {"name": base, "source": x["file"], "pieces": [{"start": a, "end": b}],
                                                           "settings": {}, "stage": "edit"})
            self._mark(clip["id"], rid)
            q["entry"] = {"clip": clip["id"], "name": base, "start": a, "end": b, "score": round(q["score"], 3), "versions": [],
                          "notes": {}, "file": x["file"]}
            odd, even = project_mod.odd_even(project_mod.clean_project(clip, dur)["pieces"])
            for label, plist in [("Odd", odd)] + ([("Even", even)] if cfg["versions"] == "both" else []):
                work.append({"q": q, "base": base, "label": label, "plist": plist, "dur": dur})
        self._step(rid, "edit", state="done", progress=1.0, note=f"{len(work)} version{'s' if len(work) != 1 else ''} made.")

        self._step(rid, "sense1", state="running")
        tick = self._ticker(rid, "sense1")
        s1 = {"finished": 0, "beats": 0, "exchanges": 0}
        for n, w in enumerate(work, 1):
            q = w["q"]
            kept0 = [(p["start"], p["end"]) for p in w["plist"] if not p.get("off")]
            w["s1"], notes1 = story.sense_one(q["reading"], kept0, q["protect"], q["banned"] + q["reading"].air)
            for key in s1:
                s1[key] += notes1.get(key, 0)
            tick(n / len(work))
        self._step(rid, "sense1", state="done", progress=1.0,
                   note=f"Mended what the 2 s split broke: {s1['finished']} sentences, {s1['exchanges']} questions and answers, {s1['beats']} hits.")

        self._step(rid, "thin", state="running")
        for w in work:
            pieces1 = project_mod.clean_project({"name": "x", "source": "x", "pieces": [{"start": a, "end": b} for a, b in w["s1"]]},
                                                w["dur"])["pieces"]
            w["thinned"] = project_mod.thin_pieces(pieces1)
        self._step(rid, "thin", state="done", progress=1.0, note="Every 4th second taken out.")

        self._step(rid, "air", state="running")
        cut_air = []
        for w in work:
            r_ = w["q"]["reading"]
            kept = [(p["start"], p["end"]) for p in w["plist"] if not p.get("off")]
            air = story.sub(r_.air, w["q"]["protect"])
            cut_air.append(story.total(story.inter(kept, air)))
        self._step(rid, "air", state="done", progress=1.0,
                   note=(f"{round(sum(cut_air), 1)} s where nothing happens taken out (shot starts and ends: nobody talks, nothing "
                         f"is heard happening, nothing moves, nobody reacts)." if sum(cut_air) > 0.05 else "No dead air found: something happens in every shot."))

        self._step(rid, "sense2", state="running")
        tick = self._ticker(rid, "sense2")
        sums = {"finished": 0, "beats": 0, "exchanges": 0, "dead": 0, "openings": 0, "flashes": 0, "hook": 0, "ending": 0}
        for n, w in enumerate(work, 1):
            if cancel.is_set():
                raise EditForgeError("Stopped.", "")
            q = w["q"]
            kept = [(p["start"], p["end"]) for p in w["thinned"] if not p.get("off")]
            w["removed"] = [(p["start"], p["end"]) for p in w["thinned"] if p.get("off")]
            w["kept"], w["notes"] = story.plan(q["reading"], kept, w["removed"], lmin, lmax, q["protect"],
                                               q["banned"] + story.sub(q["reading"].air, q["protect"]))
            for key in sums:
                sums[key] += int(w["notes"].get(key) or 0)
            tick(n / len(work))
        self._step(rid, "sense2", state="done", progress=1.0,
                   note=f"{sums['finished']} sentences and {sums['exchanges']} answers finished, {sums['beats']} hits given their run-up, "
                        f"{sums['dead']} dead shots and {sums['flashes']} flashes out, {sums['openings']} scene openings back; "
                        f"story: {sums['hook']} weak start and {sums['ending']} weak end piece(s) cut.")

        # 9. the viewer check, and save
        self._step(rid, "check", state="running")
        tick = self._ticker(rid, "check")
        found: Dict[str, int] = {}
        for n, w in enumerate(work, 1):
            q = w["q"]
            nt = w["notes"]
            pieces = story.to_pieces(w["kept"], w["removed"], q["reading"].cuts)
            if len(pieces) > project_mod.MAX_PIECES or not any(not p["off"] for p in pieces):
                pieces = w["thinned"]                    # never an empty or too large project
            v = st.save_project(uuid.uuid4().hex[:12], {
                "name": f"{w['base']} - {w['label']}", "source": q["item"]["file"], "pieces": pieces, "settings": {}, "stage": "edit",
                "parent": q["entry"]["clip"], "version": w["label"].lower(), "steps": [{"pieces": [dict(p) for p in w["plist"]], "rule": None}],
                "rule": {"interval": 0, "group": 1, "picks": [], "action": "", "hand": True, "scenes": True, "thin": True}})
            self._mark(v["id"], rid)
            q["entry"]["versions"].append(v["id"])
            length = round(project_mod.step_length(project_mod.clean_project(v, q["item"]["info"].duration)["pieces"]), 2)
            issues = story.viewer(q["reading"], w["kept"], lmin, lmax, BEST)
            for it in issues:
                key = re.sub(r"^\d+\s*|\(\d+ s\)|\d+ s: ", "", it).strip()
                found[key] = found.get(key, 0) + 1
            q["entry"]["notes"][w["label"].lower()] = dict(nt, length=length, scenes=len([p for p in pieces if not p["off"]]), issues=issues)
            if w is work[-1] or work[n]["q"] is not q:
                with self._file_lock:
                    dd = self.load(rid)
                    dd["shorts"].append(q["entry"])
                    self._write(dd)
            tick(n / len(work))
        self._step(rid, "check", state="done", progress=1.0,
                   note=("All good: no line cut, no flash, a strong start and end, the best length." if not found else
                         "Check: " + "; ".join(f"{k} ({v})" for k, v in found.items()) + "."))

    def _length_plan(self, picks: List[Dict[str, Any]], lmin: float, lmax: float) -> str:
        """Before cutting: how much is worth keeping, and what the pattern will leave."""
        worth = 0.0
        for q in picks:
            r_ = q["reading"]
            worth += sum(pl.span[1] - pl.span[0] for pl in r_.places if pl.suggest != "skip")
        n = max(1, len(picks))
        each = worth / n
        left = each * 0.5 * 0.75
        m = lambda t: f"{int(t // 60)}:{int(t % 60):02d}"
        if left > lmax:
            return f"About {m(each)} worth keeping per short; after Odd / Even and every 4th second about {m(left)}: the least important parts go."
        if left < lmin:
            return f"About {m(each)} worth keeping per short; after Odd / Even and every 4th second only about {m(left)}: the best removed seconds come back."
        return f"About {m(each)} worth keeping per short; about {m(left)} after the cuts: inside the range."

    def _fp_index(self, path: str, cancel: Optional[threading.Event] = None) -> Any:
        from .analysis import fingerprint
        return fingerprint.Index.build(path, self.folder / "cache" / f"fp-{self.state.fingerprint(path)}.npz", cancel)

    def _find_in_movies(self, x: Dict[str, Any], d: Dict[str, Any], cancel: threading.Event) -> Tuple[Optional[str], Optional[List[Tuple[float, float]]], str]:
        """A clip from your computer: is it from a movie the app has (a Clips project's movie)? Its sound says where.
        Only movies whose title matches (or, when there are few, all of them) are looked at; each is fingerprinted once."""
        from .analysis import fingerprint, movietype
        st = self.state
        want = movietype.parse_title(str(d.get("name") or ""))[0].lower()
        cands = []
        for cs in st.all_clipsets():
            try:
                path = st.resolve_input(str(cs.get("source") or ""))
            except Exception:  # noqa: BLE001 - its movie is gone
                continue
            if path and Path(path).is_file() and path not in cands:
                cands.append(path)
        named = [p for p in cands if want and movietype.parse_title(Path(p).stem)[0].lower() == want]
        for path in (named or (cands if len(cands) <= 3 else []))[:3]:
            if cancel.is_set():
                break
            try:
                idx = self._fp_index(path, cancel)
                parts = fingerprint.locate(idx, x["path"], window=2.0, hop=1.0, cancel=cancel)
            except Exception:  # noqa: BLE001
                continue
            got = sum(b - a for a, b, _ in parts)
            if parts and got >= 0.6 * x["info"].duration:
                spans = fingerprint.where(parts)
                m = lambda t: f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{int(t % 60):02d}"
                return path, spans, f"{Path(path).name} at {m(spans[0][0])}"
        return None, None, ""

    def compare(self, rid: str, edit: str) -> Dict[str, Any]:
        """Your own edit of the same clip or movie, against each version the run made: how alike, and what differs.
        Works in the background; the result shows on the run."""
        d = self.load(rid)
        if d.get("state") != "done":
            raise EditForgeError("Compare when the automation is ready.", "")
        st = self.state
        path = st.resolve_input(edit)
        self._update(rid, compare={"state": "working", "file": Path(path).name, "progress": 0.0})
        threading.Thread(target=self._compare, args=(rid, path), name="editforge-compare", daemon=True).start()
        return self.load(rid)

    def _compare(self, rid: str, edit_path: str) -> None:
        from .analysis import fingerprint, story
        st = self.state
        d = self.load(rid)
        name = Path(edit_path).name
        try:
            results = []
            sources: Dict[str, List[Dict[str, Any]]] = {}
            for s_ in d.get("shorts") or []:
                sources.setdefault(str(s_.get("file") or d.get("source")), []).append(s_)
            best_cover, n = 0.0, 0
            for file_id, shorts in sources.items():
                src = st.resolve_input(file_id)
                idx = self._fp_index(src)
                parts = fingerprint.locate(idx, edit_path, window=1.0, hop=0.5)
                spans = story.norm(fingerprint.where(parts))
                for s_ in shorts:
                    his = story.inter(spans, [(s_["start"], s_["end"])])
                    if story.total(his) < 1.0:
                        continue
                    for vid in s_.get("versions") or []:
                        try:
                            proj = st.load_project(vid)
                        except EditForgeError:
                            continue
                        mine = story.norm([(p["start"], p["end"]) for p in proj.get("pieces") or [] if not p.get("off")])
                        same = story.total(story.inter(his, mine))
                        hl, ml = story.total(his), story.total(mine)
                        dice = 2 * same / max(1e-6, hl + ml)
                        his_cuts = [b for a, b in his[:-1]]
                        my_edges = [e for sp in mine for e in sp]
                        hit = sum(1 for c in his_cuts if any(abs(c - e) <= 0.3 for e in my_edges))
                        missing = sorted(story.sub(his, mine), key=lambda x: x[0] - x[1])[:3]
                        extra = sorted(story.sub(mine, his), key=lambda x: x[0] - x[1])[:3]
                        results.append({"version": vid, "name": proj.get("name"), "alike": round(dice * 100),
                                        "cuts": round(100 * hit / len(his_cuts)) if his_cuts else None,
                                        "yours": round(hl, 1), "mine": round(ml, 1),
                                        "missing": [[round(a, 2), round(b, 2)] for a, b in missing if b - a >= 0.3],
                                        "extra": [[round(a, 2), round(b, 2)] for a, b in extra if b - a >= 0.3]})
                    best_cover = max(best_cover, story.total(his))
                n += 1
                self._update(rid, compare={"state": "working", "file": name, "progress": round(n / max(1, len(sources)), 3)})
            if not results:
                self._update(rid, compare={"state": "failed", "file": name, "error": "Your edit is not from this clip or movie (its sound does not match)."})
                return
            self._update(rid, compare={"state": "done", "file": name, "results": sorted(results, key=lambda r: -r["alike"]), "when": time.time()})
        except Exception as exc:  # noqa: BLE001 - shown, never hidden
            self._update(rid, compare={"state": "failed", "file": name, "error": "Could not compare: " + str(exc)[:200]})

    def _origin(self, file_id: str) -> Tuple[Optional[str], Optional[List[Tuple[float, float]]]]:
        """A clip made in the app: the movie it was cut from and where (its parts). Else (None, None)."""
        st = self.state
        try:
            lib = {c["file"]: c for c in st.clip_library()}
            c = lib.get(file_id)
            if not c or not c.get("clipset"):
                return None, None
            cs = next((x for x in st.all_clipsets() if x["id"] == c["clipset"]), None)
            if not cs:
                return None, None
            job = st.store.get(c["job"]) if hasattr(st.store, "get") else None
            opts = (job or {}).get("options") or {}
            clip = next((x for x in cs.get("clips") or [] if isinstance(x, dict) and x.get("id") == opts.get("clip")), None)
            if not clip:
                clip = next((x for x in cs.get("clips") or [] if isinstance(x, dict) and (x.get("made") or {}).get("job") == c["job"]), None)
            if not clip or not clip.get("parts"):
                return None, None
            parts = [(float(p["start"]), float(p["end"])) for p in clip["parts"]]
            return st.resolve_input(str(cs.get("source") or "")), parts
        except Exception:  # noqa: BLE001 - not found: the clip's own words are used
            return None, None

    def _mark(self, pid: str, rid: str) -> None:
        """Tag a project as made by this run (shown under Automation, not in the Edit list)."""
        from .core.cache import atomic_write_json
        p = self.state.load_project(pid)
        p["auto"] = rid
        atomic_write_json(self.state.project_path(pid), p)


def _talk_spans(probs: Sequence[float], step: float, a: float, b: float) -> List[Tuple[float, float]]:
    """Where speech is heard in a..b (the voice detector's probabilities above one half), as spans."""
    out: List[Tuple[float, float]] = []
    i0, i1 = max(0, int(a / step)), min(len(probs), int(b / step) + 1)
    for i in range(i0, i1):
        if probs[i] > 0.5:
            t = i * step
            if out and t - out[-1][1] <= step * 1.5:
                out[-1] = (out[-1][0], t + step)
            else:
                out.append((t, t + step))
    return [sp for sp in out if sp[1] - sp[0] >= 0.3]
