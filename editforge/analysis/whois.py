"""Who is who, and what their faces show.

Every shot is looked at a few times. Faces are found (YuNet), turned upright by their eyes, nose and mouth, and

    * compared with each other (SFace, face recognition): the same face in many shots is one person. People are put in
      order of how long they are seen: the main characters. A story is told through its main characters, so a quiet shot
      of one of them is not "nothing".
    * read for feeling (a small expression network): angry, disgusted, afraid, happy, sad, surprised or neutral. Emotion is
      Walter Murch's first reason for a cut (51 %).

All on this computer, from the app's own files (models/yunet.onnx, sface.onnx, expression.onnx). Nobody is named: a person
is only "person 1", "person 2" inside this one video, and nothing is kept.
"""

from __future__ import annotations

import subprocess
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

W = 640
MIN_FACE = 0.07             # a face lower than this share of the picture is too small to tell who it is
SAME = 0.40                 # SFace: this alike (cosine) and more is the same person (OpenCV's own limit is 0.363)
FEELINGS = ("angry", "disgust", "fearful", "happy", "neutral", "sad", "surprised")
POINTS = ((38.2946, 51.6963), (73.5318, 51.5014), (56.0252, 71.7366), (41.5493, 92.3655), (70.7299, 92.2041))


def _models() -> Path:
    return Path(__file__).resolve().parent.parent / "models"


def available() -> bool:
    try:
        import cv2
        import onnxruntime  # noqa: F401
    except ImportError:
        return False
    return hasattr(cv2, "FaceDetectorYN") and all((_models() / n).is_file() for n in ("yunet.onnx", "sface.onnx", "expression.onnx"))


@lru_cache(maxsize=2)
def _session(name: str) -> Any:
    from ..accel import Session
    return Session(_models() / name, static=True)


@dataclass
class Seen:
    """One face in one look."""
    t: float
    box: Tuple[float, float, float, float]      # x, y, w, h as shares of the picture
    person: int = -1
    feeling: str = "neutral"
    strength: float = 0.0                        # how sure the feeling is, 0..1 (0 for neutral)
    vec: Any = field(default=None, repr=False)


@dataclass
class Cast:
    faces: List[Seen] = field(default_factory=list)
    order: List[int] = field(default_factory=list)          # people, most seen first
    share: Dict[int, float] = field(default_factory=dict)   # person -> share of the looks with a face they are in
    told: Dict[int, float] = field(default_factory=dict)    # person -> 0..1, how much the film is about them (when that is known)
    names: Dict[int, str] = field(default_factory=dict)     # person -> the character's name (when that is known)

    def in_shot(self, a: float, b: float) -> List[Seen]:
        return [f for f in self.faces if a <= f.t < b]

    def main(self, a: float, b: float) -> float:
        """0..1: how much a main character is seen in a..b (1: the most seen person)."""
        best = 0.0
        top = max(self.share.values(), default=0.0)
        for f in self.in_shot(a, b):
            if f.person >= 0 and top > 0:
                seen = self.share.get(f.person, 0.0) / top
                best = max(best, self.told.get(f.person, 0.6 * seen) if self.told else seen)
        return best

    def named(self, a: float, b: float) -> List[str]:
        """Who is seen in a..b, by name, the biggest face first."""
        return list(dict.fromkeys(self.names[f.person] for f in sorted(self.in_shot(a, b), key=lambda f: -f.box[3]) if f.person in self.names))

    def feeling(self, a: float, b: float) -> Tuple[str, float]:
        """The strongest feeling on a face in a..b (big faces count more)."""
        best = ("neutral", 0.0)
        for f in self.in_shot(a, b):
            v = f.strength * min(1.0, f.box[3] / 0.25)
            if v > best[1]:
                best = (f.feeling, round(v, 3))
        return best


def _upright(img: Any, points: Any) -> Any:
    """The face turned and scaled so that its eyes, nose and mouth are where the networks expect them (112 x 112)."""
    import cv2
    import numpy as np
    m, _ = cv2.estimateAffinePartial2D(np.asarray(points, np.float32), np.asarray(POINTS, np.float32), method=cv2.LMEDS)
    return None if m is None else cv2.warpAffine(img, m, (112, 112))


