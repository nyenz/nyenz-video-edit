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
import shutil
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
RANGES = ((60, 80), (80, 100), (90, 100), (100, 120), (120, 140))   # length of a short: anywhere inside the range (1:00 to 2:20)
PAD = 10.0                      # seconds looked at around a best part (its start and end move onto the nearest scene cut)
EXTRA_PARTS = 1                 # best parts looked at closely beyond the number of shorts wanted (the weakest is dropped)
MAX_SHORTS = 12
KEEP_SHARE = 0.5 * 0.75         # a version keeps half the clip (odd / even), then 3 of every 4 seconds
EXTRA = 1.45                    # take more than needed: dead air, half lines and what runs on for too long go too
END_SKIP = 0.04                 # the last 4 % of a movie (end credits) is not used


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


def mmss(t: float) -> str:
    t = int(round(t))
    return f"{t // 60}:{t % 60:02d}"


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
    from .core.pool import in_order
    lis = talk.Listener()
    probs: List[float] = []
    db: List[float] = []
    chunk = 120.0                                        # small steps: the progress moves often and exactly
    t = 0.0
    per = int(round(HOP * talk.SR))
    fine_per = int(round(0.05 * talk.SR))
    fine: List[float] = []
    starts = []
    while t < duration - 1e-6:
        starts.append(t)
        t += chunk

    def read(at: float) -> Any:
        if cancel.is_set():
            raise EditForgeError("Stopped.", "")
        length = min(chunk, duration - at)
        wav = talk.read_audio(path, at, length)
        want = int(round(length * talk.SR))
        if len(wav) < want:                                  # a short read (the sound ends early): silence
            wav = np.concatenate([wav, np.zeros(want - len(wav), dtype=np.float32)])
        return wav[:want]

    def work(few: List[float]) -> Tuple[List[List[float]], List[Any]]:
        wavs = [read(at) for at in few]
        same = [w for w in wavs if len(w) == len(wavs[0])]          # (the last stretch is shorter: by itself)
        return lis.probs_of(same) + [lis.probs(w) for w in wavs[len(same):]], wavs

    # every stretch is listened to by itself, so several go at the same time: the answers are the same
    few = 4
    for g, (heard, wavs) in enumerate(in_order(work, [starts[i:i + few] for i in range(0, len(starts), few)])):
        if cancel.is_set():
            raise EditForgeError("Stopped.", "")
        for p, wav in zip(heard, wavs):
            probs.extend(p)
            steps = max(1, int(math.ceil(len(wav) / per)))
            for k in range(steps):
                part = wav[k * per:(k + 1) * per]
                rms = float(np.sqrt(np.mean(part.astype(np.float64) ** 2))) if len(part) else 0.0
                db.append(20 * math.log10(max(rms, 1e-5)))
            usable = (len(wav) // fine_per) * fine_per
            if usable:
                blocks = wav[:usable].astype(np.float64).reshape(-1, fine_per)
                fine.extend((20 * np.log10(np.maximum(np.sqrt((blocks ** 2).mean(axis=1)), 1e-5))).tolist())
        progress(min(1.0, (g + 1) * few * chunk / duration))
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


def blend(j: Judged, glance: Dict[str, List[float]]) -> None:
    """What the movie shows and its named sounds, worked into the score of every step. Action, faces that feel something and
    people talking are worth watching; empty pictures are not; credits and title cards never are."""
    if not glance:
        return
    n = len(j.score)
    get = lambda k: (list(glance.get(k) or []) + [0.0] * n)[:n]
    act, feel, talk_, view, empty, text = (smooth(get(k), 3) for k in ("action", "feeling", "talk", "view", "empty", "text"))
    hits, cries = smooth(get("hits"), 3), smooth(get("cries"), 3)
    for i in range(n):
        shown = 0.9 * act[i] + 0.9 * feel[i] + 0.35 * talk_[i] + 0.35 * view[i] - 0.4 * empty[i]
        heard = 0.6 * hits[i] + 0.6 * cries[i]
        ends = i < 0.07 * n or i > 0.92 * n              # credits stand at the ends; words on a screen in the middle are often story
        j.score[i] = 0.4 * j.score[i] + 0.5 * shown + 0.3 * heard - (2.0 if ends else 0.4) * text[i]


def smooth(vals: Sequence[float], reach: int) -> List[float]:
    """Each value averaged with its neighbours, ``reach`` steps to each side."""
    n = len(vals)
    run = [0.0]
    for v in vals:
        run.append(run[-1] + v)
    return [(run[min(n, i + reach + 1)] - run[max(0, i - reach)]) / (min(n, i + reach + 1) - max(0, i - reach)) for i in range(n)]


def fit_protect(r: Any, yours: Sequence[Tuple[float, float]], wish: Sequence[Any], lmax: float) -> Tuple[List[Tuple[float, float]], bool]:
    """What may never be cut. Your must-keep scenes whole when they fit in 80 % of the length, else the strongest things said
    and done in them; then, up to 40 % of the length, the strongest things of the scenes the app is sure of. (A whole film
    scene can be minutes long: keeping all of it made a short of 4:36 once.) Returns (spans, were yours too long)."""
    from .analysis import story as S
    out: List[Tuple[float, float]] = S.norm(yours)
    over = S.total(out) > 0.8 * lmax

    def best(units: Sequence[Any], room: float, start: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
        k = list(start)
        for u in sorted(units, key=lambda u: -(u.weight + (0.05 if u.kind == "exchange" else 0.0))):
            new = S.add(k, [u.span])
            if S.total(new) <= room:
                k = new
        return k
    if over:
        out = best([u for u in r.units if S.covered(yours, u.span) > 0.6 * (u.span[1] - u.span[0])], 0.8 * lmax, [])
    if wish:
        out = best([u for u in wish if u.weight >= 0.75], max(S.total(out), 0.4 * lmax), out)
    return S.norm(out), over


def understand(q: Dict[str, Any], names: Sequence[str] = ()) -> Any:
    """Everything the readers found about a pick, put together into a story.Reading."""
    from .analysis import story, talk
    x, j = q["item"], q["item"]["judged"]
    arrs = {"talk": j.speech, "loud": j.loud, "motion": j.motion, "score": j.score, "mraw": x.get("mraw") or [99.0] * len(j.speech), "db": x["db"]}
    a, b = q["start"], q["end"]
    probs, fine = x["probs"], x.get("fine") or []
    if q.get("probs"):                                 # the voices alone were heard: they say where someone talks
        probs = [0.0] * int(round(a / talk.STEP)) + list(q["probs"])
    if q.get("fx"):                                    # the effects alone: a hit is a hit, not a drum in the music
        fine = [-90.0] * int(round(a / story.FINE)) + list(q["fx"])
        floor = max(-45.0, _pct(q["fx"], 0.85))
    else:
        floor = _pct(fine, 0.8) if fine else 0.0
    i0, i1 = int(a / HOP), max(int(a / HOP) + 1, int(b / HOP))
    mr = [v for v in arrs["mraw"][i0:i1] if v]
    still = max(story.STILL, _pct(mr, 0.1)) if mr else story.STILL
    quiet = _pct(x["db"][i0:i1], 0.3) if x["db"][i0:i1] else -200.0
    return story.read_clip((a, b), q["cuts"], probs, talk.STEP, fine, lambda name, p, r: j.mean(arrs[name], p, r), q["feats"], floor, still, quiet,
                           lines=q.get("lines"), names=names, people=q.get("looks") or None, heard=q.get("heard"), moved=q.get("moved"),
                           talkers=q.get("talkers") or (), seen=q.get("seen") or (), cast=q.get("cast"), line_worth=q.get("worth"))


def almost_nothing_left(banned: Sequence[Tuple[float, float]], span: Tuple[float, float]) -> bool:
    """Is less than a quarter of the clip left?"""
    from .analysis import story
    return story.total(story.sub([span], banned)) < 0.25 * (span[1] - span[0])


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


def hear_range(state: Any, file_id: str, a: float, b: float) -> Any:
    """A method.Clip of a..b of a video from its sound alone: the words, and the pauses between them (Remove micro pauses)."""
    from .analysis import method, speech, story, talk, words as words_mod
    from .core.media import probe_media
    path = state.resolve_input(file_id)
    info = probe_media(path)
    if not info.has_audio:
        raise EditForgeError("This video has no sound.", "Choose a video where someone talks.")
    a, b = max(0.0, a), min(info.duration, b)
    movie, parts = state.auto._origin(file_id)
    hit = state.splitter.store.find(state.fingerprint(path), a, b)
    q = {"stems": {"start": float(hit["start"]), "files": hit["files"]}} if hit else {}
    from . import autoread as R
    try:                                                 # every word needs its own time: subtitles have none, so speech to text goes first
        ws = R.whisper_for(q, threading.Event())(path, a, b) if speech.whisper_available() else []
    except Exception:  # noqa: BLE001 - the pauses are still heard
        ws = []
    lines = words_mod.from_words(ws) if ws else []
    if not lines:
        lines, _how = words_mod.get_lines(path, a, b, movie=movie, parts=parts, cache_dir=state.auto.folder / "cache", fingerprint=state.fingerprint)
    if hit and R.lost_talk(path, hit["files"]["voices"], float(hit["start"]), [(a, b)]) >= 0.1:
        hit = None                                       # the split lost words: a lost word would look like a pause
    pcm = talk.read_audio(hit["files"]["voices"], a - float(hit["start"]), b - a) if hit else talk.read_audio(path, a, b - a)
    probs = talk.Listener().probs(pcm)
    r = story.Reading(span=(a, b), lines=lines, score=lambda x, y: 0.5)
    r.units = [story.Unit("sentence", (x + a, y + a), 0.6, core=(x + a + 0.08, y + a - 0.15)) for x, y in story.sentences(probs, talk.STEP, 0.0, b - a)]
    return method.Clip(r, pcm=pcm, voices=bool(hit))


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


def clean_changes(raw: Any) -> Dict[str, Dict[str, Any]]:
    """Your changes to the story plans: {number of the short: {"from": sentence, "who": {name: main?}, "moments": {n: on?}, "lines": {n: on?}}}."""
    out: Dict[str, Dict[str, Any]] = {}
    for k, v in (raw.items() if isinstance(raw, dict) else []):
        if not re.fullmatch(r"[0-9]{1,2}", str(k)) or not isinstance(v, dict):
            continue
        one: Dict[str, Any] = {}
        if isinstance(v.get("from"), int) and not isinstance(v.get("from"), bool) and 0 <= v["from"] < 1000:
            one["from"] = v["from"]
        for key in ("who", "moments", "lines"):
            if isinstance(v.get(key), dict):
                one[key] = {str(a)[:80]: bool(b) for a, b in list(v[key].items())[:60]}
        if one:
            out[str(k)] = one
    return out


def merge_changes(old: Any, new: Any) -> Dict[str, Dict[str, Any]]:
    """Newer changes over older ones. Another place in the plot has other moments: the old ones' ticks do not count for them."""
    out = clean_changes(old)
    for k, v in clean_changes(new).items():
        cur = out.setdefault(k, {})
        if "from" in v and v["from"] != cur.get("from"):
            cur.pop("moments", None)
        for key, val in v.items():
            cur[key] = dict(cur.get(key) or {}, **val) if isinstance(val, dict) else val
    return out


def story_line(d: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The story plan in numbers, for the closed fold on the card."""
    k, plans = d.get("know"), d.get("plans") or []
    if not k and not any(plans):
        return None
    places = (k or {}).get("places") or []
    return {"known": bool(k and (k.get("plot") or k.get("people"))), "read": sum(1 for p in places if p.get("ok") and p.get("got", True)), "missed": sum(1 for p in places if not p.get("ok") or not p.get("got", True)),
            "planned": bool(plans), "guess": sum(1 for p in plans if p and p.get("guess")), "keep": sum(sum(1 for m in p["moments"] if m["on"]) + sum(1 for x in p["lines"] if x["on"]) for p in plans if p)}


def know_view(m: Any) -> Dict[str, Any]:
    """What was read about the movie, for the page."""
    return {"title": m.title, "line": m.line[:240], "plot_from": m.plot_from, "plot": [s[:400] for s in m.plot[:120]], "quotes": len(m.quotes),
            "places": m.places, "people": [{"name": p.name, "actor": p.actor, "places": len(p.places)} for p in m.main()[:8]]}


# ------------------------------------------------------------------------------------------------ the runs
def cuts_mark(proj: Dict[str, Any]) -> str:
    """A short mark of a version's cuts: another mark, other cuts."""
    import hashlib
    on = [(round(float(p["start"]), 2), round(float(p["end"]), 2)) for p in proj.get("pieces") or [] if not p.get("off")]
    return hashlib.sha1(repr(on).encode()).hexdigest()[:16]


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
        lmin, lmax = (round(length * 0.9), length) if length else (90.0, 100.0)
    lmax = max(15.0, min(600.0, lmax))
    lmin = max(10.0, min(lmax, lmin or lmax * 0.9))
    return {"shorts": max(1, min(MAX_SHORTS, shorts)), "lmin": round(lmin), "lmax": round(lmax),
            "versions": "odd" if raw.get("versions") == "odd" else "both", "mode": "clips" if raw.get("mode") == "clips" else "movie",
            "ask": raw.get("ask") if raw.get("ask") in ("unsure", "always", "never") else "unsure", "split": raw.get("split") is not False}


_COMMON = (("voices", "Separate the voices", 0.9), ("words", "Read what is said", 0.08), ("meaning", "Weigh what is said", 0.01),
           ("people", "Find the people", 0.055), ("who", "Who is who, and their faces", 0.05), ("hear", "Hear what happens", 0.006),
           ("speakers", "Who is talking", 0.18), ("moves", "See what moves", 0.025), ("onscreen", "See what is on screen", 0.035),
           ("understand", "Understand the scenes", 0.003), ("plan", "The story plan", 0.02), ("review", "Your choices", 0.002), ("edit", "Odd / Even, from the best starting point", 0.015),
           ("extend", "Extend only where needed", 0.0005), ("long1", "Too long, check 1", 0.0005), ("thin", "Joined again: every 4th second out", 0.0005),
           ("long2", "Too long, check 2", 0.0005), ("length", "Fit the length", 0.0005), ("check", "Check the rules", 0.002))
STEPS = {
    "movie": (("listen", "Listen to the movie", 0.06), ("type", "Recognise the movie", 0.01), ("know", "Read up on the movie", 0.01), ("skim", "See the whole movie at a glance", 0.11),
              ("scenes", "Find the scenes in the best parts", 0.28)) + _COMMON,
    "clips": (("listen", "Listen to your clips", 0.01), ("type", "Recognise the movie", 0.01), ("know", "Read up on the movie", 0.01),
              ("scenes", "Find the scenes", 0.35)) + _COMMON,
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
            stuck = [v for v in (d.get("finals") or {}).values() if v.get("state") in ("running", "waiting")]
            for v in stuck:
                v.update(state="stopped", error="The app was closed while this was working. Press Make again.", ended=time.time())
            if stuck:
                self._write(d, must=False)
        shutil.rmtree(self.folder / "work", ignore_errors=True)          # small copies left by a run that was cut off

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
                    pc = v["pieces"]
                    vers.append({"id": vid, "name": v.get("name"), "version": v.get("version") or "",
                                 "length": round(self.state._length_of(v), 2), "sections": sum(1 for p in pc if not p.get("off"))})
                if not clip and not vers:
                    continue
                shorts.append(dict({k: v for k, v in s.items() if k != "cuts"}, name=(clip or {}).get("name") or s.get("name"), versions=vers,
                                   clip_ok=bool(clip and (not clip.get("trashed") or (d.get("trashed") and clip.get("auto_trashed"))))))
            f, eta = self.progress(d)
            finals = {}
            for vid, rec in (d.get("finals") or {}).items():
                ff, fe = self.final.progress(rec) if getattr(self, "final", None) else (0.0, None)
                for key in ("render", "preview"):
                    j = (self.state.store.get(rec[key]) or {}) if rec.get(key) else {}
                    path = str(j.get("output_path") or "")
                    fid = ""
                    if j.get("status") == "done" and path and Path(path).is_file():
                        fid = self.state.link_file(path)
                    rec = dict(rec, **{key + "_job": {"id": rec.get(key), "status": j.get("status"), "progress": j.get("progress"),
                                                      "message": j.get("message"), "error": j.get("error"), "file": fid} if j else None})
                fp = projs.get(rec.get("project") or "")
                rec["project_ok"] = bool(fp and not fp.get("trashed"))
                now_ = projs.get(vid)                    # its cuts were changed in Edit after this Final was made
                rec["edited"] = bool(rec.get("cuts") and now_ and cuts_mark(now_) != rec["cuts"])
                rec.pop("trace", None)
                finals[vid] = dict(rec, overall=round(ff, 4), eta=None if fe is None else round(fe))
            d = {k: v for k, v in d.items() if k not in ("know", "plans")}         # big: the page asks for them when you open the story plan
            out.append(dict(d, story=story_line(self.load(d["id"])), finals=finals, shorts=shorts, settings=clean_settings(d.get("settings")), overall=round(f, 4),
                            eta=None if eta is None else round(eta), now=time.time(), trashed=float(d.get("trashed") or 0)))
        return out

    # -- actions
    def start(self, source: str, settings: Any, name: str = "", sources: Optional[Sequence[str]] = None,
              hints: Optional[Sequence[str]] = None, changes: Any = None) -> Dict[str, Any]:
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
             "steps": [{"key": k, "name": n, "weight": w if k != "voices" or cfg.get("split") else 0.002, "state": "waiting", "progress": 0.0, "note": ""} for k, n, w in STEPS[cfg["mode"]]],
             "shorts": [], "changes": clean_changes(changes)}
        self._write(d)
        self._cancel[rid] = threading.Event()
        threading.Thread(target=self._run, args=(rid,), name="editforge-auto", daemon=True).start()
        return d

    def story(self, rid: str) -> Dict[str, Any]:
        """What was read about the movie, and each short's story plan."""
        d = self.load(rid)
        return {"know": d.get("know"), "plans": d.get("plans") or []}

    def choose(self, rid: str, choices: Any, decide: bool = False, plan: Any = None) -> Dict[str, Any]:
        """Your choices for the scenes shown (or 'decide for me': the app's suggestions). The run goes on."""
        d = self.load(rid)
        ev = self._review.get(rid)
        if d.get("state") != "review" or ev is None:
            raise EditForgeError("This automation is not waiting for your choices.", "")
        self._review[rid + ":plan"] = {} if decide else clean_changes(plan)
        self._review[rid + ":choices"] = {} if decide or not isinstance(choices, dict) else {str(k)[:20]: str(v) for k, v in choices.items()}
        self._review.pop(rid, None)
        ev.set()
        return d

    def stop(self, rid: str) -> Dict[str, Any]:
        d = self.load(rid)
        ev = self._cancel.get(rid)
        if ev:
            ev.set()
        for vid, rec in (d.get("finals") or {}).items():
            if rec.get("state") in ("running", "waiting") and getattr(self, "final", None):
                self.final.stop(rid, vid)
        d = self.load(rid)
        if d.get("state") in ("running", "waiting", "review"):
            d = self._update(rid, state="stopped", error="Stopped by you.", ended=time.time())
        return d

    def again(self, rid: str, plan: Any = None) -> Dict[str, Any]:
        """The same movie and settings, as a new run. ``plan``: your changes to its story plan (those made before stay)."""
        d = self.load(rid)
        if d.get("state") in ("running", "waiting", "review"):
            raise EditForgeError("This one is still working.", "Wait for it, or press Stop.")
        name = d.get("name") if d.get("typed") or not d.get("sources") else ""
        return self.start(d["source"], d.get("settings"), str(name or ""), d.get("sources") or None, d.get("hints") or None,
                          merge_changes(d.get("changes"), clean_changes(plan)))

    SCENE_MOST = 90.0            # seconds of a scene that are made ready to watch

    def scene_clip(self, file_id: str, start: float, end: float) -> Dict[str, Any]:
        """One scene as a small video that plays anywhere (Your choices: Play this scene). Kept for a few days."""
        import subprocess
        from .core.ffmpeg import get_tools
        from .core.media import probe_media
        path = self.state.resolve_input(file_id)
        info = probe_media(path)
        a = max(0.0, min(info.duration - 0.1, start))
        n = max(0.2, min(self.SCENE_MOST, info.duration - a, end - a))
        folder = self.folder / "cache" / "scenes"
        folder.mkdir(parents=True, exist_ok=True)
        for f in folder.glob("*.mp4"):
            try:
                if time.time() - f.stat().st_mtime > 3 * 86400:
                    f.unlink()
            except OSError:
                pass
        out = folder / f"{self.state.fingerprint(path)}-{int(a * 100)}-{int(n * 100)}.mp4"
        if not out.is_file():
            tmp = out.with_name(f"{uuid.uuid4().hex[:8]}.part.mp4")
            cmd = [get_tools().ffmpeg, "-nostdin", "-v", "error", "-y", "-ss", f"{a:.3f}", "-t", f"{n:.3f}", "-i", path, "-map", "0:v:0?", "-map", "0:a:0?",
                   "-vf", "scale='min(854,iw)':-2:flags=bilinear,format=yuv420p", "-c:v", "libx264", "-preset", "superfast", "-crf", "24",
                   "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart", str(tmp)]
            try:
                done = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            except (OSError, subprocess.SubprocessError) as exc:
                raise EditForgeError("This scene could not be made ready to play.", str(exc)[:120])
            if done.returncode or not tmp.is_file() or tmp.stat().st_size < 1000:
                tmp.unlink(missing_ok=True)
                raise EditForgeError("This scene could not be made ready to play.", (done.stderr or "").strip()[-160:])
            tmp.replace(out)
        else:
            os.utime(out)
        return {"file": self.state.link_file(str(out)), "seconds": round(n, 2), "cut": end - a > n + 0.5}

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
        return ([x for s in d.get("shorts") or [] for x in [s.get("clip")] + list(s.get("versions") or []) if x]
                + [f["project"] for f in (d.get("finals") or {}).values() if f.get("project")])

    def delete(self, rid: str) -> bool:
        """Into the trash of Automation, with the projects it made (Restore brings both back). It is stopped first."""
        d = self.load(rid)
        if d.get("state") in ("running", "waiting", "review") or any(f.get("state") in ("running", "waiting") for f in (d.get("finals") or {}).values()):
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

    def _each(self, rid: str, key: str, picks: List[Dict[str, Any]], cancel: threading.Event, fn: Callable[[Dict[str, Any], Callable[[float], None]], None],
              note: Callable[[], str], without: str) -> None:
        """One step over every picked part. What fails is said in the step's note (never hidden) and the run goes on without it."""
        self._step(rid, key, state="running")
        tick = self._ticker(rid, key)
        need = sum(q["end"] - q["start"] for q in picks) or 1.0
        done, why = 0.0, ""
        for q in picks:
            size = q["end"] - q["start"]
            try:
                fn(q, lambda f, d=done, n=size: tick(min(0.999, (d + max(0.0, min(1.0, f)) * n) / need)))
            except Exception as exc:  # noqa: BLE001 - shown in the note
                if not cancel.is_set():
                    why = (getattr(exc, "message", None) or str(exc) or type(exc).__name__)[:140]
            if cancel.is_set():
                raise EditForgeError("Stopped.", "")
            done += size
        self._step(rid, key, state="done", progress=1.0, warn=bool(why), note=(f"This did not work ({why}): {without} " if why else "") + note())

    def _work(self, rid: str, cancel: threading.Event) -> None:
        """The whole run. The small working copies are always cleared away at the end."""
        try:
            self._work_inside(rid, cancel)
        finally:
            shutil.rmtree(self.folder / "work" / rid, ignore_errors=True)

    def _work_inside(self, rid: str, cancel: threading.Event) -> None:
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
        kind, tried = None, []
        from . import autoread as R
        from .analysis import knowledge
        movie: Any = None
        show = None if d.get("typed") else R.series([str(d.get("movie") or "")] + [str(c.get("name") or "") for c in d.get("clips") or []] + list(d.get("hints") or []))
        if show:                                          # an episode: its own plot, not the series'
            try:
                movie = R.know(d, show, self.folder / "cache", cancel, lambda f: None)
            except Exception:  # noqa: BLE001 - looked for as a film then
                movie = None
            if movie is not None and movie.known():
                kind = dict(show, type=movietype.from_sound(all_speech, all_db)["type"])
            else:
                movie = None
        if kind is None:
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
        elif kind["how"] == "tvmaze":
            note = f"{kind['page']}: an episode. Type from the sound: {label.lower()}."
        else:
            note = f"Not recognised. Type from the sound: {label.lower()}."
        self._update(rid, kind=kind)
        self._step(rid, "type", state="done", progress=1.0, note=note)
        if cancel.is_set():
            raise EditForgeError("Stopped.", "")

        # ... and read up on it, in several free places (each once per movie, then kept)
        self._step(rid, "know", state="running")
        why_not = ""
        if movie is None:
            try:
                movie = R.know(d, kind, self.folder / "cache", cancel, self._ticker(rid, "know"))
            except Exception as exc:  # noqa: BLE001 - said in the note; the clip alone is judged then
                why_not = (getattr(exc, "message", None) or str(exc) or type(exc).__name__)[:140]
        if cancel.is_set():
            raise EditForgeError("Stopped.", "")
        if movie is not None:
            self._update(rid, know=know_view(movie))
        good = [p for p in (movie.places if movie is not None else []) if p["ok"] and p.get("got", True)]
        bad_ = [p for p in (movie.places if movie is not None else []) if not p["ok"]]
        if movie is not None and movie.known():
            lead = [p.name or p.actor for p in movie.main()][:4]
            note = (f"Read in {len(good)} place{'s' if len(good) != 1 else ''}: {', '.join(p['name'] for p in good)}. "
                    + (f"Plot of {len(movie.plot)} sentences. " if movie.plot else "No plot found. ") + (f"Main characters: {', '.join(lead)}. " if lead else "")
                    + (f"{len(movie.quotes)} lines people remember." if movie.quotes else "No list of famous lines."))
        elif why_not:
            note = f"This did not work ({why_not}): the clip itself is judged."
        else:
            note = "The movie is not known, so nothing could be read about it. It is judged by who is seen most, what is said and what happens."
        empty_ = [p["name"] for p in (movie.places if movie is not None else []) if p["ok"] and not p.get("got", True)]
        if empty_:
            note += f" Nothing in {' and '.join(empty_)}."
        if bad_:
            note += " Not reached: " + "; ".join(f"{p['name']} ({p['note']})" if p.get("note") else p["name"] for p in bad_) + "."
        self._step(rid, "know", state="done", progress=1.0, warn=bool(why_not or bad_), note=note.strip())

        # 3. scenes: the best parts of a movie (by what it shows, sounds like and says); every clip of your own
        from .analysis import scan, transnet
        lmin, lmax = float(cfg["lmin"]), float(cfg["lmax"])
        picks: List[Dict[str, Any]] = []                  # {"item", "start", "end", "score", "feats", "cuts", "work"}
        net = transnet.model_file(st.home) if transnet.available(st.home) else None
        copies = self.folder / "work" / rid
        glance: Dict[str, List[float]] = {}
        if cfg["mode"] == "movie":
            self._step(rid, "skim", state="running")
            why = ""
            try:
                glance = R.skim(items[0], cancel, self._ticker(rid, "skim"))
                if items[0].get("glance"):
                    R.save_glance(items[0]["glance"], self._glance_file(items[0]["path"]))
            except Exception as exc:  # noqa: BLE001 - said in the note; the sound alone then
                if cancel.is_set():
                    raise EditForgeError("Stopped.", "")
                why = (getattr(exc, "message", None) or str(exc))[:140]
            mins = lambda key, over: round(sum(1 for v in glance.get(key) or [] if v >= over) * HOP / 60, 1)
            self._step(rid, "skim", state="done", progress=1.0, warn=bool(why),
                       note=f"This did not work ({why}): the best parts are chosen by the sound." if why else
                            f"{mins('action', 0.5)} min of action, {mins('feeling', 0.5)} of strong feeling, {mins('talk', 0.5)} of people talking, "
                            f"{mins('text', 0.6)} of credits or titles (never used).")
        self._step(rid, "scenes", state="running")
        tick = self._ticker(rid, "scenes")
        added = 0
        if cfg["mode"] == "movie":
            x = items[0]
            dur = x["info"].duration
            loud = normalise(x["db"])
            rough = Judged(x["speech"], loud, [0.0] * len(x["speech"]), x["probs"], weights)
            blend(rough, glance)
            clip_len = min(dur, lmax / KEEP_SHARE * EXTRA)
            cands = choose_clips(rough, dur, cfg["shorts"] + EXTRA_PARTS, clip_len, [])
            parts = merge_parts([(max(0.0, a - PAD), min(dur, b + PAD)) for a, b, _ in cands])
            need = sum(b - a for a, b in parts) or 1.0
            got = 0.0
            part_data = []
            mot = [0.0] * len(x["speech"])
            for n, (a, b) in enumerate(parts):
                g0, size = got, b - a
                work = scan.work_copy(x["path"], a, b, copies / f"part-{n}.mp4", cancel, lambda f, g=g0, z=size: tick((g + 0.35 * f * z) / need))
                feats, cuts, more = scan.cuts_of(work, net, cancel, lambda f, g=g0, z=size: tick((g + (0.35 + 0.65 * f) * z) / need))
                pf = PartFeatures(feats.fps, feats.thumbs, feats.hist, work.offset)
                added += more
                got += size
                m = motion_of(pf, len(mot), work.offset)
                for i in range(len(mot)):
                    if m[i]:
                        mot[i] = m[i]
                part_data.append((a, b, pf, cuts, work))
            x["mraw"] = list(mot)
            inside = [v for v in mot if v]
            lo_m, hi_m = _pct(inside, 0.5), _pct(inside, 0.95)
            motion = [max(0.0, min(1.5, (v - lo_m) / max(1e-6, hi_m - lo_m))) if v else 0.0 for v in mot]
            j = Judged(x["speech"], loud, motion, x["probs"], weights)
            blend(j, glance)
            x["judged"] = j
            found = []
            for ca, cb, _ in cands:                       # each best part, inside the part of the movie that was read
                a0, b0 = max(0.0, ca - PAD), min(dur, cb + PAD)
                pa, pb, pf, cuts, work = next((p for p in part_data if p[0] <= a0 + 1e-6 and b0 <= p[1] + 1e-6), part_data[0])
                s, e, sc = best_window(j, a0, b0, clip_len, cuts)
                found.append({"item": x, "start": s, "end": e, "score": sc, "feats": pf, "cuts": cuts, "work": work})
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
                    f"({round(need / 60, 1)} of {round(dur / 60)} min looked at closely).") + ("" if len(picks) >= cfg["shorts"] else f" The movie only has room for {len(picks)}.")
        else:
            need = sum(x["info"].duration for x in items) or 1.0
            got = 0.0
            for n, x in enumerate(items):
                g0, du = got, x["info"].duration
                work = scan.work_copy(x["path"], 0.0, du, copies / f"clip-{n}.mp4", cancel, lambda f, g=g0, z=du: tick((g + 0.35 * f * z) / need))
                feats, cuts, more = scan.cuts_of(work, net, cancel, lambda f, g=g0, z=du: tick((g + (0.35 + 0.65 * f) * z) / need))
                pf = PartFeatures(feats.fps, feats.thumbs, feats.hist, 0.0)
                added += more
                got += du
                x["mraw"] = motion_of(pf, len(x["speech"]))
                x["judged"] = Judged(x["speech"], normalise(x["db"]), normalise(x["mraw"]), x["probs"], weights)
                picks.append({"item": x, "start": 0.0, "end": round(du, 3), "score": x["judged"].at(0, du), "feats": pf, "cuts": cuts, "work": work})
            ncuts = sum(len(q["cuts"]) for q in picks)
            note = f"{ncuts + len(picks)} shots in {len(picks)} clip{'s' if len(picks) != 1 else ''}."
        if not picks:
            raise EditForgeError("No good parts were found.", "Try a longer movie.")
        note += (f" The shot-change AI found {added} the plain look missed." if net is not None else
                 " The shot-change AI is not on this computer: found by comparing pictures.")
        from .accel import on_chip
        self._step(rid, "scenes", state="done", progress=1.0, note=note + (on_chip("transnetv2.onnx") if net is not None else ""))

        # 4. the sound taken apart, then the words: the movie's subtitles, a subtitle file, or speech to text
        from .analysis import method, story, words as words_mod, speech as speech_mod
        from .analysis import talk as talk_mod
        if cfg["split"]:
            self._each(rid, "voices", picks, cancel, lambda q, t: R.split_voices(st, q, cancel, t),
                       lambda: "Voices, music and effects apart: the words are heard without the music, the hits without the talk. Final uses the same split." + on_chip("sound-split-1.onnx")
                       if any(q.get("split") for q in picks) else "No sound to separate.", "the whole sound is used.")
        else:
            self._step(rid, "voices", state="done", progress=1.0, note="Off in this automation's settings: the whole sound is used.")
        kind = self.load(rid).get("kind") or {}
        names: List[str] = []
        plot = ""
        if movie is not None and movie.plot:
            plot = " ".join(movie.plot)
            names = list(dict.fromkeys([p.name for p in movie.main() if p.name] + words_mod.key_names(plot)))
            self._update(rid, kind=dict(kind, names=names[:12]))
        elif kind.get("how") == "wikipedia":
            plot = movietype.plot(kind.get("page") or "") or ""
            names = words_mod.key_names(plot)
            if names:
                self._update(rid, kind=dict(kind, names=names[:12]))
        hows: Dict[str, int] = {}

        def read_words(q: Dict[str, Any], tick: Callable[[float], None]) -> None:
            x = q["item"]
            q["lines"] = []
            movie, parts = self._origin(x["file"]) if cfg["mode"] == "clips" else (None, None)
            if cfg["mode"] == "clips" and movie is None:
                movie, parts, found = self._find_in_movies(x, d, cancel)
                if found:
                    q["found"] = found
            q["film"] = (movie, parts) if movie and parts else None
            tick(0.1)
            q["lines"], how = words_mod.get_lines(x["path"], q["start"], q["end"], movie=movie, parts=parts, cache_dir=self.folder / "cache",
                                                 whisper=R.whisper_for(q, cancel), fingerprint=st.fingerprint)
            hows[how or "none"] = hows.get(how or "none", 0) + 1

        def words_note() -> str:
            nlines = sum(len(q["lines"]) for q in picks)
            src_note = {"subtitles": "from the movie's subtitles", "subtitle file": "from a subtitle file", "speech to text": "by speech to text"}
            where = ", ".join(src_note[h] for h in hows if h in src_note)
            located = [q["found"] for q in picks if q.get("found")]
            no = ("Nobody says anything that could be understood." if speech_mod.whisper_available() else
                  "No subtitles, and speech to text is not on this computer: judged by the sound.")
            return ((f"{nlines} lines read {where}." if nlines else no) + (f" Found in {located[0]}." if located else "")
                    + (f" Story names: {', '.join(names[:4])}." if names else ""))
        self._each(rid, "words", picks, cancel, read_words, words_note, "the scenes are judged without the words.")
        self._each(rid, "meaning", picks, cancel, lambda q, t: R.meaning(q, plot, cancel, t),
                   lambda: (f"{sum(1 for q in picks for v in q.get('worth') or [] if v >= 0.65)} of {sum(len(q['lines']) for q in picks)} lines carry the story"
                            + (" (matched with the film's plot)." if plot else ".")) if any(q.get("worth") for q in picks) else
                   "Too few lines, or not in English: judged by names, questions and shouts.", "judged by names, questions and shouts.")

        # 5. the pictures: who is there, who they are, what they feel, who talks, what moves, what it shows
        self._each(rid, "people", picks, cancel, lambda q, t: R.people(q, st.home, cancel, t),
                   lambda: "People and close-ups found." if any(q.get("looks") for q in picks) else
                   "The person finder is not on this computer yet (it needs internet once): skipped.", "judged without it.")

        def who_note() -> str:
            casts = [q["cast"] for q in picks if q.get("cast") and q["cast"].faces]
            if not casts:
                return "No faces big enough to tell apart."
            mains = max(sum(1 for v in c.share.values() if v >= 0.2) for c in casts)
            feel: Dict[str, int] = {}
            for c in casts:
                for f in c.faces:
                    if f.strength >= 0.4:
                        feel[f.feeling] = feel.get(f.feeling, 0) + 1
            top = ", ".join(k for k, _ in sorted(feel.items(), key=lambda kv: -kv[1])[:3])
            return f"{mains} main character{'s' if mains != 1 else ''}." + (f" Faces show: {top}." if top else "")
        self._each(rid, "who", picks, cancel, lambda q, t: R.who(q, cancel, t), who_note, "main characters are not known.")

        def heard_note() -> str:
            n = {g: sum(1 for q in picks if q.get("heard") for v in q["heard"].groups.get(g, []) if v >= lim)
                 for g, lim in (("action", 0.3), ("feeling", 0.3), ("music", 0.5))}
            return (f"{n['action']} moments of action (gunshots, crashes, screams...), {n['feeling']} of feeling (laughter, crying, gasps), "
                    f"music for {round(n['music'] * 0.48)} s.") if any(q.get("heard") for q in picks) else "Judged by loudness."
        self._each(rid, "hear", picks, cancel, lambda q, t: R.hear(q, cancel, t), heard_note, "judged by loudness.")
        self._each(rid, "speakers", picks, cancel, lambda q, t: R.speakers(q, cancel, t),
                   lambda: f"{sum(len(t.faces) for q in picks for t in q.get('talkers') or [])} faces followed; someone is seen talking for "
                           f"{round(sum(1 for q in picks for t in q.get('talkers') or [] for v in t.talker if v >= 0) / 25)} s (the rest: voices off screen).",
                   "who talks is not known.")
        self._each(rid, "moves", picks, cancel, lambda q, t: R.moves(q, cancel, t),
                   lambda: "What moves in the picture found (the camera's own move left out)." if any(q.get("moved") for q in picks) else
                   "Judged by picture change.", "judged by picture change.")

        def seen_note() -> str:
            kinds: Dict[str, int] = {}
            for q in picks:
                for _t, res in q.get("seen") or []:
                    g = max(res["groups"], key=res["groups"].get)
                    kinds[g] = kinds.get(g, 0) + 1
            words_ = {"action": "action", "feeling": "feeling", "talk": "talking", "spectacle": "big views", "detail": "details", "empty": "empty",
                      "text": "credits or titles"}
            return "Pictures: " + ", ".join(f"{v} {words_[k]}" for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])) + "." if kinds else ""
        self._each(rid, "onscreen", picks, cancel, lambda q, t: R.onscreen(q, cancel, t), seen_note, "judged without it.")

        # 6. understand the scenes: shots, places, lines, questions and answers, hits, dead shots, importance
        self._step(rid, "understand", state="running")
        tick = self._ticker(rid, "understand")
        tot: Dict[str, int] = {}
        for n, q in enumerate(picks, 1):
            q["reading"] = understand(q, names)
            for key, v in q["reading"].counts().items():
                tot[key] = tot.get(key, 0) + v
            tick(n / len(picks))
        if os.environ.get("EDITFORGE_DEBUG_READING"):          # for checking the app's judgement (tests, support)
            dump = [{"span": q["reading"].span, "air": q["reading"].air, "act": q["reading"].act,
                     "units": [[u.kind, u.span, u.core, u.weight] for u in q["reading"].units], "lines": [[l.start, l.end, l.text] for l in q["reading"].lines],
                     "shots": [{k: getattr(sh, k) for k in ("span", "scene", "dead", "act", "subject", "action", "reaction", "people", "main", "face",
                                                             "close", "importance", "opening", "seen_talk", "kind", "credits", "again")} for sh in q["reading"].shots]} for q in picks]
            (self.folder / f"{rid}.reading.json").write_text(json.dumps(dump), encoding="utf-8")
        air_s = sum(e - s_ for q in picks for s_, e in q["reading"].air)
        reacts = sum(1 for q in picks for sh in q["reading"].shots if sh.reaction)
        self._step(rid, "understand", state="done", progress=1.0,
                   note=f"{tot.get('scenes', 0)} scenes, {tot.get('shots', 0)} shots, {tot.get('sentences', 0)} sentences, "
                        f"{tot.get('exchanges', 0)} questions answered, {tot.get('beats', 0)} hits, {tot.get('close', 0)} close-ups, "
                        f"{reacts} reactions, {tot.get('dead', 0)} dead shots, {round(air_s, 1)} s of dead air.")

        # ... the story plan: where in the plot, who matters, the moments to keep (it changes what everything is worth)
        def plan_it(q: Dict[str, Any], t: Callable[[float], None]) -> None:
            q["names"] = names
            if movie is not None and movie.plot:
                if cfg["mode"] == "movie":
                    if "lined" not in x_film:
                        x_film["lined"] = R.line_up(movie, items[0])
                    q["plot_at"] = storyplan.stands_at(x_film["lined"], q["start"], q["end"])
                    q["film_share"] = (q["end"] - q["start"]) / max(1.0, items[0]["info"].duration)
                elif q.get("film"):                       # a clip of a movie the app has: the whole movie is looked at once, then kept
                    src, spans = q["film"]
                    try:
                        if src not in x_film:
                            du = probe_media(src).duration
                            got_ = R.glance(src, du, self._glance_file(src), cancel, lambda f: t(0.8 * f))
                            x_film[src] = (R.line_up(movie, {"glance": got_, "info": probe_media(src)}) if got_ else None, du)
                        lined, du = x_film[src]
                        q["plot_at"] = storyplan.stands_at(lined, min(s_[0] for s_ in spans), max(s_[1] for s_ in spans))
                        q["film_share"] = (q["end"] - q["start"]) / max(1.0, du)
                    except Exception as exc:  # noqa: BLE001 - placed by its own words and pictures then
                        x_film["why"] = str(exc)[:100]
            R.plan(q, movie, cancel, lambda f: t(0.8 + 0.2 * f))
            ch = (d.get("changes") or {}).get(str(picks.index(q) + 1))
            if ch and R.change_plan(q, movie, ch):
                R.use_plan(q)
        from .analysis import storyplan
        x_film: Dict[str, Any] = {}

        def plan_note_() -> str:
            made_ = [q["plan"] for q in picks if q.get("plan")]
            if not made_:
                return ""
            sure_ = sum(1 for p in made_ if p.where[0] >= 0 and not p.guess)
            mom = sum(1 for p in made_ for m in p.moments if m.on)
            fam = sum(1 for p in made_ for k_ in p.lines if k_.famous)
            who_ = list(dict.fromkeys(w.name for p in made_ for w in p.who if w.main))
            return ((f"Placed in the plot: {sure_} of {len(made_)}. " if movie is not None and movie.plot else "No plot to place it in. ")
                    + (f"{mom} moment{'s' if mom != 1 else ''} of the plot found in the picture. " if mom else "")
                    + (f"{fam} remembered line{'s' if fam != 1 else ''} said. " if fam else "") + (f"Who matters: {', '.join(who_[:5])}." if who_ else "")).strip()
        self._each(rid, "plan", picks, cancel, plan_it, plan_note_, "the scenes are judged without the plan.")
        views = lambda: [R.plan_view(q) if q.get("plan") else None for q in picks]
        self._update(rid, plans=views())

        # 7. your choices: the scenes the app is unsure of (or all, or none) are shown to you
        self._step(rid, "review", state="running")
        def rows_now() -> List[Dict[str, Any]]:
            return [{"id": f"{k}-{pl.index}", "short": k, "file": q["item"]["file"], "start": round(pl.span[0], 3),
                             "end": round(pl.span[1], 3), "suggest": pl.suggest, "sure": pl.sure, "why": pl.why,
                             "lines": pl.lines, "importance": pl.importance} for k, q in enumerate(picks, 1) for pl in q["reading"].places]
        rows = rows_now()
        ask = cfg.get("ask", "unsure")
        unsure = [r_ for r_ in rows if not r_["sure"]]
        choices: Dict[str, str] = {r_["id"]: r_["suggest"] for r_ in rows}
        yours: set = set()                                # what you chose yourself (the rest is the app's idea)
        plan_note = self._length_plan(picks, lmin, lmax)
        lost = [k for k, q in enumerate(picks, 1) if q.get("plan") and q["plan"].guess]      # its place in the plot is only a guess
        if rows and (ask == "always" or (ask == "unsure" and (unsure or lost))):
            ev = threading.Event()
            self._review[rid] = ev
            self._update(rid, state="review", review={"rows": rows, "plan": plan_note, "asked": len(rows if ask == "always" else unsure), "place": lost})
            self._step(rid, "review", note="Waiting for you: " + (f"{len(rows)} scenes" if ask == "always" else f"{len(unsure)} scene{'s' if len(unsure) != 1 else ''} the app is not sure of" if unsure else "all scenes are clear")
                       + (", and where the clip is in the plot." if lost else "."))
            while not ev.wait(0.5):
                if cancel.is_set():
                    raise EditForgeError("Stopped.", "")
            got = self._review.pop(rid + ":choices", None) or {}
            changed = self._review.pop(rid + ":plan", None) or {}
            moved_ = False
            for k, q in enumerate(picks, 1):              # your changes to the story plan: what everything is worth is worked out again
                if q.get("plan") and changed.get(str(k)) and R.change_plan(q, movie, changed[str(k)]):
                    R.use_plan(q)
                    moved_ = True
            if moved_:
                rows = rows_now()
                choices = {r_["id"]: r_["suggest"] for r_ in rows}
                self._update(rid, changes=merge_changes(d.get("changes"), changed), plans=views())
            for key, v in (got.items() if isinstance(got, dict) else []):
                if key in choices and v in ("must", "keep", "skip"):
                    choices[key] = v
                    yours.add(key)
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
        too_much = False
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
                    else:                                # the app thinks so: the strongest of what is said and hit in it
                        q["wish"] = q.get("wish", []) + [u for u in r_.units if covered_by(pl.span, u.span)]
            if almost_nothing_left(q["banned"], r_.span):      # the app's own ideas of what to skip would leave next to nothing: they stay in
                q["banned"] = [pl.span for pl in r_.places if f"{k}-{pl.index}" in yours and choices.get(f"{k}-{pl.index}") == "skip"]
            q["banned"] += [sh.span for sh in r_.shots if sh.credits]   # credits, logos: never (with the words under them)
            q["protect"], less = fit_protect(r_, q["protect"], q.pop("wish", []), lmax)
            too_much = too_much or less
        self._step(rid, "review", state="done", progress=1.0,
                   note=f"{counts['must']} must keep, {counts['keep']} keep, {counts['skip']} skip ({how}). {plan_note}"
                        + (" Your must-keep scenes are longer than the short: their strongest parts are kept." if too_much else ""))

        # 8. your way of cutting, kept to from the first cut to the last (analysis/method.py)
        self._step(rid, "edit", state="running")
        tick = self._ticker(rid, "edit")
        work = []
        nothing: List[str] = []
        for k, q in enumerate(picks, 1):
            if cancel.is_set():
                raise EditForgeError("Stopped.", "")
            x, a, b = q["item"], q["start"], q["end"]
            clip = method.Clip(q["reading"], q["banned"], q["protect"], *R.sound_of(q), air=q["reading"].air, must=R.must_stay(q, lmax))
            made, info_ = method.make(clip, lmin, lmax, cfg["versions"] == "both", cancel.is_set, lambda f, k=k: tick((k - 1 + f) / len(picks)))
            if cancel.is_set() or not made:
                raise EditForgeError("Stopped.", "")
            base = (f"{d['name']} - Short {k}" if cfg["mode"] == "movie" else x["name"])[:68]
            made = {label: v_ for label, v_ in made.items() if story.total(v_.kept) >= 1.0}
            if not made:                                  # every scene of it skipped: no empty short, the others go on
                nothing.append(base)
                continue
            q["clip"] = clip
            proj = st.save_project(uuid.uuid4().hex[:12], {"name": base, "source": x["file"], "pieces": [{"start": a, "end": b}],
                                                           "settings": {}, "stage": "edit"})
            self._mark(proj["id"], rid)
            q["entry"] = {"clip": proj["id"], "name": base, "start": a, "end": b, "score": round(q["score"], 3), "versions": [],
                          "notes": {}, "file": x["file"], "cuts": [round(c, 3) for c in q["reading"].cuts]}
            q["shift"] = info_["shift"]
            for label in made:
                work.append({"q": q, "base": base, "label": label.capitalize(), "made": made[label], "clip": clip})
        if not work:
            raise EditForgeError("Every scene was skipped, so there is nothing to make a short from.", "Press Run again and keep some scenes, or use a longer clip.")
        n_ = lambda key: sum(int(w["made"].notes.get(key) or 0) for w in work)
        shift_note = ", ".join(f"{q['shift']:.1f} s" for q in picks if "shift" in q)
        self._step(rid, "edit", state="done", warn=bool(nothing), progress=1.0,
                   note=f"2-second sections, {len(work)} version{'s' if len(work) != 1 else ''}. {method.SHIFTS} starting points tried to the very end; the best: "
                        f"first section {shift_note} long (0.0: a full one)." + (f" Nothing left of {', '.join(nothing)}: no short made of it." if nothing else "") + (f" {round(air_s, 1)} s of dead air left out." if air_s > 0.05 else ""))
        self._step(rid, "extend", state="done", progress=1.0,
                   note=f"{n_('finished')} lines finished, {n_('left_out')} left out as a whole (never half a line), {n_('hits')} hits seen landing.")
        self._step(rid, "long1", state="done", progress=1.0,
                   note=f"{n_('long1')} stretches ran on for too long: {n_('micro1')} micro cuts in pauses, {n_('cuts1')} real cuts." if n_("long1") else "Nothing ran on for too long.")
        taken = sum(w["made"].notes["fourth"]["taken"] for w in work)
        of = sum(w["made"].notes["fourth"]["of"] for w in work)
        self._step(rid, "thin", state="done", progress=1.0,
                   note=f"{round(taken, 1)} of {round(of)} s taken out ({round(100 * taken / max(1.0, of))} %); the cut slid off a word or a hit {sum(w['made'].notes['fourth']['slid'] for w in work)} times.")
        self._step(rid, "long2", state="done", progress=1.0,
                   note=f"{n_('long2')} more stretches cut." if n_("long2") else f"Nothing over {method.HARD:.0f} s: the longest piece is {max(w['made'].notes['longest'] for w in work):.1f} s.")
        gone_ = n_("fit") + n_("start") + n_("end")
        self._step(rid, "length", state="done", progress=1.0,
                   note=(f"{gone_} of the weakest pieces left out. " if gone_ else "") + ", ".join(f"{w['label']} {mmss(w['made'].notes['length'])}" for w in work[:6]) + ".")

        # 9. were the rules kept, what would a viewer notice; and save
        self._step(rid, "check", state="running")
        tick = self._ticker(rid, "check")
        for n, w in enumerate(work, 1):
            q, v_ = w["q"], w["made"]
            pieces = story.to_pieces(v_.kept, v_.gone, q["reading"].cuts)
            own = [{"start": round(a_, 4), "end": round(b_, 4)} for a_, b_ in v_.own]
            if len(pieces) > project_mod.MAX_PIECES or not any(not p["off"] for p in pieces):
                raise EditForgeError(f"Nothing worth keeping was found in {w['base']}.", "Use a longer clip, or keep more scenes when the app asks.")
            reasons = storyplan.why(q["reading"], [(p["start"], p["end"]) for p in pieces if not p["off"]], v_.own, q.get("plan"))
            v = st.save_project(uuid.uuid4().hex[:12], {
                "name": f"{w['base']} - {w['label']}", "source": q["item"]["file"], "pieces": pieces, "settings": {}, "stage": "edit",
                "parent": q["entry"]["clip"], "version": w["label"].lower(), "why": reasons, "steps": [{"pieces": own, "rule": None}],
                "rule": {"interval": 0, "group": 1, "picks": [], "action": "", "hand": True, "scenes": True, "thin": True}})
            self._mark(v["id"], rid)
            q["entry"]["versions"].append(v["id"])
            length = round(project_mod.step_length(project_mod.clean_project(v, q["item"]["info"].duration)["pieces"]), 2)
            issues = method.issues(w["clip"], v_, lmin, lmax)
            q["entry"]["notes"][w["label"].lower()] = dict(v_.notes, length=length, scenes=len([p for p in pieces if not p["off"]]), issues=issues,
                                                                filled=method.filled(v_), left=storyplan.left_out(q["reading"], v_.kept, q.get("plan")))
            w["issues"] = issues
            if w is work[-1] or work[n]["q"] is not q:
                mine = {o["label"].lower(): o["made"].score for o in work if o["q"] is q}
                q["entry"]["best"] = max(mine, key=lambda k_: mine[k_]) if len(mine) > 1 else ""
                with self._file_lock:
                    dd = self.load(rid)
                    dd["shorts"].append(q["entry"])
                    self._write(dd)
            tick(n / len(work))
        said_ = [f"{w['label']}: " + "; ".join(w["issues"]) for w in work if w["issues"]]
        self._step(rid, "check", state="done", progress=1.0,
                   note=f"Longest piece {max(w['made'].notes['longest'] for w in work):.1f} s; {round(100 * min(w['made'].notes['own'] for w in work))} % or more of every version from its own sections; "
                        f"{n_('broken')} lines broken." + (" Look at: " + ". ".join(said_[:4]) + "." if said_ else " All good."))

    def _length_plan(self, picks: List[Dict[str, Any]], lmin: float, lmax: float) -> str:
        """Before cutting: how much is worth keeping, and what the pattern will leave."""
        worth = 0.0
        for q in picks:
            r_ = q["reading"]
            worth += sum(pl.span[1] - pl.span[0] for pl in r_.places if pl.suggest != "skip")
        n = max(1, len(picks))
        each = worth / n
        from .analysis import method
        left = each * KEEP_SHARE
        if left > lmax:
            return f"About {mmss(each)} worth keeping per short; after Odd / Even and every 4th second about {mmss(left)}: the weakest parts go."
        lo, hi = method.expect(each, lmin, lmax)
        if hi < lmin:
            return (f"About {mmss(each)} worth keeping per short: the short will be about {mmss(lo)} to {mmss(hi)}, not {mmss(lmin)}, to stay tight "
                    f"({mmss(lmin)} needs about {mmss(lmin / method.TIGHT)} of good clip).")
        if left < lmin:
            return (f"About {mmss(each)} worth keeping per short: the cuts leave about {mmss(left)}, so the best of what was left out comes back in until {mmss(lmin)}.")
        return f"About {mmss(each)} worth keeping per short; about {mmss(left)} after the cuts: inside the range."

    def _glance_file(self, path: str) -> Path:
        return self.folder / "cache" / f"glance-{self.state.fingerprint(path)}.npz"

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
