"""One careful reading of a part of a movie, shared by every stage of Automation.

A movie is big (4K, 50 GB). Reading the same minutes of it once for the cuts, once for the people, once for the faces, once for
what moves... is most of the waiting. So the part is read from the movie once, into a small working copy (640 wide, the
same frames at the same times), and every stage looks at that. No stage ever needed more than 640: the results are the same.

``skim`` looks at a whole movie at a glance: only its key pictures (one every few seconds), which FFmpeg can read many times
faster than all of them. It is how the best parts of a movie are found by what they show, not only by what they sound like.
"""

from __future__ import annotations

import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from ..core.errors import EditForgeError

WIDE = 640
SMALL_ENOUGH = 864          # a video this narrow already is read as it is


@dataclass
class Work:
    """A working copy: ``path`` holds the video's seconds ``offset`` .. ``offset + length`` (its own time starts at 0)."""
    path: str
    offset: float
    length: float
    made: bool              # True: a copy that may be deleted


def _run(cmd: Sequence[str], length: float, cancel: Optional[threading.Event], progress: Optional[Callable[[float], None]]) -> None:
    proc = subprocess.Popen(list(cmd), stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True, errors="replace")
    err: List[str] = []
    t = threading.Thread(target=lambda: err.extend(proc.stderr or []), daemon=True)
    t.start()
    try:
        for line in proc.stdout or []:
            if cancel is not None and cancel.is_set():
                raise EditForgeError("Stopped.", "")
            if line.startswith("out_time_us=") and progress:
                try:
                    progress(min(1.0, int(line.split("=")[1]) / 1e6 / max(0.1, length)))
                except ValueError:
                    pass
        if proc.wait() != 0:
            raise EditForgeError("This part of the video could not be read.", "Check that the file plays from start to end.", details="".join(err)[-1500:])
    finally:
        try:
            proc.kill()
        except OSError:
            pass
        proc.wait()
        t.join(timeout=2)


def work_copy(src: str, a: float, b: float, dst: Path, cancel: Optional[threading.Event] = None,
              progress: Optional[Callable[[float], None]] = None) -> Work:
    """The part a..b of ``src`` as a small working copy at ``dst`` (or the video itself when it is small and used whole)."""
    from ..core.ffmpeg import get_tools
    from ..core.media import probe_media
    from .shots import _native_rate
    info = probe_media(src)
    length = max(0.1, b - a)
    if a <= 0.01 and b >= info.duration - 0.05 and 0 < info.width <= SMALL_ENOUGH:
        return Work(src, 0.0, length, False)
    dst.parent.mkdir(parents=True, exist_ok=True)
    wide = min(WIDE, info.width or WIDE) // 2 * 2
    cmd = [get_tools().ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-hwaccel", "auto", "-ss", f"{max(0.0, a):.4f}",
           "-t", f"{length:.4f}", "-i", src, "-map", "0:v:0", "-an", "-sn", "-dn", "-vf", f"fps={_native_rate(src):.6f},scale={wide}:-2:flags=area,format=yuv420p",
           "-c:v", "libx264", "-preset", "ultrafast", "-crf", "19", "-g", "48", "-movflags", "+faststart", "-progress", "pipe:1", "-nostats", str(dst)]
    _run(cmd, length, cancel, progress)
    return Work(str(dst), max(0.0, a), length, True)


def cuts_of(work: Work, model: Optional[Path], cancel: Optional[threading.Event] = None,
            progress: Optional[Callable[[float], None]] = None) -> Tuple[Any, List[float], int]:
    """(picture fingerprints, every cut on its exact frame in the video's own time, how many the network added). One pass:
    the older finder and the shot-change network (TransNetV2) see the same frames and check each other, exactly as
    Separate scenes does."""
    from . import shots, transnet
    stream = transnet.Streamer(model) if model is not None else None
    try:
        feats, fine = shots.extract_all(work.path, work.length, cancel=cancel, progress=(lambda t: progress(min(1.0, t / work.length))) if progress else None,
                                        on_big=stream.push if stream else None)
        found = shots.find_cuts(feats)
        added = 0
        if stream is not None:
            probs = stream.finish()
            both = transnet.combine(found, probs, fine.rate, feats=feats)
            added = sum(1 for c in both if not any(abs(c.t - f.t) < 0.4 for f in found))
            found = both
    except BaseException:
        if stream is not None:
            stream.close()
        raise
    cuts = [round(float(c.t) + work.offset, 4) for c in shots.refine_fine(found, fine)]
    return feats, cuts, added


def skim(src: str, duration: float, w: int = 256, h: int = 144, every: float = 4.0, cancel: Optional[threading.Event] = None,
         progress: Optional[Callable[[float], None]] = None, on: Optional[Callable[[float, Any], None]] = None) -> int:
    """on(time, RGB picture) for one key picture every ``every`` seconds or so of the whole movie. Returns how many."""
    import numpy as np
    from ..core.ffmpeg import get_tools
    cmd = [get_tools().ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "info", "-skip_frame", "nokey", "-i", src, "-map", "0:v:0", "-an", "-sn",
           "-vf", f"select='isnan(prev_selected_t)+gte(t-prev_selected_t,{every:g})',showinfo,scale={w}:{h}:flags=area", "-fps_mode", "passthrough",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    times: List[float] = []
    ready = threading.Condition()

    def read_times() -> None:
        from .shots import _PTS
        for raw in proc.stderr or []:
            m = _PTS.search(raw.decode("utf-8", "replace"))
            if m:
                with ready:
                    times.append(float(m.group(1)))
                    ready.notify()
    t = threading.Thread(target=read_times, daemon=True)
    t.start()
    n = 0
    size = w * h * 3
    try:
        while True:
            if cancel is not None and cancel.is_set():
                raise EditForgeError("Stopped.", "")
            buf = proc.stdout.read(size) if proc.stdout else b""
            if len(buf) < size:
                break
            with ready:
                while len(times) <= n and t.is_alive():
                    ready.wait(0.5)
            at = times[n] if n < len(times) else n * every
            if on:
                on(at, np.frombuffer(buf, np.uint8).reshape(h, w, 3))
            n += 1
            if progress and duration > 0:
                progress(min(1.0, at / duration))
    finally:
        try:
            proc.kill()
        except OSError:
            pass
        proc.wait()
    return n
