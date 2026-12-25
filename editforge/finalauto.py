"""Automation, Final: an approved Edit version made into a finished short, by itself. Nothing is fully rendered until you
approve the quick preview.

The picture first (seven stages), then the words, then the sound:
    1 Load            the approved version (its sections in the movie)
    2 Picture check   black frames and flashes at the cuts trimmed; black bars (widescreen) found; dark shots lifted
    3 Find who        people and things in every section (the person finder already in the app)
    4 Tracking        the 9:16 window follows the subject like a camera operator: calm, a fresh start at every cut
    5 Framing         makes sense: two people talking who do not fit are shown wider; nothing to follow: the middle
    6 Across cuts     makes sense: within a scene the window does not jump a little at a cut (the eye stays put)
    7 Layout          your style: 9:16, blurred background, the sharp strip (its height, place, soft edge), never more zoom
                      than needed (and the black bars kept out of the strip)
    8 Look            brightness and colour evened out from shot to shot
    9 Captions        the words said (the movie's subtitles, a subtitle file, or speech to text), small and clean
   10 Sound           split into voices / music / effects; voices cleaned; your levels (the movie's own music very low)
   11 Your song       the part you chose (or the best part for the length); repeated with a crossfade on the beat when it
                      is shorter than the video, so it sounds like one song going on; it ends with a fade
   12 Beats           cuts moved onto the song's beats where it is safe (never in the middle of a word)
   13 Mix             your levels; loudness for YouTube (-14 LUFS)
   14 Viewer check    what a viewer would notice
   15 Preview         a quick, small render to watch. Approve: the full render.
Every level, speed and size comes from your defaults (Final defaults, with presets), which you can change at any time.
"""

from __future__ import annotations

import copy
import json
import math
import re
import shutil
import subprocess
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import project as project_mod
from .core.errors import EditForgeError

# ------------------------------------------------------------------------------------------------ your defaults
DEFAULTS: Dict[str, Any] = {
    # the layout of the short (measured from your Riddick short: a sharp strip 60 % of the height, in the middle)
    "strip": 0.60, "strip_y": 0.50, "feather": 8.0, "blur": 50.0,
    # tracking: who to follow, how it moves, space in front of a moving subject
    "track": True, "follow_who": "auto", "follow_feel": "steady", "follow_room": True,
    # sound levels (1.0 = as it is): voices, effects, the movie's own music (very low), your song
    "voices": 1.0, "effects": 0.9, "movie_music": 0.12, "song": 0.35,
    "split": True, "noise": "light", "voice_boost": True,
    # the song: fade in and out (seconds), the crossfade when it repeats (seconds), lower it while people talk
    "song_fade_in": 1.0, "song_fade_out": 2.0, "crossfade": 3.0, "duck": False, "duck_level": 0.5,
    # cuts on the song's beat: how far a cut may move (seconds)
    "beats": True, "beat_reach": 0.25,
    # captions: small and clean, under the strip
    "captions": True, "caption_style": "plain", "caption_size": "medium", "caption_height": 9.0,
    # look: lift dark shots, even out brightness from shot to shot
    "lift_dark": True, "even_look": True,
}
LIMITS: Dict[str, Tuple[float, float]] = {
    "strip": (0.2, 1.0), "strip_y": (0.2, 0.8), "feather": (0.0, 60.0), "blur": (0.0, 100.0),
    "voices": (0.0, 3.0), "effects": (0.0, 3.0), "movie_music": (0.0, 3.0), "song": (0.0, 3.0),
    "song_fade_in": (0.0, 10.0), "song_fade_out": (0.0, 10.0), "crossfade": (0.5, 10.0), "duck_level": (0.0, 1.0),
    "beat_reach": (0.05, 0.5), "caption_height": (0.0, 90.0),
}
CHOICES: Dict[str, Tuple[str, ...]] = {
    "follow_who": project_mod.FOLLOW_WHO, "follow_feel": project_mod.FOLLOW_FEELS, "noise": tuple(project_mod.NOISE_LEVELS),
    "caption_style": project_mod.CAPTION_STYLES, "caption_size": tuple(project_mod.CAPTION_SIZES),
}


def clean_defaults(raw: Any) -> Dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    out = dict(DEFAULTS)
    for k, v in DEFAULTS.items():
        if k not in raw:
            continue
        if isinstance(v, bool):
            out[k] = bool(raw[k])
        elif k in LIMITS:
            lo, hi = LIMITS[k]
            try:
                x = float(raw[k])
                if math.isfinite(x):
                    out[k] = round(max(lo, min(hi, x)), 3)
            except (TypeError, ValueError):
                pass
        elif k in CHOICES and raw[k] in CHOICES[k]:
            out[k] = raw[k]
    return out


class Defaults:
    """Your Final defaults, as named presets; one is in use. Kept in <home>/automation/final-defaults.json."""

    def __init__(self, folder: Path):
        self.file = folder / "final-defaults.json"
        self._lock = threading.Lock()

    def load(self) -> Dict[str, Any]:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        presets = d.get("presets") if isinstance(d.get("presets"), dict) else {}
        presets = {str(k)[:40]: clean_defaults(v) for k, v in list(presets.items())[:20] if str(k).strip()}
        if not presets:
            presets = {"My style": dict(DEFAULTS)}
        cur = d.get("current") if d.get("current") in presets else next(iter(presets))
        return {"current": cur, "presets": presets, "factory": dict(DEFAULTS)}

    def save(self, raw: Any) -> Dict[str, Any]:
        from .core.cache import atomic_write_json
        raw = raw if isinstance(raw, dict) else {}
        presets = raw.get("presets") if isinstance(raw.get("presets"), dict) else {}
        presets = {" ".join(str(k).split())[:40]: clean_defaults(v) for k, v in list(presets.items())[:20] if str(k).strip()}
        if not presets:
            raise EditForgeError("There must be at least one preset.", "")
        cur = raw.get("current") if raw.get("current") in presets else next(iter(presets))
        with self._lock:
            atomic_write_json(self.file, {"current": cur, "presets": presets})
        return self.load()

    def current(self) -> Dict[str, Any]:
        d = self.load()
        return dict(d["presets"][d["current"]], preset=d["current"])


