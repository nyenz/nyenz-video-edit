"""The local web page: a small HTTP server built on the Python standard library.

Safety rules:
* listens on 127.0.0.1 (this computer only) unless you explicitly choose another address,
* every request must carry a random per-run token (so other web pages cannot talk to it),
* the Host and Origin headers are checked (protects against DNS-rebinding and cross-site requests),
* the page never inserts user text as HTML (it uses textContent) and sends a strict Content-Security-Policy,
* uploaded names are cleaned, files live in their own folder, and every path is checked to stay inside its folder.
"""

from __future__ import annotations

import json
import math
import mimetypes
import os
import re
import secrets
import shutil
import sys
import threading
import time
import unicodedata
import urllib.parse
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from ..api import plan_text, prepare, read_script, validate_script
from ..core.cache import atomic_write_json, home_dir
from ..core.errors import EditForgeError
from ..core.ffmpeg import get_tools, run_ffmpeg
from ..core.fingerprint import file_fingerprint
from ..core.media import probe_media
from ..jobs.manager import JobManager
from ..jobs.store import JobStore
from ..presets.presets import PRESETS
from ..version import __version__
from . import choose as choose_mod
from .preview import PreviewMaker
from .. import combine as combine_mod
from .. import project as project_mod
from .. import clipsets as clip_mod

STATIC_DIR = Path(__file__).parent / "static"
JS, CSS = "application/javascript; charset=utf-8", "text/css; charset=utf-8"
STATIC_FILES = {"ui.css": CSS, "ui.js": JS, "app.js": JS, "workshop.js": JS, "editor.js": JS, "steps.js": JS, "layers.js": JS, "frame.js": JS, "combine.js": JS,
                "home.js": JS, "autofinal.js": JS, "storypage.js": JS, "logo.svg": "image/svg+xml", "logo.png": "image/png"}
_STATIC: Dict[str, Tuple[int, bytes, bytes, str]] = {}          # name -> (mtime, body, gzipped body, etag)
_STATIC_REF = re.compile(r'(/static/([\w.]+))(?=")')


def static_file(name: str) -> Tuple[bytes, bytes, str]:
    """A file of the page, its gzipped form and a short content hash (made once, again only if the file changes)."""
    import gzip
    import hashlib
    path = STATIC_DIR / name
    mtime = path.stat().st_mtime_ns
    hit = _STATIC.get(name)
    if hit is None or hit[0] != mtime:
        body = path.read_bytes()
        packed = gzip.compress(body, 9, mtime=0) if not name.endswith(".png") else b""
        hit = (mtime, body, packed, hashlib.sha256(body).hexdigest()[:16])
        _STATIC[name] = hit
    return hit[1], hit[2], hit[3]


def versioned(html: str) -> str:
    """Give every /static/ link in a page its content hash (?v=...), so the window keeps the file until it really changes."""
    def fix(m: "re.Match[str]") -> str:
        if m.group(2) not in STATIC_FILES:
            return m.group(1)
        return m.group(1) + "?v=" + static_file(m.group(2))[2]
    return _STATIC_REF.sub(fix, html)
