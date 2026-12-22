"""Who is talking: every face is found (YuNet, OpenCV's face finder), followed from frame to frame, and an audio-visual
network (LR-ASD, "a light weight model for active speaker detection", trained on AVA-ActiveSpeaker: 94 % mAP) watches the
lips against the sound and says, frame by frame, whether that face is the one talking.

Everything ships inside the app (models/yunet.onnx, models/lrasd_*.onnx). It follows the published demo (TalkNet /
LR-ASD Columbia demo): 25 frames a second, the face cut out a little larger than its box and lower (the mouth), made
grey at 224 x 224, its middle 112 x 112 kept; the sound as 13 MFCCs, 100 a second (4 per frame); scored on windows of
1, 2 and 4 seconds and averaged. A score above 0 means talking.
"""

from __future__ import annotations

import math
import subprocess
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

FPS = 25
SR = 16000
DETECT_W = 640              # frames are searched for faces at this width (small faces in wide shots still found)
MIN_FACE = 0.04             # faces smaller than this share of the picture height are too small to read lips
MIN_TRACK = 10              # frames (0.4 s): a face seen for less is not followed
BLOCK = 200                 # frames read at once
EVERY = 3                   # faces are looked for on every third frame (they hardly move in a twelfth of a second)
GAP = 10                    # frames a face may be missed and still be the same face
CS = 0.4                    # how much larger than the face box the cut-out is (the demo's value)


def _models() -> Path:
    return Path(__file__).resolve().parent.parent / "models"


def available() -> bool:
    try:
        import cv2
        import onnxruntime  # noqa: F401
    except ImportError:
        return False
    m = _models()
    return hasattr(cv2, "FaceDetectorYN") and all((m / n).is_file() for n in
                                                  ("yunet.onnx", "lrasd_audio_frontend.onnx", "lrasd_visual_frontend.onnx", "lrasd_av_backend.onnx"))


@lru_cache(maxsize=1)
def _sessions() -> Tuple[Any, Any, Any]:
    import onnxruntime as ort
    from ..accel import Session
    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    m = _models()
    mk = lambda n: ort.InferenceSession(str(m / n), opts, providers=["CPUExecutionProvider"])
    return mk("lrasd_audio_frontend.onnx"), Session(m / "lrasd_visual_frontend.onnx"), mk("lrasd_av_backend.onnx")


# ------------------------------------------------------------------------------------------------ the sound: MFCC
@lru_cache(maxsize=1)
def _filterbank() -> Any:
    """26 triangular mel filters over 0..8000 Hz on a 512-point FFT (python_speech_features' defaults, which LR-ASD used)."""
    import numpy as np
    mel = lambda hz: 2595 * np.log10(1 + hz / 700.0)
    imel = lambda m: 700 * (10 ** (m / 2595.0) - 1)
    pts = imel(np.linspace(mel(0), mel(SR / 2), 28))
    bins = np.floor((512 + 1) * pts / SR).astype(int)
    fb = np.zeros((26, 257), np.float64)
    for j in range(26):
        for i in range(bins[j], bins[j + 1]):
            fb[j, i] = (i - bins[j]) / max(1, bins[j + 1] - bins[j])
        for i in range(bins[j + 1], bins[j + 2]):
            fb[j, i] = (bins[j + 2] - i) / max(1, bins[j + 2] - bins[j + 1])
    return fb


