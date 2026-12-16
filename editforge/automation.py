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
LENGTHS = (45, 60, 100, 120, 180)
MAX_SHORTS = 12
KEEP_SHARE = 0.5 * 0.75         # a version keeps half the clip (odd / even), then 3 of every 4 seconds
EXTRA = 1.2                     # take a little more than needed, so the dull parts can go
END_SKIP = 0.04                 # the last 4 % of a movie (end credits) is not used
FINISH_END, FINISH_START = 2.5, 1.0     # the most a sentence may add at a cut
DULL = 0.15                     # a score this low (nobody talks, it is quiet and still) is always dull


# ------------------------------------------------------------------------------------------------ judging the movie
class Judged:
    """What the movie is like at every HOP seconds: speech (0..1), loud (0..~1.5), motion (0..~1.5), and their score."""

    def __init__(self, speech: List[float], loud: List[float], motion: List[float], probs: List[float]):
        self.speech, self.loud, self.motion, self.probs = speech, loud, motion, probs
        n = len(speech)
        self.score = [0.5 * speech[i] + 0.3 * min(1.2, loud[i]) + 0.2 * min(1.2, motion[i]) + 0.2 * speech[i] * min(1.0, loud[i])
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
        return [0.0] * n, [-90.0] * n, []
    import numpy as np
    from .analysis import talk
    lis = talk.Listener()
    probs: List[float] = []
    db: List[float] = []
    chunk = 300.0
    t = 0.0
    per = int(round(HOP * talk.SR))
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
        t += chunk
        progress(min(1.0, t / duration))
    db = (db + [-90.0] * n)[:n]
    sp = []
    per_hop = HOP / talk.STEP
    for i in range(n):
        a, b = int(i * per_hop), int((i + 1) * per_hop)
        part = probs[a:b]
        sp.append(sum(part) / len(part) if part else 0.0)
    return sp, db, probs


def motion_of(feats: Any, n: int) -> List[float]:
    """How much the picture changes in each HOP (0 when the scene finder gave nothing)."""
    if feats is None or len(feats) < 2:
        return [0.0] * n
    import numpy as np
    th = feats.thumbs.astype(np.int16)
    d = np.abs(th[1:] - th[:-1]).mean(axis=1)
    out = [0.0] * n
    cnt = [0] * n
    for k, v in enumerate(d.tolist()):
        i = int((k + 1) / feats.fps / HOP)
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


def make_sense(pieces: List[Dict[str, Any]], j: Judged, duration: float, target: float) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """After 'remove every 4th second': put back removed seconds where someone talks or something big happens, drop
    kept seconds that are dull, finish sentences at the cuts, then fit the version to ``target`` seconds."""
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
    if length > target * 1.03:                             # 4. too long: the dullest seconds go, talking last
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
    elif length < target * 0.95:                           # 5. too short: the best removed seconds come back
        order = sorted((i for i, p in enumerate(ps) if p.get("off")), key=lambda i: -j.at(ps[i]["start"], ps[i]["end"]))
        for i in order:
            if length >= target:
                break
            if _overlaps_kept(ps, ps[i]):
                continue
            if dull(ps[i]):
                continue                                   # never dull parts: a shorter short is better
            ps[i]["off"] = False
            length += project_mod.out_len(ps[i])
            notes["fit_in"] += 1
    return ps, notes


# ------------------------------------------------------------------------------------------------ the runs
def clean_settings(raw: Any) -> Dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    try:
        shorts = int(raw.get("shorts") or 3)
    except (TypeError, ValueError):
        shorts = 3
    try:
        length = int(float(raw.get("length") or 100))
    except (TypeError, ValueError):
        length = 100
    return {"shorts": max(1, min(MAX_SHORTS, shorts)), "length": length if length in LENGTHS else 100,
            "versions": "odd" if raw.get("versions") == "odd" else "both"}


STEPS = (("listen", "Listen to the movie"), ("scenes", "Find the scenes"), ("choose", "Choose the best parts"),
         ("edit", "Make the clips and edit them"))


class Runs:
    """Every automation run, one JSON file each in <home>/automation. One run works at a time; the others wait."""

    def __init__(self, state: Any):
        self.state = state
        self.folder = Path(state.home) / "automation"
        self.folder.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()                     # one run at a time (looking at a movie uses the whole computer)
        self._file_lock = threading.RLock()
        self._cancel: Dict[str, threading.Event] = {}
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
            if d.get("state") in ("running", "waiting"):          # the app was closed while it was working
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
                    s.update(fields)
            self._write(d, must="state" in fields)

    def all(self) -> List[Dict[str, Any]]:
        with self._file_lock:
            out = [json.loads(json.dumps(d)) for d in self._mem.values()]
        return sorted(out, key=lambda d: d.get("created", 0), reverse=True)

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
                    if not v or v.get("trashed"):
                        continue
                    pc = project_mod.clean_project(v, 1e9)["pieces"]
                    vers.append({"id": vid, "name": v.get("name"), "version": v.get("version") or "",
                                 "length": round(project_mod.step_length(pc), 2), "sections": sum(1 for p in pc if not p["off"])})
                if not clip and not vers:
                    continue
                shorts.append(dict(s, name=(clip or {}).get("name") or s.get("name"), versions=vers,
                                   clip_ok=bool(clip and not clip.get("trashed"))))
            out.append(dict(d, shorts=shorts))
        return out

    # -- actions
    def start(self, source: str, settings: Any, name: str = "") -> Dict[str, Any]:
        st = self.state
        src = st.resolve_input(source)
        from .core.media import probe_media
        info = probe_media(src)
        if info.duration < 10:
            raise EditForgeError("That video is too short to take shorts from.", "Choose a movie (a longer video).")
        if not info.has_video:
            raise EditForgeError("That file has no picture.", "Choose a video.")
        rid = uuid.uuid4().hex[:12]
        title = " ".join(str(name or project_mod.nice_title(Path(src).stem)).split())[:60] or "Movie"
        d = {"id": rid, "name": title, "source": source, "movie": Path(src).name, "duration": round(info.duration, 3),
             "settings": clean_settings(settings), "state": "waiting", "error": "", "created": time.time(), "ended": 0,
             "steps": [{"key": k, "name": n, "state": "waiting", "progress": 0.0, "note": ""} for k, n in STEPS], "shorts": []}
        self._write(d)
        self._cancel[rid] = threading.Event()
        threading.Thread(target=self._run, args=(rid,), name="editforge-auto", daemon=True).start()
        return d

    def stop(self, rid: str) -> Dict[str, Any]:
        d = self.load(rid)
        ev = self._cancel.get(rid)
        if ev:
            ev.set()
        if d.get("state") in ("running", "waiting"):
            d = self._update(rid, state="stopped", error="Stopped by you.", ended=time.time())
        return d

    def again(self, rid: str) -> Dict[str, Any]:
        d = self.load(rid)
        if d.get("state") in ("running", "waiting"):
            raise EditForgeError("This one is still working.", "Wait for it, or press Stop.")
        return self.start(d["source"], d.get("settings"), d.get("name") or "")

    def delete(self, rid: str) -> bool:
        """The run goes; the projects it made go to the trash of Edit (they can be restored there)."""
        d = self.load(rid)
        if d.get("state") in ("running", "waiting"):
            self.stop(rid)
        st = self.state
        ids = [x for s in d.get("shorts") or [] for x in [s.get("clip")] + list(s.get("versions") or []) if x]
        for pid in ids:
            try:
                p = st.load_project(pid)
            except EditForgeError:
                continue
            p.pop("auto", None)
            p["trashed"] = p.get("trashed") or time.time()
            from .core.cache import atomic_write_json
            atomic_write_json(st.project_path(pid), p)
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
            cur = "listen"
            try:
                self._work(rid, cancel, lambda k: None)
                if cancel.is_set():
                    return
                self._update(rid, state="done", ended=time.time())
            except EditForgeError as exc:
                if cancel.is_set():
                    return
                d = self.load(rid)
                cur = next((s["key"] for s in d["steps"] if s["state"] == "running"), cur)
                self._step(rid, cur, state="failed", note=exc.message)
                self._update(rid, state="failed", error=exc.message + ((" " + exc.fix) if getattr(exc, "fix", "") else ""), ended=time.time())
            except Exception as exc:  # noqa: BLE001 - shown to the person, never hidden
                d = self.load(rid)
                cur = next((s["key"] for s in d["steps"] if s["state"] == "running"), cur)
                self._step(rid, cur, state="failed", note=str(exc)[:200])
                self._update(rid, state="failed", error="Something went wrong: " + str(exc)[:200],
                             trace=traceback.format_exc()[-2000:], ended=time.time())
            finally:
                self._cancel.pop(rid, None)

    def _work(self, rid: str, cancel: threading.Event, _: Any) -> None:
        from .analysis import shots
        from .core.media import probe_media
        st = self.state
        d = self.load(rid)
        cfg = clean_settings(d.get("settings"))
        src = st.resolve_input(d["source"])
        info = probe_media(src)
        dur = info.duration

        # 1. listen
        self._step(rid, "listen", state="running")
        last = [0.0]

        def lp(f: float) -> None:
            if time.time() - last[0] > 1.0 or f >= 1:
                last[0] = time.time()
                self._step(rid, "listen", progress=round(f, 3))
        speech, db, probs = listen(src, dur, info.has_audio, cancel, lp)
        talk_share = sum(1 for s in speech if s >= 0.5) / max(1, len(speech))
        self._step(rid, "listen", state="done", progress=1.0,
                   note=("No sound in this video: judged by the picture only." if not info.has_audio
                         else f"Someone talks in {round(talk_share * 100)} % of the movie."))

        # 2. scenes (the same finder as Separate scenes; its results are kept for the Edit pages too)
        self._step(rid, "scenes", state="running")
        if not shots.available():
            raise EditForgeError("Finding scenes needs the 'numpy' add-on.", "Install the newest version of Nyenz Edit.")
        status = st.scenes.start(src, dur, True)
        restarts = 0
        while status["state"] not in ("ready", "failed"):
            if cancel.is_set():
                raise EditForgeError("Stopped.", "")
            if status["state"] in ("none", "stopped"):          # stopped from an Edit page of the same movie: start it again
                restarts += 1
                if restarts > 3:
                    raise EditForgeError("Finding the scenes was stopped.", "Press Run again.")
                status = st.scenes.start(src, dur, True)
                continue
            note = f"Waiting for {status.get('place')} other video(s)." if status["state"] == "queued" and status.get("place") else ""
            self._step(rid, "scenes", progress=round(float(status.get("progress") or 0), 3), note=note)
            time.sleep(1.0)
            status = st.scenes.status(src)
        if status["state"] == "failed":
            raise EditForgeError("The scenes could not be found: " + str(status.get("error") or ""), "Press Run again.")
        cuts = [float(c) for c in status.get("scenes") or []]
        feats = st.scenes.features(src)
        self._step(rid, "scenes", state="done", progress=1.0, note=f"{len(cuts) + 1} scenes.")

        # 3. choose
        self._step(rid, "choose", state="running")
        n = len(speech)
        j = Judged(speech, normalise(db), normalise(motion_of(feats, n)), probs)
        target = float(cfg["length"])
        clip_len = min(dur, target / KEEP_SHARE * EXTRA)
        picks = choose_clips(j, dur, cfg["shorts"], clip_len, cuts)
        if not picks:
            raise EditForgeError("No good parts were found.", "Try a longer movie.")
        self._step(rid, "choose", state="done", progress=1.0,
                   note=f"{len(picks)} part{'s' if len(picks) != 1 else ''} of about {round(clip_len / 60, 1)} min" +
                        ("" if len(picks) >= cfg["shorts"] else f" (the movie only has room for {len(picks)})") + ".")

        # 4. edit: the same projects as by hand
        self._step(rid, "edit", state="running")
        for k, (a, b, sc) in enumerate(picks, 1):
            if cancel.is_set():
                raise EditForgeError("Stopped.", "")
            base = f"{d['name']} - Short {k}"[:68]
            clip = st.save_project(uuid.uuid4().hex[:12], {"name": base, "source": d["source"], "pieces": [{"start": a, "end": b}],
                                                           "settings": {}, "stage": "edit"})
            self._mark(clip["id"], rid)
            entry = {"clip": clip["id"], "name": base, "start": a, "end": b, "score": round(sc, 3), "versions": [], "notes": {}}
            odd, even = project_mod.odd_even(project_mod.clean_project(clip, dur)["pieces"])
            pairs = [("Odd", odd)] + ([("Even", even)] if cfg["versions"] == "both" else [])
            for label, plist in pairs:
                thinned = project_mod.thin_pieces(plist)
                fixed, notes = make_sense(thinned, j, dur, target)
                sep, count = shots.separate(fixed, cuts, feats)
                if len(sep) > project_mod.MAX_PIECES:
                    sep = fixed
                step0 = [dict(p) for p in plist]
                v = st.save_project(uuid.uuid4().hex[:12], {
                    "name": f"{base} - {label}", "source": d["source"], "pieces": sep, "settings": {}, "stage": "edit",
                    "parent": clip["id"], "version": label.lower(),
                    "steps": [{"pieces": step0, "rule": None}],
                    "rule": {"interval": 0, "group": 1, "picks": [], "action": "", "hand": True, "scenes": True, "thin": True}})
                self._mark(v["id"], rid)
                entry["versions"].append(v["id"])
                entry["notes"][label.lower()] = dict(notes, scenes=count, length=round(project_mod.step_length(sep), 2))
            with self._file_lock:
                dd = self.load(rid)
                dd["shorts"].append(entry)
                for s in dd["steps"]:
                    if s["key"] == "edit":
                        s["progress"] = round(k / len(picks), 3)
                self._write(dd)
        self._step(rid, "edit", state="done", progress=1.0, note="Nothing was rendered: open each one to check it.")

    def _mark(self, pid: str, rid: str) -> None:
        """Tag a project as made by this run (shown under Automation, not in the Edit list)."""
        from .core.cache import atomic_write_json
        p = self.state.load_project(pid)
        p["auto"] = rid
        atomic_write_json(self.state.project_path(pid), p)