#: what browsers (Chrome, Edge, Brave, Firefox) play inside a page without help
BROWSER_VIDEO = {"h264", "vp8", "vp9", "av1"}
BROWSER_AUDIO = {"aac", "mp3", "opus", "vorbis", "flac"}
BROWSER_CONTAINERS = {".mp4", ".m4v", ".mov", ".webm"}
PAGES = {"/": "home.html", "/clips": "workshop.html", "/edit": "editor.html", "/final": "editor.html", "/studio": "editor.html", "/combine": "combine.html", "/advanced": "index.html"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma"}
SUBTITLE_EXTS = {".srt", ".vtt"}
MAX_SUBTITLE_BYTES = 5 * 1024 * 1024
PROJECT_ID = r"[0-9a-f]{12}"
MAX_RECIPES = 100
MAX_CLIPS = 200
MIN_CLIP_SECONDS = 0.04
CLIP_QUALITIES = {"best": "best", "high": "high", "small": "medium"}
MAX_JSON = 8 * 1024 * 1024
MAX_UPLOAD = 20 * 1024 ** 3
SAFE_NAME = re.compile(r"[^\w.\- ()\[\]]", re.UNICODE)
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self'; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


def clean_filename(name: str, default: str = "upload") -> str:
    """A file name that is safe to store: no folders, no odd characters, no leading dots, limited length."""
    name = unicodedata.normalize("NFC", urllib.parse.unquote(name or ""))
    name = name.replace("\\", "/").split("/")[-1]
    name = SAFE_NAME.sub("_", name).strip(" .")
    if not name:
        name = default
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    stem = stem[:100] or default
    return stem + ("." + ext[:10] if ext else "")


def playback_check(path: str, info: Dict[str, Any]) -> Tuple[bool, str]:
    """Can a browser play this file directly, with picture AND sound? Returns (yes, reason when not).

    Films often come as .mkv with Dolby sound (AC-3, E-AC-3, DTS): the picture may play but the
    sound is silent, so the page makes a light copy with normal sound for watching.
    """
    ext = Path(path).suffix.lower()
    if info.get("has_audio") and info.get("audio_codec") not in BROWSER_AUDIO:
        return False, f"browsers cannot play {str(info.get('audio_codec') or 'this').upper()} sound"
    if info.get("has_video"):
        if ext not in BROWSER_CONTAINERS:
            return False, f"browsers cannot open {ext or 'this kind of'} files"
        if info.get("video_codec") not in BROWSER_VIDEO or info.get("pix_fmt") not in ("yuv420p", "yuvj420p"):
            return False, f"browsers cannot show {info.get('video_codec') or 'this'} video"
    return True, ""


_FEATURES: Dict[str, bool] = {}


def quick_features() -> Dict[str, bool]:
    """Which add-ons are installed, WITHOUT loading them (loading OpenCV and Whisper takes seconds on a cold start).

    They are loaded only when face tracking or captions are really used.
    """
    if not _FEATURES:
        import importlib.util

        def has(mod: str) -> bool:
            try:
                return importlib.util.find_spec(mod) is not None
            except (ImportError, ValueError):
                return False

        cv = has("cv2")
        _FEATURES.update({"captions": has("faster_whisper"), "faces": cv, "objects": cv and has("numpy")})
    return dict(_FEATURES)


def examples_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "examples"


_LISTEN_LOCK = threading.Lock()


def _near_list(text: str) -> Optional[List[Optional[float]]]:
    """"0.31,,0.5" -> [0.31, None, 0.5]: where the person put the frame in each section (Tracking follows who stands there)."""
    if not text:
        return None
    out: List[Optional[float]] = []
    for part in text.split(",")[:5000]:
        try:
            v = float(part)
            out.append(max(0.0, min(1.0, v)) if math.isfinite(v) else None)
        except ValueError:
            out.append(None)
    return out


class AppState:
    """Everything the request handlers share."""

    def __init__(self, host: str, port: int, media_dir: Optional[str] = None, home: Optional[Path] = None,
                 app_mode: bool = False):
        self.host, self.port = host, port
        # app_mode: the real app (desktop or `editforge web`): light copies start as soon as a video is added,
        # old copies are cleaned up, and updates are looked for. Tests leave it off.
        self.app_mode = app_mode
        self.token = secrets.token_hex(16)
        self.home = Path(home) if home else home_dir()
        self.uploads = self.home / "uploads"
        self.outputs = self.home / "outputs"
        self.media = Path(media_dir).resolve() if media_dir else self.home / "media"
        for d in (self.uploads, self.outputs, self.media):
            d.mkdir(parents=True, exist_ok=True)
        self.uploads, self.outputs, self.media = self.uploads.resolve(), self.outputs.resolve(), self.media.resolve()
        self.store = JobStore(self.home / "jobs.sqlite3")
        self.previews = PreviewMaker(self.home / "previews", self.home / "thumbs")
        self.projects = self.home / "projects"
        self.thumbs = self.home / "thumbs"
        self.clipsets = self.home / "clipsets"
        for d in (self.projects, self.thumbs, self.clipsets):
            d.mkdir(parents=True, exist_ok=True)
        self._docs_lock = threading.RLock()
        self._docs_known: Dict[str, Dict[str, Any]] = {}
        self._lengths: Dict[Any, float] = {}
        self._task_lock = threading.RLock()            # one change at a time to a project's background task
        self.scenes = clip_mod.SceneFinder(self.home / "scenes", self.fingerprint, read_from=self._quick_copy, on_done=self._scenes_done,
                                            home=self.home)
        self.recipes_file = self.home / "recipes.json"
        from .. import automation as auto_mod
        self.auto = auto_mod.Runs(self)               # Automation: shorts out of a movie, Clips and Edit done for you
        from .. import finalauto
        from types import SimpleNamespace
        self.auto.final = finalauto.FinalMaker(self.auto, lambda pid, preview: Handler._render_project(SimpleNamespace(state=self), pid, preview))
        self._fp_cache: Dict[Tuple[str, int, int], str] = {}
        self._thumb_slots = threading.Semaphore(3)
        self._lock = threading.Lock()
        self.freed = 0                                # bytes freed by the last delete-for-good (for the message)
        # Finished videos can be opened again as a new source ("save, then edit the result").
        roots = [str(self.uploads), str(self.media), str(self.outputs)]
        if examples_dir().exists():
            roots.append(str(examples_dir().resolve()))
        self.allowed_roots = roots
        self.manager = JobManager(self.store, allowed_roots=roots, base_dir=str(self.media))
        # Linked files: videos used where they are on the computer (no copy). Only files the person chose
        # in the file window are linked, and only those exact files may be read (each is added to allowed_roots).
        self.links_file = self.home / "links.json"
        self.links: Dict[str, Dict[str, Any]] = {}
        self.last_dir = ""
        self._load_links()
        self.chooser = choose_mod.choose_file          # replaced in the tests
        self.quit_app = lambda: None                   # the desktop app closes itself here (after an update)
        from ..updater import Updater
        self.updater = Updater(self.home)
        from ..splitter import Splitter
        self.splitter = Splitter(self.home)            # splits a video's sound into voices / music / effects (nothing is loaded until used)
        if app_mode:
            self.updater.clean()
            self.updater.check_in_background()
            threading.Thread(target=self.auto_clean, name="editforge-clean", daemon=True).start()
            threading.Thread(target=self.resume_tasks, name="editforge-tasks", daemon=True).start()
            self.manager.resume_stopped()               # exports that were stopped by a closed app or a power cut go on by themselves

    # ---- linked files ------------------------------------------------------------------------------
    def _load_links(self) -> None:
        try:
            data = json.loads(self.links_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        self.last_dir = str(data.get("last_dir") or "")
        for lid, e in (data.get("files") or {}).items():
            if re.fullmatch(r"[0-9a-f]{12}", str(lid)) and isinstance(e, dict) and e.get("path"):
                self.links[lid] = {"path": str(e["path"]), "name": str(e.get("name") or Path(str(e["path"])).name),
                                   "size": int(e.get("size") or 0), "mtime": float(e.get("mtime") or 0), "added": float(e.get("added") or 0)}
                self._allow(self.links[lid]["path"])

    def _save_links(self) -> None:
        with self._lock:
            data = {"last_dir": self.last_dir, "files": self.links}
            atomic_write_json(self.links_file, data)

    def _allow(self, path: str) -> None:
        if path not in self.allowed_roots:
            self.allowed_roots.append(path)            # the job runner may read exactly this file

    def link_file(self, path: str) -> str:
        """Use a file where it is. Returns its file id 'l/<id>/<name>' (the same id if it was linked before)."""
        real = Path(path).expanduser().resolve()
        if not real.is_file():
            raise EditForgeError("I can't find that file.", "Choose it again.")
        st = real.stat()
        for lid, e in self.links.items():
            if e["path"] == str(real):
                if e.get("size") != st.st_size or e.get("mtime") != st.st_mtime:       # (pages ask for this every second)
                    e.update(size=st.st_size, mtime=st.st_mtime)
                    self._save_links()
                return f"l/{lid}/{clean_filename(e['name'])}"
        lid = uuid.uuid4().hex[:12]
        self.links[lid] = {"path": str(real), "name": real.name, "size": st.st_size, "mtime": st.st_mtime, "added": time.time()}
        self.last_dir = str(real.parent)
        self._allow(str(real))
        self._save_links()
        return f"l/{lid}/{clean_filename(real.name)}"

    def link_path(self, ident: str) -> Optional[str]:
        """Where a linked file lives (for the page to show), or None."""
        m = re.fullmatch(r"l/([0-9a-f]{12})/[^/\\]+", ident or "")
        e = self.links.get(m.group(1)) if m else None
        return e["path"] if e else None

    def can_choose(self) -> bool:
        return os.name == "nt" or sys.platform == "darwin" or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))

    def choose(self, kind: str) -> Optional[str]:
        """Open the computer's file window; returns the new file id, or None when cancelled."""
        try:
            path = self.chooser(kind if kind in choose_mod.KINDS else "video", self.last_dir or str(Path.home()))
        except choose_mod.Busy:
            raise EditForgeError("A file window is already open.", "Look for it behind the EditForge window.")
        return self.link_file(path) if path else None

    def after_add(self, ident: str) -> None:
        """A video was just added: start its light copy right away (app only), so it is ready when the Editor opens."""
        if not self.app_mode:
            return
        try:
            src = self.resolve_input(ident)
            info = probe_media(src)
            if info.has_video:
                view = self.media_view(src)
                if view["preview"]["state"] == "none":
                    self.start_preview(src, view)
        except Exception:  # noqa: BLE001 - only a head start; the page asks again when it needs it
            pass

    def start_preview(self, src: str, view: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        view = view or self.media_view(src)
        quick = (not view["plays_in_browser"]) and view.get("video_codec") in BROWSER_VIDEO and view.get("pix_fmt") in ("yuv420p", "yuvj420p")
        return self.previews.start(src, quick=quick)

    def allowed_hosts(self) -> List[str]:
        h = {f"127.0.0.1:{self.port}", f"localhost:{self.port}", f"[::1]:{self.port}", f"{self.host}:{self.port}"}
        return sorted(h)

    def resolve_input(self, ident: str) -> str:
        """Turn a file id from the page into a real path: 'u/<id>/<name>', 'o/<job>/<name>' or 'm/<name>' inside our
        folders, or 'l/<id>/<name>' for a file the person linked (chose in the file window)."""
        m = re.fullmatch(r"l/([0-9a-f]{12})/([^/\\]+)", ident or "")
        if m:
            e = self.links.get(m.group(1))
            if not e or clean_filename(e["name"]) != m.group(2):
                raise EditForgeError("That file choice is not valid.", "Choose the file again.")
            if not os.path.isfile(e["path"]):
                raise EditForgeError("I can't find that video where it was: " + e["path"], "It was moved or deleted. Choose it again.")
            return e["path"]
        m = re.fullmatch(r"([uo])/([0-9a-f]{12})/([^/\\]+)", ident or "")
        if m:
            root = self.uploads if m.group(1) == "u" else self.outputs
            path = root / m.group(2) / m.group(3)
        else:
            m = re.fullmatch(r"m/([^/\\]+)", ident or "")
            if not m:
                raise EditForgeError("That file choice is not valid.", "Pick a file from the list or upload one.")
            root, path = self.media, self.media / m.group(1)
        if ".." in path.name or path.name.startswith("."):
            raise EditForgeError("That file name is not allowed.", "Pick a file from the list.")
        try:
            real = path.resolve()
            real.relative_to(root)
        except (ValueError, OSError):
            raise EditForgeError("That file is outside the allowed folder.", "Pick a file from the list.")
        if not real.is_file():
            raise EditForgeError("I can't find that file any more.", "Upload it again.")
        return str(real)

    # ---- fingerprints and thumbnails --------------------------------------------------------------
    def fingerprint(self, path: str) -> str:
        st = os.stat(path)
        key = (path, st.st_size, st.st_mtime_ns)
        with self._lock:
            hit = self._fp_cache.get(key)
        if hit is None:
            hit = file_fingerprint(path)
            with self._lock:
                self._fp_cache[key] = hit
        return hit

    def media_view(self, src: str) -> Dict[str, Any]:
        """Facts about a file for the page: length, size, and whether it plays in a browser as it is."""
        info = probe_media(src).to_dict()
        info.pop("path", None)
        info["plays_in_browser"], info["playback_note"] = playback_check(src, info)
        info["preview"] = self.previews.status(src) if info["has_video"] else {"state": "none", "progress": 0.0, "error": ""}
        if info["has_video"] and info["preview"]["state"] == "ready":
            self.previews.ensure_strip(src)
        return info

    # ---- sound design on the split tracks (Final): measure parts for Normalise, and separate parts again ----------
    def sound_levels(self, split_id: str, layer: str, ranges: List[List[float]], file_id: str = "") -> List[Dict[str, float]]:
        """How loud each part of one split layer is: {'rms': dB, 'peak': 0..1} (rms -120 = silence). Ranges in source time."""
        import subprocess
        import numpy as np
        if file_id:
            path = self.resolve_input(file_id)
            dur = float(probe_media(path).duration or 0)
            info = {"start": 0.0, "files": {"file": path}}
            layer = "file"
            if dur > 0.1:
                ranges = [[a % dur, min(dur, a % dur + (b - a))] for a, b in ranges]
        else:
            info = self.splitter.store.resolve(split_id)
            if not info or layer not in info["files"]:
                raise EditForgeError("That sound layer was not found.", "Open Sound and split the sound again.")
        out = []
        for a, b in ranges[:2000]:
            sa, ln = max(0.0, float(a) - info["start"]), max(0.02, float(b) - float(a))
            pre = min(2.0, sa)          # FLAC: a jump into its last half second gives nothing, so start earlier and drop that
            raw = subprocess.run([get_tools().ffmpeg, "-nostdin", "-v", "error", "-ss", f"{sa - pre:.3f}", "-t", f"{ln + pre:.3f}", "-i", info["files"][layer],
                                  "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, check=False).stdout
            x = np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2").astype(np.float64)[int(round(pre * 8000)):] / 32768.0
            if not len(x):
                out.append({"rms": -120.0, "peak": 0.0})
                continue
            rms = float(np.sqrt(np.mean(x * x)))
            out.append({"rms": round(20 * np.log10(max(rms, 1e-6)), 2), "peak": round(float(np.max(np.abs(x))), 4)})
        return out

    def start_pull(self, pid: str, layer: str, pull: str, ranges: List[List[float]], quality: str, strength: str) -> Dict[str, Any]:
        """Separate again, choosing what to pull out: ``pull`` (voices / music / effects) is pulled out of the chosen parts of
        ``layer`` and joins its own track; the chosen track keeps the rest. The project gets its own copy of the split; the
        version before stays, so it can be heard again and gone back to."""
        from .. import voicesplit as VS
        from ..splitter import LAYERS
        proj = self.load_project(pid)
        sid = str(proj["settings"].get("mix_split") or "")
        base = self.splitter.store.resolve(sid)
        if not base or layer not in LAYERS or pull not in LAYERS or pull == layer:
            raise EditForgeError("Split the sound first." if not base else "Choose what to pull out of this track.",
                                 "Open Sound and press Split." if not base else "Pick Voices, Music or Effects (not the same track).")
        rs = sorted([max(base["start"], float(a)), min(base["end"], float(b))] for a, b in ranges if float(b) - float(a) > 0.05)
        if not rs:
            raise EditForgeError("Choose the parts to separate again first.", "Click parts on a sound track.")
        a = max(base["start"], rs[0][0] - 0.5)
        b = min(base["end"], max(r[1] for r in rs) + 0.5)
        if any(j.get("state") == "running" for j in getattr(self, "resplits", {}).values()):
            raise EditForgeError("Another Separate again is still working.", "Wait until it is done (see Activity).")
        quality = quality if quality in VS.QUALITIES else "balanced"
        strength = strength if strength in VS.STRENGTHS else "gentle"
        job = {"state": "running", "progress": 0.0, "error": "", "layer": layer, "pull": pull, "name": str(proj.get("name") or ""),
               "since": time.time(), "message": "Starting"}
        with self._task_lock:
            if not hasattr(self, "resplits"):
                self.resplits = {}
            self.resplits[pid] = job
        threading.Thread(target=self._pull_run, args=(pid, sid, base, layer, pull, rs, a, b, quality, strength, job),
                         name="editforge-pull", daemon=True).start()
        return dict(job)

    def _pull_run(self, pid: str, sid: str, base: Dict[str, Any], layer: str, pull: str, rs: List[List[float]], a: float, b: float,
                  quality: str, strength: str, job: Dict[str, Any]) -> None:
        import subprocess
        import tempfile
        from .. import voicesplit as VS
        from ..splitter import EXTRA, LAYERS, MODEL_ID
        try:
            S0 = base["start"]
            voice = three = None
            if pull == "voices":
                make = getattr(self, "voice_engine_factory", None)
                if make is None:
                    if not VS.model_ready(self.home):
                        job["message"] = "Downloading the voice model (66 MB, once)"
                        VS.download_model(self.home, lambda f: job.update(progress=0.15 * f))
                    make = VS.VoiceEngine
                job["message"] = "Pulling the voices out"
                voice = make(str(VS.model_path(self.home)))
            else:
                if not self.splitter.model_ready():
                    raise EditForgeError("The sound splitter's model is missing.", "Split the sound once more first.")
                job["message"] = "Pulling the " + pull + " out"
                three = self.splitter.engine_factory(str(self.splitter.model_path))
            p0 = float(job.get("progress") or 0.0)
            work = Path(tempfile.mkdtemp(prefix="pull-", dir=str(self.home)))
            got = VS.pull_out(base["files"][layer], a - S0, b - S0, work, pull, layer=layer, quality=quality, strength=strength,
                              voice_engine=voice, three_engine=three, progress=lambda f: job.update(progress=p0 + (0.92 - p0) * f))
            job["message"] = "Putting it on its track"
            inside = "+".join(f"between(t,{r[0] - S0:.4f},{r[1] - S0:.4f})" for r in rs)
            delay = int(round((a - S0) * 1000))
            stamp = time.strftime("%Y%m%d%H%M%S")
            d = Path(base["dir"]).parent / (Path(base["dir"]).name.split("~")[0] + "~" + stamp)
            d.mkdir(parents=True, exist_ok=True)
            norm = ":normalize=0" if get_tools().amix_normalize else ""

            def run(fg: str, inputs: List[str], out: Path) -> None:
                cmd = [get_tools().ffmpeg, "-nostdin", "-v", "error", "-y"]
                for i in inputs:
                    cmd += ["-i", i]
                cmd += ["-filter_complex", fg, "-map", "[z]", "-ar", "44100", "-c:a", "flac", str(out)]
                r = subprocess.run(cmd, capture_output=True, text=True, check=False)
                if r.returncode != 0:
                    raise EditForgeError("The separated sound could not be saved.", (r.stderr or "")[-200:])

            mixer = f"amix=inputs=2:duration=first:dropout_transition=0{norm}{'' if norm else ',volume=2'}"
            # the chosen track: the rest inside the chosen parts, as it was everywhere else
            run(f"[0:a]volume=volume=0:enable='{inside}'[o];[1:a]adelay={delay}:all=1,volume=volume=0:enable='not({inside})'[n];[o][n]{mixer}[z]",
                [base["files"][layer], got["rest"]], d / (layer + ".flac"))
            # its own track: what was pulled out joins it there
            run(f"[0:a]anull[o];[1:a]adelay={delay}:all=1,volume=volume=0:enable='not({inside})'[n];[o][n]{mixer}[z]",
                [base["files"][pull], got["pulled"]], d / (pull + ".flac"))
            # what was taken out on its own, to listen to (not a track)
            run(f"[0:a]volume=0[o];[1:a]adelay={delay}:all=1,volume=volume=0:enable='not({inside})'[n];[o][n]{mixer}[z]",
                [base["files"][layer], got["pulled"]], d / "removed.flac")
            for k in LAYERS:
                if k not in (layer, pull):
                    shutil.copyfile(base["files"][k], d / (k + ".flac"))
            for k in EXTRA:
                if base["files"].get(k):
                    shutil.copyfile(base["files"][k], d / (k + ".flac"))
            shutil.rmtree(work, ignore_errors=True)
            last = {"layer": layer, "pull": pull, "ranges": rs, "quality": quality, "strength": strength, "from": sid}
            atomic_write_json(d / "split.json", {"model": MODEL_ID, "start": base["start"], "end": base["end"], "seconds": 0, "mode": "best",
                                                 "when": int(time.time()), "version": __version__, "derived": True, "from": sid,
                                                 "quality": None, "found_from": base.get("found_from") or [], "last": last})
            new_id = sid.split("/")[0] + "/" + d.name
            with self._task_lock:
                proj = self.load_project(pid)
                proj["settings"]["mix_split"] = new_id
                atomic_write_json(self.project_path(pid), proj)
            job.update(state="done", progress=1.0, id=new_id, before=sid, when=time.time(), message="Done")
        except Exception as exc:  # noqa: BLE001 - shown to the person
            job.update(state="failed", error=getattr(exc, "message", None) or str(exc)[:200], when=time.time())

    def start_resplit(self, pid: str, layer: str, ranges: List[List[float]], move_found: bool) -> Dict[str, Any]:
        """Separate chosen parts of one split layer again (e.g. voices left in the music): the layer is split once more
        there, the clean part replaces it, and what was found goes to its own track (or away). The project gets its own
        cleaned-up copy of the split; the first split stays as it was."""
        from ..splitter import LAYERS
        proj = self.load_project(pid)
        sid = str(proj["settings"].get("mix_split") or "")
        base = self.splitter.store.resolve(sid)
        if not base or layer not in LAYERS:
            raise EditForgeError("Split the sound first." if not base else "Choose parts on the Voices, Music or Effects track.",
                                 "Open Sound and press Split." if not base else "Separate again works on those three tracks.")
        rs = sorted([max(base["start"], float(a)), min(base["end"], float(b))] for a, b in ranges if float(b) - float(a) > 0.05)
        if not rs:
            raise EditForgeError("Choose the parts to separate again first.", "Click parts on a sound track.")
        a = max(base["start"], rs[0][0] - 0.5)
        b = min(base["end"], max(r[1] for r in rs) + 0.5)
        if self.splitter.status().get("state") in ("downloading", "running"):
            raise EditForgeError("The sound splitter is busy with another split.", "Wait until it is done (see Activity), then try again.")
        st = self.splitter.start(base["files"][layer], a - base["start"], b - base["start"], "best")   # the strongest setting
        job = {"state": "running", "progress": 0.0, "error": "", "layer": layer, "name": str(proj.get("name") or ""), "since": time.time()}
        with self._task_lock:
            if not hasattr(self, "resplits"):
                self.resplits = {}
            self.resplits[pid] = job
        threading.Thread(target=self._resplit_run, args=(pid, sid, base, layer, rs, a, move_found, job, st),
                         name="editforge-resplit", daemon=True).start()
        return dict(job)

    def scenes_inside(self, file_id: str, start: float, end: float, sens: float) -> Dict[str, Any]:
        """Look harder for scene changes inside one part of a video (a section that should be several scenes).
        Uses the saved picture fingerprints of the video; every hard cut is then put on its exact frame."""
        from ..analysis import shots
        src = self.resolve_input(file_id)
        info = probe_media(src)
        if not info.has_video:
            raise EditForgeError("This video has no picture.", "Choose a video with a picture.")
        st = self.scenes.status(src)
        if st["state"] != "ready":
            self.scenes.start(src, info.duration, True)
            return {"state": "waiting", "progress": float(st.get("progress") or 0.0), "cuts": []}
        feats = self.scenes.features(src)
        if feats is None:
            return {"state": "ready", "cuts": [t for t in st["scenes"] if start + 0.1 < t < end - 0.1]}
        found = shots.find_cuts(feats, sens, start + 0.1, end - 0.1)
        probs, rate = self.scenes.chances(src)
        if probs is not None:                    # the network's own chances, with a lower bar: softer changes count too
            from ..analysis import transnet
            bar = max(0.08, transnet.THRESHOLD / max(1.0, sens) ** 2)
            found = [c for c in transnet.combine(found, probs, rate, bar, feats) if start + 0.1 < c.t < end - 0.1]
        out = []
        for c in found:
            t = shots.refine_cut(src, c.t, radius=0.35) if c.kind == "cut" else c.t
            if start + 0.08 < t < end - 0.08 and (not out or t - out[-1] >= 0.15):
                out.append(round(t, 4))
        return {"state": "ready", "cuts": out}

    def scene_exact(self, file_id: str, t: float, radius: float) -> Dict[str, Any]:
        """The exact moment of the picture change nearest to t (between two frames), or found False."""
        from ..analysis import shots
        src = self.resolve_input(file_id)
        radius = max(0.1, min(2.0, radius))
        got = shots.refine_cut(src, t, radius=radius)
        return {"t": got, "found": abs(got - t) > 1e-6 or False}

    def even_points(self, file_id: str, split_id: str, layer: str, strength: int) -> List[List[float]]:
        """The Even out curve of a file (music, or the video itself) or of a split layer (in the video's time)."""
        from ..analysis import evenout
        cache = str(self.thumbs)
        if split_id:
            info = self.splitter.store.resolve(split_id)
            if not info or layer not in info["files"]:
                raise EditForgeError("That sound layer was not found.", "Open Sound and split the sound again.")
            return evenout.shifted(evenout.envelope(info["files"][layer], strength, cache), info["start"])
        return evenout.envelope(self.resolve_input(file_id), strength, cache)

    def loud_curve(self, job_id: str) -> Dict[str, Any]:
        """Sound check: how loud a finished (preview) video is, moment by moment (short-term LUFS every half second),
        and the stretches that are clearly too loud or too quiet next to the YouTube level."""
        import subprocess
        job = self.store.get(job_id)
        if not job or job.get("status") != "done" or not job.get("output_path"):
            raise EditForgeError("That check is not ready.", "Wait until it is done.")
        r = subprocess.run([get_tools().ffmpeg, "-nostdin", "-hide_banner", "-i", job["output_path"], "-map", "0:a:0", "-vn",
                            "-af", "ebur128=metadata=1,ametadata=mode=print:key=lavfi.r128.S:file=-", "-f", "null", "-"],
                           capture_output=True, text=True, check=False)
        pts, t = [], None
        for line in r.stdout.splitlines():
            m = re.search(r"pts_time:([\d.]+)", line)
            if m:
                t = float(m.group(1))
                continue
            m = re.match(r"lavfi\.r128\.S=(-?[\d.]+|-inf)", line)
            if m and t is not None:
                v = -70.0 if m.group(1) == "-inf" else max(-70.0, float(m.group(1)))
                if not pts or t - pts[-1][0] >= 0.5:
                    pts.append([round(t, 2), round(v, 1)])
        # problem stretches: clearly louder than YouTube's level, or clearly quieter where there is sound
        bad: List[Dict[str, Any]] = []
        for tt, v in pts:
            kind = "loud" if v > -8.0 else "quiet" if -45.0 < v < -26.0 else ""
            if kind and bad and bad[-1]["kind"] == kind and tt - bad[-1]["end"] <= 1.01:
                bad[-1]["end"] = tt
            elif kind:
                bad.append({"kind": kind, "start": max(0.0, tt - 3.0), "end": tt})       # short-term = the 3 s before
        bad = [b for b in bad if b["end"] - b["start"] >= 3.4]
        # dead air: no sound at all for 2 seconds or more
        from ..analysis.silence import detect_silences
        try:
            for a, b in detect_silences(job["output_path"], -60.0, 2.0):
                bad.append({"kind": "silent", "start": round(a, 2), "end": round(b, 2)})
        except EditForgeError:
            pass
        warm = [x for x in pts if x[0] >= 3.0]          # short-term loudness needs 3 s of sound before it means anything
        # steady noise (hiss, hum, wind) with nothing else: quiet, and hardly changing for 4 seconds
        for k in range(0, max(0, len(warm) - 8), 4):
            w = [v for _, v in warm[k:k + 8]]
            if all(-58.0 < v < -38.0 for v in w) and max(w) - min(w) < 2.0:
                a, b = max(0.0, warm[k][0] - 3.0), warm[k + 7][0]
                if bad and bad[-1]["kind"] == "noisy" and a <= bad[-1]["end"]:
                    bad[-1]["end"] = b
                else:
                    bad.append({"kind": "noisy", "start": a, "end": b})
        bad.sort(key=lambda b: b["start"])
        return {"points": pts, "problems": bad, "loudness": (job.get("result") or {}).get("loudness")}

    def silences(self, pid: str, noise_db: float, min_s: float) -> Dict[str, Any]:
        """Silent stretches of a project's video (source time): of the Voices track when the sound is split, else of the
        sound itself. For Remove silence."""
        from ..analysis.silence import detect_silences
        proj = project_mod.clean_project(self.load_project(pid), 1e9)
        src = self.resolve_input(str(proj["source"]))
        info = probe_media(src)
        if not info.has_audio:
            raise EditForgeError("This video has no sound, so there is no silence to find.", "")
        sid = proj["settings"].get("mix_split") or ""
        split = self.splitter.store.resolve(sid) if sid else None
        noise_db, min_s = max(-70.0, min(-20.0, noise_db)), max(0.2, min(10.0, min_s))
        if split and "voices" in split["files"]:
            found = [(a + split["start"], b + split["start"]) for a, b in detect_silences(split["files"]["voices"], noise_db, min_s)]
            what = "voices"
        else:
            found = detect_silences(src, noise_db, min_s, duration=info.duration)
            what = "sound"
        return {"ranges": [[round(a, 3), round(b, 3)] for a, b in found], "from": what}

    def voices(self, pid: str, of: str = "voices") -> Dict[str, Any]:
        """When someone talks in this project's video (source time), for 'Music goes down under voices'."""
        proj = project_mod.clean_project(self.load_project(pid), 1e9)
        src = self.resolve_input(str(proj["source"]))
        info = probe_media(src)
        split = bool(proj["settings"].get("mix_split")) and bool(self.splitter.store.resolve(proj["settings"]["mix_split"]))
        of = of if of in project_mod.MIX_LAYERS else "voices"
        return {"ranges": project_mod.activity_ranges(proj, src, of, info, str(self.home)), "from": "voices" if split else "sound", "of": of}

    def resplit_status(self, pid: str) -> Dict[str, Any]:
        job = getattr(self, "resplits", {}).get(pid)
        if not job:
            return {"state": "none"}
        out = dict(job)
        if out["state"] == "running" and not out.get("pull"):
            sp = self.splitter.status()
            out["progress"] = round(0.9 * float(sp.get("progress") or 0), 3)
        return out

    def _wait_split(self, st: Dict[str, Any], job: Dict[str, Any], p0: float, p1: float) -> Dict[str, Any]:
        """Wait for the splitter (it does one thing at a time) and return the finished split."""
        while True:
            cur = self.splitter.status()
            if cur.get("state") == "ready":
                break
            if cur.get("state") in ("failed", "idle"):
                raise EditForgeError(cur.get("error") or "Separating again was stopped.", "Try again.")
            job["progress"] = p0 + (p1 - p0) * float(cur.get("progress") or 0.0)
            time.sleep(0.4)
        got = self.splitter.store.resolve(str(cur.get("id") or st.get("id") or ""))
        if not got:
            raise EditForgeError("The new separation was not found.", "Try again.")
        return got

    def _resplit_run(self, pid: str, sid: str, base: Dict[str, Any], layer: str, rs: List[List[float]], a: float, move_found: bool,
                     job: Dict[str, Any], st: Dict[str, Any]) -> None:
        """Two passes with the strongest setting: the chosen parts are split, then their clean part is split once more,
        so what hides in them is not missed. The clean part stays on the chosen track; everything found goes to its own
        'found again' track by kind (voices / music / effects), added to what an earlier Separate again found."""
        import subprocess
        from ..splitter import FOUND, LAYERS, MODEL_ID
        try:
            p1 = self._wait_split(st, job, 0.0, 0.5)
            off1 = p1["start"]                                  # stem time where pass 1 begins
            st2 = self.splitter.start(p1["files"][layer], 0.0, 0.0, "best")
            p2 = self._wait_split(st2, job, 0.5, 0.95)
            off2 = off1 + p2["start"]                           # stem time where pass 2 begins
            S0 = base["start"]
            inside = "+".join(f"between(t,{r[0] - S0:.4f},{r[1] - S0:.4f})" for r in rs)
            stamp = time.strftime("%Y%m%d%H%M%S")
            d = Path(base["dir"]).parent / (Path(base["dir"]).name.split("~")[0] + "~" + stamp)
            d.mkdir(parents=True, exist_ok=True)
            norm = ":normalize=0" if get_tools().amix_normalize else ""

            def run(fg: str, inputs: List[str], out: Path) -> None:
                cmd = [get_tools().ffmpeg, "-nostdin", "-v", "error", "-y"]
                for i in inputs:
                    cmd += ["-i", i]
                cmd += ["-filter_complex", fg, "-map", "[z]", "-c:a", "flac", str(out)]
                r = subprocess.run(cmd, capture_output=True, text=True, check=False)
                if r.returncode != 0:
                    raise EditForgeError("The cleaned sound could not be made.", (r.stderr or "")[-200:])

            def mix(parts: List[tuple], keep: Optional[str], out: Path, add: bool = False) -> None:
                """Inside the chosen parts: the sum of parts [(file, delay s)]. Outside them: keep (or silence). With add,
                keep is also heard inside (what was found there before stays)."""
                ins = [keep or base["files"][layer]] + [f for f, _ in parts]
                first = ("anull" if add else f"volume=volume=0:enable='{inside}'") if keep else "volume=0"
                fg = f"[0:a]{first}[o];"
                labels = []
                for i, (_, dl) in enumerate(parts, start=1):
                    fg += f"[{i}:a]adelay={int(round(dl * 1000))}:all=1,volume=volume=0:enable='not({inside})'[n{i}];"
                    labels.append(f"[n{i}]")
                fg += f"[o]{''.join(labels)}amix=inputs={len(parts) + 1}:duration=first:dropout_transition=0{norm}{'' if norm else f',volume={len(parts) + 1}'}[z]"
                run(fg, ins, out)

            for k in LAYERS:
                if k != layer:                                  # the other tracks stay exactly as they were
                    shutil.copyfile(base["files"][k], d / (k + ".flac"))
            # the chosen parts: only the clean part of the second pass; everywhere else the track as it was
            mix([(p2["files"][layer], off2)], base["files"][layer], d / (layer + ".flac"))
            if base["files"].get(FOUND):                        # an older combined 'found again' track stays as it was
                shutil.copyfile(base["files"][FOUND], d / (FOUND + ".flac"))
            for k in LAYERS:                                    # what both passes found, by kind
                key = "found_" + k
                had = base["files"].get(key)
                if k == layer:
                    if had:
                        shutil.copyfile(had, d / (key + ".flac"))
                    continue
                mix([(p1["files"][k], off1), (p2["files"][k], off2)], had, d / (key + ".flac"), add=True)
            found_from = sorted(set(base.get("found_from") or []) | {layer})
            atomic_write_json(d / "split.json", {"model": MODEL_ID, "start": base["start"], "end": base["end"], "seconds": 0, "mode": "best",
                                                 "when": int(time.time()), "version": __version__, "derived": True, "from": sid,
                                                 "quality": None, "found_from": found_from})
            new_id = sid.split("/")[0] + "/" + d.name
            with self._task_lock:
                proj = self.load_project(pid)
                proj["settings"]["mix_split"] = new_id
                atomic_write_json(self.project_path(pid), proj)
            job.update(state="done", progress=1.0, id=new_id, when=time.time())
        except Exception as exc:  # noqa: BLE001 - shown to the person
            job.update(state="failed", error=getattr(exc, "message", None) or str(exc)[:200], when=time.time())

    PEAK_RATE = 50                                    # loudness values a second for the sound track on the timeline

    def peaks(self, src: str) -> Optional[Path]:
        """How loud the sound is, PEAK_RATE values a second (one byte each), for the sound track drawn under the
        video. Made once in the background (low priority) and kept in <home>/thumbs. None while it is being made."""
        fp = self.fingerprint(src)
        out = self.thumbs / (fp + "_peaks.u8")
        if out.is_file():
            return out
        with self._task_lock:
            busy = getattr(self, "_peaks_busy", None)
            if busy is None:
                busy = self._peaks_busy = set()
            if fp in busy:
                return None
            busy.add(fp)
        threading.Thread(target=self._make_peaks, args=(src, out, fp), name="editforge-peaks", daemon=True).start()
        return None

    def _make_peaks(self, src: str, out: Path, fp: str) -> None:
        import subprocess
        try:
            import numpy as np
            sr, step = 8000, 8000 // self.PEAK_RATE
            cmd = [get_tools().ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-i", src, "-map", "0:a:0", "-vn",
                   "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"]
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, preexec_fn=_nice_fn(),
                                    creationflags=_low_flags())
            vals: List[Any] = []
            rest = b""
            assert proc.stdout is not None
            while True:
                buf = proc.stdout.read(step * 2 * 2000)
                if not buf:
                    break
                buf = rest + buf
                n = len(buf) // (step * 2)
                rest = buf[n * step * 2:]
                if n:
                    a = np.abs(np.frombuffer(buf[: n * step * 2], dtype="<i2").astype(np.int32)).reshape(n, step).max(axis=1)
                    vals.append(a)
            proc.wait()
            if rest:
                vals.append(np.array([np.abs(np.frombuffer(rest[: len(rest) // 2 * 2], dtype="<i2").astype(np.int32)).max(initial=0)]))
            arr = np.concatenate(vals) if vals else np.zeros(0, dtype=np.int32)
            # square root: quiet talk still shows, loud parts do not fill everything
            u8 = np.clip(np.sqrt(arr / 32768.0) * 255.0, 0, 255).astype(np.uint8)
            self.thumbs.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(".tmp")
            tmp.write_bytes(u8.tobytes())
            tmp.replace(out)
        except Exception:  # noqa: BLE001 - no sound track: nothing to draw
            try:
                self.thumbs.mkdir(parents=True, exist_ok=True)
                out.write_bytes(b"")
            except OSError:
                pass
        finally:
            with self._task_lock:
                self._peaks_busy.discard(fp)

    def thumbnail(self, src: str, at: float, height: int = 96, exact: bool = False) -> Optional[Path]:
        """A small JPEG of the picture at ``at`` seconds (made once, then kept). None if it cannot be made.
        exact: that very frame, from the video itself (for the timeline zoomed in to single frames)."""
        ms = max(0, int(round(at * 1000)))
        out = self.thumbs / (f"{self.fingerprint(src)}_{ms}{'_x' if exact else ''}.jpg" if height == 96 else f"{self.fingerprint(src)}_{ms}_h{height}.jpg")
        if out.is_file() and out.stat().st_size > 0:
            return out
        if exact:
            light = None
        elif height == 96 and abs(at - round(at)) < 0.01:          # whole seconds come from the picture strip (made in one pass)
            strip = self.previews.strip_picture(src, at)
            if strip is not None:
                return strip
        light = None if exact else self.previews.path_for(src)          # the light copy decodes many times faster than a big original
        if light is not None and light.is_file() and light.stat().st_size > 0:
            src = str(light)
        part = out.with_name(out.name + f".{uuid.uuid4().hex[:8]}.part")
        with self._thumb_slots:
            res = run_ffmpeg(["-y", "-ss", f"{ms / 1000:.3f}", "-i", src, "-map", "0:v:0", "-frames:v", "1", "-vf", f"scale=-2:{height}",
                              "-q:v", "6", "-f", "image2", str(part)], timeout=30)
        if res.ok and part.is_file() and part.stat().st_size > 0:
            os.replace(part, out)
            return out
        try:
            part.unlink()
        except OSError:
            pass
        return None

    # ---- projects ----------------------------------------------------------------------------------
    def project_path(self, pid: str) -> Path:
        if not re.fullmatch(PROJECT_ID, pid or ""):
            raise EditForgeError("That project id is not valid.", "Open the project from the list.")
        return self.projects / f"{pid}.json"

    def load_project(self, pid: str) -> Dict[str, Any]:
        path = self.project_path(pid)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise EditForgeError("I can't find that project any more.", "Open another project, or start a new one.")
        if not isinstance(data, dict):
            raise EditForgeError("That project file is damaged.", "Start a new project.")
        return data

    def save_project(self, pid: str, raw: Dict[str, Any], created: Optional[float] = None, old: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Clean and store a project. The source video must still exist (its length limits the pieces)."""
        src = self.resolve_input(str(raw.get("source") or ""))
        info = probe_media(src)
        proj = project_mod.clean_project(raw, info.duration)
        old = old or {}
        proj.update({"id": pid, "created": created or time.time(), "updated": time.time(),
                     "opened": float(old.get("opened") or time.time()), "trashed": float(old.get("trashed") or 0),
                     "src": {"name": Path(src).name, "size": os.path.getsize(src), "duration": round(info.duration, 3),
                             "has_video": info.has_video, "path": self.link_path(proj["source"]) or ""}})
        for key in project_mod.META_KEYS:                       # the page never sends these: they stay as they were
            if key in old:
                proj[key] = old[key]
        atomic_write_json(self.project_path(pid), proj)
        return proj

    # ---- work done in the background for a project (scenes), that goes on when its page is closed ----------------
    def _quick_copy(self, src: str, duration: float) -> Optional[str]:
        """The light copy of a video, when it is finished and as long as the video: reading it is about three times
        quicker than a full-size movie, and it has the same frames at the same times."""
        p = self.previews.path_for(src)
        if self.previews.status(src).get("state") != "ready" or not p.is_file():
            return None
        try:
            if abs(probe_media(str(p)).duration - duration) > 0.6:
                return None
        except Exception:  # noqa: BLE001
            return None
        return str(p)

    def start_scenes(self, pid: str) -> Dict[str, Any]:
        """Separate scenes in the background: the scenes are found (one video at a time, the others wait in line) and
        put into the project when they are ready, also when its page is closed. Returns the project's task."""
        from ..analysis import shots
        proj = self.load_project(pid)
        if (proj.get("stage") or "edit") != "edit":
            raise EditForgeError("Scenes are separated in Edit.", "Open the Edit version of this video.")
        if not shots.available():
            raise EditForgeError("Finding scenes needs the 'numpy' add-on.", "Install the newest version of Nyenz Edit.")
        src = self.resolve_input(str(proj["source"]))
        info = probe_media(src)
        if not info.has_video:
            raise EditForgeError("This video has no picture, so it has no scenes.", "Choose a video.")
        if not any(not p.get("off") for p in proj.get("pieces") or []):
            raise EditForgeError("'" + str(proj.get("name")) + "' has nothing on its timeline.", "Put a section back first.")
        with self._task_lock:
            proj = self.load_project(pid)
            if not (isinstance(proj.get("task"), dict) and proj["task"].get("kind") == "scenes"):
                proj["task"] = {"kind": "scenes", "since": time.time()}
                proj.pop("task_done", None)
                atomic_write_json(self.project_path(pid), proj)
        st = self.scenes.start(src, info.duration, True)
        if st["state"] == "ready":
            self._scenes_done(src)
        return self.task_of(self.load_project(pid))

    def stop_scenes(self, pid: str) -> Dict[str, Any]:
        with self._task_lock:
            proj = self.load_project(pid)
            if not proj.get("task"):
                return self.task_of(proj)
            proj.pop("task", None)
            atomic_write_json(self.project_path(pid), proj)
        fp = self._fp_of(str(proj.get("source") or ""))
        if fp and not any(d.get("task") and self._fp_of(str(d.get("source") or "")) == fp for d in self.all_projects()):
            try:
                self.scenes.stop(self.resolve_input(str(proj["source"])))
            except EditForgeError:
                pass
        return self.task_of(self.load_project(pid))

    def _scenes_done(self, src: str) -> None:
        """The scenes of a video are ready (or could not be found): every project waiting for them gets them now."""
        from ..analysis import shots
        try:
            fp = self.fingerprint(src)
        except OSError:
            return
        st = self.scenes.status(src)
        feats = self.scenes.features(src) if st["state"] == "ready" else None
        with self._task_lock:
            for d in self.all_projects():
                task = d.get("task") if isinstance(d.get("task"), dict) else None
                if not task or task.get("kind") != "scenes" or self._fp_of(str(d.get("source") or "")) != fp:
                    continue
                if st["state"] == "ready":
                    before = [dict(p) for p in d.get("pieces") or []]
                    new, count = shots.separate(before, st["scenes"], feats)
                    if len(new) > project_mod.MAX_PIECES:
                        d["task_done"] = {"kind": "scenes", "ok": False, "when": time.time(), "error": "That would make too many sections."}
                    else:
                        d["pieces"] = new
                        d["rule"] = {"interval": 0, "group": 1, "picks": [], "action": "", "hand": True, "scenes": True,
                                     "thin": project_mod.step_flags(d)["thin"]}
                        d["task_done"] = {"kind": "scenes", "ok": True, "when": time.time(), "scenes": count, "before": before, "seen": False}
                        d["updated"] = time.time()
                elif st["state"] == "failed":
                    d["task_done"] = {"kind": "scenes", "ok": False, "when": time.time(), "error": st.get("error") or "The scenes could not be found."}
                else:
                    continue                                   # still waiting (it was started again)
                d.pop("task", None)
                atomic_write_json(self.project_path(d["id"]), d)

    def resume_tasks(self) -> None:
        """At start: the app was closed while scenes were being found. Go on with them."""
        for d in self.all_projects():
            if isinstance(d.get("task"), dict) and d["task"].get("kind") == "scenes":
                try:
                    self.start_scenes(d["id"])
                except Exception:  # noqa: BLE001 - the video is gone: the task ends with a message
                    try:
                        with self._task_lock:
                            p = self.load_project(d["id"])
                            p.pop("task", None)
                            p["task_done"] = {"kind": "scenes", "ok": False, "when": time.time(), "error": "The video could not be read."}
                            atomic_write_json(self.project_path(d["id"]), p)
                    except EditForgeError:
                        pass

    def task_of(self, proj: Dict[str, Any]) -> Dict[str, Any]:
        """What the page and the Home card show: {'state': 'none'|'queued'|'running'|'done'|'failed', ...}."""
        task = proj.get("task") if isinstance(proj.get("task"), dict) else None
        if task:
            try:
                st = self.scenes.status(self.resolve_input(str(proj["source"])))
            except EditForgeError:
                st = {"state": "failed", "error": "The video is gone."}
            state = st.get("state")
            if state == "ready":                              # finished a moment ago: put in now
                self._scenes_done(self.resolve_input(str(proj["source"])))
                return self.task_of(self.load_project(proj["id"]))
            return {"kind": "scenes", "state": state if state in ("queued", "running") else "queued", "progress": st.get("progress", 0.0),
                    "place": st.get("place", 0), "since": task.get("since", 0)}
        done = proj.get("task_done") if isinstance(proj.get("task_done"), dict) else None
        if done:
            return {"kind": done.get("kind"), "state": "done" if done.get("ok") else "failed", "scenes": done.get("scenes", 0),
                    "error": done.get("error", ""), "when": done.get("when", 0), "seen": bool(done.get("seen", True))}
        return {"state": "none"}

    def activity(self) -> Dict[str, Any]:
        """Everything the app is working on, for the Activity list on every page: what, for which project, how far,
        and where to go to see it. Finished items stay for 15 minutes."""
        now = time.time()
        items: List[Dict[str, Any]] = []
        projects = self.all_projects()
        sets = {d["id"]: d for d in self.all_clipsets()}
        waiting_fps = set()
        for d in projects:
            if not (d.get("task") or d.get("task_done")):
                continue
            t = self.task_of(d)
            name = str(d.get("name") or "Project")
            base = {"kind": "scenes", "title": name, "link": "/edit?p=" + d["id"], "project": d["id"]}
            if t["state"] in ("queued", "running"):
                waiting_fps.add(self._fp_of(str(d.get("source") or "")))
                items.append(dict(base, state=t["state"], progress=t.get("progress", 0.0), since=t.get("since", 0),
                                  what="Waiting to separate scenes" + (f" ({t['place']} in line)" if t.get("place") else "") if t["state"] == "queued" else "Separating scenes",
                                  stop="/api/projects/" + d["id"] + "/scenes-stop"))
            elif t["state"] in ("done", "failed") and now - float(t.get("when") or 0) < 900:
                items.append(dict(base, state=t["state"], progress=1.0, since=t.get("when", 0),
                                  what=(f"{t.get('scenes', 0)} scenes separated" if t["state"] == "done" else "Scenes: " + str(t.get("error") or "failed"))))
        for j in self.scenes.jobs():                      # Find scenes in a clip project (no Edit project waits for it)
            src = str(j.get("src") or "")
            try:
                if self.fingerprint(src) in waiting_fps:
                    continue
            except OSError:
                continue
            cs = next((c for c in sets.values() if self._fp_of(str(c.get("source") or "")) == self.fingerprint(src)), None)
            items.append({"kind": "scenes", "title": cs.get("name") if cs else j.get("name"), "what": "Finding scenes" if j["state"] == "running" else "Waiting to find scenes",
                          "state": j["state"], "progress": j.get("progress", 0.0), "since": j.get("since", 0),
                          "link": "/clips?c=" + cs["id"] if cs else "", "stop": "/api/activity/stop/scenes/" + self.fingerprint(src),
                          "stop_tip": "Stop finding scenes in this video. You can find them again later (Find scenes, or Separate scenes)."})
        groups: Dict[str, Dict[str, Any]] = {}
        for job in self.store.list(300):
            opts = job.get("options") if isinstance(job.get("options"), dict) else {}
            status = job["status"]
            recent = status in ("done", "failed") and now - float(job.get("updated") or 0) < 900
            if status not in ("queued", "running") and not recent:
                continue
            if opts.get("preview"):
                continue
            cid = str(opts.get("clipset") or "")
            if cid:
                g = groups.setdefault(cid, {"n": 0, "done": 0, "busy": 0, "failed": 0, "progress": 0.0, "since": 0.0})
                g["n"] += 1
                g["since"] = max(g["since"], float(job.get("updated") or 0))
                if status == "done":
                    g["done"] += 1
                    g["progress"] += 1.0
                elif status == "failed":
                    g["failed"] += 1
                else:
                    g["busy"] += 1
                    g["progress"] += float(job.get("progress") or 0)
                continue
            pid = str(opts.get("project_id") or "")
            proj = next((d for d in projects if d["id"] == pid), None)
            title = str(proj.get("name")) if proj else str(opts.get("output_name") or "Video")
            items.append({"kind": "export", "title": title, "state": "done" if status == "done" else status,
                          "what": {"queued": "Waiting to export", "running": "Exporting", "done": "Exported", "failed": "Export failed"}[status],
                          "progress": 1.0 if status == "done" else float(job.get("progress") or 0), "since": float(job.get("updated") or 0),
                          "link": ("/final?p=" + pid) if proj else "", "job": job["id"]})
        for cid, g in groups.items():
            cs = sets.get(cid)
            busy = g["busy"] > 0
            items.append({"kind": "clips", "title": str((cs or {}).get("name") or "Clips"), "state": "running" if busy else ("failed" if g["failed"] else "done"),
                          "what": (f"Making clips · {g['done']} of {g['n']} made" if busy else f"{g['done']} clips made" + (f", {g['failed']} failed" if g["failed"] else "")),
                          "progress": g["progress"] / max(1, g["n"]), "since": g["since"], "link": "/clips?c=" + cid if cs else "/?phase=made"})
        for k, v in self.previews.running():
            items.append({"kind": "copy", "title": str(v.get("name") or "A video"), "what": "Making a light copy for smooth playing", "state": "running",
                          "progress": float(v.get("progress") or 0), "since": float(v.get("since") or 0), "link": "",
                          "stop": "/api/activity/stop/copy/" + k, "stop_label": "Pause",
                          "stop_tip": "Pause it. The parts already made are kept; it carries on when you open this video again (until then it plays the original)."})
        for r in self.auto.all():                          # Automation runs
            if r.get("trashed"):
                continue
            if r.get("state") == "review":
                items.append({"kind": "auto", "title": str(r.get("name") or "Automation"), "state": "running",
                              "what": "Automation · waiting for your choices", "progress": self.auto.progress(r)[0],
                              "since": float(r.get("started") or r.get("created") or 0), "link": "/?phase=auto",
                              "stop": "/api/auto/" + r["id"] + "/stop", "stop_tip": "Stop this automation."})
            elif r.get("state") in ("running", "waiting"):
                f, _eta = self.auto.progress(r)
                cur = next((s_ for s_ in r.get("steps") or [] if s_.get("state") == "running"), None)
                items.append({"kind": "auto", "title": str(r.get("name") or "Automation"), "state": "running" if r["state"] == "running" else "queued",
                              "what": ("Automation · " + cur["name"]) if cur else "Automation · waiting", "progress": f,
                              "since": float(r.get("started") or r.get("created") or 0), "link": "/?phase=auto",
                              "stop": "/api/auto/" + r["id"] + "/stop", "stop_tip": "Stop this automation. What it made so far is kept."})
            for vid_, fin in (r.get("finals") or {}).items():
                if fin.get("state") in ("running", "waiting"):
                    cur = next((s_ for s_ in fin.get("steps") or [] if s_.get("state") == "running"), None)
                    items.append({"kind": "auto", "title": str(r.get("name") or "Automation"), "state": "running" if fin["state"] == "running" else "queued",
                                  "what": ("Automation Final · " + cur["name"]) if cur else "Automation Final · waiting", "progress": self.auto.final.progress(fin)[0],
                                  "since": float(fin.get("started") or 0) or now, "link": "/?phase=auto",
                                  "stop": "/api/auto/" + r["id"] + "/final/" + vid_ + "/stop", "stop_tip": "Stop making this Final."})
            if r.get("state") in ("done", "failed") and now - float(r.get("ended") or 0) < 900:
                items.append({"kind": "auto", "title": str(r.get("name") or "Automation"), "state": r["state"],
                              "what": "Automation ready to check" if r["state"] == "done" else "Automation failed: " + str(r.get("error") or "")[:120],
                              "progress": 1.0, "since": float(r.get("ended") or 0), "link": "/?phase=auto"})
        for rp, rj in list(getattr(self, "resplits", {}).items()):
            if rj["state"] == "running" or now - float(rj.get("when") or 0) < 900:
                st_r = self.resplit_status(rp)
                items.append({"kind": "split", "title": rj["name"] or "Sound", "state": st_r["state"] if st_r["state"] != "none" else "done",
                              "what": {"running": ("Pulling " + rj["pull"] + " out of the " + rj["layer"] + " (" + str(rj.get("message") or "") + ")") if rj.get("pull")
                                       else "Separating the chosen " + rj["layer"] + " parts again",
                                       "done": ("Pulled " + rj["pull"] + " out of the " + rj["layer"]) if rj.get("pull") else "The chosen parts are separated again",
                                       "failed": "Separating again failed"}.get(st_r["state"], ""), "progress": float(st_r.get("progress") or 0),
                              "since": float(rj.get("since") or 0), "link": "/final?p=" + rp, "project": rp})
        sp = self.splitter.status()
        if sp.get("state") in ("running", "downloading") and not any(r["state"] == "running" for r in getattr(self, "resplits", {}).values()):
            items.append({"kind": "split", "title": "Sound", "what": "Splitting voices, music and effects", "state": "running",
                          "progress": float(sp.get("progress") or 0), "since": 0, "link": ""})
        order = {"running": 0, "queued": 1, "failed": 2, "done": 3}
        items.sort(key=lambda i: (order.get(i["state"], 4), -float(i.get("since") or 0)))
        return {"items": items, "busy": sum(1 for i in items if i["state"] in ("running", "queued"))}

    def edit_project(self, pid: str, **fields: Any) -> Dict[str, Any]:
        """Change a few fields of a stored project without checking its video (it may be missing)."""
        with self._task_lock:
            proj = self.load_project(pid)
            proj.update(fields)
            atomic_write_json(self.project_path(pid), proj)
        return proj

    def all_projects(self) -> List[Dict[str, Any]]:
        """Every stored project, to read (change one with load_project / patch_project, never here)."""
        return [d for d in self._docs(self.projects) if isinstance(d.get("pieces"), list)]

    def _docs(self, folder: Path) -> List[Dict[str, Any]]:
        """The JSON files of a folder. A file is read again only when it changed (its time or size): Home, Activity and
        Automation ask for this every second, and reading 250 projects each time took half a second."""
        out: List[Dict[str, Any]] = []
        with self._docs_lock:
            known = self._docs_known.setdefault(str(folder), {})
            here = set()
            try:
                entries = list(os.scandir(folder))
            except OSError:
                return out
            for e in entries:
                if not e.name.endswith(".json"):
                    continue
                try:
                    st = e.stat() if os.name != "nt" else os.stat(e.path)      # (Windows' folder listing can show an old size)
                    sig = (st.st_mtime_ns, st.st_size)
                    old = known.get(e.name)
                    if old is None or old[0] != sig:
                        with open(e.path, encoding="utf-8") as fh:
                            d = json.load(fh)
                        old = known[e.name] = (sig, d if isinstance(d, dict) and d.get("id") else None)
                except (OSError, ValueError):
                    known.pop(e.name, None)
                    continue
                here.add(e.name)
                if old[1] is not None:
                    out.append(dict(old[1]))
            for gone in set(known) - here:
                del known[gone]
        return out

    def _length_of(self, d: Dict[str, Any]) -> float:
        """How long a stored project plays, worked out once per saved state."""
        key = (d["id"], d.get("updated"), len(d["pieces"]))
        with self._docs_lock:
            v = self._lengths.get(key)
        if v is None:
            v = round(project_mod.step_length(project_mod.clean_project(d, 1e9)["pieces"]), 3)
            with self._docs_lock:
                if len(self._lengths) > 5000:
                    self._lengths.clear()
                self._lengths[key] = v
        return v

    def list_projects(self) -> List[Dict[str, Any]]:
        """The Home screen's cards: newest opened first. 'missing' when the video was moved or deleted."""
        out = []
        for d in self.all_projects():
            try:
                src = d.get("src") if isinstance(d.get("src"), dict) else {}
                try:
                    path = self.resolve_input(str(d["source"]))
                    missing = False
                    size, dur = os.path.getsize(path), float(src.get("duration") or 0)
                except EditForgeError:
                    path, missing = "", True
                    size, dur = int(src.get("size") or 0), float(src.get("duration") or 0)
                pieces = d["pieces"]
                out.append({"id": d["id"], "name": d["name"], "source": d["source"], "source_name": str(d["source"]).rsplit("/", 1)[-1],
                            "pieces": len(pieces), "updated": d.get("updated", 0), "opened": d.get("opened") or d.get("updated", 0),
                            "trashed": d.get("trashed") or 0, "missing": missing, "size": size, "duration": dur,
                            "length": self._length_of(d),
                            "steps": len(d.get("steps") or []), "has_video": bool(src.get("has_video", True)),
                            "stage": d.get("stage") if d.get("stage") in project_mod.STAGES else "edit",
                            "parent": str(d.get("parent") or ""), "version": str(d.get("version") or ""), "auto": str(d.get("auto") or ""),
                            "linked": str(d["source"]).startswith("l/"), "where": self.link_path(str(d["source"])) or path,
                            "task": self.task_of(d) if (d.get("task") or d.get("task_done")) else {"state": "none"},
                            "thumb_at": _thumb_time(pieces, dur), "done": project_mod.step_flags(d)})
            except (KeyError, TypeError, ValueError):
                continue
        made = {d["parent"] for d in out if d["version"] and not d["trashed"] and d["stage"] == "edit"}
        by_id = {d["id"]: d for d in out}
        sent = {d["parent"]: d["id"] for d in out if d["stage"] == "final" and not d["trashed"] and d["parent"]}
        for d in out:
            d["done"]["made_versions"] = d["id"] in made     # Odd / Even were already made from this clip
            d["sent"] = sent.get(d["id"], "")                # its Final project, when it was sent on
            root, seen = d, set()                            # the first project of this video: its folder on Home
            while root["parent"] in by_id and root["id"] not in seen:
                seen.add(root["id"])
                root = by_id[root["parent"]]
            d["root"], d["root_name"] = root["id"], root["name"]
        return sorted(out, key=lambda d: d["opened"], reverse=True)

    def _fp_of(self, source: str) -> str:
        try:
            return self.fingerprint(self.resolve_input(str(source)))
        except Exception:  # noqa: BLE001 - a missing file has nothing to clean
            return ""

    def _drop_upload(self, source: str) -> int:
        """A sent-in copy (not linked) that no project or clip project uses any more is deleted. Returns the bytes freed."""
        m = re.fullmatch(r"u/([0-9a-f]{12})/[^/\\]+", source)
        if not m or m.group(1) in self.used_uploads():
            return 0
        d = self.uploads / m.group(1)
        size = sum(f.stat().st_size for f in d.rglob("*") if f.is_file()) if d.is_dir() else 0
        shutil.rmtree(d, ignore_errors=True)
        return 0 if d.exists() else size

    def drop_video_caches(self, fp: str) -> int:
        """After a project is deleted for good: remove the light copy and the small pictures of its video at once
        (they can be GBs for a long movie), unless another project, clip project (also in the trash) still uses that video.
        Your own video file and made clips are never touched. Returns the bytes freed."""
        if not fp:
            return 0
        for d in self.all_projects() + self.all_clipsets():
            if self._fp_of(str(d.get("source") or "")) == fp:
                return 0
        busy = {Path(k).name for k, v in self.previews._jobs.items() if v.get("state") == "running"}
        freed = 0

        def gone(f: Path) -> int:
            try:
                size = f.stat().st_size
            except OSError:
                return 0
            return size if _unlink(f) else 0
        for f in list(self.previews.folder.glob(fp + ".*")):
            if f.name not in busy:
                freed += gone(f)
        if not busy.intersection(f.name for f in self.previews.folder.glob(fp + ".*")):
            _unlink(self.thumbs / (fp + "_s.done"))
            for f in list(self.thumbs.glob(fp + "_*.jpg")) + list(self.thumbs.glob(fp + "_peaks.u8")):
                freed += gone(f)
        return freed

    def start_subjects(self, pid: str) -> Dict[str, Any]:
        """Find who to follow in a project's sections (for the tall / square preview), in the background. Saved per video,
        so the export uses the same finds."""
        from ..analysis import subjects as SU
        proj = project_mod.clean_project(self.load_project(pid), 1e9)
        src = self.resolve_input(str(proj["source"]))
        info = probe_media(src)
        if not info.has_video:
            raise EditForgeError("This file has no picture to follow anything in.", "Choose a video.")
        ranges = [(p["start"], p["end"]) for p in proj["pieces"] if not p["off"]]
        if not hasattr(self, "subject_jobs"):
            self.subject_jobs = {}
        job = self.subject_jobs.get(pid)
        if job and job["state"] == "running":
            return {k: v for k, v in job.items() if k != "samples"}
        job = {"state": "running", "progress": 0.0, "error": "", "name": str(proj.get("name") or ""), "since": time.time(),
               "message": "Finding who to follow" if SU.ready(self.home) else "Downloading the tracking model (36 MB, once)"}
        self.subject_jobs[pid] = job

        def run() -> None:
            try:
                if not SU.ready(self.home):
                    SU.download(self.home, lambda f: job.update(progress=0.2 * f))
                job["message"] = "Finding who to follow"
                p0 = float(job["progress"])
                fp = self.fingerprint(src)
                samples = SU.Finder(self.home / "subjects", self.home).find(src, fp, ranges, info.width, info.height,
                                                                           progress=lambda f: job.update(progress=p0 + (1 - p0) * 0.99 * f))
                job.update(state="done", progress=1.0, samples=samples, fp=fp, when=time.time())
            except Exception as exc:  # noqa: BLE001 - shown to the person
                job.update(state="failed", error=getattr(exc, "message", None) or str(exc)[:200], when=time.time())
        threading.Thread(target=run, name="editforge-subjects", daemon=True).start()
        return {k: v for k, v in job.items() if k != "samples"}

    def subjects_status(self, pid: str, near: Optional[Sequence[Optional[float]]] = None) -> Dict[str, Any]:
        """The state of Find who to follow, and when done the path of every section (source time, centre x) with the
        project's own choices (who, feel, space in front). ``near``: per section (all pieces, in order), where the person
        put the frame on the source (centre x 0..1) or None; then whoever stands there is followed."""
        from ..analysis import subjects as SU
        job = getattr(self, "subject_jobs", {}).get(pid)
        if not job:
            return {"state": "none"}
        out = {k: v for k, v in job.items() if k not in ("samples", "fp")}
        if job["state"] == "done":
            proj = project_mod.clean_project(self.load_project(pid), 1e9)
            st = proj["settings"]
            cuts = SU._scene_cuts(self.home / "scenes", job["fp"])
            paths: List[Any] = [None] * len(proj["pieces"])
            free = []                                    # the sections that are followed by themselves
            for i, p in enumerate(proj["pieces"]):
                if p["off"]:
                    continue
                if p["follow"]["mode"] == "object" and p["follow"]["path"]:
                    paths[i] = [[t, x] for t, x, _y in p["follow"]["path"]]
                else:
                    free.append(i)
            ps = proj["pieces"]
            made = SU.joined_paths(job["samples"], [(ps[i]["start"], ps[i]["end"]) for i in free], cuts,
                                   ["faces" if ps[i]["follow"]["mode"] == "face" else st["follow_who"] for i in free], st["follow_feel"], st["follow_room"],
                                   [near[i] if near and i < len(near) else None for i in free])
            for i, path in zip(free, made):
                paths[i] = [list(q) for q in path]
            out["paths"] = paths
        return out

    # ---- the cut pattern (right-click, Cut in a pattern): your numbers stay until you change them
    PATTERN = {"keep": 0.5, "cut": 3.0, "unit": "frames"}

    def cut_pattern(self) -> Dict[str, Any]:
        try:
            return self._clean_pattern(json.loads((self.home / "cut-pattern.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return dict(self.PATTERN)

    def _clean_pattern(self, raw: Any) -> Dict[str, Any]:
        raw = raw if isinstance(raw, dict) else {}
        unit = "s" if raw.get("unit") == "s" else "frames"
        cut = max(0.02, min(60.0, _float(raw.get("cut"), 3.0)))
        return {"keep": round(max(0.1, min(60.0, _float(raw.get("keep"), 0.5))), 3), "cut": float(max(1, round(cut))) if unit == "frames" else round(cut, 3), "unit": unit}

    def save_cut_pattern(self, raw: Any) -> Dict[str, Any]:
        out = self._clean_pattern(raw)
        atomic_write_json(self.home / "cut-pattern.json", out)
        return out

    HISTORY_MAX = 4_000_000            # bytes of Back history kept per project

    def history_path(self, pid: str) -> Path:
        return self.project_path(pid).with_suffix(".history.json")

    def load_history(self, pid: str) -> Dict[str, Any]:
        """The Back list of a project: for each kind of change, the last few versions before it (kept when the app closes)."""
        self.project_path(pid)
        try:
            data = json.loads(self.history_path(pid).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_history(self, pid: str, hist: Any) -> Dict[str, Any]:
        if not self.project_path(pid).is_file():
            raise EditForgeError("That project was not found.", "Open it from the list.")
        clean: Dict[str, Any] = {}
        if isinstance(hist, dict):
            for label, items in list(hist.items())[:40]:
                if not isinstance(items, list):
                    continue
                keep = [x for x in items[:5] if isinstance(x, dict) and isinstance(x.get("before"), str) and len(x["before"]) < 1_500_000]
                if keep:
                    clean[str(label)[:40]] = [{"when": float(x.get("when") or 0), "before": x["before"], "what": str(x.get("what") or "")[:120]} for x in keep]
        text = json.dumps(clean)
        while len(text) > self.HISTORY_MAX and clean:             # too big: drop the oldest entries first
            label = min(clean, key=lambda k: clean[k][-1]["when"])
            clean[label].pop()
            if not clean[label]:
                del clean[label]
            text = json.dumps(clean)
        atomic_write_json(self.history_path(pid), clean)
        return {"ok": True, "size": len(text)}

    def delete_project(self, pid: str) -> bool:
        """Delete for good. A video copy that was sent in (not linked) and that no other project uses is deleted too."""
        try:
            proj = self.load_project(pid)
        except EditForgeError:
            return False
        fp = self._fp_of(str(proj.get("source") or ""))
        try:
            self.project_path(pid).unlink()
        except OSError:
            return False
        try:
            self.history_path(pid).unlink()
        except OSError:
            pass
        self.drop_previews(pid)
        self.freed = self._drop_upload(str(proj.get("source") or "")) + self.drop_video_caches(fp)
        return True

    def duplicate_project(self, pid: str) -> Dict[str, Any]:
        proj = self.load_project(pid)
        new = dict(proj, id=uuid.uuid4().hex[:12], name=(str(proj.get("name") or "Project")[:74] + " copy"), created=time.time(),
                   updated=time.time(), opened=time.time(), trashed=0)
        new.pop("auto", None)                                # a copy is your own: it shows in Edit
        atomic_write_json(self.project_path(new["id"]), new)
        return new

    # ---- clip projects (phase 1: take clips out of a movie) ---------------------------------------
    def used_uploads(self) -> set:
        """Folders of sent-in copies that a project or a clip project still uses."""
        return {str(d.get("source")).split("/")[1] for d in self.all_projects() + self.all_clipsets()
                if str(d.get("source")).startswith("u/") and not d.get("freed")}

    def clipset_path(self, cid: str) -> Path:
        if not re.fullmatch(clip_mod.CLIPSET_ID, cid or ""):
            raise EditForgeError("That clip project id is not valid.", "Open it from Home.")
        return self.clipsets / f"{cid}.json"

    def load_clipset(self, cid: str) -> Dict[str, Any]:
        try:
            data = json.loads(self.clipset_path(cid).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise EditForgeError("I can't find that clip project any more.", "Open another one from Home.")
        if not isinstance(data, dict) or not isinstance(data.get("clips"), list):
            raise EditForgeError("That clip project file is damaged.", "Start a new clip project.")
        return data

    def all_clipsets(self) -> List[Dict[str, Any]]:
        return [d for d in self._docs(self.clipsets) if isinstance(d.get("clips"), list)]

    def source_duration(self, ident: str) -> Optional[float]:
        """Length of a project's video, or None when it is gone (moved, deleted, or freed)."""
        try:
            return probe_media(self.resolve_input(ident)).duration
        except EditForgeError:
            return None

    def save_clipset(self, cid: str, raw: Dict[str, Any], old: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        old = old or {}
        source = str(old.get("source") or raw.get("source") or "")
        dur = self.source_duration(source)
        if dur is None and not old:
            self.resolve_input(source)                       # raises the clear "can't find" message
        cs = clip_mod.clean_clipset(dict(raw, source=source), dur if dur is not None else 1e9)
        if dur is None:                                      # the movie is gone: only names may change, never the parts
            byid = {c["id"]: c for c in old.get("clips") or []}
            cs["clips"] = [dict(byid[c["id"]], name=c["name"]) for c in cs["clips"] if c["id"] in byid]
        olds = {c["id"]: c for c in old.get("clips") or [] if isinstance(c, dict)}
        for c in cs["clips"]:                                # "made" is only ever set here, by the app, never by the page
            c["made"] = (olds.get(c["id"]) or {}).get("made")
        now = time.time()
        src = old.get("src") if isinstance(old.get("src"), dict) else {}
        if dur is not None:
            path = self.resolve_input(source)
            info = probe_media(path)
            src = {"name": Path(path).name, "size": os.path.getsize(path), "duration": round(info.duration, 3),
                   "has_video": info.has_video, "path": self.link_path(source) or ""}
        cs.update({"id": cid, "kind": "clips", "created": float(old.get("created") or now), "updated": now,
                   "opened": float(old.get("opened") or now), "trashed": float(old.get("trashed") or 0),
                   "freed": float(old.get("freed") or 0), "src": src})
        atomic_write_json(self.clipset_path(cid), cs)
        return cs

    def edit_clipset(self, cid: str, **fields: Any) -> Dict[str, Any]:
        cs = self.load_clipset(cid)
        cs.update(fields)
        atomic_write_json(self.clipset_path(cid), cs)
        return cs

    def clip_state(self, cs: Dict[str, Any], clip: Dict[str, Any]) -> Dict[str, Any]:
        """Is this clip made? {'state': 'none'|'queued'|'running'|'done'|'failed'|'old', 'file': id, 'progress', 'error'}."""
        made = clip.get("made") or {}
        job = self.store.get(made["job"]) if made.get("job") else None
        if not job:
            return {"state": "none", "file": "", "progress": 0.0, "error": "", "size": 0}
        status = job.get("status")
        fid = self.output_id(job) or ""
        out = {"state": status if status in ("queued", "running", "done", "failed") else "failed", "file": fid,
               "progress": float(job.get("progress") or 0), "error": str(job.get("error") or ""), "size": 0}
        if status == "done" and not fid:
            out["state"] = "none"                            # the made file was removed in Exports
        if fid:
            try:
                out["size"] = os.path.getsize(self.resolve_input(fid))
            except (EditForgeError, OSError):
                pass
        if out["state"] == "done" and made.get("key") != clip_mod.clip_key(cs["source"], clip):
            out["state"] = "old"                             # changed after it was made
        return out

    def clipset_view(self, cs: Dict[str, Any]) -> Dict[str, Any]:
        info = None
        try:
            path = self.resolve_input(cs["source"])
            info = self.media_view(path)
            info["where"] = self.link_path(cs["source"]) or ""
        except EditForgeError:
            pass
        states = {c["id"]: self.clip_state(cs, c) for c in cs["clips"]}
        return {"clipset": cs, "info": info, "states": states}

    def list_clipsets(self) -> List[Dict[str, Any]]:
        out = []
        for d in self.all_clipsets():
            try:
                src = d.get("src") if isinstance(d.get("src"), dict) else {}
                clips = [c for c in d["clips"] if isinstance(c, dict) and c.get("parts")]
                states = [self.clip_state(d, c)["state"] for c in clips]
                missing = self.source_duration(str(d["source"])) is None
                first = clips[0]["parts"][0]["start"] if clips else 0.0
                made = [c for c, s in zip(clips, states) if s == "done"]
                thumb_file = self.clip_state(d, made[0])["file"] if made and missing else ""
                out.append({"id": d["id"], "kind": "clips", "name": d["name"], "source": d["source"],
                            "source_name": str(d["source"]).rsplit("/", 1)[-1], "clips": len(clips), "made": states.count("done"),
                            "length": round(sum(clip_mod.clip_length(c) for c in clips), 3), "updated": d.get("updated", 0),
                            "opened": d.get("opened") or d.get("updated", 0), "trashed": d.get("trashed") or 0,
                            "freed": d.get("freed") or 0, "missing": missing, "size": int(src.get("size") or 0),
                            "duration": float(src.get("duration") or 0), "has_video": bool(src.get("has_video", True)),
                            "thumb_at": round(first + 0.5, 2), "thumb_file": thumb_file})
            except (KeyError, TypeError, ValueError, IndexError):
                continue
        return sorted(out, key=lambda d: d["opened"], reverse=True)

    def delete_clipset(self, cid: str) -> bool:
        try:
            cs = self.load_clipset(cid)
            fp = self._fp_of(str(cs.get("source") or ""))
            self.clipset_path(cid).unlink()
        except (EditForgeError, OSError):
            return False
        self.freed = self._drop_upload(str(cs.get("source") or "")) + self.drop_video_caches(fp)
        return True

    def make_clips(self, cid: str, ids: Optional[List[str]] = None) -> List[str]:
        """Start one export per clip that is not made yet (or changed since). Returns the ids of the clips started."""
        cs = self.load_clipset(cid)
        src = self.resolve_input(cs["source"])
        dur = probe_media(src).duration
        cs = self.save_clipset(cid, cs, cs)                  # clean it against the movie as it is now
        stem = Path(src).stem[:40]
        started = []
        for clip in cs["clips"]:
            if ids is not None and clip["id"] not in ids:
                continue
            st = self.clip_state(cs, clip)
            if st["state"] in ("done", "queued", "running"):
                continue
            proj = clip_mod.clip_project(cs, clip, dur)
            project_mod.plan_project(proj, src, stems_home=str(self.home))          # a clear message before anything starts
            name = clean_filename(project_mod.joined_name(stem, clip["name"])).rsplit(".", 1)[0][:80]
            job = self.manager.submit(json.dumps(proj), src, "", {"kind": "project", "preview": False, "music_path": None,
                                                                 "output_dir": str(self.outputs), "stems_home": str(self.home),
                                                                 "output_name": name, "clipset": cid, "clip": clip["id"],
                                                                 "clip_name": clip["name"], "movie_name": Path(src).name})
            clip["made"] = {"job": job, "key": clip_mod.clip_key(cs["source"], clip)}
            started.append(clip["id"])
        if not started and not cs["clips"]:
            raise EditForgeError("There are no clips to make.", "Mark a part, then press Add clip.")
        atomic_write_json(self.clipset_path(cid), dict(cs, updated=time.time()))
        return started

    def free_movie(self, cid: str, delete_original: bool) -> Dict[str, Any]:
        """After every clip is made, the movie is no longer needed. A sent-in copy is deleted; a movie used where it is
        on the computer is deleted only when the person says so (delete_original)."""
        cs = self.load_clipset(cid)
        states = [self.clip_state(cs, c)["state"] for c in cs["clips"]]
        if not states or any(s != "done" for s in states):
            raise EditForgeError("Make every clip first.", "Press Make clips and wait until all of them are done.")
        others = [d for d in self.all_projects() + self.all_clipsets() if d.get("id") != cid and str(d.get("source")) == cs["source"]
                  and not d.get("trashed") and not d.get("freed")]
        if others:
            raise EditForgeError("Another project still uses this movie.", "Delete or finish that project first.")
        freed = 0
        try:
            path = self.resolve_input(cs["source"])
        except EditForgeError:
            path = ""
        if path:
            size = os.path.getsize(path)
            try:
                pv = [self.previews.path_for(path), self.previews.quick_path_for(path)]
            except OSError:
                pv = []
            if cs["source"].startswith("u/"):
                shutil.rmtree(self.uploads / cs["source"].split("/")[1], ignore_errors=True)
                freed += size
            elif cs["source"].startswith("l/"):
                if not delete_original:
                    return {"ask": True, "path": path, "size": size}
                try:
                    os.remove(path)
                except OSError as exc:
                    raise EditForgeError("The movie file could not be deleted: " + str(exc), "Close any program that plays it, then try again.")
                freed += size
            else:
                raise EditForgeError("This movie is not one the app may delete.", "Delete it yourself if you no longer need it.")
            for f in pv:
                if f.is_file():
                    freed += f.stat().st_size
                    _unlink(f)
        self.edit_clipset(cid, freed=time.time())
        return {"freed": freed}

    def users_of(self, fid: str) -> List[Dict[str, Any]]:
        """The Edit and Final projects that use this file as their video (also the ones in the trash)."""
        out = []
        for d in self.all_projects():
            if str(d.get("source") or "") == fid:
                out.append({"id": d["id"], "name": str(d.get("name") or ""), "trashed": bool(d.get("trashed")),
                            "stage": d.get("stage") if d.get("stage") in project_mod.STAGES else "edit"})
        return out

    def clip_library(self) -> List[Dict[str, Any]]:
        """Every made clip, newest first. A clip lives on here when its clip project is deleted.
        'used_by': the Edit / Final projects that use it."""
        sets = {d["id"]: d for d in self.all_clipsets()}
        users: Dict[str, List[Dict[str, Any]]] = {}
        for d in self.all_projects():
            src = str(d.get("source") or "")
            if src.startswith("o/"):
                users.setdefault(src, []).append({"id": d["id"], "name": str(d.get("name") or ""), "trashed": bool(d.get("trashed")),
                                                   "stage": d.get("stage") if d.get("stage") in project_mod.STAGES else "edit"})
        out = []
        for job in self.store.list(5000):
            opts = job.get("options") if isinstance(job.get("options"), dict) else {}
            if not opts.get("clipset") or opts.get("preview"):
                continue
            fid = self.output_id(job)
            if not fid:
                continue
            cs = sets.get(str(opts.get("clipset")))
            clip = None
            if cs:
                clip = next((c for c in cs["clips"] if isinstance(c, dict) and c.get("id") == opts.get("clip")), None)
                if clip and (clip.get("made") or {}).get("job") != job["id"]:
                    clip = None                              # that clip was made again since: this is an older file of it
            res = job.get("result") if isinstance(job.get("result"), dict) else {}
            f = Path(job["output_path"])
            try:
                size = f.stat().st_size
            except OSError:
                continue
            name = str((clip or {}).get("name") or opts.get("clip_name") or f.stem)
            movie = str(opts.get("movie_name") or ((cs or {}).get("src") or {}).get("name") or "")
            u = users.get(fid, [])
            out.append({"file": fid, "job": job["id"], "name": name, "movie": movie, "size": size,
                        "length": round(float(res.get("duration") or (clip_mod.clip_length(clip) if clip else 0)), 3),
                        "when": float(job.get("updated") or job.get("created") or 0),
                        "clipset": cs["id"] if cs else "", "clipset_name": str((cs or {}).get("name") or ""),
                        "clipset_trashed": bool(cs and cs.get("trashed")), "current": bool(clip),
                        "used_by": u, "in_use": any(not x["trashed"] for x in u)})
        return out

    def made_clips(self) -> List[Dict[str, Any]]:
        """Every made clip (to start an Edit project from one). Older name of clip_library."""
        return self.clip_library()

    def drop_previews(self, pid: str) -> int:
        """Delete the finished quick-preview files of a project (they are only for a look or a sound check). Returns how many."""
        n = 0
        for job in self.store.list(500):
            opts = job.get("options") if isinstance(job.get("options"), dict) else {}
            if opts.get("preview") and opts.get("kind") == "project" and str(opts.get("project_id") or "") == pid \
                    and job.get("status") in ("done", "failed", "cancelled", "interrupted"):
                shutil.rmtree(self.outputs / job["id"], ignore_errors=True)
                self.store.delete(job["id"])
                n += 1
        return n

    def final_videos(self) -> List[Dict[str, Any]]:
        """Phase 3: finished videos made from Edit projects (not quick previews, not clips)."""
        names = {d["id"]: d.get("name") for d in self.all_projects()}
        out = []
        for job in self.store.list(500):
            opts = job.get("options") if isinstance(job.get("options"), dict) else {}
            if opts.get("preview") or opts.get("clipset") or opts.get("kind") not in ("project", "combine"):
                continue
            fid = self.output_id(job)
            if not fid:
                continue
            f = Path(job["output_path"])
            res = job.get("result") if isinstance(job.get("result"), dict) else {}
            pid = str(opts.get("project_id") or "")
            out.append({"id": fid, "job": job["id"], "name": f.name, "size": f.stat().st_size, "duration": float(res.get("duration") or 0),
                        "when": float(job.get("updated") or job.get("created") or 0),
                        "project_id": pid if pid in names else "", "project_name": names.get(pid) or "",
                        "loudness": res.get("loudness") if isinstance(res.get("loudness"), dict) else None})
        return out

    def cleanup(self) -> List[Dict[str, Any]]:
        """Things that are most likely not needed any more, so storage stays free and nothing is deleted by mistake:
        a movie whose clips are all made, a video whose Odd and Even are both exported (its projects and its clip),
        older exports of the same project, and leftover quick previews. Nothing here is deleted by itself."""
        out: List[Dict[str, Any]] = []
        projs = [d for d in self.all_projects() if not d.get("trashed")]
        by_id = {d["id"]: d for d in projs}

        def root_of(d: Dict[str, Any]) -> Dict[str, Any]:
            seen = set()
            while d.get("parent") in by_id and d["id"] not in seen:
                seen.add(d["id"])
                d = by_id[d["parent"]]
            return d

        def fsize(path: str) -> int:
            try:
                return Path(path).stat().st_size
            except OSError:
                return 0

        # stage 1: every clip made, the movie still kept
        for cs in self.list_clipsets():
            if cs["trashed"] or cs["freed"] or not cs["clips"] or cs["made"] < cs["clips"]:
                continue
            out.append({"key": "movie:" + cs["id"], "stage": "clips", "kind": "movie", "title": cs["name"],
                        "why": f"All {cs['clips']} clips are made. The movie can go: the clips stay in Made clips.",
                        "size": cs["size"], "act": {"type": "free", "id": cs["id"]}})
        # finished exports per project (newest first)
        exports: Dict[str, List[Dict[str, Any]]] = {}
        previews = []
        for job in self.store.list(5000):
            opts = job.get("options") if isinstance(job.get("options"), dict) else {}
            if job.get("status") != "done" or not job.get("output_path") or opts.get("clipset"):
                continue
            if opts.get("preview"):
                previews.append(job)
            elif opts.get("kind") == "project":
                exports.setdefault(str(opts.get("project_id") or ""), []).append(job)
        for v in exports.values():
            v.sort(key=lambda j: float(j.get("updated") or j.get("created") or 0), reverse=True)
        # stage 3: a video whose Odd and Even are both exported
        folders: Dict[str, List[Dict[str, Any]]] = {}
        for d in projs:
            folders.setdefault(root_of(d)["id"], []).append(d)
        clips = {c["file"]: c for c in self.clip_library()}
        finished_roots = set()
        for rid, group in folders.items():
            finals = {d.get("version"): d for d in group if d.get("stage") == "final" and d.get("version") in ("odd", "even")}
            if not all(v in finals and exports.get(finals[v]["id"]) for v in ("odd", "even")):
                continue
            finished_roots.add(rid)
            root = by_id.get(rid) or group[0]
            src = str(root.get("source") or "")
            clip = clips.get(src)
            out.append({"key": "video:" + rid, "stage": "final", "kind": "video", "title": str(root.get("name") or "Video"),
                        "why": f"Odd and Even are both exported. Its {len(group)} Edit and Final projects can go to the Trash; "
                               "the finished videos stay." + (" Its clip can go too." if clip else ""),
                        "size": clip["size"] if clip else 0,
                        "act": {"type": "video", "projects": [d["id"] for d in group], "clip_job": clip["job"] if clip else ""}})
        # older exports of the same project, and leftover quick previews
        for pid, v in exports.items():
            for j in v[1:]:
                name = str((by_id.get(pid) or {}).get("name") or Path(j["output_path"]).stem)
                out.append({"key": "old:" + j["id"], "stage": "final", "kind": "old", "title": name,
                            "why": "An older export: the same project was exported again later.",
                            "size": fsize(j["output_path"]), "act": {"type": "job", "id": j["id"]}})
        for j in previews:
            out.append({"key": "pre:" + j["id"], "stage": "final", "kind": "preview", "title": Path(j["output_path"]).name,
                        "why": "A quick preview, only made to check things.", "size": fsize(j["output_path"]), "act": {"type": "job", "id": j["id"]}})
        # made clips nobody needs any more: an older file of a clip, not used anywhere
        for c in clips.values():
            if not c["current"] and not c["in_use"]:
                out.append({"key": "clip:" + c["job"], "stage": "clips", "kind": "clip", "title": c["name"],
                            "why": "An older file of a clip that was made again, not used by any project.",
                            "size": c["size"], "act": {"type": "job", "id": c["job"]}})
        return out

    def fork_project(self, pid: str, step: int) -> Dict[str, Any]:
        """A new project that starts again from one step (keeps the first pattern cut for another video)."""
        proj = self.load_project(pid)
        steps = proj.get("steps") if isinstance(proj.get("steps"), list) else []
        new = dict(proj, id=uuid.uuid4().hex[:12], created=time.time(), updated=time.time(), opened=time.time(), trashed=0)
        if 1 <= step <= len(steps):
            st = steps[step - 1]
            new.update(pieces=st.get("pieces") or [], rule=st.get("rule"), steps=steps[:step - 1])
        new["name"] = (str(proj.get("name") or "Project")[:66] + f" from step {step}")
        new.pop("auto", None)
        atomic_write_json(self.project_path(new["id"]), new)
        return new

    # ---- storage ------------------------------------------------------------------------------------
    def storage(self) -> Dict[str, Any]:
        def size(d: Path) -> int:
            total = 0
            for root, _dirs, files in os.walk(d):
                for f in files:
                    try:
                        total += os.path.getsize(os.path.join(root, f))
                    except OSError:
                        pass
            return total
        parts = {"uploads": self.uploads, "previews": self.previews.folder, "exports": self.outputs, "thumbs": self.thumbs,
                 "work": self.home / "work", "stems": self.splitter.store.root, "models": self.home / "models"}
        out = {k: size(v) for k, v in parts.items()}
        try:
            free = shutil.disk_usage(self.home).free
        except OSError:
            free = 0
        used_uploads = self.used_uploads()
        loose = sum(size(d) for d in self.uploads.iterdir() if d.is_dir() and d.name not in used_uploads) if self.uploads.exists() else 0
        return {"sizes": out, "total": sum(out.values()), "free": free, "home": str(self.home), "loose_uploads": loose,
                "linked": len(self.links)}

    def clean_storage(self, what: str) -> int:
        """Free space. Returns how many files or folders were removed."""
        n = 0
        if what == "previews":                   # light copies: made again when a video is opened
            busy = {Path(k).name for k, v in self.previews._jobs.items() if v.get("state") == "running"}
            for f in self.previews.folder.glob("*.mp4"):
                if f.name not in busy:
                    n += _unlink(f)
        elif what == "thumbs":
            for f in self.thumbs.glob("*_s.done"):    # first the markers, so the picture strips are made again later
                _unlink(f)
            for f in self.thumbs.glob("*.jpg"):
                n += _unlink(f)
            for f in self.thumbs.glob("*_peaks.u8"):
                n += _unlink(f)
        elif what == "uploads":                  # copies of videos sent in by dragging, that no project uses
            used = self.used_uploads()
            for d in list(self.uploads.iterdir()):
                if d.is_dir() and d.name not in used:
                    shutil.rmtree(d, ignore_errors=True)
                    n += 1
        elif what == "stems":                    # split sound layers that no saved project uses (made again when needed)
            used = {str((d.get("settings") or {}).get("mix_split") or "") for d in self.all_projects()}
            busy = self.splitter.status().get("state") in ("downloading", "running")
            for item in self.splitter.store.all():
                if item["id"] not in used and not busy:
                    self.splitter.store.delete(item["id"])
                    n += 1
        elif what == "work":
            if not any(j["status"] in ("queued", "running") for j in self.store.list(200)):
                for d in (self.home / "work").glob("*"):
                    shutil.rmtree(d, ignore_errors=True) if d.is_dir() else _unlink(d)
                    n += 1
        else:
            raise EditForgeError("Nothing to clean there.", "")
        return n

    def auto_clean(self, days: float = 30.0) -> None:
        """At start: remove light copies and pictures not used for a month, and sent-in copies no project uses
        that are older than a month. Saved projects keep their light copies."""
        try:
            cutoff = time.time() - days * DAY_SECONDS
            keep = set()
            for d in self.all_projects() + self.all_clipsets():
                try:
                    keep.add(self.fingerprint(self.resolve_input(str(d["source"]))))
                except Exception:  # noqa: BLE001
                    continue
            for f in self.previews.folder.glob("*.mp4"):
                if f.name.split(".")[0] not in keep and f.stat().st_mtime < cutoff:
                    _unlink(f)
            for f in self.thumbs.glob("*.jpg"):
                if f.stat().st_mtime < cutoff:
                    _unlink(f)
            used = self.used_uploads()
            for d in self.uploads.iterdir():
                if d.is_dir() and d.name not in used and d.stat().st_mtime < cutoff:
                    shutil.rmtree(d, ignore_errors=True)
        except Exception:  # noqa: BLE001 - cleaning must never stop the app
            pass

    def load_recipes(self) -> List[Dict[str, Any]]:
        try:
            data = json.loads(self.recipes_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return data if isinstance(data, list) else []

    def save_recipes(self, raw: Any) -> List[Dict[str, Any]]:
        """Saved patterns: 'in every group of N pick these positions, and give them these edits'."""
        if not isinstance(raw, list) or len(raw) > MAX_RECIPES:
            raise EditForgeError(f"You can keep at most {MAX_RECIPES} saved patterns.", "Delete one you no longer use.")
        out = []
        for r in raw:
            if not isinstance(r, dict):
                continue
            if r.get("type") == "steps":            # a whole stack of steps, to repeat on another video
                rules = [x for x in (project_mod.clean_rule(x) for x in (r.get("steps") or [])[:project_mod.MAX_STEPS]) if x and x["interval"] > 0]
                name = " ".join(str(r.get("name") or "").split())[:60]
                if name and rules:
                    out.append({"name": name, "type": "steps", "steps": rules})
                continue
            try:
                group = max(1, min(100, int(r.get("group", 1))))
                picks = sorted({int(x) for x in r.get("picks", []) if 1 <= int(x) <= group})
            except (TypeError, ValueError):
                continue
            name = " ".join(str(r.get("name") or "").split())[:60]
            if not name or not picks:
                continue
            look = project_mod.clean_piece(dict(r.get("look") or {}, start=0, end=10), 10.0) if isinstance(r.get("look"), dict) else None
            if look:
                look.pop("start"), look.pop("end"), look.pop("unit", None)
            out.append({"name": name, "group": group, "picks": picks, "look": look})
        atomic_write_json(self.recipes_file, out)
        return out

    def output_id(self, job: Dict[str, Any]) -> Optional[str]:
        """The file id of a finished job's video, or None if it is not there."""
        if job.get("status") != "done" or not job.get("output_path"):
            return None
        path = Path(job["output_path"])
        try:
            path.resolve().relative_to(self.outputs / job["id"])
        except (ValueError, OSError):
            return None
        return f"o/{job['id']}/{path.name}" if path.is_file() else None

    def list_files(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for job in self.store.list(60):
            opts = job.get("options") if isinstance(job.get("options"), dict) else {}
            ident = None if opts.get("preview") else self.output_id(job)      # quick previews are for watching, not for editing
            if ident:
                f = Path(job["output_path"])
                out.append({"id": ident, "name": f.name, "size": f.stat().st_size, "where": "made here", "audio": False})
        for d in sorted(self.uploads.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True) if self.uploads.exists() else []:
            if d.is_dir() and re.fullmatch(r"[0-9a-f]{12}", d.name):
                for f in d.iterdir():
                    if f.is_file():
                        out.append({"id": f"u/{d.name}/{f.name}", "name": f.name, "size": f.stat().st_size, "where": "uploaded",
                                    "audio": f.suffix.lower() in AUDIO_EXTS, "subtitles": f.suffix.lower() in SUBTITLE_EXTS})
        for lid, e in sorted(self.links.items(), key=lambda kv: kv[1]["added"], reverse=True):
            p = Path(e["path"])
            if p.is_file():
                ext = p.suffix.lower()
                out.append({"id": f"l/{lid}/{clean_filename(e['name'])}", "name": e["name"], "size": p.stat().st_size, "where": str(p.parent),
                            "linked": True, "audio": ext in AUDIO_EXTS, "subtitles": ext in SUBTITLE_EXTS})
        for f in sorted(self.media.iterdir()):
            if f.is_file() and not f.name.startswith("."):
                out.append({"id": f"m/{f.name}", "name": f.name, "size": f.stat().st_size, "where": "media folder",
                            "audio": f.suffix.lower() in AUDIO_EXTS, "subtitles": f.suffix.lower() in SUBTITLE_EXTS})
        return out


DAY_SECONDS = 24 * 3600


def reveal_file(path: str) -> bool:
    """Show a made file in its folder (Explorer on Windows). The app runs on the person's own computer, so this opens
    their file manager. False when there is no file, or no file manager (for example on a test server)."""
    if not path or not os.path.isfile(path) or os.environ.get("EDITFORGE_NO_REVEAL"):
        return False
    import subprocess
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            opener = shutil.which("xdg-open")
            if not opener:
                return False
            subprocess.Popen([opener, os.path.dirname(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


def _jobs_busy(state: "AppState") -> bool:
    try:
        return any(j["status"] in ("queued", "running") for j in state.store.list(200))
    except Exception:  # noqa: BLE001
        return False


def _float(value: Any, default: float) -> float:
    try:
        v = float(value)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def _unlink(p: Path) -> int:
    try:
        p.unlink()
        return 1
    except OSError:
        return 0


def _nice_fn() -> Any:
    """Background work runs at low priority, so the app stays quick (posix)."""
    if os.name != "posix":
        return None
    return lambda: os.nice(10)


def _low_flags() -> int:
    return 0x4000 if os.name == "nt" else 0              # BELOW_NORMAL_PRIORITY_CLASS on Windows


def _thumb_time(pieces: List[Dict[str, Any]], duration: float) -> float:
    """A moment for the project's picture: a little into the first kept piece (not the black first frame)."""
    for p in pieces:
        if isinstance(p, dict) and not p.get("off"):
            try:
                a, b = float(p["start"]), float(p["end"])
                return round(min(b - 0.05, a + min(2.0, (b - a) / 2)), 2)
            except (KeyError, TypeError, ValueError):
                break
    return round(min(1.0, max(0.0, duration - 0.05)), 2)


class Handler(BaseHTTPRequestHandler):
    server_version = "EditForge"
    protocol_version = "HTTP/1.1"
    state: AppState

    # ---- plumbing ------------------------------------------------------------------------------
    def log_message(self, fmt: str, *args: Any) -> None:  # keep the console quiet
        if os.environ.get("EDITFORGE_WEB_LOG"):
            sys.stderr.write("web: " + fmt % args + "\n")

    def _headers(self, status: int, ctype: str, length: int, extra: Optional[Dict[str, str]] = None) -> None:
        head = {"Content-Type": ctype, "Content-Length": str(length), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer", "Content-Security-Policy": CSP,
                "Cross-Origin-Resource-Policy": "same-origin"}
        head.update(extra or {})
        self.send_response(status)
        for k, v in head.items():
            self.send_header(k, v)
        self.end_headers()

    def _send(self, body: bytes, ctype: str, extra: Optional[Dict[str, str]] = None, packed: Optional[bytes] = None) -> None:
        """Send a page or file, gzipped when the window accepts it (scripts shrink to about a quarter)."""
        extra = dict(extra or {})
        if "gzip" in (self.headers.get("Accept-Encoding") or "") and len(body) > 1024:
            if packed is None:
                import gzip
                packed = gzip.compress(body, 6, mtime=0)
            if packed:
                body = packed
                extra.update({"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
        self._headers(200, ctype, len(body), extra)
        self.wfile.write(body)

    def _json(self, obj: Any, status: int = 200) -> None:
        body = json.dumps(obj, default=str).encode("utf-8")
        self._headers(status, "application/json; charset=utf-8", len(body))
        self.wfile.write(body)

    def _error(self, status: int, message: str, fix: str = "", line: Optional[int] = None, details: str = "") -> None:
        self._json({"error": message, "fix": fix, "line": line, "details": details}, status)

    def _fail(self, exc: Exception) -> None:
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
            return                                       # the page was left before its answer was sent: nobody is there to tell
        if isinstance(exc, EditForgeError):
            self._error(400, exc.message, exc.fix, exc.line, (exc.details or "")[-1500:])
        else:
            self._error(500, "Something unexpected went wrong.", "Try again. If it keeps happening, restart Nyenz Edit.", None, str(exc)[:300])

    def _guard(self, need_token: bool = True, query_token: bool = False) -> Optional[Dict[str, List[str]]]:
        """Check Host, Origin and token. Returns the parsed query, or None after sending an error."""
        st = self.state
        host = self.headers.get("Host", "")
        if host not in st.allowed_hosts():
            self._error(403, "This request is not allowed (unknown Host).", "Open the page from the address EditForge printed.")
            return None
        origin = self.headers.get("Origin")
        if origin is not None and origin != f"http://{host}":
            self._error(403, "This request came from another web page and was blocked.")
            return None
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        if need_token:
            given = self.headers.get("X-EditForge-Token") or (query.get("t", [""])[0] if query_token else "")
            if not secrets.compare_digest(given.encode(), st.token.encode()):
                self._error(403, "Missing or wrong security token.", "Reload the page.")
                return None
        return query

    def _with_body(self, handler: Callable[[], None]) -> None:
        """Run a handler and make sure the request's body is read to the end afterwards. A body left unread (a route
        that needs no data, or an error answered early) stayed in the connection and the next request on it was read
        as garbage ("{}GET /api/jobs" -> 501), so a click after 'Show in folder' failed (1.40.6)."""
        try:
            self._unread = max(0, int(self.headers.get("Content-Length") or 0))
        except ValueError:
            self._unread = 0
            self.close_connection = True
        try:
            handler()
        finally:
            left = getattr(self, "_unread", 0)
            if left > 0:
                if left <= MAX_JSON:
                    try:
                        self.rfile.read(left)
                    except OSError:
                        self.close_connection = True
                else:
                    self.close_connection = True      # too much to read for nothing: close this connection instead
            self._unread = 0

    def _read_json(self, allow_list: bool = False) -> Optional[Any]:
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            self._error(415, "Expected JSON.")
            return None
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > MAX_JSON:
            self._error(413, "That request is too large.")
            return None
        raw = self.rfile.read(length) if length else b"{}"
        self._unread = 0
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            self._error(400, "The request was not valid JSON.")
            return None
        if not isinstance(data, dict) and not (allow_list and isinstance(data, list)):
            self._error(400, "The request should be a JSON object.")
            return None
        return data

    # ---- routes --------------------------------------------------------------------------------
    def do_GET(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        try:
            if path in PAGES:
                if self._guard(need_token=False) is None:
                    return
                html = (STATIC_DIR / PAGES[path]).read_text(encoding="utf-8").replace("{{TOKEN}}", self.state.token).replace("{{VERSION}}", __version__)
                self._send(versioned(html).encode("utf-8"), "text/html; charset=utf-8")
            elif path == "/favicon.ico":
                body = (STATIC_DIR / "logo.svg").read_bytes()
                self._headers(200, "image/svg+xml", len(body), {"Cache-Control": "max-age=86400"})
                self.wfile.write(body)
            elif path == "/api/hello":
                # No key needed: lets a second start of the app find this one instead of starting twice.
                self._json({"app": "EditForge", "version": __version__})
            elif path.startswith("/static/"):
                if self._guard(need_token=False) is None:
                    return
                name = path[len("/static/"):]
                if name not in STATIC_FILES:
                    self._error(404, "Not found.")
                    return
                body, packed, tag = static_file(name)
                want = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("v", [""])[0]
                cache = "public, max-age=31536000, immutable" if want == tag else "no-cache"
                etag = f'"{tag}"'
                if self.headers.get("If-None-Match") == etag:
                    self._headers(304, STATIC_FILES[name], 0, {"Cache-Control": cache, "ETag": etag})
                    return
                self._send(body, STATIC_FILES[name], {"Cache-Control": cache, "ETag": etag}, packed)
            elif path == "/api/state":
                if self._guard() is None:
                    return
                self._json({"version": __version__, "presets": [{"name": p.name, "label": p.label, "description": p.description} for p in PRESETS],
                            "features": quick_features(), "media_dir": str(self.state.media), "can_choose": self.state.can_choose()})
            elif path == "/api/files":
                if self._guard() is None:
                    return
                self._json({"files": self.state.list_files()})
            elif path == "/api/examples":
                if self._guard() is None:
                    return
                self._json({"examples": self._examples()})
            elif path == "/api/jobs":
                if self._guard() is None:
                    return
                jobs = self.state.store.list(400)
                for job in jobs:
                    job["file_id"] = self.state.output_id(job)
                    opts = job.pop("options", None) or {}
                    if opts.get("title"):
                        job["title"] = str(opts["title"])[:120]     # renamed in Exports
                    job["kind"] = opts.get("kind") or "script"
                    job["preview"] = bool(opts.get("preview"))
                    job["project_id"] = str(opts.get("project_id") or "")
                    job["songs"] = [str(x)[:120] for x in (opts.get("songs") or [])][:8]
                    job["group"] = ("preview" if job["preview"] else "clip" if opts.get("clipset") else "studio" if opts.get("studio")
                                    else "final")                    # Exports: one tab per group
                    job.pop("script", None)          # can be large, and the page does not need it
                    job.pop("plan", None)
                self._json({"jobs": jobs})
            elif path == "/api/info":
                query = self._guard()
                if query is None:
                    return
                self._json(self.state.media_view(self.state.resolve_input((query.get("id") or [""])[0])))
            elif path == "/api/preview":
                query = self._guard()
                if query is None:
                    return
                self._json(self.state.previews.status(self.state.resolve_input((query.get("id") or [""])[0])))
            elif path == "/api/split":
                query = self._guard()
                if query is None:
                    return
                src = self.state.resolve_input((query.get("id") or [""])[0])
                dur = probe_media(src).duration
                a = _float((query.get("start") or ["0"])[0], 0.0)
                b = _float((query.get("end") or [str(dur)])[0], dur)
                self._json(self.state.splitter.info(src, a, min(b, dur) if b > 0 else dur, (query.get("prefer") or [""])[0]))
            elif path == "/media":
                self._media()
            elif path == "/thumb":
                self._thumb()
            elif path == "/api/peaks":
                query = self._guard()
                if query is None:
                    return
                layer = (query.get("layer") or [""])[0]
                if layer:                               # one split sound layer (voices / music / effects / found)
                    found = self.state.splitter.store.resolve((query.get("split") or [""])[0])
                    if not found or layer not in found["files"]:
                        self._error(404, "That sound layer was not found.")
                        return
                    src = found["files"][layer]
                else:
                    try:
                        src = self.state.resolve_input((query.get("id") or [""])[0])
                    except EditForgeError:
                        self._error(404, "No sound for that.")
                        return
                f = self.state.peaks(src)
                if f is None:
                    self._json({"state": "making"}, 202)
                    return
                body = f.read_bytes()
                self._headers(200, "application/octet-stream", len(body), {"X-Peak-Rate": str(self.state.PEAK_RATE), "Cache-Control": "private, max-age=86400"})
                self.wfile.write(body)
            elif path == "/api/projects":
                if self._guard() is None:
                    return
                self._json({"projects": self.state.list_projects()})
            elif re.fullmatch(rf"/api/projects/{PROJECT_ID}/subjects", path):
                query = self._guard()
                if query is None:
                    return
                self._json(self.state.subjects_status(path.split("/")[3], _near_list((query.get("near") or [""])[0])))
            elif re.fullmatch(rf"/api/projects/{PROJECT_ID}/history", path):
                if self._guard() is None:
                    return
                self._json({"history": self.state.load_history(path.split("/")[3])})
            elif re.fullmatch(rf"/api/projects/{PROJECT_ID}/resplit", path):
                if self._guard() is None:
                    return
                self._json(self.state.resplit_status(path.split("/")[3]))
            elif re.fullmatch(rf"/api/projects/{PROJECT_ID}/voices", path):
                query = self._guard()
                if query is None:
                    return
                self._json(self.state.voices(path.split("/")[3], (query.get("of") or ["voices"])[0]))
            elif re.fullmatch(rf"/api/projects/{PROJECT_ID}/task", path):
                if self._guard() is None:
                    return
                proj = self.state.load_project(path.split("/")[3])
                self._json({"task": self.state.task_of(proj), "updated": proj.get("updated", 0)})
            elif path == "/api/activity":
                if self._guard() is None:
                    return
                self._json(self.state.activity())
            elif re.fullmatch(rf"/api/projects/{PROJECT_ID}", path):
                if self._guard() is None:
                    return
                pid = path.rsplit("/", 1)[1]
                view = self._project_view(self.state.load_project(pid))
                self.state.edit_project(pid, opened=time.time())
                self._json(view)
            elif path == "/api/clipsets":
                if self._guard() is None:
                    return
                self._json({"clipsets": self.state.list_clipsets()})
            elif path == "/api/auto":
                if self._guard() is None:
                    return
                self._json({"runs": self.state.auto.view()})
            elif path == "/api/cut-pattern":
                if self._guard() is None:
                    return
                self._json({"pattern": self.state.cut_pattern()})
            elif re.fullmatch(r"/api/auto/[0-9a-f]{12}/story", path):
                if self._guard() is None:
                    return
                self._json(self.state.auto.story(path.split("/")[3]))
            elif path == "/api/auto/final/defaults":
                if self._guard() is None:
                    return
                self._json(self.state.auto.final.defaults.load())
            elif re.fullmatch(rf"/api/clipsets/{clip_mod.CLIPSET_ID}", path):
                if self._guard() is None:
                    return
                cid = path.rsplit("/", 1)[1]
                cs = self.state.edit_clipset(cid, opened=time.time())
                self._json(self.state.clipset_view(cs))
            elif path == "/api/scenes":
                query = self._guard()
                if query is None:
                    return
                self._json(self.state.scenes.status(self.state.resolve_input((query.get("id") or [""])[0])))
            elif path == "/api/clips/library":
                if self._guard() is None:
                    return
                self._json({"clips": self.state.clip_library()})
            elif path == "/api/clips/made":
                if self._guard() is None:
                    return
                self._json({"clips": self.state.made_clips()})
            elif path == "/api/final":
                if self._guard() is None:
                    return
                self._json({"videos": self.state.final_videos()})
            elif path == "/api/cleanup":
                if self._guard() is None:
                    return
                self._json({"items": self.state.cleanup()})
            elif path == "/api/storage":
                if self._guard() is None:
                    return
                self._json(self.state.storage())
            elif path == "/api/update":
                if self._guard() is None:
                    return
                self._json(self.state.updater.status())
            elif path == "/api/recipes":
                if self._guard() is None:
                    return
                self._json({"recipes": self.state.load_recipes()})
            elif re.fullmatch(r"/api/jobs/[0-9a-f]{12}/curve", path):
                if self._guard() is None:
                    return
                self._json(self.state.loud_curve(path.split("/")[3]))
            elif path == "/api/envelope":
                query = self._guard()
                if query is None:
                    return
                q1 = lambda k: (query.get(k) or [""])[0]
                self._json({"points": self.state.even_points(q1("file"), q1("split"), q1("layer"), int(_float(q1("s"), 1.0)))})
            elif re.fullmatch(r"/api/jobs/[0-9a-f]{12}", path):
                if self._guard() is None:
                    return
                job = self.state.store.get(path.rsplit("/", 1)[1])
                if not job:
                    self._error(404, "No such job.")
                else:
                    job.pop("script", None)
                    self._json(job)
            elif re.fullmatch(r"/download/[0-9a-f]{12}", path):
                self._download(path.rsplit("/", 1)[1])
            else:
                self._error(404, "Not found.")
        except Exception as exc:  # pragma: no cover - defensive
            self._fail(exc)

    def do_POST(self) -> None:
        self._with_body(self._do_POST)

    def _do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            query = self._guard()
            if query is None:
                return
            if path == "/api/upload":
                self._upload(query)
            elif path == "/api/choose":
                data = self._read_json()
                if data is None:
                    return
                try:
                    ident = self.state.choose(str(data.get("kind") or "video"))
                except choose_mod.NoDialog:
                    self._json({"no_dialog": True})
                    return
                self._json(self._file_reply(ident) if ident else {"cancelled": True})
            elif path == "/api/split/levels":
                data = self._read_json()
                if data is None:
                    return
                rng = [r for r in (data.get("ranges") or []) if isinstance(r, list) and len(r) == 2]
                self._json({"levels": self.state.sound_levels(str(data.get("split") or ""), str(data.get("layer") or ""),
                                                              [[_float(r[0], 0.0), _float(r[1], 0.0)] for r in rng], str(data.get("file") or ""))})
            elif re.fullmatch(rf"/api/projects/{PROJECT_ID}/resplit", path):
                data = self._read_json()
                if data is None:
                    return
                rng = [r for r in (data.get("ranges") or []) if isinstance(r, list) and len(r) == 2]
                rng = [[_float(r[0], 0.0), _float(r[1], 0.0)] for r in rng]
                if data.get("pull"):                       # 1.37: choose what to pull out; it joins its own track
                    self._json(self.state.start_pull(path.split("/")[3], str(data.get("layer") or ""), str(data.get("pull") or ""), rng,
                                                     str(data.get("quality") or "balanced"), str(data.get("strength") or "gentle")))
                else:
                    self._json(self.state.start_resplit(path.split("/")[3], str(data.get("layer") or ""), rng, bool(data.get("move_found", True))))
            elif re.fullmatch(rf"/api/projects/{PROJECT_ID}/(scenes|scenes-stop|task-seen)", path):
                if self._read_json() is None:
                    return
                pid, what = path.split("/")[3], path.split("/")[4]
                if what == "scenes":
                    self._json(self.state.start_scenes(pid))
                elif what == "scenes-stop":
                    self._json(self.state.stop_scenes(pid))
                else:
                    with self.state._task_lock:
                        proj = self.state.load_project(pid)
                        if isinstance(proj.get("task_done"), dict):
                            proj["task_done"]["seen"] = True
                            proj["task_done"].pop("before", None)
                            atomic_write_json(self.state.project_path(pid), proj)
                    self._json({"ok": True})
            elif re.fullmatch(rf"/api/projects/{PROJECT_ID}/(rename|duplicate|trash|restore|relink)", path):
                data = self._read_json()
                if data is None:
                    return
                self._json(self._project_action(path.split("/")[3], path.split("/")[4], data))
            elif path == "/api/trash/empty":
                freed = 0
                n = 0
                for d in self.state.list_projects():
                    if d["trashed"] and not d.get("auto"):          # an automation's projects go with it (its own trash)
                        self.state.freed = 0
                        n += self.state.delete_project(d["id"])
                        freed += self.state.freed
                self._json({"deleted": n, "freed": freed})
            elif path == "/api/storage/clean":
                data = self._read_json()
                if data is None:
                    return
                n = self.state.clean_storage(str(data.get("what") or ""))
                self._json({"removed": n, "storage": self.state.storage()})
            elif path == "/api/update/check":
                self._json(self.state.updater.check(force=True))
            elif path == "/api/update/download":
                self._json(self.state.updater.download())
            elif path == "/api/update/skip":
                data = self._read_json()
                if data is None:
                    return
                self.state.updater.skip(str(data.get("version") or ""))
                self._json(self.state.updater.status())
            elif path == "/api/update/install":
                from ..updater import can_install
                if not can_install():
                    raise EditForgeError("Only the installed app can update itself.", "Download the new NyenzEdit-Setup.exe from the release page.")
                self._json(self.state.updater.install(lambda: _jobs_busy(self.state), self.state.quit_app))
            elif path == "/api/validate":
                data = self._read_json()
                if data is None:
                    return
                inp = self.state.resolve_input(data["input"]) if data.get("input") else None
                self._json(validate_script(str(data.get("script", "")), inp, base_dir=str(self.state.media),
                                           allowed_roots=self.state.allowed_roots))
            elif path == "/api/preview":
                data = self._read_json()
                if data is None:
                    return
                self._json(self.state.start_preview(self.state.resolve_input(str(data.get("input", "")))), 202)
            elif path == "/api/split":
                data = self._read_json()
                if data is None:
                    return
                src = self.state.resolve_input(str(data.get("input", "")))
                self._json(self.state.splitter.start(src, _float(data.get("start"), 0.0), _float(data.get("end"), 0.0),
                                                     "best" if data.get("mode") == "best" else "fast"), 202)
            elif path == "/api/split/cancel":
                if self._read_json() is None:
                    return
                self.state.splitter.cancel()
                self._json({"ok": True})
            elif path == "/api/projects":
                data = self._read_json()
                if data is None:
                    return
                self._json(self._new_project(data), 201)
            elif re.fullmatch(rf"/api/projects/{PROJECT_ID}/fork", path):
                data = self._read_json()
                if data is None:
                    return
                self._json({"project": self.state.fork_project(path.split("/")[3], int(_float(data.get("step"), 1)))}, 201)
            elif re.fullmatch(rf"/api/projects/{PROJECT_ID}/(sections|to-final)", path):
                data = self._read_json()
                if data is None:
                    return
                self._json(self._sections(path.split("/")[3], path.split("/")[4], data))
            elif path == "/api/clipsets":
                data = self._read_json()
                if data is None:
                    return
                self._json(self._new_clipset(data), 201)
            elif path == "/api/auto":
                data = self._read_json()
                if data is None:
                    return
                srcs = data.get("sources") if isinstance(data.get("sources"), list) else None
                hints = data.get("hints") if isinstance(data.get("hints"), list) else None
                self._json({"run": self.state.auto.start(str(data.get("source") or ""), data.get("settings"), str(data.get("name") or ""),
                                                         [str(x) for x in srcs] if srcs else None, [str(x) for x in hints] if hints else None)}, 201)
            elif re.fullmatch(r"/api/activity/stop/(scenes|copy)/[0-9A-Za-z._-]{4,120}", path):
                if self._read_json() is None:
                    return
                kind, key = path.split("/")[4], path.split("/")[5]
                done = False
                if kind == "copy":
                    done = self.state.previews.stop(key)
                else:
                    for j in self.state.scenes.jobs():
                        try:
                            if self.state.fingerprint(str(j.get("src") or "")) == key:
                                done = self.state.scenes.stop(str(j["src"])) or done
                        except OSError:
                            continue
                self._json({"stopped": bool(done)})
            elif path == "/api/auto/final/defaults":
                data = self._read_json()
                if data is None:
                    return
                self._json(self.state.auto.final.defaults.save(data))
            elif path == "/api/auto/final/style":
                data = self._read_json()
                if data is None:
                    return
                from .. import finalauto
                self._json({"style": finalauto.style_from(self.state.resolve_input(str(data.get("file") or "")))})
            elif path == "/api/auto/song":
                data = self._read_json()
                if data is None:
                    return
                from .. import finalauto
                self._json(finalauto.song_info(self.state.resolve_input(str(data.get("file") or "")), _float(data.get("length"), 0.0) or None))
            elif re.fullmatch(r"/api/auto/[0-9a-f]{12}/final", path):
                data = self._read_json()
                if data is None:
                    return
                part = data.get("part") if isinstance(data.get("part"), list) and len(data.get("part")) == 2 else None
                self._json({"final": self.state.auto.final.start(path.split("/")[3], str(data.get("version") or ""),
                                                                 str(data.get("song") or "") or None, [float(x) for x in part] if part else None)}, 201)
            elif re.fullmatch(r"/api/auto/[0-9a-f]{12}/final/[0-9a-f]{12}/(stop|approve)", path):
                if self._read_json() is None:
                    return
                bits = path.split("/")
                self._json({"final": getattr(self.state.auto.final, bits[6])(bits[3], bits[5])})
            elif path == "/api/cut-pattern":
                data = self._read_json()
                if data is None:
                    return
                self._json({"pattern": self.state.save_cut_pattern(data)})
            elif path == "/api/auto/scene":
                data = self._read_json()
                if data is None:
                    return
                self._json(self.state.auto.scene_clip(str(data.get("file") or ""), _float(data.get("start"), 0.0), _float(data.get("end"), 0.0)))
            elif re.fullmatch(rf"/api/projects/{PROJECT_ID}/back-to-edit", path):
                data = self._read_json()
                if data is None:
                    return
                self._json(self._back_to_edit(self.state.load_project(path.split("/")[3]), data))
            elif path == "/api/improve":
                data = self._read_json()
                if data is None:
                    return
                self._json(self._improve(data))
            elif re.fullmatch(r"/api/auto/[0-9a-f]{12}/compare", path):
                data = self._read_json()
                if data is None:
                    return
                self._json({"run": self.state.auto.compare(path.split("/")[3], str(data.get("edit") or ""))})
            elif re.fullmatch(r"/api/auto/[0-9a-f]{12}/choose", path):
                data = self._read_json()
                if data is None:
                    return
                self._json({"run": self.state.auto.choose(path.split("/")[3], data.get("choices"), bool(data.get("decide")), data.get("plan"))})
            elif re.fullmatch(r"/api/auto/[0-9a-f]{12}/identify", path):
                data = self._read_json()
                if data is None:
                    return
                self._json({"run": self.state.auto.identify(path.split("/")[3], str(data.get("name") or ""))})
            elif re.fullmatch(r"/api/auto/[0-9a-f]{12}/(stop|again|delete|restore|purge)", path):
                data = self._read_json()
                if data is None:
                    return
                rid, act = path.split("/")[3], path.split("/")[4]
                if act in ("delete", "restore", "purge"):
                    self._json({act: getattr(self.state.auto, act)(rid)})
                elif act == "again":
                    self._json({"run": self.state.auto.again(rid, data.get("plan"))})
                else:
                    self._json({"run": getattr(self.state.auto, act)(rid)})
            elif re.fullmatch(rf"/api/clipsets/{clip_mod.CLIPSET_ID}/(rename|trash|restore|make|free)", path):
                data = self._read_json()
                if data is None:
                    return
                self._json(self._clipset_action(path.split("/")[3], path.split("/")[4], data))
            elif path == "/api/scenes":
                data = self._read_json()
                if data is None:
                    return
                src = self.state.resolve_input(str(data.get("id") or ""))
                info = probe_media(src)
                self._json(self.state.scenes.start(src, info.duration, info.has_video))
            elif path == "/api/scenes/inside":
                data = self._read_json()
                if data is None:
                    return
                self._json(self.state.scenes_inside(str(data.get("id") or ""), _float(data.get("start"), 0.0), _float(data.get("end"), 0.0),
                                                    _float(data.get("sens"), 1.8)))
            elif path == "/api/scenes/exact":
                data = self._read_json()
                if data is None:
                    return
                self._json(self.state.scene_exact(str(data.get("id") or ""), _float(data.get("t"), 0.0), _float(data.get("radius"), 0.6)))
            elif re.fullmatch(rf"/api/projects/{PROJECT_ID}/render", path):
                data = self._read_json()
                if data is None:
                    return
                if data.get("replace"):                          # quick versions are throwaways: keep only the newest one
                    self.state.drop_previews(path.split("/")[3])
                self._json({"id": self._render_project(path.split("/")[3], bool(data.get("preview")))}, 201)
            elif path == "/api/beats":
                data = self._read_json()
                if data is None:
                    return
                self._json(self._beats(str(data.get("input", ""))))
            elif path == "/api/sentences":
                data = self._read_json()
                if data is None:
                    return
                self._json(self._sentences(data))
            elif path == "/api/track":
                data = self._read_json()
                if data is None:
                    return
                self._json(self._track(data))
            elif path == "/api/combine":
                data = self._read_json()
                if data is None:
                    return
                self._json({"id": self._combine(data)}, 201)
            elif path == "/api/clips":
                data = self._read_json()
                if data is None:
                    return
                self._json({"jobs": self._make_clips(data)}, 201)
            elif path == "/api/plan":
                data = self._read_json()
                if data is None:
                    return
                plan = self._make_plan(data)
                self._json(plan.to_dict())
            elif path == "/api/jobs":
                data = self._read_json()
                if data is None:
                    return
                plan = self._make_plan(data)  # fail early with a clear message
                opts = self._options(data)
                opts["output_dir"] = str(self.state.outputs)
                job_id = self.state.manager.submit(str(data.get("script", "")), plan.media.path, "", opts)
                self._json({"id": job_id, "warnings": plan.warnings}, 201)
            elif re.fullmatch(r"/api/jobs/[0-9a-f]{12}/cancel", path):
                ok = self.state.manager.cancel(path.split("/")[3])
                self._json({"ok": ok})
            elif re.fullmatch(rf"/api/projects/{PROJECT_ID}/subjects", path):
                if self._read_json() is None:
                    return
                self._json(self.state.start_subjects(path.split("/")[3]))
            elif re.fullmatch(rf"/api/projects/{PROJECT_ID}/silences", path):
                data = self._read_json()
                if data is None:
                    return
                self._json(self.state.silences(path.split("/")[3], _float(data.get("noise"), -40.0), _float(data.get("min"), 1.0)))
            elif re.fullmatch(r"/api/jobs/[0-9a-f]{12}/rename", path):
                data = self._read_json()
                if data is None:
                    return
                job = self.state.store.get(path.split("/")[3])
                name = re.sub(r"[\x00-\x1f]", "", str(data.get("name") or "")).strip()[:120]
                if not job or not name:
                    raise EditForgeError("That export could not be renamed.", "Type a name and try again.")
                opts = job.get("options") if isinstance(job.get("options"), dict) else {}
                opts["title"] = name
                self.state.store.update(job["id"], options=opts)
                self._json({"ok": True, "title": name})
            elif re.fullmatch(r"/api/jobs/[0-9a-f]{12}/reveal", path):
                job = self.state.store.get(path.split("/")[3])
                self._json({"ok": bool(job) and reveal_file(job.get("output_path") or "")})
            elif re.fullmatch(r"/api/jobs/[0-9a-f]{12}/resume", path):
                ok = self.state.manager.resume(path.split("/")[3])
                self._json({"ok": ok})
            else:
                self._error(404, "Not found.")
        except Exception as exc:
            self._fail(exc)

    def do_PUT(self) -> None:
        self._with_body(self._do_PUT)

    def _do_PUT(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        try:
            if self._guard() is None:
                return
            data = self._read_json(allow_list=path == "/api/recipes")
            if data is None:
                return
            if re.fullmatch(rf"/api/projects/{PROJECT_ID}/history", path):
                self._json(self.state.save_history(path.split("/")[3], data.get("history")))
            elif re.fullmatch(rf"/api/projects/{PROJECT_ID}", path):
                pid = path.rsplit("/", 1)[1]
                with self.state._task_lock:
                    old = self.state.load_project(pid)
                    data["source"] = old["source"]          # a project always stays with its own video (Find it again changes it)
                    done = old.get("task_done") if isinstance(old.get("task_done"), dict) else {}
                    if old.get("task") or (done.get("ok") and not done.get("seen", True)):
                        # scenes are being put in (or were, and the page has not loaded them yet): its timeline stays as it is
                        for k in ("pieces", "steps", "rule"):
                            data[k] = old.get(k)
                    self._json(self.state.save_project(pid, data, old.get("created"), old))
            elif re.fullmatch(rf"/api/clipsets/{clip_mod.CLIPSET_ID}", path):
                cid = path.rsplit("/", 1)[1]
                old = self.state.load_clipset(cid)
                self._json(self.state.clipset_view(self.state.save_clipset(cid, data, old)))
            elif path == "/api/recipes":
                self._json({"recipes": self.state.save_recipes(data)})
            else:
                self._error(404, "Not found.")
        except Exception as exc:
            self._fail(exc)

    def do_DELETE(self) -> None:
        self._with_body(self._do_DELETE)

    def _do_DELETE(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        try:
            if self._guard() is None:
                return
            if re.fullmatch(rf"/api/projects/{PROJECT_ID}", path):
                self.state.freed = 0
                self._json({"ok": self.state.delete_project(path.rsplit("/", 1)[1]), "freed": self.state.freed})
            elif re.fullmatch(rf"/api/clipsets/{clip_mod.CLIPSET_ID}", path):
                self.state.freed = 0
                self._json({"ok": self.state.delete_clipset(path.rsplit("/", 1)[1]), "freed": self.state.freed})
            elif re.fullmatch(r"/api/jobs/[0-9a-f]{12}", path):
                jid = path.rsplit("/", 1)[1]
                job = self.state.store.get(jid)
                fid = self.state.output_id(job) if job else None
                used = self.state.users_of(fid) if fid else []
                if used:                                     # never break a project: its video must stay
                    names = ", ".join("'" + u["name"] + "'" + (" (in the trash)" if u["trashed"] else "") for u in used[:3])
                    raise EditForgeError("This video is used by " + names + ".",
                                         "Delete that project first (also from the trash), then remove the video.")
                if job and job["status"] in ("done", "failed", "cancelled", "interrupted"):
                    shutil.rmtree(self.state.outputs / jid, ignore_errors=True)
                    self.state.store.delete(jid)
                    self._json({"ok": True})
                else:
                    self._json({"ok": False})
            else:
                self._error(404, "Not found.")
        except Exception as exc:  # pragma: no cover
            self._fail(exc)

    # ---- helpers -------------------------------------------------------------------------------
    def _options(self, data: Dict[str, Any]) -> Dict[str, Any]:
        o = data.get("options") or {}
        if not isinstance(o, dict):
            o = {}
        out: Dict[str, Any] = {}
        if o.get("preset"):
            out["preset"] = str(o["preset"])[:40]
        out["preview"] = bool(o.get("preview"))
        out["fast_cuts"] = True if o.get("fast_cuts") else None
        if o.get("quality"):
            out["quality"] = str(o["quality"])[:20]
        return out

    def _make_plan(self, data: Dict[str, Any]):
        if not data.get("input"):
            raise EditForgeError("No video was chosen.", "Upload a video or pick one from the list first.")
        inp = self.state.resolve_input(str(data["input"]))
        o = self._options(data)
        script = read_script(str(data.get("script", "")))
        return prepare(script, input_path=inp, preset=o.get("preset"), quality=o.get("quality"), fast_cuts=o.get("fast_cuts"),
                       preview=bool(o.get("preview")), base_dir=str(self.state.media), allowed_roots=self.state.allowed_roots)

    # ---- projects, beats, combine ------------------------------------------------------------------
    def _project_view(self, proj: Dict[str, Any]) -> Dict[str, Any]:
        """A project plus the facts about its video that the editor page needs."""
        try:
            info = self.state.media_view(self.state.resolve_input(proj["source"]))
        except EditForgeError as exc:
            raise EditForgeError("The video this project was made from is gone.", "Delete this project and start a new one. (" + exc.message + ")")
        info["where"] = self.state.link_path(proj["source"]) or ""
        return {"project": proj, "info": info}

    # ---- Edit stage: the three buttons, and the way on to Final -----------------------------------------
    def _sections(self, pid: str, what: str, data: Dict[str, Any]) -> Dict[str, Any]:
        st = self.state
        proj = st.load_project(pid)
        src = st.resolve_input(str(proj.get("source") or ""))
        info = probe_media(src)
        if what == "to-final":
            return self._to_final(proj, bool(data.get("new")))
        action = str(data.get("action") or "")
        # the page sends what it is showing (it may not be saved yet)
        cur = project_mod.clean_project({"source": proj["source"], "pieces": data.get("pieces", proj.get("pieces")),
                                         "steps": data.get("steps", proj.get("steps"))}, info.duration)
        pieces, steps = cur["pieces"], cur["steps"]
        if not any(not p.get("off") for p in pieces):
            raise EditForgeError("There is nothing left in the timeline.", "Put a section back first (Undo).")
        if action == "versions":
            odd, even = project_mod.odd_even(pieces)
            base = " ".join(str(proj.get("name") or "Clip").split())[:68]
            taken = {str(d.get("name")) for d in st.all_projects() if d.get("parent") == pid}
            made = []
            for label, plist in (("Odd", odd), ("Even", even)):
                name, k = f"{base} - {label}", 2
                while name in taken:
                    name, k = f"{base} - {label} {k}", k + 1
                taken.add(name)
                new = st.save_project(uuid.uuid4().hex[:12], {"name": name, "source": proj["source"], "pieces": plist, "settings": proj.get("settings"),
                                                              "stage": "edit", "parent": pid, "version": label.lower()})
                made.append({"id": new["id"], "name": new["name"], "version": label.lower(), "sections": len(plist)})
            return {"versions": made}
        if action == "thin":
            if len(steps) + 1 >= project_mod.MAX_STEPS:
                raise EditForgeError("This version has too many steps.", "Start from a fresh version.")
            new = project_mod.thin_pieces(pieces)
            gone = sum(1 for p in new if p.get("off"))
            kept_first = [dict(p) for p in pieces]
            steps = steps + [{"pieces": kept_first, "rule": proj.get("rule") if isinstance(proj.get("rule"), dict) else None,
                              "length": round(project_mod.step_length(kept_first), 3)}]
            rule = {"interval": project_mod.THIN_SECTION, "group": project_mod.THIN_EVERY, "picks": [project_mod.THIN_EVERY], "action": "remove", "hand": False}
            return {"pieces": new, "steps": steps, "rule": rule, "removed": gone, "sections": len(new)}
        if action == "scenes":
            from ..analysis import shots
            if not shots.available():
                raise EditForgeError("Finding scenes needs the 'numpy' add-on.", "Install the newest version of Nyenz Edit.")
            status = st.scenes.start(src, info.duration, info.has_video)
            if status["state"] == "failed":
                raise EditForgeError(status.get("error") or "The scenes could not be found.", "Try again.")
            feats = st.scenes.features(src) if status["state"] == "ready" else None
            if status["state"] != "ready" or feats is None:
                return {"state": "running", "progress": status.get("progress", 0.0)}
            new, count = shots.separate(pieces, status["scenes"], feats)
            if len(new) > project_mod.MAX_PIECES:
                raise EditForgeError("That would make too many sections.", "Remove some sections first.")
            return {"state": "ready", "pieces": new, "scenes": count, "cuts": len(status["scenes"])}
        raise EditForgeError("I don't know that action.", "Reload the page and try again.")

    def _to_final(self, proj: Dict[str, Any], again: bool = False) -> Dict[str, Any]:
        """Send an Edit version on to Final: a Final project that starts from the same plan (nothing is rendered)."""
        st = self.state
        if (proj.get("stage") or "edit") == "final":
            raise EditForgeError("This one is already in Final.", "Open it from the Final tab.")
        if proj.get("stage") == "studio":
            raise EditForgeError("Studio projects are not sent to Final.", "Export it from Studio: it has every Final tool.")
        on = lambda d: [(round(float(p["start"]), 2), round(float(p["end"]), 2)) for p in d.get("pieces") or [] if not p.get("off")]
        for d in [] if again else st.all_projects():    # sent before: open that one, never a second copy of the same thing
            if d.get("parent") == proj["id"] and d.get("stage") == "final" and not d.get("trashed"):
                return {"project": {"id": d["id"], "name": d.get("name")}, "existing": True, "differs": on(d) != on(proj)}
        new = st.save_project(uuid.uuid4().hex[:12], {"name": proj.get("name"), "source": proj["source"], "pieces": proj.get("pieces"),
                                                      "steps": proj.get("steps"), "rule": proj.get("rule"), "settings": proj.get("settings"),
                                                      "texts": proj.get("texts"), "stage": "final", "parent": proj["id"],
                                                      "version": proj.get("version") or ""})
        return {"project": {"id": new["id"], "name": new["name"]}}

    def _back_to_edit(self, proj: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
        """Final -> Edit: the Edit version this Final came from (taken out of the trash if it is there; made again from the
        Final when it is gone). The Final is not touched. {"look": true}: only tell if the cuts differ."""
        st = self.state
        if proj.get("stage") != "final":
            raise EditForgeError("Only a Final goes back to Edit.", "")
        old = None
        pid = str(proj.get("parent") or "")
        if pid:
            try:
                old = st.load_project(pid)
            except EditForgeError:
                old = None
        if old is not None and (old.get("stage") or "edit") != "edit":
            old = None
        on = lambda d: [(round(float(p["start"]), 2), round(float(p["end"]), 2)) for p in d.get("pieces") or [] if not p.get("off")]
        if data.get("look"):
            return {"found": old is not None, "differs": bool(old is not None and on(old) != on(proj)), "name": (old or proj).get("name")}
        if old is not None:
            back = bool(old.get("trashed"))
            if back:
                st.edit_project(old["id"], trashed=0)
            return {"id": old["id"], "name": old.get("name"), "restored": back, "made": False}
        name = re.sub(r"\s*-\s*Final$", "", str(proj.get("name") or "Video"))[:80]
        keep = ("start", "end", "off", "speed", "reverse", "volume", "mute")
        new = st.save_project(uuid.uuid4().hex[:12], {"name": name, "source": proj["source"], "stage": "edit", "version": proj.get("version") or "",
                                                      "pieces": [{k: p[k] for k in keep if k in p} for p in proj.get("pieces") or []], "settings": {}})
        st.edit_project(proj["id"], parent=new["id"])
        return {"id": new["id"], "name": new["name"], "restored": False, "made": True}

    def _new_clipset(self, data: Dict[str, Any]) -> Dict[str, Any]:
        src_id = str(data.get("source") or "")
        if not src_id:
            raise EditForgeError("No movie was chosen.", "Choose a movie first.")
        src = self.state.resolve_input(src_id)
        info = probe_media(src)
        if info.duration < 0.5:
            raise EditForgeError("That file is too short to take clips from.", "Choose a longer video.")
        name = " ".join(str(data.get("name") or project_mod.nice_title(Path(src).stem)).split())[:80]
        cs = self.state.save_clipset(uuid.uuid4().hex[:12], {"name": name, "source": src_id, "clips": []})
        return self.state.clipset_view(cs)

    def _clipset_action(self, cid: str, action: str, data: Dict[str, Any]) -> Dict[str, Any]:
        st = self.state
        if action == "rename":
            name = " ".join(str(data.get("name") or "").split())[:80]
            if not name:
                raise EditForgeError("The name is empty.", "Type a name.")
            return st.edit_clipset(cid, name=name, updated=time.time())
        if action == "trash":
            return st.edit_clipset(cid, trashed=time.time())
        if action == "restore":
            return st.edit_clipset(cid, trashed=0)
        if action == "make":
            ids = data.get("ids")
            started = st.make_clips(cid, [str(x) for x in ids] if isinstance(ids, list) else None)
            return dict(st.clipset_view(st.load_clipset(cid)), started=started)
        return st.free_movie(cid, bool(data.get("delete_original")))

    def _project_action(self, pid: str, action: str, data: Dict[str, Any]) -> Dict[str, Any]:
        st = self.state
        if action == "rename":
            name = " ".join(str(data.get("name") or "").split())[:80]
            if not name:
                raise EditForgeError("The name is empty.", "Type a name.")
            return st.edit_project(pid, name=name, updated=time.time())
        if action == "duplicate":
            return st.duplicate_project(pid)
        if action == "trash":
            return st.edit_project(pid, trashed=time.time())
        if action == "restore":
            return st.edit_project(pid, trashed=0)
        # relink: "Find it again" -- choose the moved video (or give a file id the page already has)
        ident = str(data.get("file") or "")
        if not ident:
            try:
                ident = st.choose("video") or ""
            except choose_mod.NoDialog:
                return {"no_dialog": True}
            if not ident:
                return {"cancelled": True}
        src = st.resolve_input(ident)
        info = probe_media(src)
        old = st.load_project(pid)
        want = float((old.get("src") or {}).get("duration") or 0)
        note = ""
        if want and abs(info.duration - want) > max(1.0, want * 0.01):
            note = f"This video is {info.duration:.0f} s long; the old one was {want:.0f} s. Pieces past its end were dropped."
        old["source"] = ident
        proj = st.save_project(pid, old, old.get("created"), old)
        return {"project": proj, "note": note}

    def _file_reply(self, ident: str) -> Dict[str, Any]:
        """What the page needs to know about a newly linked file."""
        src = self.state.resolve_input(ident)
        info = probe_media(src)
        out = {"id": ident, "name": Path(src).name, "size": os.path.getsize(src), "duration": info.duration, "has_video": info.has_video,
               "has_audio": info.has_audio, "width": info.width, "height": info.height, "linked": True, "where": src,
               "subtitles": Path(src).suffix.lower() in SUBTITLE_EXTS}
        if out["subtitles"]:
            from ..analysis.speech import import_transcript
            out["words"] = len(import_transcript(src))
            if not out["words"]:
                raise EditForgeError("I could not find any timed lines in that subtitle file.", "Choose a .srt or .vtt file with times.")
        threading.Thread(target=self.state.after_add, args=(ident,), daemon=True).start()
        return out

    def _new_project(self, data: Dict[str, Any]) -> Dict[str, Any]:
        src_id = str(data.get("source") or "")
        if not src_id:
            raise EditForgeError("No video was chosen.", "Choose a video first.")
        src = self.state.resolve_input(src_id)
        info = probe_media(src)
        if info.duration < 0.1:
            raise EditForgeError("That file is too short to edit.", "Choose a longer video.")
        try:
            interval = float(data.get("interval") or 0)
        except (TypeError, ValueError):
            interval = 0.0
        pieces = project_mod.slice_pieces(info.duration, interval) if interval > 0 else project_mod.slice_pieces(info.duration, info.duration + 1)
        name = str(data.get("name") or project_mod.nice_title(Path(src).stem))      # the title comes from the file name
        proj = self.state.save_project(uuid.uuid4().hex[:12], {"name": name, "source": src_id, "pieces": pieces, "settings": {},
                                                               "stage": data.get("stage") if data.get("stage") in ("final", "studio") else "edit"})
        return self._project_view(proj)

    def _render_project(self, pid: str, preview: bool) -> str:
        proj = self.state.load_project(pid)
        src = self.state.resolve_input(proj["source"])
        proj = project_mod.clean_project(proj, probe_media(src).duration)
        music_path = None
        if proj["settings"]["music"]:
            try:
                music_path = self.state.resolve_input(proj["settings"]["music"])
            except EditForgeError:
                raise EditForgeError("The music file of this project is gone.", "Choose the music again in the Music box, or choose 'No music'.")
        layers = []
        for x in proj["settings"]["layers"]:
            try:
                layers.append({"path": self.state.resolve_input(x["file"]), "volume": x["volume"], "mute": x["mute"], "solo": x["solo"],
                               "parts": x.get("parts"), "duck": x.get("duck"), "auto": x.get("auto"),
                               "fade_in": x.get("fade_in"), "fade_out": x.get("fade_out"), "start": x.get("start"),
                               "vline": x.get("vline"), "shape": x.get("shape")})
            except EditForgeError:
                raise EditForgeError("A music file of this project is gone.", "Open Audio and remove that music, or add it again.")
        captions_path = None
        cap = proj["settings"]["captions"]
        if cap not in ("off", "auto"):
            try:
                captions_path = self.state.resolve_input(cap)
            except EditForgeError:
                raise EditForgeError("The subtitle file of this project is gone.", "Choose it again in the Captions box, or switch captions off.")
        if cap == "auto":
            from ..analysis.speech import whisper_available
            if not whisper_available():
                raise EditForgeError("Automatic captions need the free 'faster-whisper' add-on, which is not installed.",
                                     "Install it with:  pip install faster-whisper   -- or add a subtitle file (.srt) instead.")
        else:                                                    # fail early with a clear message (speech recognition is too slow to try here)
            project_mod.plan_project(proj, src, music_path=music_path, layers=layers, captions_path=captions_path, preview=preview,
                                     stems_home=str(self.state.home))
        opts = {"kind": "project", "preview": preview, "music_path": music_path, "layers": layers, "captions_path": captions_path, "project_id": pid,
                "output_dir": str(self.state.outputs), "stems_home": str(self.state.home),
                "output_name": project_mod.output_stem(proj, src, preview), "studio": proj.get("stage") == "studio",
                "songs": [os.path.basename(x["path"]) for x in layers if not x.get("mute")][:8],        # shown on the finished export
                "sharpen": _sharpen_band(proj) if proj["settings"].get("sharpen") and not preview else None}
        return self.state.manager.submit(json.dumps(proj), src, "", opts)

    def _beats(self, ident: str) -> Dict[str, Any]:
        """Tempo and beat times of a music file (the result is cached, so asking twice is quick)."""
        from ..analysis.manager import Analyzer
        path = self.state.resolve_input(ident)
        info = probe_media(path)
        if not info.has_audio:
            raise EditForgeError("That file has no sound, so there is no beat to find.", "Choose a music file.")
        beats = Analyzer(info).beats()
        return {"tempo": beats.tempo, "beats": beats.beats, "duration": info.duration, "notes": beats.notes}

    def _improve(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Improve on selected sections (Edit page): the part around them is looked at and listened to, then one rule
        (sense, words, smooth, tighten, breathe, fit) is used. Returns the new sections for that stretch; the page
        puts them in (so Ctrl+Z undoes it)."""
        from .. import automation
        from ..analysis import story
        how = str(data.get("how") or "")
        if how not in story.IMPROVE and how != "pauses":
            raise EditForgeError("Unknown way to improve.", "")
        sel = data.get("sel") if isinstance(data.get("sel"), list) else []
        spans = []
        for x in sel[:400]:
            try:
                a, b, off = float(x[0]), float(x[1]), bool(x[2])
            except (TypeError, ValueError, IndexError):
                continue
            if b > a:
                spans.append((a, b, off))
        if not spans:
            raise EditForgeError("Select the sections to improve first.", "")
        try:
            lo, hi = float(data.get("lo")), float(data.get("hi"))
        except (TypeError, ValueError):
            lo, hi = min(a for a, _, _ in spans) - 6, max(b for _, b, _ in spans) + 6
        a0, b0 = max(0.0, min(lo, min(a for a, _, _ in spans) - 1)), max(hi, max(b for _, b, _ in spans) + 1)
        if b0 - a0 > 900:
            raise EditForgeError("That is too much at once (over 15 minutes).", "Select fewer sections.")
        seconds = None
        if how == "fit":
            try:
                seconds = max(1.0, min(600.0, float(data.get("seconds"))))
            except (TypeError, ValueError):
                raise EditForgeError("How many seconds should it be?", "")
        if how == "pauses":
            return self._micro_pauses(str(data.get("input") or ""), spans, a0, b0)
        r = automation.read_range(self.state, str(data.get("input") or ""), a0, b0)
        kept = [(a, b) for a, b, off in spans if not off]
        removed = [(a, b) for a, b, off in spans if off]
        k, rem, msg = story.improve(r, kept, removed, how, (max(0.0, lo), hi), seconds)
        pieces = story.to_pieces(k, rem, r.cuts)
        return {"pieces": pieces, "note": msg, "before": round(sum(b - a for a, b in kept), 2), "after": round(story.total(k), 2)}

    def _micro_pauses(self, file_id: str, spans: List[Any], a0: float, b0: float) -> Dict[str, Any]:
        """Remove micro pauses: only the sound is listened to (the voices alone when they were separated)."""
        from .. import automation
        from ..analysis import method, story
        c = automation.hear_range(self.state, file_id, a0, b0)
        kept = [(a, b) for a, b, off in spans if not off]
        out, gone, note = [], [], {"pauses": 0, "fillers": 0}
        for a, b in kept:                                   # section by section: the order you put them in stays
            parts, n = method.no_pauses(c, a, b)
            out += [{"start": round(x, 4), "end": round(y, 4), "off": False} for x, y in parts]
            gone += story.sub([(a, b)], parts)
            for k in note:
                note[k] += n[k]
        before, after = sum(b - a for a, b in kept), sum(p["end"] - p["start"] for p in out)
        if before - after < 0.05:
            raise EditForgeError("No micro pauses were found here." if c.says else "Nobody talks here that the app could hear.", "Choose sections where someone talks.")
        out += [{"start": a, "end": b, "off": True} for a, b, off in spans if off]
        msg = f"{note['pauses']} micro pause{'s' if note['pauses'] != 1 else ''}" + (f" and {note['fillers']} um/uh or repeated word{'s' if note['fillers'] != 1 else ''}" if note["fillers"] else "") + " taken out."
        return {"pieces": out, "note": msg, "before": round(before, 2), "after": round(after, 2)}

    def _sentences(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Finish the sentences: for each section (source start, end), where talking that goes on at its end stops (and,
        with "starts", where talking going on at its start began). Heard on this computer by the small speech model."""
        from ..analysis import talk
        src = self.state.resolve_input(str(data.get("input", "")))
        info = probe_media(src)
        if not info.has_audio:
            raise EditForgeError("This video has no sound, so there is no talking to finish.", "Choose a video with sound.")
        ranges = []
        for q in (data.get("ranges") if isinstance(data.get("ranges"), list) else [])[:5000]:
            try:
                a, b = float(q[0]), float(q[1])
            except (TypeError, ValueError, IndexError):
                raise EditForgeError("A section's times are missing.", "Try again.")
            if not (math.isfinite(a) and math.isfinite(b)) or b <= a:
                raise EditForgeError("A section's times are not right.", "Try again.")
            ranges.append((max(0.0, a), min(info.duration, b)))
        if not ranges:
            raise EditForgeError("There are no sections to finish.", "Cut the video into sections first.")
        try:
            max_end = max(0.3, min(10.0, float(data.get("max_end", 3.0))))
            max_start = max(0.0, min(5.0, float(data.get("max_start", 1.5))))
        except (TypeError, ValueError):
            max_end, max_start = 3.0, 1.5
        with _LISTEN_LOCK:                   # one at a time: the model is small, two at once would only be slower
            if getattr(self.state, "listener", None) is None:
                self.state.listener = talk.Listener()
            edges = talk.sentence_edges(src, ranges, info.duration, max_end, max_start, bool(data.get("starts", True)), self.state.listener)
        return {"edges": edges, "duration": info.duration}

    def _track(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Follow the thing inside a box the user drew on the video, between two times."""
        from ..analysis.follow import track_object
        src = self.state.resolve_input(str(data.get("input", "")))
        info = probe_media(src)
        if not info.has_video:
            raise EditForgeError("This file has no picture to follow anything in.", "Choose a video.")
        try:
            at, start, end = float(data["at"]), float(data["start"]), float(data["end"])
            box = [float(data["box"][k]) for k in ("x", "y", "w", "h")]
        except (KeyError, TypeError, ValueError):
            raise EditForgeError("The box or the times are missing.", "Draw the box on the video again.")
        if any(v != v for v in box + [at, start, end]) or box[2] <= 0 or box[3] <= 0:
            raise EditForgeError("The box is empty.", "Drag a box around the thing you want to follow.")
        start, end = max(0.0, start), min(info.duration, end)
        if end - start < 0.2:
            raise EditForgeError("The picked pieces are too short to follow anything.", "Pick longer pieces.")
        points, found = track_object(src, at, box, start, end, info.width, info.height)
        return {"path": [list(p) for p in points], "found": found}

    def _combine(self, data: Dict[str, Any]) -> str:
        if not data.get("a") or not data.get("b"):
            raise EditForgeError("Two videos are needed.", "Choose the first and the second video.")
        a, b = self.state.resolve_input(str(data["a"])), self.state.resolve_input(str(data["b"]))
        opts = combine_mod.clean_options(data.get("options"))
        combine_mod.build_command(probe_media(a), probe_media(b), opts, "check.mp4")     # fail early with a clear message
        name = f"{Path(a).stem[:40]}_{opts['mode']}_{Path(b).stem[:40]}"
        return self.state.manager.submit(json.dumps(opts), a, "", {"kind": "combine", "second_path": b, "output_name": name,
                                                                    "output_dir": str(self.state.outputs)})

    def _thumb(self) -> None:
        """A small picture of one moment of a video, for the piece grid."""
        query = self._guard(query_token=True)
        if query is None:
            return
        try:
            src = self.state.resolve_input((query.get("id") or [""])[0])
            at = float((query.get("at") or ["0"])[0])
            if not (0 <= at < 1e6):
                raise ValueError
        except (EditForgeError, ValueError):
            self._error(404, "No picture for that.")
            return
        pic = self.state.thumbnail(src, at, 240 if (query.get("h") or [""])[0] == "240" else 96, (query.get("exact") or [""])[0] == "1")
        if pic is None:
            self._error(404, "No picture for that.")
            return
        body = pic.read_bytes()
        self._headers(200, "image/jpeg", len(body), {"Cache-Control": "private, max-age=86400"})
        self.wfile.write(body)

    def _make_clips(self, data: Dict[str, Any]) -> List[str]:
        """Start one job per marked clip (or one job that joins them) and return the job ids.

        Clips are always cut from the ORIGINAL file, frame-exact, never from the preview copy.
        """
        if not data.get("input"):
            raise EditForgeError("No video was chosen.", "Choose a video in step 1 first.")
        src = self.state.resolve_input(str(data["input"]))
        info = probe_media(src)
        raw = data.get("clips")
        if not isinstance(raw, list) or not raw:
            raise EditForgeError("There are no clips to make.", "Mark a start and an end, then press 'Add clip'.")
        if len(raw) > MAX_CLIPS:
            raise EditForgeError(f"That is more than {MAX_CLIPS} clips at once.", "Make them in smaller groups.")
        clips: List[Tuple[float, float, str]] = []
        for n, c in enumerate(raw, 1):
            try:
                start, end = float(c["start"]), float(c["end"])
            except (TypeError, ValueError, KeyError):
                raise EditForgeError(f"Clip {n} has a start or end that is not a time.", "Delete that clip and mark it again.")
            if not (start == start and end == end):  # NaN
                raise EditForgeError(f"Clip {n} has a start or end that is not a time.", "Delete that clip and mark it again.")
            start, end = max(0.0, start), min(end, info.duration)
            if end - start < MIN_CLIP_SECONDS:
                raise EditForgeError(f"Clip {n} is empty or too short (the end must come after the start).",
                                     "Move the end later, or delete that clip.")
            name = clean_filename(str(c.get("name") or ""), default=f"clip{n:02d}").rsplit(".", 1)[0][:60] or f"clip{n:02d}"
            clips.append((start, end, name))
        quality = CLIP_QUALITIES.get(str(data.get("quality") or "best"), "best")
        stem = Path(src).stem[:60]
        base = {"quality": quality, "output_dir": str(self.state.outputs), "preview": False, "fast_cuts": None}
        if data.get("join"):
            # Joined in the order of the list (not time order), so it goes through the project planner.
            proj = project_mod.clean_project({"name": f"{stem}_joined", "source": "", "settings": {"quality": {"medium": "small"}.get(quality, quality)},
                                              "pieces": [{"start": a, "end": b} for a, b, _ in clips]}, info.duration)
            project_mod.plan_project(proj, src)
            return [self.state.manager.submit(json.dumps(proj), src, "", {"kind": "project", "preview": False, "music_path": None,
                                                                         "output_dir": str(self.state.outputs), "output_name": f"{stem}_joined"})]
        return [self.state.manager.submit(f"keep {a:.3f}-{b:.3f}", src, "", dict(base, output_name=project_mod.joined_name(stem, name)))
                for a, b, name in clips]

    def _media(self) -> None:
        """Send a video/audio file to the page's player, with support for jumping around (HTTP Range)."""
        query = self._guard(query_token=True)
        if query is None:
            return
        layer = (query.get("layer") or [""])[0]
        if layer:                                   # one sound layer (voices / music / effects) of a split video
            found = self.state.splitter.store.resolve((query.get("split") or [""])[0])
            files = dict(found["files"], **({"removed": found["removed"]} if found and found.get("removed") else {})) if found else {}
            if not found or layer not in files:
                self._error(404, "That sound layer was not found.", "Open Sound and press Split.")
                return
            src, path, kind = files[layer], Path(files[layer]), ""
        else:
            try:
                src = self.state.resolve_input((query.get("id") or [""])[0])
            except EditForgeError as exc:
                self._error(404, exc.message, exc.fix)
                return
            path = Path(src)
            kind = (query.get("preview") or [""])[0]
        if kind in ("1", "q"):
            path = self.state.previews.path_for(src) if kind == "1" else self.state.previews.quick_path_for(src)
            if not path.is_file():
                self._error(404, "The preview copy is not ready yet.")
                return
            if not self.headers.get("Range", "").startswith("bytes=") or self.headers.get("Range", "").startswith("bytes=0-"):
                try:
                    os.utime(path)                 # "last used", for the clean-up of old light copies
                except OSError:
                    pass
        size = path.stat().st_size
        ctype = "audio/flac" if path.suffix == ".flac" else (mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        start, end, status = 0, size - 1, 200
        rng = self.headers.get("Range")
        if rng:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", rng.strip())
            if not m or (not m.group(1) and not m.group(2)):
                self._headers(416, ctype, 0, {"Content-Range": f"bytes */{size}"})
                return
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            if start > end or start >= size:
                self._headers(416, ctype, 0, {"Content-Range": f"bytes */{size}"})
                return
            status = 206
        extra = {"Accept-Ranges": "bytes"}
        if status == 206:
            extra["Content-Range"] = f"bytes {start}-{end}/{size}"
        self._headers(status, ctype, end - start + 1, extra)
        remaining = end - start + 1
        try:
            with open(path, "rb") as fh:
                fh.seek(start)
                while remaining > 0:
                    chunk = fh.read(min(256 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the player stopped reading (normal when you jump to another time)

    def _examples(self) -> List[Dict[str, str]]:
        out = []
        d = examples_dir()
        if d.exists():
            for f in sorted(d.glob("*.txt")):
                text = f.read_text(encoding="utf-8")
                first = text.splitlines()[0].lstrip("# ").strip() if text else f.stem
                out.append({"name": f.stem.replace("_", " "), "description": first, "script": text})
        return out

    def _upload(self, query: Dict[str, List[str]]) -> None:
        name = clean_filename((query.get("name") or ["upload"])[0])
        try:
            length = int(self.headers.get("Content-Length") or -1)
        except ValueError:
            length = -1
        if length <= 0:
            self._error(411, "The upload has no size.", "Try uploading the file again.")
            return
        if length > MAX_UPLOAD:
            self._error(413, "That file is too large for the web page.", "Put it in the media folder instead.")
            return
        uid = uuid.uuid4().hex[:12]
        folder = self.state.uploads / uid
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / name
        part = folder / (name + ".part")
        remaining = length
        try:
            with open(part, "wb") as fh:
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise EditForgeError("The upload stopped before it finished.", "Try uploading the file again.")
                    fh.write(chunk)
                    remaining -= len(chunk)
                    self._unread = remaining
            os.replace(part, dest)
            if dest.suffix.lower() in SUBTITLE_EXTS:            # a subtitle file for captions, not a video
                if length > MAX_SUBTITLE_BYTES:
                    raise EditForgeError("That subtitle file is too large.", "Subtitle files are small text files (.srt or .vtt).")
                from ..analysis.speech import import_transcript
                words = import_transcript(str(dest))
                if not words:
                    raise EditForgeError("I could not find any timed lines in that subtitle file.", "Choose a .srt or .vtt file with times.")
                self._json({"id": f"u/{uid}/{name}", "name": name, "size": dest.stat().st_size, "subtitles": True, "words": len(words),
                            "has_video": False, "has_audio": False, "duration": 0, "width": 0, "height": 0}, 201)
                return
            info = probe_media(str(dest))
        except BaseException as exc:
            shutil.rmtree(folder, ignore_errors=True)
            if isinstance(exc, EditForgeError):
                self._fail(exc)
                return
            raise
        self._json({"id": f"u/{uid}/{name}", "name": name, "size": dest.stat().st_size, "duration": info.duration,
                    "has_video": info.has_video, "has_audio": info.has_audio, "width": info.width, "height": info.height}, 201)
        threading.Thread(target=self.state.after_add, args=(f"u/{uid}/{name}",), daemon=True).start()

    def _download(self, job_id: str) -> None:
        if self._guard(query_token=True) is None:
            return
        job = self.state.store.get(job_id)
        if not job or job["status"] != "done" or not job.get("output_path"):
            self._error(404, "That result is not ready.")
            return
        path = Path(job["output_path"]).resolve()
        try:
            path.relative_to(self.state.outputs)
        except ValueError:
            self._error(403, "That file is not available.")
            return
        if not path.is_file():
            self._error(404, "The file has been removed.")
            return
        size = path.stat().st_size
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        quoted = urllib.parse.quote(clean_filename(path.name))
        self._headers(200, ctype, size, {"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"})
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(1024 * 1024)
                if not chunk:
                    break
                self.wfile.write(chunk)


class EditForgeServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_server(host: str = "127.0.0.1", port: int = 0, media_dir: Optional[str] = None, home: Optional[Path] = None,
                app_mode: bool = False) -> Tuple[EditForgeServer, AppState]:
    """Create the server (port 0 picks a free port; used by the tests)."""
    state = AppState(host, port, media_dir, home, app_mode)
    handler = type("BoundHandler", (Handler,), {"state": state})
    srv = EditForgeServer((host, port), handler)
    state.port = srv.server_address[1]
    return srv, state


def serve(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True, media_dir: Optional[str] = None) -> int:
    """Run the web page until Ctrl+C."""
    srv = None
    for p in range(port, port + 20):
        try:
            srv, state = make_server(host, p, media_dir, app_mode=True)
            break
        except OSError:
            continue
    if srv is None:
        raise EditForgeError(f"Ports {port} to {port + 19} are all in use.", "Close the other EditForge window, or choose --port 9000.")
    url = f"http://127.0.0.1:{state.port}/" if host in ("127.0.0.1", "localhost") else f"http://{host}:{state.port}/"
    print(f"EditForge is running at {url}")
    print(f"Put videos you want to edit in: {state.media}")
    if host not in ("127.0.0.1", "localhost", "::1"):
        print("WARNING: you chose an address that other computers can reach. Anyone who can open that address can use EditForge.")
    print("Press Ctrl+C to stop.")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        state.manager.shutdown()
        state.previews.shutdown()
        srv.server_close()
    return 0


def _sharpen_band(proj: Dict[str, Any]) -> List[float]:
    """The rows Sharpen works on, as shares of the height: the sharp strip (with its soft edge) when there is one, else all."""
    fr = proj["settings"].get("frame") or {}
    m = fr.get("mask") or {}
    if fr.get("bg") == "blur" and m.get("shape") == "strip" and not m.get("invert"):
        y, h = float(m.get("y", 0.5)), float(m.get("h", 1.0))
        pad = float(m.get("feather", 0.0)) / 100.0 + 0.02
        return [round(max(0.0, y - h / 2 - pad), 4), round(min(1.0, y + h / 2 + pad), 4)]
    return [0.0, 1.0]
