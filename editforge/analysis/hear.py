"""Hear what happens: what kind of sound is heard, every 0.48 s (YAMNet, Google's AudioSet sound classifier, which ships
inside the app: models/yamnet.onnx).

Loudness alone cannot tell a gunshot from a door, or a tense silence from an empty one. YAMNet names the sound: speech,
music, a gunshot, an explosion, a scream, a crash, a punch, laughter, crying, silence, the hum of a room. The
groups below are what an editor listens for:

    talk      people talking, shouting, whispering
    action    gunshots, explosions, crashes, hits, screams, roars, skids, sirens (something happens)
    feeling   laughter, crying, gasps, sighs, groans (a reaction: emotion, Murch's first rule)
    music     the film's score
    empty     silence and room tone / wind / rain alone (nothing happens)
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

SR = 16000
HOP = 0.48                     # seconds between YAMNet's patches (each covers 0.96 s)
GROUPS: Dict[str, Sequence[str]] = {
    "talk": ("Speech", "Conversation", "Narration, monologue", "Shout", "Bellow", "Yell", "Whispering",
             "Hubbub, speech noise, speech babble"),
    "action": ("Explosion", "Gunshot, gunfire", "Machine gun", "Fusillade", "Artillery fire", "Cap gun", "Burst, pop", "Boom",
               "Bang", "Slam", "Smash, crash", "Breaking", "Shatter", "Glass", "Thump, thud", "Slap, smack", "Whack, thwack",
               "Crack", "Screaming", "Roar", "Growling", "Howl", "Roaring cats (lions, tigers)", "Skidding", "Tire squeal",
               "Siren", "Car alarm", "Vehicle horn, car horn, honking", "Thunder", "Fireworks", "Firecracker", "Chop", "Knock",
               "Helicopter", "Race car, auto racing", "Jet engine", "Engine starting"),
    "feeling": ("Laughter", "Crying, sobbing", "Wail, moan", "Sigh", "Groan", "Gasp"),
    "music": ("Music",),
    "empty": ("Silence", "Inside, small room", "Inside, large room or hall", "Inside, public space", "Outside, urban or manmade",
              "Outside, rural or natural", "Wind", "Wind noise (microphone)", "Rain", "Thunderstorm"),
}


def _models() -> Path:
    return Path(__file__).resolve().parent.parent / "models"


def available() -> bool:
    try:
        import onnxruntime  # noqa: F401
    except ImportError:
        return False
    return (_models() / "yamnet.onnx").is_file()


@lru_cache(maxsize=1)
def _session() -> Any:
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.log_severity_level = 3
    return ort.InferenceSession(str(_models() / "yamnet.onnx"), opts, providers=["CPUExecutionProvider"])


@lru_cache(maxsize=1)
def _labels() -> List[str]:
    return (_models() / "yamnet_labels.txt").read_text(encoding="utf-8").splitlines()


@lru_cache(maxsize=1)
def _mel() -> Any:
    """TensorFlow's linear_to_mel_weight_matrix (HTK mel), 257 FFT bins to 64 bands, 125 to 7500 Hz, as YAMNet was trained."""
    import numpy as np
    mel = lambda f: 1127.0 * np.log1p(np.asarray(f, np.float64) / 700.0)
    freqs = np.linspace(0.0, SR / 2, 257)[1:]
    sm = mel(freqs)[:, None]
    edges = np.linspace(mel(125.0), mel(7500.0), 66)
    lo, mid, hi = edges[:-2], edges[1:-1], edges[2:]
    w = np.maximum(0.0, np.minimum((sm - lo) / (mid - lo), (hi - sm) / (hi - mid)))
    return np.pad(w, [[1, 0], [0, 0]]).astype(np.float32)


def patches(wav: Any) -> Any:
    """YAMNet's input: log-mel patches of 96 frames x 64 bands, one every 0.48 s (features.py of YAMNet)."""
    import numpy as np
    x = np.asarray(wav, np.float32)
    if len(x) < 15600:
        x = np.pad(x, (0, 15600 - len(x)))
    n = 1 + (len(x) - 400) // 160
    idx = np.arange(400)[None, :] + 160 * np.arange(n)[:, None]
    win = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 400)).astype(np.float32)      # periodic Hann
    spec = np.abs(np.fft.rfft(x[idx] * win, 512)).astype(np.float32)
    logmel = np.log(spec @ _mel() + 0.001)
    if len(logmel) < 96:
        logmel = np.pad(logmel, ((0, 96 - len(logmel)), (0, 0)), constant_values=np.log(0.001))
    m = 1 + (len(logmel) - 96) // 48
    pidx = np.arange(96)[None, :] + 48 * np.arange(m)[:, None]
    return logmel[pidx]


@dataclass
class Heard:
    """Group scores (0..1) every HOP seconds from ``start`` (each patch's centre is at start + i*HOP + 0.48)."""
    start: float
    groups: Dict[str, List[float]] = field(default_factory=dict)
    top: List[str] = field(default_factory=list)       # the most likely sound of each patch (its name)

    def at(self, name: str, t: float) -> float:
        g = self.groups.get(name) or []
        if not g:
            return 0.0
        i = int(round((t - self.start - 0.48) / HOP))
        return g[max(0, min(len(g) - 1, i))]

    def mean(self, name: str, a: float, b: float) -> float:
        g = self.groups.get(name) or []
        if not g:
            return 0.0
        i0 = max(0, int((a - self.start - 0.48) / HOP))
        i1 = min(len(g), max(i0 + 1, int(round((b - self.start - 0.48) / HOP)) + 1))
        part = g[i0:i1]
        return sum(part) / len(part) if part else 0.0

    def peak(self, name: str, a: float, b: float) -> float:
        g = self.groups.get(name) or []
        i0 = max(0, int((a - self.start - 0.48) / HOP))
        i1 = min(len(g), max(i0 + 1, int(round((b - self.start - 0.48) / HOP)) + 1))
        return max(g[i0:i1] or [0.0])


def listen(path: str, start: float, end: float, cancel: Optional[threading.Event] = None,
           progress: Optional[Callable[[float], None]] = None) -> Optional[Heard]:
    """What kind of sound is heard in path's start..end (None when the model cannot run here)."""
    if not available():
        return None
    import numpy as np
    from .talk import read_audio
    sess, labels = _session(), _labels()
    groups_idx = {g: [labels.index(n) for n in names if n in labels] for g, names in GROUPS.items()}
    out = Heard(start=start, groups={g: [] for g in GROUPS})
    block = 60.0                                     # read a minute at a time (memory stays small)
    parts = []
    t = start
    while t < end - 0.05:
        n = min(block, end - t)
        want = max(1, int(round(n / HOP)))
        parts.append((t, n, want))
        t += want * HOP

    def hear(part: Tuple[float, float, int]) -> Any:
        at, n, want = part
        if cancel is not None and cancel.is_set():
            return None
        wav = read_audio(path, at, n + 0.48)            # a little extra so the last patch is whole
        return sess.run(None, {"patches": patches(wav)[:want].astype(np.float32)})[0]

    from ..core.pool import in_order
    for (at, n, want), scores in zip(parts, in_order(hear, parts)):       # (each minute is heard by itself: several at a time)
        if scores is None:
            return None
        for g, idx in groups_idx.items():
            out.groups[g] += [round(float(v), 4) for v in (scores[:, idx].max(axis=1) if idx else np.zeros(len(scores)))]
        out.top += [labels[int(i)] for i in scores.argmax(axis=1)]
        if progress:
            progress(min(1.0, (at + want * HOP - start) / max(0.1, end - start)))
    return out
