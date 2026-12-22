"""Speech transcripts: import your own (SRT / VTT / JSON) or make one with local Whisper.

Automatic transcription uses the free ``faster-whisper`` add-on if it is installed. It runs on your
own computer. The first time a model name such as ``base`` is used, faster-whisper downloads the
model file once (about 150 MB for ``base``); after that it works offline. You can also point
``model=`` at a folder that already holds a model.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..core.errors import Cancelled, FeatureUnavailable, MediaError, ScriptError
from ..core.timecode import parse_time_value


@dataclass
class Word:
    """One spoken word with its time in the ORIGINAL (source) video, in seconds."""

    text: str
    start: float
    end: float
    sure: float = 1.0                    # how sure speech to text is of it (0..1)

    def to_list(self) -> list:
        return [self.text, round(self.start, 3), round(self.end, 3)]


def whisper_available() -> bool:
    """True if faster-whisper can be imported."""
    try:
        import faster_whisper  # noqa: F401
        return True
    except Exception:
        return False


_TIME_LINE = re.compile(r"(\d+:\d{2}:\d{2}[.,]\d{1,3}|\d{1,2}:\d{2}[.,]\d{1,3})\s*-->\s*(\d+:\d{2}:\d{2}[.,]\d{1,3}|\d{1,2}:\d{2}[.,]\d{1,3})")


def _t(text: str) -> float:
    return parse_time_value(text.replace(",", ".")).to_seconds()


def parse_cues(text: str) -> List[Tuple[float, float, str]]:
    """Read SRT or WebVTT text into (start, end, text) cues."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    cues: List[Tuple[float, float, str]] = []
    blocks = re.split(r"\n\s*\n", text)
    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip() != ""]
        for i, ln in enumerate(lines):
            m = _TIME_LINE.search(ln)
            if m:
                body = " ".join(re.sub(r"<[^>]+>|\{[^}]*\}", "", x).strip() for x in lines[i + 1:]).strip()
                if body:
                    cues.append((_t(m.group(1)), _t(m.group(2)), body))
                break
    return cues


def cues_to_words(cues: List[Tuple[float, float, str]]) -> List[Word]:
    """Spread each cue's time over its words (longer words get more time)."""
    words: List[Word] = []
    for start, end, body in cues:
        parts = body.split()
        if not parts or end <= start:
            continue
        weights = [max(1, len(p)) for p in parts]
        total = float(sum(weights))
        t = start
        for p, w in zip(parts, weights):
            d = (end - start) * w / total
            words.append(Word(p, round(t, 3), round(t + d, 3)))
            t += d
    return words


def _words_from_json(data: Any) -> List[Word]:
    words: List[Word] = []

    def add(item: Dict[str, Any]) -> None:
        text = str(item.get("text", item.get("word", ""))).strip()
        if text and "start" in item and "end" in item:
            words.append(Word(text, float(item["start"]), float(item["end"])))

    if isinstance(data, dict):
        if isinstance(data.get("words"), list):
            for w in data["words"]:
                add(w) if isinstance(w, dict) else None
        for seg in data.get("segments", []) or []:
            if isinstance(seg, dict) and isinstance(seg.get("words"), list) and seg["words"]:
                for w in seg["words"]:
                    add(w)
            elif isinstance(seg, dict) and "start" in seg and "end" in seg:
                words.extend(cues_to_words([(float(seg["start"]), float(seg["end"]), str(seg.get("text", "")))]))
    elif isinstance(data, list):
        for w in data:
            if isinstance(w, dict):
                add(w)
            elif isinstance(w, (list, tuple)) and len(w) == 3:
                words.append(Word(str(w[0]), float(w[1]), float(w[2])))
    return words


def import_transcript(path: str) -> List[Word]:
    """Read a transcript file (.srt, .vtt or .json) into words with times."""
    p = Path(path)
    if not p.exists():
        raise ScriptError(f"I can't find the transcript file '{path}'.", "Check the name and folder.")
    try:
        text = p.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise ScriptError(f"'{path}' is not a text file I can read.", "Save it as plain text (UTF-8).")
    ext = p.suffix.lower()
    if ext == ".json" or text.lstrip().startswith(("{", "[")):
        try:
            words = _words_from_json(json.loads(text))
        except ValueError:
            raise ScriptError(f"The transcript file '{path}' is not valid JSON.", "Check the file, or use an .srt file.")
    else:
        words = cues_to_words(parse_cues(text))
    if not words:
        raise ScriptError(f"I found no timed words in '{path}'.",
                          "Use an .srt or .vtt file with time lines like 00:00:01,000 --> 00:00:03,000, or a JSON file with words and times.")
    return sorted(words, key=lambda w: w.start)


WORD_MAX = 1.2              # seconds: no spoken word is longer (Whisper sometimes starts a word before a long silence)
_MODELS: Dict[Tuple[str, str], Any] = {}
_MODEL_LOCK = threading.Lock()


def _whisper_model(model: str, dev: str) -> Any:
    """The loaded model, kept for the next transcript (loading it takes a second or more each time)."""
    from faster_whisper import WhisperModel  # type: ignore
    with _MODEL_LOCK:
        wm = _MODELS.get((model, dev))
        if wm is None:
            wm = WhisperModel(model, device=dev, compute_type="float16" if dev == "cuda" else "int8")
            _MODELS.clear()
            _MODELS[(model, dev)] = wm
        return wm