def mfcc(signal: Any) -> Any:
    """python_speech_features.mfcc(signal, 16000, winlen=0.025, winstep=0.01, numcep=13), in numpy: 100 rows a second."""
    import numpy as np
    x = np.asarray(signal, np.float64)
    if x.dtype.kind == "f" and np.abs(x).max(initial=0) <= 1.5:
        x = x * 32768.0                                # the demo read 16-bit wave files: the same scale
    x = np.append(x[:1], x[1:] - 0.97 * x[:-1])
    n = 1 if len(x) <= 400 else 1 + int(math.ceil((len(x) - 400) / 160))
    x = np.concatenate([x, np.zeros(max(0, (n - 1) * 160 + 400 - len(x)))])
    idx = np.arange(400)[None, :] + 160 * np.arange(n)[:, None]
    pow_ = np.abs(np.fft.rfft(x[idx], 512)) ** 2 / 512
    energy = pow_.sum(1)
    energy[energy == 0] = np.finfo(float).eps
    feat = pow_ @ _filterbank().T
    feat[feat == 0] = np.finfo(float).eps
    feat = np.log(feat)
    k = np.arange(26)
    dct = np.cos(np.pi * np.arange(13)[:, None] * (2 * k[None, :] + 1) / 52) * np.sqrt(2 / 26)
    dct[0] /= np.sqrt(2)
    c = feat @ dct.T
    c *= 1 + 11 * np.sin(np.pi * np.arange(13) / 22)    # ceplifter 22
    c[:, 0] = np.log(energy)
    return c.astype(np.float32)


# ------------------------------------------------------------------------------------------------ the faces
@dataclass
class Face:
    """One face followed through a stretch of frames. Boxes are shares of the picture (x, y, w, h); score > 0: talking."""
    frames: List[int] = field(default_factory=list)
    boxes: List[Tuple[float, float, float, float]] = field(default_factory=list)
    scores: List[float] = field(default_factory=list)
    misses: int = 0
    crops: Dict[int, Any] = field(default_factory=dict, repr=False)

    def cx(self, i: int) -> float:
        x, _y, w, _h = self.boxes[i]
        return x + w / 2


@dataclass
class Talk:
    """Who talks in start..end: faces and, for every frame, which face talks (an index into faces, or -1: nobody seen)."""
    start: float
    faces: List[Face] = field(default_factory=list)
    talker: List[int] = field(default_factory=list)

    def at(self, t: float) -> Optional[Tuple[float, float, float, float]]:
        """The box of the face talking at t (None: nobody seen talking)."""
        i = int(round((t - self.start) * FPS))
        if not (0 <= i < len(self.talker)) or self.talker[i] < 0:
            return None
        f = self.faces[self.talker[i]]
        return f.boxes[f.frames.index(i)]

    def share(self, a: float, b: float) -> float:
        """How much of a..b someone is seen talking."""
        i0, i1 = max(0, int((a - self.start) * FPS)), min(len(self.talker), int((b - self.start) * FPS))
        part = self.talker[i0:i1]
        return sum(1 for v in part if v >= 0) / len(part) if part else 0.0


def _iou(a: Sequence[float], b: Sequence[float]) -> float:
    ax2, ay2, bx2, by2 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw, ih = max(0.0, min(ax2, bx2) - max(a[0], b[0])), max(0.0, min(ay2, by2) - max(a[1], b[1]))
    inter = iw * ih
    return inter / max(1e-9, a[2] * a[3] + b[2] * b[3] - inter)


def _crop(gray: Any, box: Tuple[float, float, float, float], W: int, H: int) -> Any:
    import cv2
    import numpy as np
    x, y, w, h = box[0] * W, box[1] * H, box[2] * W, box[3] * H
    s = max(w, h) / 2
    bsi = int(s * (1 + 2 * CS))
    pad = cv2.copyMakeBorder(gray, bsi, bsi, bsi, bsi, cv2.BORDER_CONSTANT, value=110)
    mx, my = x + w / 2 + bsi, y + h / 2 + bsi
    face = pad[int(my - s):int(my + s * (1 + 2 * CS)), int(mx - s * (1 + CS)):int(mx + s * (1 + CS))]
    if face.size == 0:
        return np.full((112, 112), 110, np.uint8)
    face = cv2.resize(face, (224, 224))
    return face[56:168, 56:168]


