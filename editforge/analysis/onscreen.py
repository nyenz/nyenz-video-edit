"""What is on screen: CLIP (OpenAI, ViT-B/32, 8-bit) looks at one picture of a shot and says which kind of scene it is
most like: a fight, a gunfight, an explosion, a chase, crying, laughing, a kiss, two people talking, a landscape, an
empty room, end credits, a studio logo, a black screen.

The picture model ships inside the app (models/clip_vision.onnx). The words were turned into CLIP's numbers once, when
the app was built (models/clip_labels.json), so the app needs no text model. Groups:

    action, feeling, talk, spectacle   something worth watching
    detail                             an object, a machine, a building, someone walking: tells something, calmly
    empty                              nothing to watch
    text                               credits, logos, title cards: never part of a short
"""

from __future__ import annotations

import json
import subprocess
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

GROUPS = ("action", "feeling", "talk", "spectacle", "detail", "empty", "text")
MEAN = (0.48145466, 0.4578275, 0.40821073)
STD = (0.26862954, 0.26130258, 0.27577711)


def _models() -> Path:
    return Path(__file__).resolve().parent.parent / "models"


def available() -> bool:
    try:
        import cv2  # noqa: F401
        import onnxruntime  # noqa: F401
    except ImportError:
        return False
    return (_models() / "clip_vision.onnx").is_file() and (_models() / "clip_labels.json").is_file()


@lru_cache(maxsize=1)
def _model() -> Any:
    from ..accel import Session
    return Session(_models() / "clip_vision.onnx")


@lru_cache(maxsize=1)
def _labels() -> Dict[str, Any]:
    import numpy as np
    d = json.loads((_models() / "clip_labels.json").read_text(encoding="utf-8"))
    return {"labels": d["labels"], "groups": [d["groups"][l] for l in d["labels"]], "embeds": np.array(d["embeds"], np.float32)}


def prepare(rgb: Any) -> Any:
    """CLIP's input: the short side made 224 (bicubic), the middle 224 x 224, scaled and normalised, channels first."""
    import cv2
    import numpy as np
    h, w = rgb.shape[:2]
    k = 224 / min(h, w)
    img = cv2.resize(rgb, (max(224, round(w * k)), max(224, round(h * k))), interpolation=cv2.INTER_CUBIC)
    y, x = (img.shape[0] - 224) // 2, (img.shape[1] - 224) // 2
    img = img[y:y + 224, x:x + 224].astype(np.float32) / 255.0
    img = (img - np.array(MEAN, np.float32)) / np.array(STD, np.float32)
    return img.transpose(2, 0, 1)


def judge(pictures: Sequence[Any]) -> List[Dict[str, Any]]:
    """For each RGB picture: the share of each group (summing to 1) and the most likely kind of scene."""
    import numpy as np
    if not len(pictures):
        return []
    lab = _labels()
    out = []
    for i in range(0, len(pictures), 16):
        x = np.stack([prepare(p) for p in pictures[i:i + 16]])
        emb = _model().run(None, {"pixel_values": x})[0]
        emb = emb / np.linalg.norm(emb, axis=1, keepdims=True)
        logits = 100.0 * emb @ lab["embeds"].T
        pr = np.exp(logits - logits.max(axis=1, keepdims=True))
        pr /= pr.sum(axis=1, keepdims=True)
        for row, vec in zip(pr, emb):
            g = {name: 0.0 for name in GROUPS}
            for v, grp in zip(row, lab["groups"]):
                g[grp] += float(v)
            out.append({"groups": {k: round(v, 3) for k, v in g.items()}, "kind": lab["labels"][int(row.argmax())],
                        "vec": vec.astype(np.float32)})       # CLIP's numbers for the picture: how alike two shots are
    return out


def look(path: str, times: Sequence[float], cancel: Optional[threading.Event] = None,
         progress: Optional[Callable[[float], None]] = None) -> Optional[List[Dict[str, Any]]]:
    """What is on screen at each of ``times`` (one picture each). None when it cannot run here."""
    if not available():
        return None
    import numpy as np
    from ..core.ffmpeg import get_tools
    from ..core.pool import in_order

    def read(t: float) -> Any:
        if cancel is not None and cancel.is_set():
            return None
        raw = subprocess.run([get_tools().ffmpeg, "-nostdin", "-v", "error", "-threads", "2", "-ss", f"{max(0.0, t):.3f}", "-i", path, "-frames:v", "1",
                              "-vf", "scale=-2:256", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=120).stdout
        h = 256
        w = len(raw) // (h * 3)
        return np.frombuffer(raw[:w * h * 3], np.uint8).reshape(h, w, 3) if w > 0 else np.zeros((h, h, 3), np.uint8)
    pics = []
    for k, pic in enumerate(in_order(read, times)):                       # several pictures are fetched at a time
        if pic is None:
            return None
        pics.append(pic)
        if progress and k % 8 == 0:
            progress(0.7 * (k + 1) / max(1, len(times)))
    res = judge(pics)
    if progress:
        progress(1.0)
    return res
