"""Who is on screen: people, and how close (a close-up shows a face big: emotion, Murch's first rule).

Uses the person finder the app already has (YOLOX, on this computer). One look per second; for every shot:
how many people, and how big the biggest one is (a share of the picture: 0.25 and more is a close-up)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

CLOSE = 0.22                # the biggest person covers this share of the picture: a close-up
RATE = 1.0                  # looks per second


def look(path: str, a: float, b: float, cancel: threading.Event, progress: Callable[[float], None],
         home: Optional[Path] = None) -> Dict[float, Tuple[int, float]]:
    """{time: (people, biggest share)} once a second in a..b. Empty when the person finder is not on this computer."""
    from . import subjects
    from ..core.ffmpeg import get_tools
    import numpy as np
    import subprocess
    if not subjects.ready(home):
        try:
            subjects.download(home)
        except Exception:  # noqa: BLE001 - no internet to fetch it: the scenes are judged without it
            return {}
    sess = subjects._session(home)
    w, h = 640, 360
    args = [get_tools().ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error"] + (["-ss", f"{a:.3f}"] if a > 0 else []) + [
        "-t", f"{max(0.1, b - a):.3f}", "-i", path, "-map", "0:v:0", "-an",
        "-vf", f"fps={RATE:g},scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    out: Dict[float, Tuple[int, float]] = {}
    size = w * h * 3
    n = 0
    total = max(1, int((b - a) * RATE))
    try:
        while True:
            if cancel.is_set():
                proc.kill()
                break
            buf = proc.stdout.read(size) if proc.stdout else b""
            if len(buf) < size:
                break
            rgb = np.frombuffer(buf, np.uint8).reshape(h, w, 3)
            boxes = [x for x in subjects.detect_frame(sess, rgb) if x[4] == subjects.PERSON]
            big = max(((x[2] - x[0]) * (x[3] - x[1]) for x in boxes), default=0.0)
            out[round(a + (n + 0.5) / RATE, 3)] = (len(boxes), round(float(big), 4))
            n += 1
            progress(min(1.0, n / total))
    finally:
        try:
            proc.kill()
        except OSError:
            pass
    return out


def per_shot(looks: Dict[float, Tuple[int, float]], shots: Sequence[Tuple[float, float]]) -> List[Tuple[int, float]]:
    """(most people seen, biggest share) for every shot (0, 0 when none was looked at)."""
    res = []
    for a, b in shots:
        seen = [v for t, v in looks.items() if a <= t < b]
        if not seen:                                       # a short shot between two looks: the nearest look
            near = min(looks.items(), key=lambda kv: abs(kv[0] - (a + b) / 2), default=None)
            seen = [near[1]] if near and abs(near[0] - (a + b) / 2) < 0.8 else []
        res.append((max((s[0] for s in seen), default=0), max((s[1] for s in seen), default=0.0)))
    return res
