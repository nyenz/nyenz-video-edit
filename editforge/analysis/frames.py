"""Single pictures of a video at given times, quickly.

Many stages need one picture here and there. Starting FFmpeg once per picture costs a fraction of a second each time (and far
more on a 4K movie). When the times are close together the video is read once from the first to the last and the wanted
pictures are picked out on the way; when they are far apart, each group is read by itself."""

from __future__ import annotations

import subprocess
import threading
from typing import Any, Iterator, List, Optional, Sequence, Tuple

GROUP = 12.0                # seconds: a bigger gap than this is jumped over instead of read through


def at_times(path: str, times: Sequence[float], w: int, h: int, cancel: Optional[threading.Event] = None) -> Iterator[Tuple[float, Any]]:
    """(time, RGB picture h x w x 3) for every time, in order. A time past the end gives the last picture there was."""
    import numpy as np
    from ..core.ffmpeg import get_tools
    from ..core.media import probe_media
    ts = sorted(float(t) for t in times)
    if not ts:
        return
    fps = float(probe_media(path).fps or 25.0)
    rate = min(fps, 12.0)                              # near enough: within a 24th of a second of the asked time
    groups: List[List[float]] = [[ts[0]]]
    for t in ts[1:]:
        if t - groups[-1][-1] > GROUP:
            groups.append([t])
        else:
            groups[-1].append(t)
    size = w * h * 3
    for g in groups:
        start = max(0.0, g[0] - 0.5 / rate)
        cmd = [get_tools().ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}", "-t", f"{g[-1] - start + 2.0 / rate:.3f}",
               "-i", path, "-map", "0:v:0", "-an", "-vf", f"fps={rate:g},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        last, n, k = None, -1, 0
        try:
            while k < len(g):
                if cancel is not None and cancel.is_set():
                    return
                want = max(0, int(round((g[k] - start) * rate)))
                while n < want:
                    buf = proc.stdout.read(size) if proc.stdout else b""
                    if len(buf) < size:
                        break
                    last, n = buf, n + 1
                if last is None:                       # nothing could be read here
                    break
                pic = np.frombuffer(last, np.uint8).reshape(h, w, 3)
                yield g[k], pic
                k += 1
        finally:
            try:
                proc.kill()
            except OSError:
                pass
            proc.wait()