# ------------------------------------------------------------------------------------------------ your style from a sample
def style_from(path: str) -> Dict[str, Any]:
    """Copy my style: the sharp strip (height, place, how soft its edges are) measured in one of your finished 9:16 shorts.
    The sharp rows are where the picture has fine detail (the blurred background has none)."""
    import numpy as np
    from .core.ffmpeg import get_tools
    from .core.media import probe_media
    info = probe_media(path)
    if info.width >= info.height:
        raise EditForgeError("That video is not tall (9:16).", "Choose one of your finished shorts.")
    W, H = 360, 640
    rows = []
    for k in range(7):
        t = info.duration * (k + 0.5) / 7
        raw = subprocess.run([get_tools().ffmpeg, "-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1", "-vf",
                              f"scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=60).stdout
        if len(raw) < W * H:
            continue
        g = np.frombuffer(raw[:W * H], np.uint8).reshape(H, W).astype(np.float32)
        lap = np.abs(g[2:, 1:-1] + g[:-2, 1:-1] + g[1:-1, 2:] + g[1:-1, :-2] - 4 * g[1:-1, 1:-1])
        rows.append(lap.mean(axis=1))
    if not rows:
        raise EditForgeError("That video could not be read.", "")
    r = np.convolve(np.mean(rows, axis=0), np.ones(7) / 7, "same")
    lo, hi = np.percentile(r, 10), np.percentile(r, 90)
    if hi < lo * 1.5:
        raise EditForgeError("No sharp strip was found in that video.", "Choose a short made with a blurred background.")
    sharp = np.where(r > (lo + hi) / 2)[0]
    a, b = int(sharp.min()), int(sharp.max())
    strip = (b - a) / (H - 2)
    edge_rows = int(np.sum((r[max(0, a - 20):a] > lo + 0.2 * (hi - lo)))) + int(np.sum((r[b:b + 20] > lo + 0.2 * (hi - lo))))
    return {"strip": round(max(0.2, min(1.0, strip)), 3), "strip_y": round((a + b) / 2 / (H - 2), 3),
            "feather": round(max(0.0, min(40.0, edge_rows / 2 / H * 100 * 4)), 1)}


# ------------------------------------------------------------------------------------------------ the song
def song_info(path: str, length: Optional[float] = None) -> Dict[str, Any]:
    """Tempo, beats, bars, how loud it is beat by beat, and the best part for a video of ``length`` seconds."""
    import numpy as np
    from .analysis.manager import Analyzer
    from .analysis import talk
    from .core.media import probe_media
    info = probe_media(path)
    if not info.has_audio:
        raise EditForgeError("That file has no sound.", "Choose a song.")
    b = Analyzer(info).beats()
    beats = [float(x) for x in (b.beats or [])]
    wav = talk.read_audio(path, 0.0, info.duration)
    sr = talk.SR
    hop = 0.5
    per = int(sr * hop)
    energy = []
    for k in range(int(len(wav) / per) + 1):
        part = wav[k * per:(k + 1) * per]
        energy.append(round(float(20 * np.log10(max(1e-5, float(np.sqrt(np.mean(part.astype(np.float64) ** 2))) if len(part) else 1e-5))), 2))
    bars: List[float] = []
    if len(beats) >= 8:                                  # the bar starts: of the 4 ways to count, the one whose beats are loudest
        def loud_at(t: float) -> float:
            i = int(t / hop)
            return energy[i] if 0 <= i < len(energy) else -90.0
        phase = max(range(4), key=lambda p: sum(loud_at(t) for t in beats[p::4]))
        bars = beats[phase::4]
    out = {"duration": round(info.duration, 3), "tempo": round(float(b.tempo or 0), 1), "beats": [round(x, 3) for x in beats],
           "bars": [round(x, 3) for x in bars], "energy": energy, "hop": hop}
    if length:
        out["suggest"] = best_part(out, float(length))
    return out


def best_part(song: Dict[str, Any], length: float) -> List[float]:
    """The loudest stretch of ``length`` seconds that starts on a bar (the whole song when it is shorter)."""
    dur = float(song["duration"])
    if dur <= length + 0.5:
        return [0.0, round(dur, 3)]
    e, hop = song["energy"], float(song["hop"])
    starts = [t for t in (song.get("bars") or []) if t + length <= dur] or [i * hop for i in range(int((dur - length) / hop) + 1)]
    def mean(a: float, b: float) -> float:
        part = e[int(a / hop):int(b / hop)]
        return sum(part) / len(part) if part else -90.0
    a = max(starts, key=lambda t: mean(t, t + length) - (0.5 if t < 2 else 0))
    return [round(a, 3), round(a + length, 3)]


def snap_part(song: Dict[str, Any], a: float, b: float) -> Tuple[float, float]:
    """A chosen part moved onto the bars nearby (so its repeats join on the beat)."""
    bars = song.get("bars") or song.get("beats") or []
    if not bars:
        return a, b
    na = min(bars, key=lambda t: abs(t - a)) if any(abs(t - a) <= 1.0 for t in bars) else a
    nb = min(bars, key=lambda t: abs(t - b)) if any(abs(t - b) <= 1.0 for t in bars) else b
    return (na, nb) if nb - na >= 2.0 else (a, b)


def song_layers(file_id: str, a: float, b: float, total: float, d: Dict[str, Any], song: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[float], str]:
    """The song as Final music layers: the part a..b plays from the start of the video; when it is shorter than the video it
    repeats: each copy fades in on its own layer while the one before fades out (on the beat), like one song going on.
    Returns (layers, the song's beats in the video's time, what was done)."""
    part = b - a
    vol = float(d["song"])
    duck = {"on": True, "by": {"voices": float(d["duck_level"])}} if d["duck"] else None
    beats = [x for x in (song.get("beats") or []) if a <= x < b]
    if part >= total - 0.05:
        layer = {"file": file_id, "volume": vol, "mute": False, "solo": False, "start": round(a, 3),
                 "fade_in": d["song_fade_in"], "fade_out": d["song_fade_out"]}
        if duck:
            layer["duck"] = duck
        return [layer], [x - a for x in beats if x - a <= total], "plays once"
    beat = 60.0 / song["tempo"] if song.get("tempo") else 0.5
    x = min(float(d["crossfade"]), part / 3)
    x = max(beat, round(x / beat) * beat) if beat > 0 else x   # a whole number of beats
    step = part - x
    copies = []
    t = 0.0
    while t < total - 0.05:
        copies.append(t)
        t += step
    grid: List[float] = []
    layers = []
    for lane in (0, 1):
        own = [(k, t0) for k, t0 in enumerate(copies) if k % 2 == lane]
        if not own:
            continue
        parts, vline = [], []
        at = 0.0
        for k, t0 in own:
            t1 = min(total, t0 + part)
            if t0 > at + 0.01:
                parts.append({"end": round(t0, 3), "volume": 1.0, "mute": True})
            parts.append({"end": round(t1, 3) if t1 < total - 0.01 else None, "volume": 1.0, "mute": False, "from": round(a, 3)})
            if k > 0:
                vline += [[round(t0, 3), 0.0], [round(t0 + x, 3), 1.0]]
            else:
                vline += [[0.0, 1.0]]
            if k < len(copies) - 1 and t1 < total - 0.01:
                vline += [[round(t1 - x, 3), 1.0], [round(t1, 3), 0.0]]
            at = t1
        if parts and parts[-1]["end"] is not None:
            parts.append({"end": None, "volume": 1.0, "mute": True})
        layer = {"file": file_id, "volume": vol, "mute": False, "solo": False, "start": round(a, 3), "parts": parts,
                 "vline": vline, "fade_in": d["song_fade_in"] if lane == 0 else 0.0, "fade_out": d["song_fade_out"]}
        if duck:
            layer["duck"] = duck
        layers.append(layer)
    for k, t0 in enumerate(copies):                        # the beats heard: each copy's own beats until the next one is in
        end = copies[k + 1] + x / 2 if k + 1 < len(copies) else total
        grid += [t0 + (bt - a) for bt in beats if t0 + (bt - a) < end and (k == 0 or bt - a >= x / 2)]
    return layers, sorted(grid), f"repeats {len(copies)} times with a {round(x, 1)} s crossfade on the beat"


# ------------------------------------------------------------------------------------------------ helpers
RAT = {"9:16": 9 / 16}


def share(width: int, height: int, scale: float) -> float:
    """How wide the picture is on the 9:16 canvas (1 = exactly the canvas width) at this scale."""
    va, ca = width / max(1, height), RAT["9:16"]
    fit_w = 1.0 if va >= ca else va / ca
    return fit_w * scale


def fit_height(width: int, height: int) -> float:
    """The picture's height share of the canvas at scale 1."""
    va, ca = width / max(1, height), RAT["9:16"]
    return ca / va if va >= ca else 1.0


def letterbox(path: str, a: float, b: float) -> float:
    """How much of the picture's height is real picture (1.0: no black bars), from ffmpeg's crop detector on a few frames."""
    from .core.ffmpeg import get_tools
    from .core.media import probe_media
    info = probe_media(path)
    hs = []
    for k in range(5):
        t = a + (b - a) * (k + 0.5) / 5
        out = subprocess.run([get_tools().ffmpeg, "-v", "info", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "4", "-vf", "cropdetect=24:2:0",
                              "-f", "null", "-"], capture_output=True, text=True, timeout=120).stderr
        m = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", out)
        if m:
            hs.append(int(m[-1][1]))
    if not hs or not info.height:
        return 1.0
    return max(0.3, min(1.0, max(hs) / info.height))


def to_srt(cues: Sequence[Tuple[float, float, str]]) -> str:
    def ts(t: float) -> str:
        ms = int(round(max(0.0, t) * 1000))
        return f"{ms // 3600000:02d}:{ms % 3600000 // 60000:02d}:{ms % 60000 // 1000:02d},{ms % 1000:03d}"
    return "\n".join(f"{i}\n{ts(a)} --> {ts(b)}\n{t}\n" for i, (a, b, t) in enumerate((c for c in cues if c[1] > c[0] and c[2]), 1))


def level(path: str, spans: Sequence[Tuple[float, float]], shift: float = 0.0) -> float:
    """How loud (dB) a sound file is over some spans (its time = the span's time - shift). -90: silent."""
    import numpy as np
    from .analysis import talk
    sq, n = 0.0, 0
    for a, b in spans:
        x = talk.read_audio(path, max(0.0, a - shift), b - a).astype(np.float64)
        sq += float((x ** 2).sum())
        n += len(x)
    return 10 * math.log10(max(1e-9, sq / n)) if n else -90.0


def balance(voices: float, others: Sequence[float], want: float = 9.0) -> Tuple[float, float]:
    """(how far the voices stand above the rest, what the music and song must be multiplied by so they stand ``want`` dB
    above it: never under a third of what you chose). Levels in dB, as they will be mixed."""
    rest = 10 * math.log10(max(1e-9, sum(10 ** (v / 10) for v in others)))
    gap = voices - rest
    if voices < -60 or rest < -60 or gap >= want:
        return gap, 1.0
    return gap, max(0.34, 10 ** ((gap - want) / 20))


def inspect(path: str, seconds: float) -> List[str]:
    """What is wrong with a finished video, by looking and listening to all of it (FFmpeg's own checks): black or frozen
    stretches, silent holes, the wrong loudness, sound and picture of different length. Empty: nothing."""
    from .core.ffmpeg import get_tools
    from .core.media import probe_media
    info = probe_media(path)
    cmd = [get_tools().ffmpeg, "-nostdin", "-hide_banner", "-i", path]
    if info.has_video:
        cmd += ["-vf", "scale=-2:240,blackdetect=d=0.25:pix_th=0.05,freezedetect=n=0.001:d=2.5"]
    if info.has_audio:
        cmd += ["-af", "silencedetect=n=-48dB:d=1.5,ebur128=peak=true"]
    log = subprocess.run(cmd + ["-f", "null", "-"], capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL, timeout=1800).stderr
    out = []
    m = lambda t: f"{int(float(t) // 60)}:{int(float(t) % 60):02d}"
    for a, d in re.findall(r"black_start:([\d.]+).*?black_duration:([\d.]+)", log)[:3]:
        out.append(f"black picture at {m(a)} for {float(d):.1f} s")
    for a in re.findall(r"freeze_start: ([\d.]+)", log)[:3]:
        out.append(f"the picture stands still at {m(a)}")
    for a in re.findall(r"silence_start: (-?[\d.]+)", log)[:3]:
        if float(a) < seconds - 1.6:
            out.append(f"silence at {m(max(0.0, float(a)))}")
    loud = re.findall(r"I:\s+(-?[\d.]+) LUFS", log)
    if loud and info.has_audio and not -16.5 <= float(loud[-1]) <= -11.5:
        out.append(f"loudness {float(loud[-1]):.1f} LUFS (YouTube wants about -14)")
    if abs(info.duration - seconds) > 0.6:
        out.append(f"it is {info.duration:.1f} s long instead of {seconds:.1f} s")
    return out


LOST_MOST = 0.2             # the split is not used when more than this share of the talk is missing from the voices
STEPS = (("load", "Load the approved version", 0.01), ("copy", "Read its pictures", 0.03), ("picture", "Picture check", 0.03), ("join", "Join the scenes again", 0.001),
         ("subjects", "Find who to follow", 0.08), ("talkers", "Who is talking", 0.08), ("track", "The camera: still, pan, follow", 0.01),
         ("framing", "Make sense: framing", 0.01), ("cuts", "Make sense: across cuts", 0.01), ("layout", "Layout", 0.01), ("look", "Look", 0.01),
         ("sound", "Voices, music and effects apart", 0.45), ("captions", "Captions", 0.06), ("song", "Your song", 0.03),
         ("beats", "Cuts on the beat", 0.02), ("balance", "Make sense: the voices stand out", 0.02), ("mix", "Mix and loudness", 0.01),
         ("check", "Viewer check", 0.01), ("preview", "Quick preview", 0.2), ("inspect", "Watch the preview for mistakes", 0.03))


# ------------------------------------------------------------------------------------------------ the work
class FinalMaker:
    """Runs Automation Final for one approved version. Its state lives in the Automation run (run['finals'][version])."""

    def __init__(self, runs: Any, render: Callable[[str, bool], str]):
        self.runs = runs
        self.state = runs.state
        self.render = render
        self.defaults = Defaults(runs.folder)
        self._lock = threading.Lock()
        self._cancel: Dict[str, threading.Event] = {}

    # -- the record (inside the run)
    def _get(self, rid: str, vid: str) -> Dict[str, Any]:
        return dict((self.runs.load(rid).get("finals") or {}).get(vid) or {})

    def _put(self, rid: str, vid: str, **fields: Any) -> Dict[str, Any]:
        with self.runs._file_lock:
            d = self.runs.load(rid)
            fin = dict(d.get("finals") or {})
            rec = dict(fin.get(vid) or {})
            rec.update(fields)
            fin[vid] = rec
            d["finals"] = fin
            self.runs._write(d, must=fields.get("_must", True))
            return rec

    def _step(self, rid: str, vid: str, key: str, **fields: Any) -> None:
        with self.runs._file_lock:
            rec = self._get(rid, vid)
            for s in rec.get("steps") or []:
                if s["key"] == key:
                    s.update(fields)
            self._put(rid, vid, steps=rec.get("steps") or [], _must="state" in fields)

    def _tick(self, rid: str, vid: str, key: str) -> Callable[[float], None]:
        last = [0.0]

        def tick(f: float) -> None:
            now = time.time()
            if now - last[0] >= 0.5 or f >= 1:
                last[0] = now
                self._step(rid, vid, key, progress=round(max(0.0, min(1.0, f)), 4))
        return tick

    # -- actions
    def start(self, rid: str, vid: str, song: Optional[str] = None, part: Optional[Sequence[float]] = None) -> Dict[str, Any]:
        d = self.runs.load(rid)
        if not any(vid in (s.get("versions") or []) for s in d.get("shorts") or []):
            raise EditForgeError("That version is not part of this automation.", "")
        cur = self._get(rid, vid)
        if cur.get("state") in ("running", "waiting"):
            raise EditForgeError("This one is already being made.", "Wait for it, or press Stop.")
        if song:
            self.state.resolve_input(song)
        dflt = self.defaults.current()
        rec = {"state": "waiting", "song": song or "", "part": list(part)[:2] if part else None, "defaults": dflt, "error": "",
               "started": 0, "steps": [{"key": k, "name": n, "weight": w, "state": "waiting", "progress": 0.0, "note": ""} for k, n, w in STEPS],
               "project": cur.get("project") or "", "preview": "", "render": "", "checks": []}
        self._put(rid, vid, **rec)
        ev = threading.Event()
        self._cancel[rid + vid] = ev
        threading.Thread(target=self._run, args=(rid, vid, ev), name="editforge-final", daemon=True).start()
        return self._get(rid, vid)

    def stop(self, rid: str, vid: str) -> Dict[str, Any]:
        ev = self._cancel.get(rid + vid)
        if ev:
            ev.set()
        rec = self._get(rid, vid)
        if rec.get("state") in ("running", "waiting"):
            rec = self._put(rid, vid, state="stopped", error="Stopped by you.")
        return rec

    def approve(self, rid: str, vid: str) -> Dict[str, Any]:
        """The full render of the Final project (as it is now: with any change you made by hand)."""
        rec = self._get(rid, vid)
        if rec.get("state") not in ("ready", "rendered") or not rec.get("project"):
            raise EditForgeError("It is not ready to render yet.", "")
        jid = self.render(rec["project"], False)
        return self._put(rid, vid, state="rendered", render=jid, approved=time.time())

    def progress(self, rec: Dict[str, Any]) -> Tuple[float, Optional[float]]:
        steps = rec.get("steps") or []
        tot = sum(float(s.get("weight") or 0.05) for s in steps) or 1.0
        done = sum(float(s.get("weight") or 0.05) * (1.0 if s.get("state") == "done" else float(s.get("progress") or 0) if s.get("state") == "running" else 0.0)
                   for s in steps)
        f = done / tot
        if rec.get("state") != "running" or not rec.get("started"):
            return f, None
        spent = time.time() - float(rec["started"])
        return f, (None if f < 0.03 or spent < 4 else max(0.0, spent * (1 - f) / f))

    def _run(self, rid: str, vid: str, cancel: threading.Event) -> None:
        with self.runs._lock:                             # one automation at a time: each uses the whole computer
            if not cancel.is_set():
                self._put(rid, vid, state="running", started=time.time())
                self._run_now(rid, vid, cancel)
        if self._cancel.get(rid + vid) is cancel:
            self._cancel.pop(rid + vid, None)

    def _run_now(self, rid: str, vid: str, cancel: threading.Event) -> None:
        try:
            self._work(rid, vid, cancel)
            if not cancel.is_set():
                self._put(rid, vid, state="ready", ended=time.time())
        except Exception as exc:  # noqa: BLE001 - shown, never hidden
            if cancel.is_set():
                return
            rec = self._get(rid, vid)
            cur = next((s["key"] for s in rec.get("steps") or [] if s["state"] == "running"), "load")
            msg = (exc.message + ((" " + exc.fix) if getattr(exc, "fix", "") else "")) if isinstance(exc, EditForgeError) else "Something went wrong: " + str(exc)[:200]
            self._step(rid, vid, cur, state="failed", note=msg[:300])
            self._put(rid, vid, state="failed", error=msg, ended=time.time(),
                      **({} if isinstance(exc, EditForgeError) else {"trace": traceback.format_exc()[-2000:]}))

    def _to_trash(self, pid: str) -> None:
        from .core.cache import atomic_write_json
        st = self.state
        try:
            with st._task_lock:
                p = st.load_project(pid)
                if not p.get("trashed"):
                    p["trashed"] = time.time()
                    p.pop("auto", None)
                    atomic_write_json(st.project_path(pid), p)
        except EditForgeError:
            pass

    def _check(self, cancel: threading.Event) -> None:
        if cancel.is_set():
            raise EditForgeError("Stopped.", "")

    def _work(self, rid: str, vid: str, cancel: threading.Event) -> None:
        try:
            self._work_inside(rid, vid, cancel)
        finally:
            shutil.rmtree(self.runs.folder / "work" / f"final-{vid}", ignore_errors=True)

    def _cuts_of(self, rid: str, vid: str) -> List[float]:
        """The movie's shot changes in this short, as Edit found them ([]: an older automation)."""
        for s in self.runs.load(rid).get("shorts") or []:
            if vid in (s.get("versions") or []):
                return [float(c) for c in s.get("cuts") or []]
        return []

    def _work_inside(self, rid: str, vid: str, cancel: threading.Event) -> None:
        from . import automation as A, autoread as R
        from .analysis import camera, scan, speaker as speaker_mod, talk, words as words_mod, subjects as SU
        from .core.media import probe_media
        st = self.state
        rec = self._get(rid, vid)
        D = clean_defaults(rec.get("defaults"))

        # 1. load: the approved version, as a Final project (made once; a new run starts it again from the version)
        self._step(rid, vid, "load", state="running")
        ver = st.load_project(vid)
        src = st.resolve_input(ver["source"])
        info = probe_media(src)
        if not info.has_video:
            raise EditForgeError("This version has no picture.", "")
        from .automation import cuts_mark
        self._put(rid, vid, cuts=cuts_mark(ver))
        proj = project_mod.clean_project(ver, info.duration)
        pieces = [p for p in proj["pieces"] if not p["off"]]
        if not pieces:
            raise EditForgeError("This version has no sections left.", "Open it in Edit.")
        before = rec.get("project")                        # made before (and maybe changed by you): it goes to the trash, never over it
        name = f"{ver.get('name') or 'Short'} - Final"[:80]
        a0, b0 = min(p["start"] for p in pieces), max(p["end"] for p in pieces)
        self._step(rid, vid, "load", state="done", progress=1.0, note=f"{len(pieces)} sections, {round(sum((p['end'] - p['start']) / p['speed'] for p in pieces), 1)} s.")
        self._check(cancel)

        # 1b. a small working copy of the part it uses: every picture step looks at that (a 4K movie is read once)
        self._step(rid, vid, "copy", state="running")
        tick = self._tick(rid, vid, "copy")
        folder = self.runs.folder / "work" / f"final-{vid}"
        work = scan.work_copy(src, a0, b0, folder / "part.mp4", cancel, tick)
        off = work.offset
        self._step(rid, vid, "copy", state="done", progress=1.0, note=f"{round(b0 - a0)} s of the movie, read once for every step that looks.")
        self._check(cancel)

        # 2. picture check: black / flash frames at the cuts, black bars, dark shots
        self._step(rid, vid, "picture", state="running")
        tick = self._tick(rid, vid, "picture")
        raw = A.read_part(work.path, a0 - off, b0 - a0, cancel, lambda s: tick(0.8 * s / max(0.1, b0 - a0)))
        feats = A.PartFeatures(raw.fps, raw.thumbs, raw.hist, a0) if raw is not None else None
        bright = lambda x, y: float(feats.thumbs[feats.at(x):max(feats.at(x) + 1, feats.at(y))].mean()) / 255.0 if feats is not None else 0.5
        trimmed = 0
        for p in pieces:                                   # a black or flash frame right at a cut: the cut moves past it
            for side in ("start", "end"):
                for _ in range(4):
                    if p["end"] - p["start"] < 0.6:
                        break
                    t = p["start"] if side == "start" else p["end"] - 1 / 12
                    if bright(t, t + 1 / 12) >= 0.04:
                        break
                    if side == "start":
                        p["start"] = round(p["start"] + 1 / 12, 4)
                    else:
                        p["end"] = round(p["end"] - 1 / 12, 4)
                    trimmed += 1
        real = letterbox(work.path, a0 - off, b0 - off)
        # the edit is one long video again: pieces of the same shot are one scene, whatever small cuts are in it
        cuts = self._cuts_of(rid, vid) or ([t for t, _k in A.part_cuts(feats)] if feats is not None else [])
        scenes = camera.joined(pieces, cuts)
        spans = [(pieces[g[0]]["start"], pieces[g[-1]]["end"]) for g in scenes]
        one = [bright(p["start"], p["end"]) for p in pieces]
        levels = list(one)
        for g in scenes:                                   # one scene, one brightness
            size = sum(pieces[i]["end"] - pieces[i]["start"] for i in g) or 1.0
            same = sum(one[i] * (pieces[i]["end"] - pieces[i]["start"]) for i in g) / size
            for i in g:
                levels[i] = same
        tick(1.0)
        dark = sum(1 for v in levels if v < 0.2)
        self._step(rid, vid, "picture", state="done", progress=1.0,
                   note=(f"{trimmed} black frame(s) at cuts trimmed. " if trimmed else "No black frames at the cuts. ")
                        + (f"Black bars: the picture is {round(real * 100)} % of the height (kept out of the strip). " if real < 0.97 else "No black bars. ")
                        + (f"{dark} dark shot(s)." if dark else ""))
        self._check(cancel)
        small = len(pieces) - len(scenes)
        self._step(rid, vid, "join", state="done", progress=1.0,
                   note=f"{len(pieces)} pieces put back together as {len(scenes)} scenes" + (f": {small} cuts lie inside a scene, and the camera goes on through them." if small else "."))

        # 3. find who to follow: people and things, a few times a second
        self._step(rid, vid, "subjects", state="running")
        tick = self._tick(rid, vid, "subjects")
        samples: Dict[float, Any] = {}
        said = ""
        looked: List[Tuple[float, float]] = []             # the pieces, and the short gaps inside a scene (long gaps are never seen)
        for g in scenes:
            for n, i in enumerate(g):
                x, y = pieces[i]["start"], pieces[i]["end"]
                if n and x - looked[-1][1] <= 1.0:
                    looked[-1] = (looked[-1][0], y)
                else:
                    looked.append((x, y))
        if D["track"]:
            try:
                if not SU.ready(st.home):
                    SU.download(st.home, lambda f: tick(0.2 * f))
                got = SU.Finder(st.home / "subjects", st.home).find(work.path, f"{st.fingerprint(src)}-w{int(off * 1000)}",
                                                                   [(x - off, y - off) for x, y in looked], info.width, info.height,
                                                                   progress=lambda f: tick(0.2 + 0.8 * f), cancel=cancel)
                samples = {round(t + off, 4): v for t, v in got.items()}
            except Exception as exc:  # noqa: BLE001 - no model, no internet: the middle is shown, and said so
                self._check(cancel)
                said = "The person finder could not run (" + (getattr(exc, "message", None) or str(exc))[:80] + "). "
        found = sum(1 for p in pieces if any(p["start"] - 0.4 <= t <= p["end"] + 0.4 and samples[t] for t in samples))
        self._step(rid, vid, "subjects", state="done", progress=1.0, warn=bool(said),
                   note=said + (f"Someone or something to follow in {found} of {len(pieces)} sections." if D["track"] else "Tracking is off in your defaults."))
        self._check(cancel)

        # 3b. who is talking: lips against the voices (alone, when the sound was split in Edit)
        self._step(rid, vid, "talkers", state="running")
        tick = self._tick(rid, vid, "talkers")
        talkers: Dict[int, Any] = {}
        said = ""
        if D["track"] and info.has_audio:
            try:
                if speaker_mod.available():
                    hit = st.splitter.store.find(st.fingerprint(src), a0, b0)
                    lis = talk.Listener()
                    for k, (x, y) in enumerate(spans):
                        self._check(cancel)
                        if y - x >= 0.5:
                            pr = lis.probs(talk.read_audio(src, x, y - x))
                            if hit and not (len(pr) and max(pr) > 0.5):
                                pr = lis.probs(talk.read_audio(hit["files"]["voices"], x - float(hit["start"]), y - x))
                            if len(pr) and max(pr) > 0.5:
                                tk = speaker_mod.find(work.path, x - off, y - off, [], cancel, sound=src, sound_shift=off,
                                                      voices=(hit["files"]["voices"], off - float(hit["start"])) if hit else None)
                                if tk is not None and any(v >= 0 for v in tk.talker):
                                    tk.start += off
                                    talkers[k] = tk
                        tick((k + 1) / len(spans))
                else:
                    said = "The face finder is not on this computer. "
            except Exception as exc:  # noqa: BLE001 - said in the note
                self._check(cancel)
                said = "Who is talking could not run (" + (getattr(exc, "message", None) or str(exc))[:80] + "). "
        self._step(rid, vid, "talkers", state="done", progress=1.0, warn=bool(said),
                   note=said + f"Someone is seen talking in {len(talkers)} of {len(scenes)} scenes.")
        self._check(cancel)

        # 4-7. tracking, framing, across cuts, layout
        fh = fit_height(info.width, info.height)
        scale = round(max(1.0, D["strip"] / (fh * real)), 4)          # the strip filled (the black bars kept out of it)
        frame = project_mod.clean_frame({"ratio": "9:16", "bg": "blur", "blur": D["blur"], "scale": scale,
                                         "mask": {"shape": "strip", "x": 0.5, "y": D["strip_y"], "w": 1.0, "h": D["strip"], "feather": D["feather"]}})
        shw = share(info.width, info.height, scale)
        lim = max(0.0, shw - 1)
        # 4. the camera, planned once for every scene: one way of moving for each look (still, pan or follow); from face to face it cuts
        self._step(rid, vid, "track", state="running")
        plans: List[Tuple[List[Tuple[float, float]], List[str]]] = []
        ways: Dict[str, int] = {}
        for k, (x, y) in enumerate(spans):
            other = SU.range_path(samples, x, y, [], D["follow_who"], D["follow_feel"], D["follow_room"]) if samples else []
            pts, how = camera.plan(x, y, 1.0 / shw, talkers.get(k), other) if D["track"] and lim > 0 else ([], [])
            plans.append((pts, how))
            for w in how:
                ways[w] = ways.get(w, 0) + 1
        jumps = sum(max(0, len(h) - 1) for _p, h in plans)
        self._step(rid, vid, "track", state="done", progress=1.0,
                   note=(f"{ways.get('still', 0)} looks held still, {ways.get('pan', 0)} smooth pans, {ways.get('follow', 0)} followed; "
                         f"{len(talkers)} scenes look at the face that is talking" + (f", {jumps} cuts from one face to another." if jumps else ".")) if ways else
                   "The middle is shown.")

        # 5. framing makes sense: two people who talk over each other are shown together, wider
        self._step(rid, vid, "framing", state="running")
        tracked = wide = middle = 0
        for k, (g, (x0, y0), (path, how)) in enumerate(zip(scenes, spans, plans)):
            own_scale = scale
            if len(how) >= 3 and k in talkers and (y0 - x0) / len(how) < 1.6:      # back and forth too fast to cut between
                xs = [c for _t, c in path]
                spread = max(xs) - min(xs) + 0.5 / shw
                if spread < 0.95:
                    own_scale = round(max(1.0 / share(info.width, info.height, 1.0), scale * 0.62, scale * min(1.0, 1.0 / (spread * shw))), 4)
                    mid = (max(xs) + min(xs)) / 2
                    path = [(x0, mid), (y0, mid)]
                    wide += len(g)
            own_shw = share(info.width, info.height, own_scale)
            lm = max(0.0, own_shw - 1)
            for i in g:                                    # every piece takes its own part of its scene's camera
                p = pieces[i]
                place: Dict[str, Any] = {"x": 0.0, "y": 0.0, "scale": own_scale, "rotate": 0.0}
                if path:
                    pts = [[t, round(max(-lm, min(lm, -(cx - 0.5) * own_shw * 2)), 5), 0.0] for t, cx in camera.part(path, p["start"], p["end"])]
                    place["track"] = {"path": pts, "found": 1, "axes": "x", "auto": True, "base": 0.0}
                    tracked += 1
                else:
                    middle += 1
                p["place"] = place
        self._step(rid, vid, "framing", state="done", progress=1.0,
                   note=f"{tracked} sections framed on someone or something, {wide} shown wider so two people fit, {middle} with nothing to follow (the middle).")
        self._step(rid, vid, "cuts", state="running")
        held = 0
        for prev, p in zip(pieces, pieces[1:]):            # the same shot going on, or a cut inside one scene: no small jump
            ta, tb = (prev.get("place") or {}).get("track"), (p.get("place") or {}).get("track")
            if not ta or not tb:
                continue
            same_scene = abs(p["start"] - prev["end"]) < 3.0
            jump = tb["path"][0][1] - ta["path"][-1][1]
            if same_scene and 0.0 < abs(jump) < 0.06:
                tb["path"] = [[q[0], round(q[1] - jump, 5), q[2]] for q in tb["path"]]
                held += 1
        self._step(rid, vid, "cuts", state="done", progress=1.0, note=f"The window held still across {held} cut(s) where it would have jumped a little.")
        self._step(rid, vid, "layout", state="running")
        crop_px = info.width / max(1e-6, shw)
        self._step(rid, vid, "layout", state="done", progress=1.0,
                   note=f"9:16, blurred background, sharp strip {round(D['strip'] * 100)} % high; the picture is shown {round(scale, 2)}× "
                        f"({int(crop_px)} of {info.width} pixels wide are seen)" + (" — the picture may look soft: a sharper copy of the movie helps." if crop_px < 540 else "."))
        self._check(cancel)

        # 8. look: dark shots lifted, brightness evened from shot to shot
        self._step(rid, vid, "look", state="running")
        lifted = evened = 0
        med = sorted(levels)[len(levels) // 2] if levels else 0.4
        for p, v in zip(pieces, levels):
            c = dict(p.get("color") or {})
            add = 0.0
            if D["lift_dark"] and v < 0.2:
                add += min(0.12, (0.28 - v) * 0.6)
                lifted += 1
            if D["even_look"] and abs(v - med) > 0.08:
                add += max(-0.05, min(0.05, (med - v) * 0.3))
                evened += 1
            if abs(add) > 0.005:
                c["brightness"] = round(max(-1.0, min(1.0, float(c.get("brightness") or 0.0) + add)), 3)
                p["color"] = c
        self._step(rid, vid, "look", state="done", progress=1.0, note=f"{lifted} dark shot(s) lifted, {evened} evened out.")
        self._check(cancel)

        # 9. sound: split, clean voices, your levels
        self._step(rid, vid, "sound", state="running")
        tick = self._tick(rid, vid, "sound")
        split_id, sound_note = "", ""
        if D["split"] and info.has_audio:
            try:
                job = st.splitter.start(src, a0, b0, "fast")
                while job.get("state") in ("downloading", "running"):
                    if cancel.is_set():
                        st.splitter.cancel()
                        raise EditForgeError("Stopped.", "")
                    tick(float(job.get("progress") or 0) * 0.99)
                    time.sleep(1.0)
                    job = st.splitter.status()
                if job.get("state") in ("ready", "done") or job.get("id"):
                    hit = st.splitter.store.find(st.fingerprint(src), a0, b0)
                    split_id = (hit or {}).get("id") or job.get("id") or ""
                if not split_id:
                    sound_note = "The sound could not be split (" + str(job.get("error") or "")[:80] + "): the original sound is used. "
            except EditForgeError:
                raise
            except Exception as exc:  # noqa: BLE001
                sound_note = "The sound could not be split (" + str(exc)[:80] + "): the original sound is used. "
        lost_note = ""
        if split_id:                                       # an old or noisy sound: the splitter takes part of the talk for noise
            hit = st.splitter.store.resolve(split_id)
            lost = R.lost_talk(src, hit["files"]["voices"], float(hit["start"]), [(p["start"], p["end"]) for p in pieces])
            if lost > LOST_MOST:
                split_id = ""
                lost_note = (f"Splitting this sound loses {round(100 * lost)} % of the talk (old or noisy sound), so the movie's own sound is used: "
                             "every word stays, and its music cannot be lowered. ")
        self._step(rid, vid, "sound", state="done", progress=1.0, warn=bool(lost_note),
                   note=sound_note + lost_note + (f"Split into voices, music, effects: voices {int(D['voices'] * 100)} %, effects {int(D['effects'] * 100)} %, "
                                      f"the movie's music {int(D['movie_music'] * 100)} %; voices cleaned ({D['noise']} noise removal)." if split_id else
                                      ("No sound." if not info.has_audio else "")))
        self._check(cancel)

        # 10. captions: the words said, small and clean, under the strip (heard in the voices alone when the sound was split)
        self._step(rid, vid, "captions", state="running")
        cap_id, cap_note, cap_warn = "off", "Captions are off in your defaults.", False
        if D["captions"]:
            movie, parts = self.runs._origin(ver["source"])
            hit = st.splitter.store.find(st.fingerprint(src), a0, b0)
            q = {"stems": {"start": float(hit["start"]), "files": hit["files"]}} if hit else {}
            lines, how, bad = [], "", ""
            try:
                lines, how = words_mod.get_lines(src, a0, b0, movie=movie, parts=parts, cache_dir=self.runs.folder / "cache",
                                                 whisper=R.whisper_for(q, cancel), fingerprint=st.fingerprint)
            except Exception as exc:  # noqa: BLE001 - said in the note
                self._check(cancel)
                bad = (getattr(exc, "message", None) or str(exc))[:120]
            kept_lines = words_mod.still_said(lines, [(p["start"], p["end"]) for p in pieces])
            cues = [c for l in kept_lines for c in words_mod.chunks(l)]
            if cues:
                f = self.runs.folder / "captions" / f"{vid}.srt"
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(to_srt(cues), encoding="utf-8")
                cap_id = st.link_file(str(f))
                cap_note = f"{len(kept_lines)} lines ({how}), shown a few words at a time."
            else:
                from .analysis.speech import whisper_available
                deaf = not bad and not whisper_available()           # never called "nothing is said"
                cap_note = (f"The words could not be read ({bad}): no captions." if bad else
                            "Speech to text is not on this computer and the movie has no subtitles: no captions." if deaf else
                            "Nothing understandable is said: no captions.")
                cap_warn = bool(bad or deaf)
        self._step(rid, vid, "captions", state="done", progress=1.0, note=cap_note, warn=cap_warn)
        self._check(cancel)

        total = sum((p["end"] - p["start"]) / p["speed"] for p in pieces)
        # 11. the song
        self._step(rid, vid, "song", state="running")
        layers: List[Dict[str, Any]] = []
        grid: List[float] = []
        song_note = "No song chosen."
        if rec.get("song"):
            spath = st.resolve_input(rec["song"])
            si = song_info(spath, total)
            a, b = (float(rec["part"][0]), float(rec["part"][1])) if rec.get("part") else tuple(si["suggest"])
            a, b = snap_part(si, max(0.0, a), min(si["duration"], b))
            layers, grid, how = song_layers(rec["song"], a, b, total, D, si)
            m = lambda t: f"{int(t // 60)}:{int(t % 60):02d}"
            song_note = f"{Path(spath).name}: {m(a)}–{m(b)} ({si['tempo']} BPM), {how}, at {int(D['song'] * 100)} %."
        self._step(rid, vid, "song", state="done", progress=1.0, note=song_note)
        self._check(cancel)

        # 12. cuts on the beat (never in the middle of a word)
        self._step(rid, vid, "beats", state="running")
        moved = kept_still = 0
        if grid and D["beats"] and len(pieces) > 1:
            lis = talk.Listener() if info.has_audio else None
            at = 0.0
            for i, p in enumerate(pieces[:-1]):
                at += (p["end"] - p["start"]) / p["speed"]
                near = min(grid, key=lambda g: abs(g - at))
                delta = near - at
                if abs(delta) < 0.02 or abs(delta) > D["beat_reach"]:
                    continue
                talking = False
                if lis is not None:
                    w = talk.read_audio(src, max(0.0, p["end"] - 0.3), 0.6)
                    pr = lis.probs(w) if len(w) else []
                    talking = any(v > 0.5 for v in pr)
                new_end = p["end"] + delta * p["speed"]
                clash = any(q is not p and q["start"] < new_end and q["end"] > p["end"] for q in pieces) if delta > 0 else False
                nxt = pieces[i + 1]                        # two pieces that would touch are one: never longer than the rule
                shut = delta > 0 and nxt["start"] >= p["end"] - 1e-6 and nxt["start"] - new_end < 0.06 and nxt["start"] - p["end"] > 0.02
                if talking or clash or shut or new_end - p["start"] < 0.4 or new_end > info.duration or (delta > 0 and new_end - p["start"] > 3.0):
                    kept_still += 1
                    continue
                p["end"] = round(new_end, 4)
                at += delta
                moved += 1
        self._step(rid, vid, "beats", state="done", progress=1.0,
                   note=(f"{moved} cut(s) moved onto the beat; {kept_still} left where they are (a word or the next shot was in the way)." if grid else
                         "No song: the cuts stay where they are." if not rec.get("song") else "Cuts on the beat are off in your defaults."))
        self._check(cancel)

        # 12b. the voices stand out: measured while people talk, as it will be mixed
        self._step(rid, vid, "balance", state="running")
        less = 1.0
        bal = "No split sound: nothing to weigh."
        if split_id:
            hit = st.splitter.store.resolve(split_id)
            zero = float(hit["start"])
            lis = talk.Listener()
            spoken: List[Tuple[float, float]] = []
            for p in pieces:
                for x, y in R.speech_in(lis, hit["files"]["voices"], zero, p["start"], p["end"]):
                    spoken.append((x, y))
            db = lambda g: 20 * math.log10(max(1e-4, g))
            if sum(y - x for x, y in spoken) >= 2.0:
                v = level(hit["files"]["voices"], spoken, zero) + db(D["voices"])
                rest = [level(hit["files"]["music"], spoken, zero) + db(D["movie_music"])]
                if layers and rec.get("song"):
                    a_ = float(layers[0]["start"])
                    rest.append(level(st.resolve_input(rec["song"]), [(a_, a_ + 30.0)]) + db(D["song"]))
                gap, less = balance(v, rest)
                bal = (f"Voices stand {gap:.0f} dB above the music: clear." if less >= 0.999 else
                       f"Voices stood only {gap:.0f} dB above the music, so the music was lowered to {round(less * 100)} % of your level.")
            else:
                bal = "Almost nobody talks: your levels are used."
        self._step(rid, vid, "balance", state="done", progress=1.0, note=bal)
        self._check(cancel)

        # 13. mix and loudness: everything into the Final project
        self._step(rid, vid, "mix", state="running")
        total = sum((p["end"] - p["start"]) / p["speed"] for p in pieces)
        if layers and rec.get("song"):                     # the song fitted to the length after the beat moves
            si = song_info(st.resolve_input(rec["song"]), total)
            a, b = (float(rec["part"][0]), float(rec["part"][1])) if rec.get("part") else tuple(si["suggest"])
            a, b = snap_part(si, max(0.0, a), min(si["duration"], b))
            layers, _g, _h = song_layers(rec["song"], a, b, total, dict(D, song=round(D["song"] * less, 3)), si)
        settings = dict(proj["settings"])
        settings.update({"frame": frame, "shape": "original", "follow_who": D["follow_who"], "follow_feel": D["follow_feel"],
                         "follow_room": D["follow_room"], "made_for": "youtube", "loudness_step": 0, "layers": layers,
                         "captions": cap_id, "caption_style": D["caption_style"], "caption_size": D["caption_size"],
                         "caption_position": "bottom", "caption_height": D["caption_height"], "noise": D["noise"],
                         "voice_boost": D["voice_boost"], "duck": bool(D["duck"])})
        if split_id:
            settings.update({"mix_split": split_id, "mix_voices": D["voices"], "mix_effects": D["effects"], "mix_music": round(D["movie_music"] * less, 3)})
        body = {"name": name, "source": ver["source"], "pieces": [dict(p) for p in pieces], "settings": settings, "texts": ver.get("texts") or [],
                "stage": "final", "parent": vid, "version": ver.get("version") or "", "auto_final": rid}
        pid = st.save_project(uuid.uuid4().hex[:12], body)["id"]
        self.runs._mark(pid, rid)
        self._put(rid, vid, project=pid)
        if before:
            self._to_trash(before)
        self._step(rid, vid, "mix", state="done", progress=1.0,
                   note=f"Loudness for YouTube (-14 LUFS, peaks under -1.5 dB). Song lowered while people talk: {'on' if D['duck'] else 'off'}.")
        self._check(cancel)

        # 14. viewer check
        self._step(rid, vid, "check", state="running")
        notes = []
        if middle > len(pieces) / 2 and D["track"]:
            notes.append(f"{middle} of {len(pieces)} sections had nothing to follow (shown in the middle)")
        if crop_px < 540:
            notes.append("the picture is enlarged a lot (it may look soft)")
        if cap_id == "off" and D["captions"]:
            notes.append("no captions (no words were found)")
        if lost_note:
            notes.append("the movie's own sound is used (splitting it lost words), so its music is not lowered")
        elif D["split"] and info.has_audio and not split_id:
            notes.append("the sound was not split (the movie's music is not lowered)")
        if rec.get("song") and not layers:
            notes.append("the song could not be placed")
        if total < 60 or total > 140:
            notes.append(f"{int(total)} s long (a short is best 1:30–1:40)")
        first = pieces[0]
        if not (first.get("place") or {}).get("track") and D["track"]:
            notes.append("the first seconds have nothing to follow")
        self._put(rid, vid, checks=notes)
        self._step(rid, vid, "check", state="done", progress=1.0,
                   note="All good." if not notes else "Check: " + "; ".join(notes) + ".")
        self._check(cancel)

        # 15. quick preview (small and fast, to watch before you approve)
        self._step(rid, vid, "preview", state="running")
        tick = self._tick(rid, vid, "preview")
        jid = self.render(pid, True)
        self._put(rid, vid, preview=jid)
        while True:
            if cancel.is_set():
                try:
                    st.manager.cancel(jid)
                except Exception:  # noqa: BLE001
                    pass
                raise EditForgeError("Stopped.", "")
            job = st.store.get(jid) or {}
            stt = str(job.get("status") or job.get("state") or "")
            tick(float(job.get("progress") or 0))
            if stt in ("done", "finished", "complete", "completed"):
                break
            if stt in ("failed", "error", "cancelled", "canceled"):
                raise EditForgeError("The preview could not be made: " + str(job.get("error") or job.get("message") or "")[:200], "Open it in Final to see why.")
            time.sleep(1.0)
        self._step(rid, vid, "preview", state="done", progress=1.0, note="Watch it, change anything in Final, then press Approve.")
        self._check(cancel)

        # 16. the preview is watched and listened to by the computer, from start to end
        self._step(rid, vid, "inspect", state="running")
        try:
            wrong = inspect(str((st.store.get(jid) or {}).get("output_path") or ""), total)
            say = "Nothing wrong: no black or frozen picture, no silent hole, the right loudness and length." if not wrong else "Look at: " + "; ".join(wrong) + "."
        except Exception as exc:  # noqa: BLE001 - said in the note
            wrong, say = [], "The preview could not be checked (" + (getattr(exc, "message", None) or str(exc))[:100] + ")."
        self._put(rid, vid, checks=notes + wrong)
        self._step(rid, vid, "inspect", state="done", progress=1.0, warn=bool(wrong), note=say)
