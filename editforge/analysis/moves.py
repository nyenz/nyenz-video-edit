"""See what moves: optical flow (OpenCV's Farneback) on a small copy of the picture, 6 times a second.

A plain picture difference cannot tell a slow camera pan over an empty room (nothing happens) from a fight (something
happens): both change the picture. Optical flow says where every bit of the picture went. The camera's own move is the
common motion of the whole picture (the median); what is left, things moving against the picture around them, is the
subject's motion (people, cars, hands). That is what makes a moment alive.

Each sample: subject motion, camera motion (both in picture widths per second, so any size of video compares the same).
"""

from __future__ import annotations

import subprocess
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, List, Optional, Sequence

FPS = 6.0
W, H = 192, 108


def available() -> bool:
    try:
        import cv2  # noqa: F401
        return True
    except ImportError:
        return False


@dataclass
class Moves:
    start: float
    subject: List[float] = field(default_factory=list)
    camera: List[float] = field(default_factory=list)

    def _range(self, a: float, b: float) -> slice:
        i0 = max(0, int((a - self.start) * FPS))
        return slice(i0, min(len(self.subject), max(i0 + 1, int((b - self.start) * FPS))))

    def mean(self, which: str, a: float, b: float) -> float:
        part = getattr(self, which)[self._range(a, b)]
        return sum(part) / len(part) if part else 0.0

    def peak(self, which: str, a: float, b: float) -> float:
        return max(getattr(self, which)[self._range(a, b)] or [0.0])

    def at(self, which: str, t: float) -> float:
        g = getattr(self, which)
        if not g:
            return 0.0
        return g[max(0, min(len(g) - 1, int((t - self.start) * FPS)))]


def look(path: str, start: float, end: float, cuts: Sequence[float] = (), cancel: Optional[threading.Event] = None,
         progress: Optional[Callable[[float], None]] = None) -> Optional[Moves]:
    """Subject and camera motion of path's start..end. At a cut the flow means nothing: that sample is 0."""
    if not available():
        return None
    import cv2
    import numpy as np
    from ..core.ffmpeg import get_tools
    length = max(0.1, end - start)
    args = [get_tools().ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, start):.3f}", "-t", f"{length:.3f}",
            "-i", path, "-map", "0:v:0", "-an", "-vf", f"fps={FPS:g},scale={W}:{H}:flags=area,format=gray", "-f", "rawvideo", "-"]
    out = Moves(start=start)
    size = W * H
    cut_idx = {int((c - start) * FPS) for c in cuts if start <= c <= end} | {int((c - start) * FPS) + 1 for c in cuts if start <= c <= end}
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    prev = None
    n = 0
    want = int(length * FPS) + 1
    try:
        while True:
            if cancel is not None and cancel.is_set():
                proc.kill()
                return None
            buf = proc.stdout.read(size) if proc.stdout else b""
            if len(buf) < size:
                break
            img = np.frombuffer(buf, np.uint8).reshape(H, W)
            if prev is None or n in cut_idx:
                out.subject.append(0.0)
                out.camera.append(0.0)
            else:
                flow = cv2.calcOpticalFlowFarneback(prev, img, None, 0.5, 3, 13, 3, 5, 1.1, 0)
                fx, fy = flow[..., 0], flow[..., 1]
                cx, cy = float(np.median(fx)), float(np.median(fy))
                rest = np.hypot(fx - cx, fy - cy)
                # the moving part: the top 10 % of the picture (a person moving in a big still room still counts)
                subj = float(np.percentile(rest, 90))
                out.subject.append(round(subj * FPS / W, 5))
                out.camera.append(round(float(np.hypot(cx, cy)) * FPS / W, 5))
            prev = img
            n += 1
            if progress and n % 30 == 0:
                progress(min(1.0, n / want))
    finally:
        try:
            proc.kill()
        except OSError:
            pass
        proc.wait()
    return out
