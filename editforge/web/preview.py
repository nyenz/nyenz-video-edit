"""Light preview copies for the web page player.

Browsers can only play some video types (mostly H.264/AAC in MP4, or WebM). When the
page cannot play a file, or the file is very heavy, we make a small 480p copy that
plays and seeks smoothly. The copy is ONLY for watching in the page: finished videos
are always made from the original file, so quality is not affected.

Films often come as .mkv with H.264 picture and Dolby sound. The picture is fine for a browser,
only the box and the sound are not, so first a *quick copy* is made: the picture is copied as it is
and only the sound is changed. That takes seconds instead of minutes, so the video plays (with sound)
almost at once. The 480p light copy is then made in the background and replaces the quick copy.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from ..core.errors import EditForgeError
from ..core.ffmpeg import friendly_ffmpeg_error, run_ffmpeg
from ..core.fingerprint import file_fingerprint
from ..core.media import probe_media

PREVIEW_HEIGHT = 480
STRIP_HEIGHT = 96            # the timeline pictures: one per second of the video, made in the same pass as the light copy


class _Either:
    """Set when the app closes (all copies stop) or when this one copy is stopped from Activity."""

    def __init__(self, a: threading.Event, b: threading.Event):
        self.a, self.b = a, b

    def is_set(self) -> bool:
        return self.a.is_set() or self.b.is_set()


class PreviewMaker:
    """Makes preview copies in background threads and remembers their progress."""

    def __init__(self, folder: Path, strips: Optional[Path] = None):
        self.folder = Path(folder)
        self.strips = Path(strips) if strips else None
        self._strip_running: set = set()
        self.folder.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._jobs: Dict[str, Dict[str, Any]] = {}
        self._cancel = threading.Event()
        for stale in self.folder.glob("*.part"):
            try:
                stale.unlink()
            except OSError:
                pass

    def path_for(self, source: str) -> Path:
        return self.folder / (file_fingerprint(source) + f".{PREVIEW_HEIGHT}p.mp4")

    def quick_path_for(self, source: str) -> Path:
        return self.folder / (file_fingerprint(source) + ".quick.mp4")

    def status(self, source: str) -> Dict[str, Any]:
        """Return {'state': 'none'|'running'|'ready'|'failed', 'progress': 0..1, 'error': str}."""
        out = self.path_for(source)
        with self._lock:
            job = dict(self._jobs.get(str(out), {}))
        if out.is_file() and out.stat().st_size > 0:
            return {"state": "ready", "progress": 1.0, "error": ""}
        if job.get("state") == "running":
            q = self.quick_path_for(source)
            job["quick"] = q.is_file() and q.stat().st_size > 0
            return job
        if job.get("state") == "failed":
            return job
        return {"state": "none", "progress": 0.0, "error": ""}

    def start(self, source: str, quick: bool = False) -> Dict[str, Any]:
        """Start making the preview copy unless it exists or is already being made.

        ``quick=True``: first make a quick copy (picture copied, sound made playable) to watch at once.
        """
        info = probe_media(source)
        if not info.has_video:
            raise EditForgeError("This file has no picture, so it does not need a preview copy.", "Just press play.")
        out = self.path_for(source)
        st = self.status(source)
        if st["state"] in ("running", "ready"):
            return st
        with self._lock:
            if self._jobs.get(str(out), {}).get("state") == "running":
                return dict(self._jobs[str(out)])
            stop = threading.Event()
            self._jobs[str(out)] = {"state": "running", "progress": 0.0, "error": "", "name": Path(source).name, "since": time.time(), "stop": stop}
        threading.Thread(target=self._both, args=(source, out, info.duration, info.has_audio, quick, _Either(self._cancel, stop)),
                         name="editforge-preview", daemon=True).start()
        return {"state": "running", "progress": 0.0, "error": ""}

    # ---- the picture strip: <fingerprint>_s000000.jpg = second 0, _s000001.jpg = second 1 ...
    def strip_pattern(self, source: str) -> Optional[str]:
        return str(self.strips / (file_fingerprint(source) + "_s%06d.jpg")) if self.strips else None

    def strip_done(self, source: str) -> bool:
        return bool(self.strips) and (self.strips / (file_fingerprint(source) + "_s.done")).is_file()

    def strip_picture(self, source: str, at: float) -> Optional[Path]:
        """The strip picture for second ``at`` once it is safely written, else None."""
        if not self.strips:
            return None
        k = max(0, int(round(at)))
        fp = file_fingerprint(source)
        p = self.strips / f"{fp}_s{k:06d}.jpg"
        if not p.is_file():
            return None
        done = (self.strips / f"{fp}_s.done").is_file()
        if done or (self.strips / f"{fp}_s{k + 2:06d}.jpg").is_file():     # while it is being made, the newest file may be half written
            return p
        return None

    def ensure_strip(self, source: str) -> None:
        """Old light copies were made without the strip: make it now from the light copy (small, so quick)."""
        if not self.strips or self.strip_done(source):
            return
        light = self.path_for(source)
        key = str(light)
        if not (light.is_file() and light.stat().st_size > 0):
            return                                   # the light copy pass will make it
        with self._lock:
            if key in self._strip_running or self._jobs.get(key, {}).get("state") == "running":
                return
            self._strip_running.add(key)

        def run() -> None:
            try:
                res = run_ffmpeg(["-y", "-i", str(light)] + self._strip_args(source), cancel=self._cancel, low_priority=True, threads=2)
                if res.ok:
                    self._mark_strip(source)
            except Exception:  # noqa: BLE001 - thumbnails then come one by one, as before
                pass
            finally:
                with self._lock:
                    self._strip_running.discard(key)
        threading.Thread(target=run, name="editforge-strip", daemon=True).start()

    def _strip_args(self, source: str) -> list:
        return ["-map", "0:v:0", "-vf", f"fps=1:round=up,scale=-2:{STRIP_HEIGHT}:flags=fast_bilinear", "-q:v", "6",
                "-start_number", "0", "-f", "image2", self.strip_pattern(source)]

    def _mark_strip(self, source: str) -> None:
        try:
            (self.strips / (file_fingerprint(source) + "_s.done")).write_text("ok")
        except OSError:
            pass

    def shutdown(self) -> None:
        self._cancel.set()

    def _set(self, out: Path, **fields: Any) -> None:
        with self._lock:
            job = self._jobs.setdefault(str(out), {"state": "running", "progress": 0.0, "error": ""})
            if job.get("state") == "stopped" and fields.get("state") == "failed":
                return                                   # stopped from Activity: that is not a failure
            job.update(fields)

    def running(self) -> list:
        """(key, job) of every light copy being made, for Activity. The key is the copy's file name."""
        with self._lock:
            return [(Path(k).name, {kk: vv for kk, vv in v.items() if kk != "stop"}) for k, v in self._jobs.items() if v.get("state") == "running"]

    def stop(self, key: str) -> bool:
        """Stop (pause) one light copy. The 2-minute parts already made are kept: it carries on from there next time."""
        with self._lock:
            for k, v in self._jobs.items():
                if Path(k).name == key and v.get("state") == "running":
                    if v.get("stop") is not None:
                        v["stop"].set()
                    v["state"] = "stopped"
                    return True
        return False

    def _both(self, source: str, out: Path, duration: float, has_audio: bool, quick: bool, ev: Any = None) -> None:
        try:
            self._both_work(source, out, duration, has_audio, quick, ev or self._cancel)
        except Exception as exc:  # noqa: BLE001 - never leave it 'running' for ever: show the failure
            self._set(out, state="failed", error=str(exc)[:300])

    def _both_work(self, source: str, out: Path, duration: float, has_audio: bool, quick: bool, ev: Any) -> None:
        q = self.quick_path_for(source)
        if quick and not (q.is_file() and q.stat().st_size > 0):
            part = str(q) + ".part"
            args = ["-y", "-i", source, "-map", "0:v:0", "-c:v", "copy"]
            args += ["-map", "0:a:0", "-c:a", "aac", "-b:a", "192k", "-ac", "2"] if has_audio else ["-an"]
            try:
                res = run_ffmpeg(args + ["-f", "mp4", part], cancel=ev, low_priority=True)
                if res.ok:
                    os.replace(part, q)
            except Exception:  # noqa: BLE001 - the light copy below is still made
                pass
            finally:
                if os.path.exists(part):
                    try:
                        os.remove(part)
                    except OSError:
                        pass
        if ev.is_set():
            return
        self._make(source, out, duration, has_audio, ev)
        if out.is_file():
            try:
                q.unlink()                     # the light copy replaces the quick copy (saves disk space)
            except OSError:
                pass

    SEG = 120.0                 # a long video's light copy is made in parts of 2 minutes, each kept as it is done

    def _make(self, source: str, out: Path, duration: float, has_audio: bool, ev: Any = None) -> None:
        ev = ev or self._cancel
        if duration > self.SEG * 4:
            try:
                self._make_in_parts(source, out, duration, has_audio, ev)
            except Exception as exc:  # never let the thread die silently
                self._set(out, state="failed", error=str(exc)[:300])
            return
        part = str(out) + ".part"
        # A keyframe every half second makes jumping around in the player quick and exact.
        # The fast scaler saves about a fifth of the time; at 480p it looks the same.
        args = ["-y", "-i", source, "-map", "0:v:0", "-vf", f"scale=-2:{PREVIEW_HEIGHT}:flags=fast_bilinear", "-c:v", "libx264",
                "-preset", "veryfast", "-crf", "27", "-g", "12", "-pix_fmt", "yuv420p"]
        args += ["-map", "0:a:0", "-c:a", "aac", "-b:a", "96k", "-ac", "2"] if has_audio else ["-an"]
        args += ["-movflags", "+faststart", "-f", "mp4", part]
        if self.strips:                              # same decode, second output: every timeline picture at once
            self.strips.mkdir(parents=True, exist_ok=True)
            args += self._strip_args(source)

        def on_progress(d: Dict[str, str]) -> None:
            try:
                t = float(d.get("out_time_us", "0")) / 1e6
            except ValueError:
                return
            self._set(out, progress=max(0.0, min(0.99, t / max(duration, 0.001))))

        try:
            res = run_ffmpeg(args, on_progress=on_progress, cancel=ev, low_priority=True)
            if res.ok:
                os.replace(part, out)
                if self.strips:
                    self._mark_strip(source)
                self._set(out, state="ready", progress=1.0, error="")
            else:
                message, fix = friendly_ffmpeg_error(res.stderr_tail, res.returncode)
                self._set(out, state="failed", error=f"{message} {fix}".strip())
        except Exception as exc:  # never let the thread die silently
            self._set(out, state="failed", error=str(exc)[:300])
        finally:
            if os.path.exists(part):
                try:
                    os.remove(part)
                except OSError:
                    pass

    def _make_in_parts(self, source: str, out: Path, duration: float, has_audio: bool, ev: Any = None) -> None:
        """A long video: the picture in parts of SEG seconds (each finished part is kept, so after a power cut or a restart
        it goes on from there), the sound in one quick pass, then all joined without making them again."""
        ev = ev or self._cancel
        import json
        import math
        import shutil
        d = Path(str(out) + ".parts")
        d.mkdir(parents=True, exist_ok=True)
        key = {"duration": round(duration, 2), "seg": self.SEG, "h": PREVIEW_HEIGHT, "audio": has_audio}
        meta = d / "meta.json"
        try:
            if json.loads(meta.read_text()) != key:
                shutil.rmtree(d, ignore_errors=True)
                d.mkdir(parents=True, exist_ok=True)
        except (OSError, ValueError):
            pass
        meta.write_text(json.dumps(key))
        for stale in d.glob("*.part"):
            stale.unlink(missing_ok=True)
        n = int(math.ceil(duration / self.SEG))
        if self.strips:
            self.strips.mkdir(parents=True, exist_ok=True)
        for k in range(n):
            a = k * self.SEG
            seg = d / f"{k:04d}.mp4"
            if seg.is_file() and seg.stat().st_size > 0:
                self._set(out, progress=min(0.95, 0.9 * (a + self.SEG) / duration))
                continue
            part = str(seg) + ".part"
            length = min(self.SEG, duration - a)
            args = ["-y", "-ss", f"{a:.3f}", "-t", f"{length:.3f}", "-i", source, "-map", "0:v:0", "-an",
                    "-vf", f"scale=-2:{PREVIEW_HEIGHT}:flags=fast_bilinear", "-c:v", "libx264", "-preset", "veryfast", "-crf", "27", "-g", "12",
                    "-pix_fmt", "yuv420p", "-f", "mp4", part]
            if self.strips:
                args += ["-map", "0:v:0", "-vf", f"fps=1:round=up,scale=-2:{STRIP_HEIGHT}:flags=fast_bilinear", "-q:v", "6",
                         "-start_number", str(int(round(a))), "-f", "image2", self.strip_pattern(source)]

            def on_progress(dd: Dict[str, str], a=a) -> None:
                try:
                    t = float(dd.get("out_time_us", "0")) / 1e6
                except ValueError:
                    return
                self._set(out, progress=max(0.0, min(0.95, 0.9 * (a + t) / max(duration, 0.001))))
            res = run_ffmpeg(args, on_progress=on_progress, cancel=ev, low_priority=True)
            if not res.ok:
                if os.path.exists(part):
                    os.remove(part)
                message, fix = friendly_ffmpeg_error(res.stderr_tail, res.returncode)
                self._set(out, state="failed", error=f"{message} {fix}".strip())
                return
            os.replace(part, seg)
        audio = d / "sound.m4a"
        if has_audio and not (audio.is_file() and audio.stat().st_size > 0):
            res = run_ffmpeg(["-y", "-i", source, "-map", "0:a:0", "-vn", "-c:a", "aac", "-b:a", "96k", "-ac", "2", "-f", "mp4", str(audio) + ".part"],
                             cancel=ev, low_priority=True)
            if not res.ok:
                message, fix = friendly_ffmpeg_error(res.stderr_tail, res.returncode)
                self._set(out, state="failed", error=f"{message} {fix}".strip())
                return
            os.replace(str(audio) + ".part", audio)
        self._set(out, progress=0.97)
        lst = d / "list.txt"
        lst.write_text("".join(f"file '{(d / f'{k:04d}.mp4').as_posix()}'\n" for k in range(n)), encoding="utf-8")
        part = str(out) + ".part"
        args = ["-y", "-f", "concat", "-safe", "0", "-i", str(lst)] + (["-i", str(audio)] if has_audio else [])
        args += ["-map", "0:v:0"] + (["-map", "1:a:0"] if has_audio else []) + ["-c", "copy", "-movflags", "+faststart", "-f", "mp4", part]
        res = run_ffmpeg(args, cancel=ev, low_priority=True)
        if not res.ok:
            if os.path.exists(part):
                os.remove(part)
            message, fix = friendly_ffmpeg_error(res.stderr_tail, res.returncode)
            self._set(out, state="failed", error=f"{message} {fix}".strip())
            return
        os.replace(part, out)
        if self.strips:
            self._mark_strip(source)
        shutil.rmtree(d, ignore_errors=True)
        self._set(out, state="ready", progress=1.0, error="")
