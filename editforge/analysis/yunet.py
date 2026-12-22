"""YuNet, the face finder, on the app's fast engine (accel.py): the answers of OpenCV's own ``FaceDetectorYN`` (same model, same
steps, a test compares them), in about half the time. Without OpenVINO it is OpenCV's finder."""

from __future__ import annotations

from typing import Any, Tuple

STRIDES = (8, 16, 32)


class _Fast:
    def __init__(self, session: Any, size: Tuple[int, int], score: float, nms: float, top: int):
        import numpy as np
        self.s, self.score, self.nms, self.top = session, score, nms, top
        w, h = size
        self.w, self.h = w, h
        self.W, self.H = ((w - 1) // 32 + 1) * 32, ((h - 1) // 32 + 1) * 32
        self.x = np.zeros((1, 3, self.H, self.W), np.float32)
        self.names = [o.name for o in session.get_outputs()]
        cells = []
        for st in STRIDES:
            r, c = np.mgrid[0:self.H // st, 0:self.W // st]
            cells.append((st, np.stack([c.ravel(), r.ravel()], 1).astype(np.float32)))
        self.cells = cells
        self.old: Any = None

    def detect(self, img: Any) -> Tuple[int, Any]:
        """(1, rows of x, y, w, h, five points (x, y), score) or (1, None), like OpenCV."""
        import cv2
        import numpy as np
        if img.shape[:2] != (self.h, self.w):
            raise ValueError("the picture has another size than the finder was made for")
        if self.old is not None:
            return self.old.detect(img)
        self.x[0, :, :self.h, :self.w] = img.transpose(2, 0, 1)
        try:
            got = dict(zip(self.names, self.s.run(None, {"input": self.x})))
        except Exception:  # noqa: BLE001 - the engine failed: OpenCV's own finder goes on with the work
            self.old = _opencv((self.w, self.h), self.score, self.nms, self.top)
            return self.old.detect(img)
        rows = []
        for st, cell in self.cells:
            sure = np.sqrt(np.clip(got[f"cls_{st}"].ravel(), 0, 1) * np.clip(got[f"obj_{st}"].ravel(), 0, 1))
            k = np.flatnonzero(sure >= self.score)
            if not len(k):
                continue
            box, pts, at = got[f"bbox_{st}"][0][k], got[f"kps_{st}"][0][k], cell[k]
            mid, size = (box[:, :2] + at) * st, np.exp(box[:, 2:4]) * st
            rows.append(np.concatenate([mid - size / 2, size, (pts + np.tile(at, 5)) * st, sure[k, None]], 1))
        if not rows:
            return 1, None
        f = np.concatenate(rows).astype(np.float32)
        if len(f) > 1:
            keep = cv2.dnn.NMSBoxes(f[:, :4].astype(np.int32).tolist(), f[:, 14].tolist(), self.score, self.nms, 1.0, self.top)
            f = f[np.asarray(keep).ravel()]
        return 1, f


def _opencv(size: Tuple[int, int], score: float, nms: float, top: int) -> Any:
    import cv2
    from .faces import FACE_MODEL
    return cv2.FaceDetectorYN.create(str(FACE_MODEL), "", size, score, nms, top)


def finder(size: Tuple[int, int], score: float = 0.7, nms: float = 0.3, top: int = 50) -> Any:
    """A face finder for pictures (BGR, uint8) of ``size`` = (width, height)."""
    from .faces import FACE_MODEL
    try:
        from .. import accel
        if accel.core() is not None:
            return _Fast(accel.Session(FACE_MODEL, static=True), size, score, nms, top)
    except Exception:  # noqa: BLE001 - OpenCV's own is always there
        pass
    return _opencv(size, score, nms, top)
