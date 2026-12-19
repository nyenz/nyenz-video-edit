"""Sharpen the picture: Real-ESRGAN (realesr-general-x4v3, a small network made for real, compressed video) puts back
the detail lost when a wide movie is enlarged to fill a tall short.

How: the finished video is read frame by frame. Only the sharp strip is worked on (the blurred background does not need
it). The strip is made half size, where it holds about the detail the movie really had, enlarged 4 times by the
network (that restores edges and texture instead of smearing them), then made its own size again and blended back with
a soft edge. The sound is copied as it is. It is slow (seconds a frame without a graphics card), so it is a choice.
"""

from __future__ import annotations

import subprocess
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Optional, Tuple

from ..core.errors import EditForgeError

MIX = 0.6       # how much of the network's picture is used (all of it looks over-sharp and waxy; measured on a close-up:
                # the network alone has twice the fine detail of the real picture, this mix about as much as the real one)


def _model() -> Path:
    return Path(__file__).resolve().parent.parent / "models" / "realesr_general_x4v3.onnx"


def available() -> bool:
    try:
        import cv2  # noqa: F401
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


def frame(img: Any, band: Tuple[int, int]) -> Any:
    """One RGB frame with rows band[0]..band[1] sharpened."""
    import cv2
    import numpy as np
    y0, y1 = band
    part = img[y0:y1]
    h, w = part.shape[:2]
    small = cv2.resize(part, (max(8, w // 2), max(8, h // 2)), interpolation=cv2.INTER_AREA)
    x = small.astype(np.float32).transpose(2, 0, 1)[None] / 255.0
    big = _session().run(None, {"input": x})[0][0].transpose(1, 2, 0)
    big = np.clip(big * 255.0 + 0.5, 0, 255).astype(np.uint8)
    sharp = cv2.resize(big, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32) * MIX + part.astype(np.float32) * (1 - MIX)
    out = img.copy()
    edge = min(12, h // 8)
    if edge > 0:                                       # blended in over a few rows at the top and bottom of the strip
        a = np.ones((h, 1, 1), np.float32)
        ramp = np.linspace(0, 1, edge, dtype=np.float32)[:, None, None]
        a[:edge] = ramp
        a[-edge:] = ramp[::-1]
        out[y0:y1] = np.clip(sharp * a + part * (1 - a) + 0.5, 0, 255).astype(np.uint8)
    else:
        out[y0:y1] = np.clip(sharp + 0.5, 0, 255).astype(np.uint8)
    return out


def video(src: str, dst: str, band: Optional[Tuple[float, float]] = None, cancel: Optional[threading.Event] = None,
          progress: Optional[Callable[[float, str], None]] = None) -> None:
    """src sharpened into dst. ``band``: the rows to work on as shares of the height (None: all of the picture)."""
    import numpy as np
    from ..core.ffmpeg import get_tools
    from ..core.media import probe_media
    if not available():
        raise EditForgeError("Sharpening is not on this computer.", "")
    info = probe_media(src)
    W, H = info.width, info.height
    fps = float(info.fps or 30.0)
    total = max(1, int(info.duration * fps))
    b0, b1 = band or (0.0, 1.0)
    rows = (max(0, int(b0 * H) // 2 * 2), min(H, (int(b1 * H) + 1) // 2 * 2))
    ff = get_tools().ffmpeg
    dec = subprocess.Popen([ff, "-nostdin", "-v", "error", "-i", src, "-map", "0:v:0", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    enc = subprocess.Popen([ff, "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", f"{fps:.6f}",
                            "-i", "-", "-i", src, "-map", "0:v:0", "-map", "1:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                            "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", dst],
                           stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    n = 0
    try:
        while True:
            if cancel is not None and cancel.is_set():
                raise EditForgeError("Stopped.", "")
            buf = dec.stdout.read(W * H * 3) if dec.stdout else b""
            if len(buf) < W * H * 3:
                break
            img = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
            enc.stdin.write(frame(img, rows).tobytes())
            n += 1
            if progress and n % 5 == 0:
                progress(min(0.999, n / total), f"Sharpening the picture: frame {n} of {total}")
        enc.stdin.close()
        err = enc.stderr.read().decode("utf-8", "replace") if enc.stderr else ""
        if enc.wait() != 0:
            raise EditForgeError("The sharpened video could not be written.", "", err[-1500:])
    finally:
        for p in (dec, enc):
            try:
                p.kill()
            except OSError:
                pass
        dec.wait()
