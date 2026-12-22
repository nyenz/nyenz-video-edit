"""Runs the heavy AI models as fast as this computer can, with the same answers.

Three ways, best first; whatever goes wrong with one, the next one is used:

1. the graphics chip (Intel, through OpenVINO), but only for a model that a check on THIS computer found both clearly faster
   and equal (full precision; at least 60 dB between the two answers);
2. the processor with OpenVINO (Intel's free engine, Apache 2.0). Measured against onnxruntime: splitting the sound 1.6 times
   faster, who is talking 2 times, people and expressions 1.3 to 1.6 times, answers equal to 5 or more digits;
3. the processor with onnxruntime, as before.

The check of the graphics chip runs once, in a program of its own: a driver that crashes takes that program down, not the app.
What it found is kept in ``<home>/accel.json`` until the driver, the chip or OpenVINO changes. If the app itself ever dies
twice while the chip is in use, the chip is left alone from then on.

A session here answers to ``run(None, {name: array})`` and ``get_inputs()`` like onnxruntime's own.
"""

from __future__ import annotations

import atexit
import json
import os
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

#: the models worth the graphics chip: big, and always (or nearly always) fed the same size. File name -> an input like real ones.
GPU_MODELS: Dict[str, Tuple[int, ...]] = {
    "sound-split-1.onnx": (1, 1025, 517, 2),
    "transnetv2.onnx": (1, 100, 27, 48, 3),
    "subjects-yolox.onnx": (1, 3, 640, 640),
    "voice-split-1.onnx": (1, 4, 3072, 256),
    "realesr_general_x4v3.onnx": (1, 3, 304, 540),
}
#: the models that OpenVINO really runs faster on the processor; the others stay with onnxruntime there (measured, 1.49)
CPU_MODELS = ("sound-split-1.onnx", "subjects-yolox.onnx", "expression.onnx", "sface.onnx", "lrasd_visual_frontend.onnx", "yunet.onnx")
SAME = 1e-3               # the answers may differ by this much of their own size (60 dB: far under what can be heard or seen)
FASTER = 1.25             # ... and the chip must win by this much, or the processor keeps the work
CHECK_SECONDS = 300
OFF = "EDITFORGE_ACCEL"   # "ort": onnxruntime only; "cpu": never the graphics chip

_LOCK = threading.RLock()
_core: Any = None
_no_openvino = ""
_live = 0                 # how many sessions use the graphics chip now


# ------------------------------------------------------------------------------------------------ OpenVINO
def core() -> Any:
    """OpenVINO, loaded once; None when it is not in this copy or does not run on this processor."""
    global _core, _no_openvino
    with _LOCK:
        if _core is None and not _no_openvino:
            if os.environ.get(OFF) == "ort":
                _no_openvino = "switched off"
                return None
            try:
                # its model converter (and the usage reporting that comes with it) is not needed: never loaded, nothing is sent
                sys.modules.setdefault("openvino.tools.ovc", None)      # type: ignore[arg-type]
                import openvino as ov
                _core = ov.Core()
            except Exception as exc:  # noqa: BLE001 - the old way still works
                _no_openvino = f"{type(exc).__name__}: {str(exc)[:200]}"
        return _core


def _folder() -> Path:
    from .core.cache import home_dir
    return home_dir()


def chip() -> str:
    """The graphics chip OpenVINO can use, with its driver ('' when there is none): a change of it means a new check."""
    c = core()
    if c is None or os.environ.get(OFF) == "cpu":
        return ""
    try:
        if not any(str(d).split(".")[0] == "GPU" for d in c.available_devices):
            return ""
        out = [str(c.get_property("GPU", "FULL_DEVICE_NAME"))]
        for key in ("GPU_DRIVER_VERSION", "GPU_DEVICE_ID"):
            try:
                out.append(str(c.get_property("GPU", key)))
            except Exception:  # noqa: BLE001 - not every version tells
                pass
        return " ".join(out)
    except Exception:  # noqa: BLE001
        return ""


def _key(name: str) -> str:
    import openvino as ov
    return f"{name} | OpenVINO {ov.__version__.split('-')[0]}"


# ------------------------------------------------------------------------------------------------ what the check found
def _file() -> Path:
    return _folder() / "accel.json"


def _load() -> Dict[str, Any]:
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d: Dict[str, Any]) -> None:
    from .core.cache import atomic_write_json
    try:
        atomic_write_json(_file(), d)
    except OSError:
        pass


def _mark() -> Path:
    return _folder() / "accel.busy"


def _strikes(d: Dict[str, Any]) -> int:
    """The mark of a running chip that is still there when the app starts: the app died while the chip worked."""
    p = _mark()
    try:
        if _live == 0 and p.exists() and p.read_text(encoding="utf-8").strip() != str(os.getpid()):
            p.unlink()
            d["strikes"] = int(d.get("strikes") or 0) + 1
            _save(d)
    except (OSError, ValueError):
        pass
    return int(d.get("strikes") or 0)