def _where_voices(alone: Any, whole: Any, n: int) -> Any:
    """For each of ``n`` pictures: True to listen to the voices alone, False where they are silent but the whole sound talks."""
    import numpy as np
    from .talk import STEP, Listener
    lis = Listener()
    pr = [np.asarray(lis.probs(x), np.float32) for x in (alone, whole)]
    wide = max(1, int(round(0.4 / STEP)))                  # talk within 0.4 s counts: the short stops between words
    near = []
    for p in pr:
        p = np.pad(p, wide, mode="edge") if len(p) else np.zeros(2 * wide + 1, np.float32)
        near.append(np.lib.stride_tricks.sliding_window_view(p, 2 * wide + 1).max(1))
    k = np.clip((np.arange(n) / FPS / STEP).astype(int), 0, min(len(near[0]), len(near[1])) - 1)
    return ~((near[0][k] < 0.35) & (near[1][k] > 0.5))


def find(path: str, start: float, end: float, cuts: Sequence[float] = (), cancel: Optional[threading.Event] = None,
         progress: Optional[Callable[[float], None]] = None, sound: Optional[str] = None, sound_shift: float = 0.0,
         voices: Optional[Tuple[str, float]] = None) -> Optional[Talk]:
    """Who talks in path's start..end. Faces are never followed across a cut. ``sound``: another file with the sound (the
    movie when ``path`` is a silent working copy); path's time t is its time t + sound_shift. ``voices``: (file, shift) of
    the voices alone when the sound was split: the lips are matched to them where they hold talk. Where they are silent but
    the whole sound talks (the splitter took it for noise: a third of the talk of an old film), to the whole sound."""
    if not available():
        return None
    import cv2
    import numpy as np
    from ..core.ffmpeg import get_tools
    from ..core.media import probe_media
    from .talk import read_audio
    info = probe_media(path)
    if not info.width or not info.height:
        return None
    W = DETECT_W
    H = max(2, int(round(W * info.height / info.width / 2)) * 2)
    length = max(0.1, end - start)
    from .yunet import finder
    det = finder((W, H))
    proc = subprocess.Popen([get_tools().ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, start):.3f}",
                             "-t", f"{length:.3f}", "-i", path, "-map", "0:v:0", "-an", "-vf", f"fps={FPS},scale={W}:{H}",
                             "-pix_fmt", "bgr24", "-f", "rawvideo", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    cut_frames = {int(round((c - start) * FPS)) for c in cuts if start < c < end}
    want = int(length * FPS) + 1
    live: List[Face] = []
    done: List[Face] = []
    recent: Dict[int, Any] = {}                       # the last few frames (grey)
    n = 0
    try:
        while True:
            if cancel is not None and cancel.is_set():
                proc.kill()
                return None
            buf = proc.stdout.read(W * H * 3) if proc.stdout else b""
            if len(buf) < W * H * 3:
                break
            img = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
            if n in cut_frames:                        # a new shot: nobody carries over
                done += live
                live = []
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            recent[n] = gray
            recent.pop(n - EVERY - 1, None)
            if n % EVERY and n not in cut_frames and n + 1 not in cut_frames:      # looked for on every third frame; the lips in between are still seen
                n += 1
                continue
            _ok, found = det.detect(img)
            boxes = [(float(f[0]) / W, float(f[1]) / H, float(f[2]) / W, float(f[3]) / H) for f in (found if found is not None else [])
                     if f[3] / H >= MIN_FACE]
            used: set = set()
            for face in live:
                best, bi = 0.3, -1
                for j, b in enumerate(boxes):
                    if j not in used and _iou(face.boxes[-1], b) > best:
                        best, bi = _iou(face.boxes[-1], b), j
                if bi >= 0:
                    used.add(bi)
                    last, was = face.frames[-1], face.boxes[-1]
                    for k in range(last + 1, n):        # the frames in between: the box in between, the real picture when it is still here
                        f_ = (k - last) / (n - last)
                        bx = tuple(p + (q - p) * f_ for p, q in zip(was, boxes[bi]))
                        face.frames.append(k)
                        face.boxes.append(bx)
                        face.crops[k] = _crop(recent[k], bx, W, H) if k in recent else face.crops[last]
                    face.frames.append(n)
                    face.boxes.append(boxes[bi])
                    face.crops[n] = _crop(gray, boxes[bi], W, H)
                    face.misses = 0
                else:
                    face.misses += EVERY
            for j, b in enumerate(boxes):
                if j not in used:
                    live.append(Face(frames=[n], boxes=[b], crops={n: _crop(gray, b, W, H)}))
            done += [f for f in live if f.misses > GAP]
            live = [f for f in live if f.misses <= GAP]
            n += 1
            if progress and n % (EVERY * 8) == 1:
                progress(min(0.8, 0.8 * n / want))
    finally:
        try:
            proc.kill()
        except OSError:
            pass
        proc.wait()
    faces = [f for f in done + live if len(f.frames) >= MIN_TRACK]
    out = Talk(start=start, faces=faces, talker=[-1] * n)
    if not faces:
        return out
    wav = read_audio(sound or path, max(0.0, start + (sound_shift if sound else 0.0)), length)
    feats = mfcc(wav)
    clean, use_clean = None, None
    if voices is not None:
        a = start + voices[1]
        alone = read_audio(voices[0], max(0.0, a), length + min(0.0, a))
        if a < 0:                                       # the split begins a little later than this part
            alone = np.concatenate([np.zeros(int(-a * 16000), np.float32), alone])
        alone = np.pad(alone, (0, max(0, len(wav) - len(alone))))[:len(wav)]
        clean = mfcc(alone)
        use_clean = _where_voices(alone, wav, n)
    aud, vis, back = _sessions()
    best = [(-99.0, -1)] * n
    for fi, f in enumerate(faces):
        if cancel is not None and cancel.is_set():
            return None
        have = f.crops
        frames = [k for k in f.frames if k in have]
        if len(frames) < MIN_TRACK:
            f.scores = [-9.0] * len(f.frames)
            continue
        video = np.stack([have[k] for k in frames]).astype(np.float32)
        a0 = frames[0] * 4
        audio = feats[a0:a0 + 4 * len(frames)]
        m = min(len(video), len(audio) // 4)
        video, audio = video[:m], audio[:4 * m]
        # the lips and the sound are each read once (in blocks); only the last, light part looks at them in windows of 1, 2
        # and 4 s, as the demo does with all of it (three times the work for the same answer)
        audio2 = clean[a0:a0 + 4 * len(frames)][:4 * m] if clean is not None else None
        ae, ve, ae2 = [], [], []
        for i in range(0, m, BLOCK):
            j = min(m, i + BLOCK)
            if m - j < 12:
                j = m
            ae.append(aud.run(None, {"audio_feature": audio[None, 4 * i:4 * j]})[0])
            ve.append(vis.run(None, {"visual_feature": video[None, i:j]})[0])
            if audio2 is not None:
                ae2.append(aud.run(None, {"audio_feature": audio2[None, 4 * i:4 * j]})[0])
            if j == m:
                break
        ae, ve = np.concatenate(ae, axis=1), np.concatenate(ve, axis=1)
        m = min(m, ae.shape[1], ve.shape[1])

        def match(heard: Any) -> Any:
            per = []
            for secs in (1, 2, 4):
                sc: List[float] = []
                for i in range(0, m, secs * FPS):
                    j = min(m, i + secs * FPS)
                    sc += [float(v) for v in back.run(None, {"audio_embed": heard[:, i:j], "visual_embed": ve[:, i:j]})[0].ravel()]
                per.append(sc[:m])
            return np.mean(per, axis=0)
        s = match(ae)
        if ae2:
            s = np.where(use_clean[np.clip(np.asarray(frames[:m]), 0, n - 1)], match(np.concatenate(ae2, axis=1)), s)
        s = np.convolve(s, np.ones(5) / 5, "same")      # smoothed over 0.2 s (as the demo does)
        score_of = {k: float(v) for k, v in zip(frames[:m], s)}
        f.scores = [round(score_of.get(k, -9.0), 3) for k in f.frames]
        f.crops = {}
        for k, v in zip(f.frames, f.scores):
            if 0 <= k < n and v > 0 and v > best[k][0]:
                best[k] = (v, fi)
        if progress:
            progress(0.8 + 0.2 * (fi + 1) / len(faces))
    out.talker = [fi for _v, fi in best]
    return out