def read_pcm(path: str, start: float = 0.0, length: Optional[float] = None) -> Any:
    """The sound of a file (or a part of it) as Whisper wants it: one channel, 16000 samples a second, -1..1."""
    import subprocess
    import numpy as np
    from ..core.ffmpeg import get_tools
    r = subprocess.run([get_tools().ffmpeg, "-nostdin", "-v", "error"] + (["-ss", f"{start:.3f}"] if start > 0 else [])
                       + (["-t", f"{length:.3f}"] if length else []) + ["-i", path, "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    if r.returncode != 0 and not r.stdout:
        raise MediaError("The sound could not be read for the words.", "Check that the file plays.", r.stderr.decode("utf-8", "replace")[-800:])
    return np.frombuffer(r.stdout[:len(r.stdout) // 4 * 4], np.float32)


def transcribe(path: str, *, language: str = "auto", model: str = "base", device: str = "auto",
               cancel: Optional[threading.Event] = None, gentle: bool = False, start: float = 0.0,
               length: Optional[float] = None) -> Tuple[List[Word], str]:
    """Transcribe with faster-whisper (word-level timing). Returns (words, language). ``gentle``: also quiet lines.
    ``start``/``length``: only that part of the file (the times are then counted from ``start``)."""
    if not whisper_available():
        raise FeatureUnavailable(
            "Automatic captions are switched off because the free 'faster-whisper' add-on is not installed.",
            "Install it with:  pip install faster-whisper   -- or give your own transcript: captions transcript=my.srt")
    dev = "cpu" if device in ("auto", "cpu") else device
    if device == "auto":
        try:
            import ctranslate2  # type: ignore
            if ctranslate2.get_cuda_device_count() > 0:
                dev = "cuda"
        except Exception:
            dev = "cpu"
    if model == "base":                                  # the model the installer put on this computer: no download needed
        try:
            from .. import modelpack
            model = modelpack.local_whisper() or model
        except Exception:  # noqa: BLE001
            pass
    try:
        wm = _whisper_model(model, dev)
    except Exception as exc:
        raise MediaError(f"Whisper could not load the model '{model}' ({exc}).",
                         "The first use of a model name downloads it once, which needs internet. "
                         "Connect once and try again, or give model=<folder that holds a downloaded model>.")
    # The sound is read with the app's own FFmpeg and handed over as samples. Whisper's own reader (PyAV) is not used: a
    # newer PyAV (19) no longer takes an option faster-whisper gives it, and every transcript failed because of that.
    pcm = read_pcm(path, start, length)
    if not len(pcm):
        return [], language
    opts: Dict[str, Any] = dict(word_timestamps=True, vad_filter=True)
    if gentle:                                           # quiet or half-covered lines too (a movie: music and action over the words)
        opts.update(vad_parameters=dict(threshold=0.25, min_silence_duration_ms=700, speech_pad_ms=500))
    segments, info = wm.transcribe(pcm, language=None if language == "auto" else language, **opts)
    words: List[Word] = []
    for seg in segments:
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        for w in (seg.words or []):
            text = (w.word or "").strip()
            if text:
                a, b = float(w.start), float(w.end)
                if b - a > WORD_MAX:                    # a word stretched over a silence before it: only its end is right
                    a = b - WORD_MAX
                words.append(Word(text, a, b, float(getattr(w, "probability", 1.0) or 0.0)))
    return words, getattr(info, "language", language)


def listen_part(path: str, a: float, b: float, *, move: float = 0.0, cancel: Optional[threading.Event] = None, gentle: bool = True) -> List[Word]:
    """The words said in a..b of a file, with ``move`` added to a's own time (a voices layer starts in the middle of its video)."""
    a = max(0.0, a)
    words, _lang = transcribe(path, cancel=cancel, gentle=gentle, start=a, length=max(0.1, b - a))
    return [Word(w.text, round(w.start + a + move, 3), round(w.end + a + move, 3), w.sure) for w in words]


def best_of(one: List[Word], two: List[Word], gap: float = 0.6) -> List[Word]:
    """Two readings of the same sound (the whole sound, and its voices alone): stretch by stretch the one that is surer.
    With loud music under the talk the voices alone read better; on an old or noisy film the splitter takes half of the
    talk for noise, and the whole sound reads better. A stretch ends where both are silent for ``gap`` seconds."""
    if not one or not two:
        return list(one or two)
    marks = sorted([(w.start, w.end) for w in one] + [(w.start, w.end) for w in two])
    spans: List[List[float]] = []
    for a, b in marks:
        if spans and a - spans[-1][1] < gap:
            spans[-1][1] = max(spans[-1][1], b)
        else:
            spans.append([a, b])
    out: List[Word] = []
    for a, b in spans:
        x, y = ([w for w in ws if a <= w.start <= b] for ws in (one, two))
        out += max((x, y), key=lambda ws: sum(w.sure - 0.3 for w in ws))          # (a guessed word counts against its reading)
    return out