def _busy(more: int) -> None:
    global _live
    with _LOCK:
        _live = max(0, _live + more)
        try:
            if _live:
                _mark().write_text(str(os.getpid()), encoding="utf-8")
            else:
                _mark().unlink(missing_ok=True)
        except OSError:
            pass


@atexit.register
def _clean() -> None:
    if _live:
        try:
            _mark().unlink(missing_ok=True)
        except OSError:
            pass


def use_chip(path: Path) -> bool:
    """Whether this model runs on the graphics chip here (the check is made the first time it is asked)."""
    if path.name not in GPU_MODELS:
        return False
    name = chip()
    if not name:
        return False
    with _LOCK:
        d = _load()
        if d.get("chip") != _key(name):
            d = {"chip": _key(name), "models": {}}
            _save(d)
        if _strikes(d) >= 2:
            return False
        if path.name not in d["models"]:
            _check_in_own_program(path)
            d = _load()
        return bool((d.get("models") or {}).get(path.name, {}).get("use"))


def _check_in_own_program(path: Path) -> None:
    d = _load()
    d.setdefault("models", {})[path.name] = {"use": False, "why": "the check did not finish"}      # stays when the program crashes
    _save(d)
    cmd = [sys.executable, "--check-chip", str(path)] if getattr(sys, "frozen", False) else [sys.executable, "-m", "editforge.accel", str(path)]
    env = dict(os.environ)
    if not getattr(sys, "frozen", False):
        env["PYTHONPATH"] = str(Path(__file__).resolve().parent.parent) + os.pathsep + env.get("PYTHONPATH", "")
    try:
        subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=CHECK_SECONDS, env=env,
                       creationflags=0x08000000 if os.name == "nt" else 0)
    except (OSError, subprocess.SubprocessError):
        pass


def _sample(path: Path) -> Any:
    import numpy as np
    shape = GPU_MODELS[path.name]
    rng = np.random.default_rng(7)
    if path.name == "sound-split-1.onnx":
        from . import splitter
        from .analysis.talk import read_audio
        x = read_audio(str(Path(__file__).resolve().parent / "models" / "selftest_speech.flac"), 0, 6)
        x = np.interp(np.arange(splitter.CHUNK) / splitter.SAMPLE_RATE, np.arange(len(x)) / 16000.0, x).astype(np.float32)
        return splitter.stft((x + rng.normal(0, 0.02, x.shape).astype(np.float32))[None], np)
    if path.name == "voice-split-1.onnx":
        return rng.normal(0, 3.0, shape).astype(np.float32)
    x = rng.random(shape, dtype=np.float32)
    return x if path.name.startswith("realesr") else x * 255.0


def check(path: Path, device: str = "GPU") -> Dict[str, Any]:
    """Run a model on the processor and on ``device``, a few times each: is it the same, and is it faster?"""
    import numpy as np
    x = _sample(path)
    took, answers = [], []
    for dev in ("CPU", device):
        s = _Ov(path, dev, static=True, count=False)
        feed = {s.get_inputs()[0].name: x}
        s.run(None, feed)                                               # (the first time it also gets ready)
        best = 1e9
        for _ in range(2):
            t = time.perf_counter()
            out = s.run(None, feed)
            best = min(best, time.perf_counter() - t)
        took.append(best)
        answers.append(out)
        del s
    off = max(float(np.sqrt(np.mean((a - b) ** 2) / max(1e-20, float(np.mean(a ** 2))))) for a, b in zip(*answers))
    gain = took[0] / max(1e-9, took[1])
    good = off <= SAME and gain >= FASTER                               # (a broken answer, 'not a number', fails this too)
    why = "" if good else "its answers differ" if not off <= SAME else "the processor is as fast"
    return {"use": bool(good), "times": round(gain, 2), "off": float("%.2g" % off) if off == off else None, "why": why}


def check_main(path: str) -> int:
    """``--check-chip <model>``: the check itself, in a program of its own."""
    p = Path(path)
    try:
        found = check(p)
    except Exception as exc:  # noqa: BLE001 - said in the file
        found = {"use": False, "why": f"{type(exc).__name__}: {str(exc)[:160]}"}
    d = _load()
    d.setdefault("models", {})[p.name] = found
    _save(d)
    return 0