def read_face(img: Any, points: Any) -> Tuple[Any, str, float]:
    """(who: SFace's 128 numbers, feeling, how sure). ``img`` is BGR."""
    import numpy as np
    face = _upright(img, points)
    if face is None:
        return None, "neutral", 0.0
    rgb = face[:, :, ::-1].astype(np.float32).transpose(2, 0, 1)[None]
    s = _session("sface.onnx")
    v = s.run(None, {s.get_inputs()[0].name: rgb})[0][0]
    v = v / max(1e-6, float(np.linalg.norm(v)))
    e = _session("expression.onnx")
    y = e.run(None, {e.get_inputs()[0].name: (rgb / 255.0 - 0.5) / 0.5})[0].reshape(-1)[:7]
    p = np.exp(y - y.max())
    p /= p.sum()
    k = int(p.argmax())
    return v, FEELINGS[k], (0.0 if FEELINGS[k] == "neutral" else round(float(max(0.0, (p[k] - 0.4) / 0.6)), 3))


def group(faces: List[Seen]) -> None:
    """The same person in different looks gets the same number: each face joins the person it is most like on average, big
    clear faces first; then two groups that are clearly one person are joined."""
    import numpy as np
    order = sorted((f for f in faces if f.vec is not None), key=lambda f: -f.box[3])
    people: List[List[Any]] = []
    for f in order:
        best, bi = SAME, -1
        for i, vs in enumerate(people):
            sim = float(np.mean(sorted((float(f.vec @ v) for v in vs), reverse=True)[:3]))
            if sim > best:
                best, bi = sim, i
        if bi < 0:
            people.append([f.vec])
            bi = len(people) - 1
        elif len(people[bi]) < 40:
            people[bi].append(f.vec)
        f.person = bi
    means = [np.mean(vs, axis=0) for vs in people]
    means = [m / max(1e-6, float(np.linalg.norm(m))) for m in means]
    to = list(range(len(people)))
    for i in range(len(people)):
        for j in range(i):
            if to[j] == j and float(means[i] @ means[j]) >= 0.55:
                to[i] = j
                break
    for f in order:
        f.person = to[f.person]


def look(path: str, times: Sequence[float], cancel: Optional[threading.Event] = None,
         progress: Optional[Callable[[float], None]] = None) -> Optional[Cast]:
    """The faces at each of ``times`` (sorted), who they are and what they show. None when it cannot run here."""
    if not available():
        return None
    import cv2
    import numpy as np
    from ..core.media import probe_media
    from .frames import at_times
    from ..core.pool import ahead
    info = probe_media(path)
    if not info.width or not info.height:
        return Cast()
    H = max(2, int(round(W * info.height / info.width / 2)) * 2)
    from .yunet import finder
    det = finder((W, H), 0.75)
    out = Cast()
    for n, (t, rgb) in enumerate(ahead(at_times(path, times, W, H, cancel))):
        if cancel is not None and cancel.is_set():
            return None
        img = np.ascontiguousarray(rgb[:, :, ::-1])
        _ok, found = det.detect(img)
        for f in (found if found is not None else []):
            if f[3] / H < MIN_FACE:
                continue
            vec, feel, sure = read_face(img, np.asarray(f[4:14]).reshape(5, 2))
            out.faces.append(Seen(round(float(t), 3), (float(f[0]) / W, float(f[1]) / H, float(f[2]) / W, float(f[3]) / H), -1, feel, sure, vec))
        if progress:
            progress((n + 1) / max(1, len(times)))
    group(out.faces)
    looks = len({f.t for f in out.faces}) or 1
    for p in {f.person for f in out.faces if f.person >= 0}:
        out.share[p] = round(len({f.t for f in out.faces if f.person == p}) / looks, 4)
    out.order = sorted(out.share, key=lambda p: -out.share[p])
    return out
