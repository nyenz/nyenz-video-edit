"""Where a clip is in a movie, by its sound: the 'landmark' fingerprint (A. Wang, "An Industrial-Strength Audio Search
Algorithm", ISMIR 2003 - the way Shazam finds a song). Written here, on this computer, no outside service.

How:
    1. the sound becomes a spectrogram (8 kHz, 64 ms windows, 32 ms steps)
    2. its loudest points (peaks) are kept: a few per step, each louder than its neighbours in time and pitch
    3. peaks are paired (an anchor with the next few peaks after it): (pitch 1, pitch 2, time between) is a hash
    4. a movie's hashes are stored once (cached); a clip's hashes are looked up: the true place is where many of them
       agree on the same time shift (movie time - clip time)
A clip cut together from several parts (an edit) is matched a little at a time: every short window finds its own
shift, so each part is placed where it came from.
"""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from typing import Any, Callable, List, Optional, Sequence, Tuple

SR = 8000
N_FFT = 512
HOP = 256                    # 32 ms
STEP = HOP / SR
PEAKS = 5                    # peaks kept per step
FAN = 5                      # pairs per anchor
DT_MAX = 32                  # steps (1 s)
DF_MAX = 64                  # bins
MIN_VOTES = 6                # hashes that must agree on a shift


def read(path: str, start: float = 0.0, length: Optional[float] = None, cancel: Optional[threading.Event] = None) -> Any:
    """The sound of ``path`` at 8 kHz mono (float32)."""
    import numpy as np
    from ..core.ffmpeg import get_tools
    args = [get_tools().ffmpeg, "-nostdin", "-v", "error"] + (["-ss", f"{start:.3f}"] if start > 0 else []) + (
        ["-t", f"{length:.3f}"] if length else []) + ["-i", path, "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    chunks = []
    try:
        while True:
            if cancel is not None and cancel.is_set():
                proc.kill()
                break
            b = proc.stdout.read(1 << 20) if proc.stdout else b""
            if not b:
                break
            chunks.append(b)
    finally:
        proc.wait()
    data = b"".join(chunks)
    return np.frombuffer(data[: len(data) // 4 * 4], dtype=np.float32)


def peaks(wav: Any) -> Tuple[Any, Any]:
    """(step index, frequency bin) of the spectrogram's peaks."""
    import numpy as np
    if len(wav) < N_FFT * 2:
        return np.zeros(0, np.int32), np.zeros(0, np.int32)
    n = 1 + (len(wav) - N_FFT) // HOP
    win = np.hanning(N_FFT).astype(np.float32)
    out_t, out_f = [], []
    block = 4096                                          # steps at a time (memory stays small for a whole movie)
    for b0 in range(0, n, block):
        b1 = min(n, b0 + block)
        idx = (np.arange(b0, b1)[:, None] * HOP + np.arange(N_FFT)[None, :])
        frames = wav[idx] * win
        mag = np.log1p(np.abs(np.fft.rfft(frames, axis=1))[:, 1:N_FFT // 2])        # (steps, 255 bins)
        # louder than its neighbours in pitch (one bin each side) and in time (3 steps each side)
        f_ok = np.zeros_like(mag, dtype=bool)
        f_ok[:, 1:-1] = (mag[:, 1:-1] > mag[:, :-2]) & (mag[:, 1:-1] >= mag[:, 2:])
        padded = np.pad(mag, ((3, 3), (0, 0)), mode="edge")
        tmax = np.max(np.stack([padded[k:k + len(mag)] for k in range(7)]), axis=0)
        ok = f_ok & (mag >= tmax) & (mag > np.mean(mag) + 0.5 * np.std(mag))
        vals = np.where(ok, mag, -1.0)
        top = np.argsort(-vals, axis=1)[:, :PEAKS]
        rows = np.repeat(np.arange(len(mag)), top.shape[1])
        cols = top.ravel()
        good = vals[rows, cols] > 0
        out_t.append((rows[good] + b0).astype(np.int32))
        out_f.append((cols[good] + 1).astype(np.int32))
    if not out_t:
        return np.zeros(0, np.int32), np.zeros(0, np.int32)
    return np.concatenate(out_t), np.concatenate(out_f)


def hashes(t: Any, f: Any) -> Tuple[Any, Any]:
    """(hash, anchor step) for every pair of peaks."""
    import numpy as np
    order = np.lexsort((f, t))
    t, f = t[order], f[order]
    hs, ts = [], []
    n = len(t)
    for k in range(1, 3 * FAN + 1):                       # each peak paired with the next few after it
        if k >= n:
            break
        dt = t[k:] - t[:-k]
        df = f[k:].astype(np.int64) - f[:-k].astype(np.int64)
        ok = (dt > 0) & (dt <= DT_MAX) & (np.abs(df) <= DF_MAX)
        a_f, b_f, d_t = f[:-k][ok].astype(np.int64), f[k:][ok].astype(np.int64), dt[ok].astype(np.int64)
        hs.append((a_f << 15) | (b_f << 6) | d_t)
        ts.append(t[:-k][ok])
    if not hs:
        return np.zeros(0, np.int64), np.zeros(0, np.int32)
    return np.concatenate(hs), np.concatenate(ts).astype(np.int32)


class Index:
    """A movie's hashes, sorted for look-ups. Saved to (and read from) a .npz file."""

    def __init__(self, h: Any, t: Any):
        import numpy as np
        order = np.argsort(h, kind="stable")
        self.h, self.t = h[order], t[order]

    @classmethod
    def build(cls, path: str, cache: Optional[Path] = None, cancel: Optional[threading.Event] = None,
              progress: Optional[Callable[[float], None]] = None) -> "Index":
        import numpy as np
        if cache is not None and cache.is_file():
            try:
                z = np.load(cache)
                return cls(z["h"], z["t"])
            except (OSError, ValueError, KeyError):
                pass
        if progress:
            progress(0.05)
        wav = read(path, cancel=cancel)
        if progress:
            progress(0.5)
        t, f = peaks(wav)
        h, ts = hashes(t, f)
        idx = cls(h, ts)
        if cache is not None:
            try:
                cache.parent.mkdir(parents=True, exist_ok=True)
                np.savez(cache, h=idx.h, t=idx.t)
            except OSError:
                pass
        if progress:
            progress(1.0)
        return idx

    def votes(self, h: Any, t: Any) -> Any:
        """Every (movie step - clip step) shift the clip's hashes point to."""
        import numpy as np
        lo = np.searchsorted(self.h, h, "left")
        hi = np.searchsorted(self.h, h, "right")
        cnt = hi - lo
        keep = (cnt > 0) & (cnt < 200)                      # a hash in hundreds of places says nothing
        if not keep.any():
            return np.zeros(0, np.int32)
        lo, cnt, tq = lo[keep], cnt[keep], t[keep]
        starts = np.repeat(lo, cnt)
        offs = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
        return self.t[starts + offs] - np.repeat(tq, cnt)


def best_shift(idx: Index, h: Any, t: Any) -> Tuple[Optional[float], int]:
    """(shift in seconds, votes) where most hashes agree, or (None, votes) when too few agree."""
    import numpy as np
    v = idx.votes(h, t)
    if not len(v):
        return None, 0
    vals, counts = np.unique(v, return_counts=True)
    k = int(np.argmax(counts))
    near = int(counts[max(0, k - 1):k + 2].sum())           # a shift one step either side is the same place
    if near < MIN_VOTES:
        return None, near
    return float(vals[k]) * STEP, near


def locate(idx: Index, path: str, window: float = 2.0, hop: float = 1.0, cancel: Optional[threading.Event] = None,
           progress: Optional[Callable[[float], None]] = None) -> List[Tuple[float, float, float]]:
    """Where each part of ``path`` is in the movie: [(clip start, clip end, movie start)], joined where the shift holds."""
    import numpy as np
    wav = read(path, cancel=cancel)
    t, f = peaks(wav)
    h, ts = hashes(t, f)
    total = len(wav) / SR
    places: List[Tuple[float, float]] = []                 # (clip time, shift)
    w, s = int(window / STEP), int(hop / STEP)
    a = 0
    n_steps = int(total / STEP)
    while a < max(1, n_steps - w // 2):
        if cancel is not None and cancel.is_set():
            break
        sel = (ts >= a) & (ts < a + w)
        shift, _ = best_shift(idx, h[sel], ts[sel]) if sel.any() else (None, 0)
        if shift is not None:
            places.append((a * STEP, shift))
        a += s
        if progress:
            progress(min(1.0, a / max(1, n_steps)))
    out: List[List[float]] = []
    for at, shift in places:
        if out and abs(out[-1][2] - shift) < 0.1 and at - out[-1][1] <= hop + 1e-6:
            out[-1][1] = min(total, at + window)
        else:
            out.append([at, min(total, at + window), shift])
    # where exactly one part ends and the next starts: each hash near the join says which shift it belongs to
    for i in range(len(out) - 1):
        sa, sb = out[i][2], out[i + 1][2]
        lo_t, hi_t = min(out[i][1], out[i + 1][0]) - window, max(out[i][1], out[i + 1][0]) + window
        sel = (ts >= int(lo_t / STEP)) & (ts <= int(hi_t / STEP))
        marks = []
        for hv, tv in zip(h[sel], ts[sel]):
            k0 = np.searchsorted(idx.h, hv, "left")
            k1 = np.searchsorted(idx.h, hv, "right")
            if not 0 < k1 - k0 < 200:
                continue
            d = (idx.t[k0:k1] - tv) * STEP
            if np.any(np.abs(d - sa) <= 1.5 * STEP):
                marks.append((tv * STEP, 0))
            elif np.any(np.abs(d - sb) <= 1.5 * STEP):
                marks.append((tv * STEP, 1))
        if marks:
            marks.sort()
            best, best_b = -1, None
            for cut in sorted({m[0] for m in marks}):
                score = sum(1 for m in marks if (m[0] < cut and m[1] == 0) or (m[0] >= cut and m[1] == 1))
                if score > best:
                    best, best_b = score, cut
            if best_b is not None:
                out[i][1] = out[i + 1][0] = best_b
        elif out[i][1] > out[i + 1][0]:
            out[i][1] = out[i + 1][0] = (out[i][1] + out[i + 1][0]) / 2
    return [(round(float(x), 3), round(float(y), 3), round(float(x + sh), 3)) for x, y, sh in out if y - x > 0.2]


def where(parts: Sequence[Tuple[float, float, float]]) -> List[Tuple[float, float]]:
    """The movie's spans a located clip covers: [(movie start, movie end)]."""
    return [(round(m, 3), round(m + (y - x), 3)) for x, y, m in parts]