# ------------------------------------------------------------------------------------------------ sessions
class _Ov:
    """One model in OpenVINO. ``static``: made for the exact size of the input (quicker; the last two sizes are kept)."""

    def __init__(self, path: Path, device: str, static: bool, count: bool = True):
        c = core()
        self.path, self.device, self.static = Path(path), device, static
        self.model = c.read_model(str(path))
        self._inputs = [SimpleNamespace(name=i.get_any_name(), shape=str(i.get_partial_shape())) for i in self.model.inputs]
        self._outputs = [SimpleNamespace(name=next(iter(sorted(o.get_names())), "")) for o in self.model.outputs]
        self._made: "OrderedDict[Any, Any]" = OrderedDict()
        self._lock = threading.Lock()                                   # one question at a time
        self._counted = count and device == "GPU"
        if self._counted:
            _busy(+1)
        if not static:
            self._for({})

    def get_inputs(self) -> List[Any]:
        return self._inputs

    def get_outputs(self) -> List[Any]:
        return self._outputs

    def _for(self, feed: Dict[str, Any]) -> Any:
        shape = tuple((k, tuple(v.shape)) for k, v in sorted(feed.items())) if self.static else ()
        m = self._made.get(shape)
        if m is None:
            model = self.model
            if self.static:
                model = model.clone()
                model.reshape({k: list(s) for k, s in shape})
            cfg = {"PERFORMANCE_HINT": "LATENCY", "INFERENCE_PRECISION_HINT": "f32"}      # full precision: never faster by being rougher
            if self.device == "GPU":
                cfg["CACHE_DIR"] = str(_folder() / "cache" / "chip")                      # getting ready takes long; only the first time
            m = core().compile_model(model, self.device, cfg)
            self._made[shape] = m
            while len(self._made) > 2:
                self._made.popitem(last=False)
        else:
            self._made.move_to_end(shape)
        return m

    def run(self, _names: Any, feed: Dict[str, Any]) -> List[Any]:
        with self._lock:
            return [v for v in self._for(feed)(feed).to_tuple()]

    def close(self) -> None:
        self._made.clear()
        if self._counted:
            self._counted = False
            _busy(-1)

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:  # noqa: BLE001 - the app is closing
            pass


def _ort(path: Path, spin: bool = False) -> Any:
    import onnxruntime as ort
    o = ort.SessionOptions()
    o.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    n = os.cpu_count() or 2
    o.intra_op_num_threads = n if n <= 4 else n - 1
    o.inter_op_num_threads = 1
    o.enable_mem_pattern = False                                        # memory patterns kept GBs for good after a split
    o.log_severity_level = 3
    if not spin:
        o.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return ort.InferenceSession(str(path), sess_options=o, providers=["CPUExecutionProvider"])


def _room(path: Path) -> bool:
    """Splitting the sound takes 2.1 GB of memory with OpenVINO and 1 GB with onnxruntime: a full computer gets the small one."""
    if path.name != "sound-split-1.onnx":
        return True
    from .core.resources import available_memory_mb
    return available_memory_mb() >= 3500


class Session:
    """A model on the best thing here. When that fails while working, the next one takes over and the work goes on."""

    def __init__(self, path: Any, static: bool = False):
        self.path, self.static = Path(path), static
        self.where, self._s = "", None
        ways = []
        if core() is not None:
            if use_chip(self.path):
                ways.append(("graphics chip", lambda: _Ov(self.path, "GPU", True)))
            if self.path.name in CPU_MODELS and _room(self.path):
                ways.append(("processor", lambda: _Ov(self.path, "CPU", static)))
        ways.append(("processor (onnxruntime)", lambda: _ort(self.path)))
        self._ways = ways
        self._next()

    def _next(self) -> None:
        while self._ways:
            where, make = self._ways.pop(0)
            try:
                self._s, self.where = make(), where
                return
            except Exception:  # noqa: BLE001 - the next way; the last one's error is the caller's
                if not self._ways:
                    raise

    def get_inputs(self) -> List[Any]:
        return self._s.get_inputs()

    def get_outputs(self) -> List[Any]:
        return self._s.get_outputs()

    def run(self, names: Any, feed: Dict[str, Any]) -> List[Any]:
        while True:
            try:
                return self._s.run(names, feed)
            except Exception as exc:  # noqa: BLE001
                if not self._ways:
                    raise
                if self.where == "graphics chip":
                    d = _load()
                    d.setdefault("models", {})[self.path.name] = {"use": False, "why": f"it failed while working: {str(exc)[:120]}"}
                    _save(d)
                self._next()


def on_chip(name: str) -> str:
    """" On the graphics chip, 3.1 times as fast." for a step's note, when that model runs there on this computer (else nothing)."""
    if core() is None or not chip():
        return ""
    v = (_load().get("models") or {}).get(name) or {}
    return f" On the graphics chip, {v['times']:g} times as fast." if v.get("use") and v.get("times") else ""


def report() -> str:
    """One line for the log and the app's own check."""
    c = core()
    if c is None:
        return "AI engine: onnxruntime" + (f" (OpenVINO: {_no_openvino})" if _no_openvino else "")
    name = chip()
    d = _load().get("models") or {}
    on = [f"{k.split('.')[0]} {v.get('times')}x" for k, v in d.items() if v.get("use")]
    return "AI engine: OpenVINO; graphics chip: " + (name or "none it can use") + (f" ({', '.join(on)})" if on else "")


if __name__ == "__main__":
    sys.exit(check_main(sys.argv[1]))
