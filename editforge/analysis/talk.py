"""Finish the sentences: where talking starts and stops near the ends of the sections, so a section cut in the middle of
a sentence can be made just long enough to finish it (or start a little earlier).

The listening is done by Silero VAD (MIT License, Silero Team), a 2 MB model that ships inside the app
(``editforge/models/silero_vad.onnx``) and runs on this computer: no internet, no outside service.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..core.errors import FeatureUnavailable, MediaError
from ..core.ffmpeg import get_tools

MODEL = Path(__file__).resolve().parents[1] / "models" / "silero_vad.onnx"
SR = 16000
CHUNK = 512                     # 32 ms a step, as the model wants at 16 kHz
CONTEXT = 64                    # the last samples of the step before go in front of each step (as the model was made)
STEP = CHUNK / SR
ON, OFF = 0.5, 0.35             # talking from 0.5; quiet below 0.35 (a gap, so a soft syllable does not count as a stop)
PAUSE = 0.30                    # a stop is at least this long a quiet
PRE = 0.6                       # the model listens this long before the place it is asked about (it needs to settle)
PAD_END, PAD_START = 0.12, 0.08


class Listener:
    """The Silero model, one session (it is small: about 10 MB of memory)."""

    def __init__(self, path: Optional[str] = None):
        try:
            import numpy as np
            import onnxruntime as ort
        except ImportError as exc:  # pragma: no cover - both ship with the app
            raise FeatureUnavailable("Finish the sentences needs numpy and onnxruntime.", "Install the app again.") from exc
        p = Path(path) if path else MODEL
        if not p.is_file():
            raise FeatureUnavailable("The speech model is missing from the app (silero_vad.onnx).", "Install the app again.")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads, opts.inter_op_num_threads = 1, 1
        opts.log_severity_level = 3
        self.np = np
        self.sess = ort.InferenceSession(str(p), sess_options=opts, providers=["CPUExecutionProvider"])

    def probs(self, wav: Any) -> List[float]:
        """How sure the model is that someone talks, for every 32 ms step of 16 kHz mono audio."""
        np = self.np
        state = np.zeros((2, 1, 128), dtype=np.float32)
        ctx = np.zeros((1, CONTEXT), dtype=np.float32)
        sr = np.array(SR, dtype=np.int64)
        out: List[float] = []
        wav = np.asarray(wav, dtype=np.float32)
        for i in range(0, len(wav) - CHUNK + 1, CHUNK):
            x = wav[i:i + CHUNK].reshape(1, CHUNK)
            p, state = self.sess.run(None, {"input": np.concatenate([ctx, x], axis=1), "state": state, "sr": sr})
            ctx = x[:, -CONTEXT:]
            out.append(float(p.reshape(-1)[0]))
        return out

    def probs_of(self, wavs: Sequence[Any]) -> List[List[float]]:
        """``probs`` of several stretches of the same length, listened to at the same time (the same answers, much quicker)."""
        np = self.np
        if len(wavs) < 2 or len({len(w) for w in wavs}) > 1:
            return [self.probs(w) for w in wavs]
        wav = np.stack([np.asarray(w, dtype=np.float32) for w in wavs])
        state = np.zeros((2, len(wavs), 128), dtype=np.float32)
        x = np.zeros((len(wavs), CONTEXT + CHUNK), dtype=np.float32)
        sr = np.array(SR, dtype=np.int64)
        out = []
        for i in range(0, wav.shape[1] - CHUNK + 1, CHUNK):
            x[:, :CONTEXT] = x[:, -CONTEXT:]
            x[:, CONTEXT:] = wav[:, i:i + CHUNK]
            p, state = self.sess.run(None, {"input": x, "state": state, "sr": sr})
            out.append(p.reshape(-1))
        return np.stack(out, 1).astype(float).tolist() if out else [[] for _ in wavs]


def read_audio(path: str, start: float, length: float) -> Any:
    """16 kHz mono float samples of a stretch of a file (silence where the file has no sound there)."""
    import numpy as np
    start = max(0.0, start)
    cmd = [get_tools().ffmpeg, "-v", "error", "-ss", f"{start:.3f}", "-t", f"{max(0.05, length):.3f}", "-i", str(path),
           "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    res = subprocess.run(cmd, capture_output=True, timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if res.returncode != 0:
        raise MediaError("The sound could not be read: " + res.stderr.decode("utf-8", "replace").strip()[-200:])
    return np.frombuffer(res.stdout, dtype=np.float32)


def _talking_at(probs: Sequence[float], i: int) -> bool:
    lo, hi = max(0, i - 2), min(len(probs), i + 3)
    near = probs[lo:hi]
    return bool(near) and max(near) >= ON and sum(near) / len(near) >= OFF


def find_stop(probs: Sequence[float], t0: float, at: float, upto: float) -> Tuple[Optional[float], str]:
    """Where the talking that goes on at ``at`` stops (a quiet of PAUSE seconds), looking no further than ``upto``.
    ``probs`` start at ``t0``. Returns (time, "") or (None, "quiet") when nobody talks at ``at``, (None, "long") when the
    talking goes on past ``upto``."""
    i = int(round((at - t0) / STEP))
    if i < 0 or i >= len(probs) or not _talking_at(probs, i):
        return None, "quiet"
    need = int(round(PAUSE / STEP))
    run, j = 0, i
    while j < len(probs) and t0 + j * STEP <= upto:
        run = run + 1 if probs[j] < OFF else 0
        if run >= need:
            return t0 + (j - run + 1) * STEP, ""
        j += 1
    return None, "long"


def best_breath(probs: Sequence[float], t0: float, lo: float, hi: float, forward: bool = True) -> Optional[float]:
    """When the talking goes on past the limit: the longest short quiet (a breath between words, at least 0.12 s) in
    [lo, hi]; its start going forward, its end going back. None when there is none."""
    i0, i1 = max(0, int((lo - t0) / STEP)), min(len(probs), int((hi - t0) / STEP) + 1)
    best, run, at = 0, 0, None
    for j in range(i0, i1):
        run = run + 1 if probs[j] < OFF else 0
        if run > best:
            best, at = run, j
    if at is None or best * STEP < 0.12:
        return None
    return t0 + (at - best + 1) * STEP if forward else t0 + (at + 1) * STEP


def find_begin(probs: Sequence[float], t0: float, at: float, downto: float) -> Tuple[Optional[float], str]:
    """Where the talking that goes on at ``at`` began (just after a quiet of PAUSE seconds), looking back no further than
    ``downto``."""
    i = int(round((at - t0) / STEP))
    if i < 0 or i >= len(probs) or not _talking_at(probs, i):
        return None, "quiet"
    need = int(round(PAUSE / STEP))
    run, j = 0, i
    while j >= 0 and t0 + j * STEP >= downto:
        run = run + 1 if probs[j] < OFF else 0
        if run >= need:
            return t0 + (j + run) * STEP, ""
        j -= 1
    return None, "long"


def sentence_edges(path: str, ranges: Sequence[Tuple[float, float]], duration: float, max_end: float = 3.0,
                   max_start: float = 1.5, starts: bool = True, listener: Optional[Listener] = None,
                   progress: Optional[Any] = None) -> List[Dict[str, Any]]:
    """For every (start, end) of source time: where to move the end so the talking going on there can finish, and (with
    ``starts``) where to move the start so it does not begin in the middle of a sentence.
    Each answer: {"end": new end or None, "start": new start or None, "end_why": "" (the sentence ends there), "breath"
    (still talking after the limit: it stops at the longest breath), "quiet" (nobody talks at the cut) or "long" (no
    breath either), "start_why": the same for the start}.
    Close places are heard in one go (one read of the sound, one pass of the model), so many short sections stay quick."""
    lis = listener or Listener()
    out: List[Dict[str, Any]] = [{"end": None, "start": None, "end_why": "quiet", "start_why": "quiet"} for _ in ranges]
    asks: List[Tuple[float, float, int, str]] = []          # (from, to, which range, "end" or "start")
    for k, (a, b) in enumerate(ranges):
        a, b = float(a), float(b)
        if b < duration - 0.05:
            asks.append((max(0.0, b - PRE), min(duration, b + max_end + 0.1), k, "end"))
        if starts and a > 0.05:
            asks.append((max(0.0, a - max_start - 0.1 - PRE), min(duration, a + 0.2), k, "start"))
    asks.sort()
    groups: List[List[Tuple[float, float, int, str]]] = []
    for q in asks:
        if groups and q[0] <= max(g[1] for g in groups[-1]) + 2.0 and q[1] - groups[-1][0][0] < 600:
            groups[-1].append(q)
        else:
            groups.append([q])
    for gi, grp in enumerate(groups):
        g0, g1 = grp[0][0], max(q[1] for q in grp)
        pr = lis.probs(read_audio(path, g0, g1 - g0))
        for _w0, _w1, k, kind in grp:
            a, b = float(ranges[k][0]), float(ranges[k][1])
            if kind == "end":
                hi = min(duration, b + max_end)
                stop, why = find_stop(pr, g0, b, hi)
                if why == "long":
                    stop = best_breath(pr, g0, b + 0.2, hi, True)
                    why = "breath" if stop is not None else "long"
                if stop is not None:
                    out[k]["end"] = round(min(duration, max(b, stop + PAD_END)), 3)
                out[k]["end_why"] = why
            else:
                lo = max(0.0, a - max_start)
                begin, why = find_begin(pr, g0, a, lo)
                if why == "long":
                    begin = best_breath(pr, g0, lo, a - 0.2, False)
                    why = "breath" if begin is not None else "long"
                if begin is not None:
                    out[k]["start"] = round(max(0.0, min(a, begin - PAD_START)), 3)
                out[k]["start_why"] = why
        if progress:
            progress((gi + 1) / len(groups))
    return out
