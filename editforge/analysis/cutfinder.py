"""Every cut, found by TransNetV2 (a network trained only to find where one shot ends and the next begins, hard cuts
and soft ones: fades and dissolves; flashes and fast motion are not cuts to it). It ships inside the app
(models/transnetv2.onnx) and works on every frame, at 48 x 27 pixels, 100 frames at a time.

The picture-difference finder already in the app and this one each catch cuts the other misses (tested on a fast fight
scene: all the cuts either one found were real), so Automation uses both together.
"""

from __future__ import annotations

import subprocess
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, List, Optional

W, H = 48, 27
SURE = 0.5


def _model() -> Path:
    return Path(__file__).resolve().parent.parent / "models" / "transnetv2.onnx"


def available() -> bool:
    try:
        import onnxruntime  # noqa: F401
    except ImportError:
        return False
    return _model().is_file()


@lru_cache(maxsize=1)
def _session() -> Any:
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    return ort.InferenceSession(str(_model()), opts, providers=["CPUExecutionProvider"])


def predict(frames: Any) -> Any:
    """Cut probability for every frame (the frame where the old shot ends), as the original inference does: 25 copies
    of the first frame before, the last frame repeated after, windows of 100 frames that move on by 50, the middle 50 kept."""
    import numpy as np
    n = len(frames)
    if n == 0:
        return np.zeros(0, np.float32)
    end_pad = 25 + 50 - (n % 50 if n % 50 else 50)
    x = np.concatenate([np.repeat(frames[:1], 25, 0), frames, np.repeat(frames[-1:], end_pad, 0)]).astype(np.float32)
    sess = _session()
    out = []
    for i in range(0, len(x) - 50, 50):
        single = sess.run(None, {"input": x[None, i:i + 100]})[0]
        out.append(single[0, 25:75, 0])
    p = np.concatenate(out)[:n]
    if p.min() < 0 or p.max() > 1:                     # raw scores: made into probabilities
        p = 1 / (1 + np.exp(-p))
    return p


def find(path: str, start: float, end: float, cancel: Optional[threading.Event] = None,
         progress: Optional[Callable[[float], None]] = None) -> Optional[List[float]]:
    """The cuts in path's start..end (seconds, the first frame of each new shot). None when it cannot run here."""
    if not available():
        return None
    import numpy as np
    from ..core.ffmpeg import get_tools
    from ..core.media import probe_media
    fps = float(probe_media(path).fps or 25.0)
    length = max(0.1, end - start)
    proc = subprocess.Popen([get_tools().ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, start):.3f}",
                             "-t", f"{length:.3f}", "-i", path, "-map", "0:v:0", "-an", "-vf", f"scale={W}:{H}",
                             "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    size = W * H * 3
    frames: List[Any] = []
    probs: List[float] = []
    want = max(1, int(length * fps))
    done = 0
    block = 1000                                       # frames at a time (with 50 frames of overlap for the window edges)
    try:
        while True:
            if cancel is not None and cancel.is_set():
                proc.kill()
                return None
            buf = proc.stdout.read(size) if proc.stdout else b""
            if len(buf) == size:
                frames.append(np.frombuffer(buf, np.uint8).reshape(H, W, 3))
            last = len(buf) < size
            if len(frames) >= block + 50 or (last and frames):
                p = predict(np.stack(frames))
                keep = len(frames) if last else block
                probs += [float(v) for v in p[:keep]]
                done += keep
                frames = frames[keep:] if not last else []
                if progress:
                    progress(min(1.0, done / want))
            if last:
                break
    finally:
        try:
            proc.kill()
        except OSError:
            pass
        proc.wait()
    cuts = []
    for i in range(1, len(probs) - 1):
        if probs[i] > SURE and probs[i] >= probs[i - 1] and probs[i] > probs[i + 1]:
            cuts.append(round(start + (i + 1) / fps, 3))
    return cuts


def merge(old: List[float], new: List[float], near: float = 0.25) -> List[float]:
    """Both finders' cuts together; two cuts this close are the same cut (the first finder's exact frame is kept)."""
    out = sorted(old)
    for c in new:
        if not any(abs(c - o) < near for o in out):
            out.append(c)
    return sorted(out)
