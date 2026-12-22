"""Who is on screen: people, and how close (a close-up shows a face big: emotion, Murch's first rule).

Uses the person finder the app already has (YOLOX, on this computer). A few looks in every shot:
how many people, and how big the biggest one is (a share of the picture: 0.25 and more is a close-up)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

CLOSE = 0.22                # the biggest person covers this share of the picture: a close-up


def look(path: str, times: Sequence[float], cancel: threading.Event, progress: Callable[[float], None],
         home: Optional[Path] = None) -> Dict[float, Tuple[int, float]]:
    """{time: (people, biggest share)} at each of ``times`` (a few in every shot: once a second missed the short shots and
    looked at the long ones far too often). Empty when the person finder is not on this computer."""
    from . import subjects
    from .frames import at_times
    from ..core.pool import ahead
    from ..core.media import probe_media
    if not subjects.ready(home):
        try:
            subjects.download(home)
        except Exception:  # noqa: BLE001 - no internet to fetch it: the scenes are judged without it
            return {}
    sess = subjects._session(home)
    info = probe_media(path)
    w = 640
    h = max(2, int(round(w * (info.height or 360) / (info.width or 640) / 2)) * 2)
    out: Dict[float, Tuple[int, float]] = {}
    for n, (t, rgb) in enumerate(ahead(at_times(path, times, w, h, cancel))):
        boxes = [x for x in subjects.detect_frame(sess, rgb) if x[4] == subjects.PERSON]
        big = max(((x[2] - x[0]) * (x[3] - x[1]) for x in boxes), default=0.0)
        out[round(t, 3)] = (len(boxes), round(float(big), 4))
        progress((n + 1) / max(1, len(times)))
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
