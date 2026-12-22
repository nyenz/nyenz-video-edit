"""Face tracking, active-speaker guess and smooth re-framing (optional: needs OpenCV).

Everything that does not need OpenCV (tracking, smoothing, path simplifying) lives here as plain
Python so it can be tested without it. Only ``detect_faces`` needs ``opencv-python-headless``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, List, Optional

FACE_MODEL = Path(__file__).resolve().parent.parent / "models" / "yunet.onnx"


def opencv_available() -> bool:
    """True if faces can be found: OpenCV is here, with the face model that ships in the app (YuNet; any OpenCV from 4.8)."""
    try:
        import cv2
        return hasattr(cv2, "FaceDetectorYN") and FACE_MODEL.is_file()
    except Exception:
        return False


def make_face_provider(analyzer: Any) -> Optional[Callable[..., Any]]:
    """Return the function that fills in face-based crop paths, or None if OpenCV is missing."""
    if not opencv_available():
        return None
    try:
        from .facepath import fill_reframe_paths
    except ImportError:  # pragma: no cover
        return None
    return lambda segs, planner: fill_reframe_paths(segs, planner, analyzer)
