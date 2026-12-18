"""What is said in a clip, with times: the lines of dialogue.

Where the words come from, best first (all on this computer, no outside service):
    1. subtitles inside the movie file (most Blu-ray / WEB copies carry them: exact words, exact times)
    2. a subtitle file next to the movie: same name, .srt / .en.srt / .eng.srt
    3. Whisper (speech to text), the captions model the installer put on this computer
A clip made in the app knows where it came from in the movie, so the movie's subtitles are moved onto the clip.

A line: (start, end, text) in the clip's own seconds. What the lines are used for:
    - a sentence ends where the line ends (more exact than the speech finder alone)
    - a question ('?') and the line that answers it are one exchange: both or neither
    - lines that name the story's people or things (from Wikipedia's plot) count more
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

TEXT_SUBS = {"subrip", "ass", "ssa", "mov_text", "webvtt", "text", "srt"}
SIDE_SUFFIXES = (".srt", ".en.srt", ".eng.srt", ".english.srt", ".vtt", ".en.vtt")
ANSWER_GAP = 2.5            # a reply starts this soon after a question: it answers it
_STOP = {"The", "A", "An", "He", "She", "They", "His", "Her", "Their", "It", "In", "On", "At", "As", "After", "Before",
         "When", "While", "With", "This", "That", "Then", "There", "But", "And", "Meanwhile", "Later", "However", "Back",
         "Upon", "During", "One", "Two", "Three", "Having", "Despite", "Once", "Although", "Now", "Soon", "Some", "Its"}


@dataclass
class Line:
    start: float
    end: float
    text: str

    @property
    def question(self) -> bool:
        return self.text.rstrip().rstrip('"\'').endswith("?")


def clean(text: str) -> str:
    """'- <i>Get down!</i>' -> 'Get down!' (no tags, no leading dashes, one space)."""
    t = re.sub(r"<[^>]+>|\{[^}]*\}|\[[^\]]*\]|\([A-Z ]+\)", " ", text)
    t = re.sub(r"(^|\s)-\s*", r"\1", t)
    return " ".join(t.split())


def subtitle_streams(path: str) -> List[Dict[str, Any]]:
    """The text subtitle tracks inside a video: [{'index', 'lang', 'title', 'forced'}], English first."""
    from ..core.ffmpeg import get_tools
    try:
        out = subprocess.run([get_tools().ffprobe, "-v", "error", "-select_streams", "s", "-show_entries",
                              "stream=index,codec_name:stream_tags=language,title:stream_disposition=forced",
                              "-of", "json", path], capture_output=True, text=True, timeout=60)
        streams = json.loads(out.stdout or "{}").get("streams") or []
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    found = []
    for n, s in enumerate(streams):
        if str(s.get("codec_name") or "").lower() not in TEXT_SUBS:
            continue
        tags = s.get("tags") or {}
        lang = str(tags.get("language") or "").lower()
        title = str(tags.get("title") or "")
        forced = bool((s.get("disposition") or {}).get("forced")) or "forced" in title.lower()
        found.append({"n": n, "index": s.get("index"), "lang": lang, "title": title, "forced": forced})
    # English, full (not forced, not for the deaf with [SOUNDS] if a plain one exists) first
    return sorted(found, key=lambda s: (s["lang"] not in ("eng", "en", ""), s["forced"], "sdh" in s["title"].lower()))


def read_embedded(path: str, cache: Optional[Path] = None) -> List[Line]:
    """The movie's own subtitles (the best English track), in the movie's seconds. Cached by the caller's file name."""
    if cache is not None and cache.is_file():
        try:
            return [Line(*x) for x in json.loads(cache.read_text(encoding="utf-8"))]
        except (OSError, ValueError, TypeError):
            pass
    from ..core.ffmpeg import get_tools
    from .speech import parse_cues
    lines: List[Line] = []
    for s in subtitle_streams(path)[:2]:
        try:
            out = subprocess.run([get_tools().ffmpeg, "-nostdin", "-v", "error", "-i", path, "-map", f"0:s:{s['n']}",
                                  "-f", "srt", "-"], capture_output=True, timeout=600)
        except (OSError, subprocess.SubprocessError):
            continue
        cues = parse_cues(out.stdout.decode("utf-8", "replace"))
        lines = [Line(round(a, 3), round(b, 3), clean(t)) for a, b, t in cues if clean(t)]   # ffmpeg counts from the file's start, as the app does
        if len(lines) >= 20:                         # a real dialogue track (a forced one has a handful of lines)
            break
    if cache is not None and lines:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps([[l.start, l.end, l.text] for l in lines]), encoding="utf-8")
        except OSError:
            pass
    return lines


def side_file(path: str) -> Optional[Path]:
    p = Path(path)
    for suf in SIDE_SUFFIXES:
        f = p.with_name(p.stem + suf)
        if f.is_file():
            return f
    return None


def read_side(path: str) -> List[Line]:
    from .speech import parse_cues
    f = side_file(path)
    if not f:
        return []
    try:
        text = f.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [Line(round(a, 3), round(b, 3), clean(t)) for a, b, t in parse_cues(text) if clean(t)]


def from_words(words: Sequence[Any]) -> List[Line]:
    """Whisper's words joined into lines: a line ends at . ? ! or a pause of 0.7 s."""
    lines: List[Line] = []
    cur: List[Any] = []
    for w in words:
        if cur and (w.start - cur[-1].end > 0.7):
            lines.append(Line(cur[0].start, cur[-1].end, " ".join(x.text for x in cur)))
            cur = []
        cur.append(w)
        if re.search(r"[.?!]['\"]?$", w.text):
            lines.append(Line(cur[0].start, cur[-1].end, " ".join(x.text for x in cur)))
            cur = []
    if cur:
        lines.append(Line(cur[0].start, cur[-1].end, " ".join(x.text for x in cur)))
    return [Line(round(l.start, 3), round(l.end, 3), clean(l.text)) for l in lines if clean(l.text)]


def onto_clip(lines: Sequence[Line], parts: Sequence[Tuple[float, float]]) -> List[Line]:
    """Lines in the movie's seconds -> the clip's seconds (the clip is ``parts`` of the movie, one after another)."""
    out: List[Line] = []
    at = 0.0
    for a, b in parts:
        for l in lines:
            if l.end > a and l.start < b:
                out.append(Line(round(at + max(l.start, a) - a, 3), round(at + min(l.end, b) - a, 3), l.text))
        at += b - a
    return out


def within(lines: Sequence[Line], a: float, b: float) -> List[Line]:
    return [l for l in lines if l.end > a and l.start < b]


def get_lines(path: str, a: float, b: float, *, movie: Optional[str] = None, parts: Optional[Sequence[Tuple[float, float]]] = None,
              cache_dir: Optional[Path] = None, whisper: Optional[Callable[[str, float, float], List[Any]]] = None,
              fingerprint: Optional[Callable[[str], str]] = None) -> Tuple[List[Line], str]:
    """The lines said in a..b of ``path`` and where they came from: 'subtitles', 'subtitle file', 'speech to text' or ''.
    ``movie`` + ``parts``: the clip was cut from that movie (its subtitles are used, moved onto the clip)."""
    def cache_for(p: str) -> Optional[Path]:
        if cache_dir is None or fingerprint is None:
            return None
        try:
            return cache_dir / f"subs-{fingerprint(p)}.json"
        except OSError:
            return None
    for src, mapping in (([movie], parts) if movie and parts else ([], None)), ([path], None):
        for p in src:
            if not p or not Path(p).is_file():
                continue
            for how, reader in (("subtitles", lambda q: read_embedded(q, cache_for(q))), ("subtitle file", read_side)):
                lines = reader(p)
                if lines:
                    if mapping:
                        lines = onto_clip(lines, mapping)
                    return within(lines, a, b), how
    if whisper is not None:
        try:
            words = whisper(path, a, b)
        except Exception:  # noqa: BLE001 - no words: the speech finder alone is used
            words = []
        if words:
            return within(from_words(words), a, b), "speech to text"
    return [], ""


# ------------------------------------------------------------------------------------------------ what matters in them
def key_names(plot: str, limit: int = 40) -> List[str]:
    """The story's people, places and things: capitalised words the plot uses at least twice (not at a sentence start)."""
    counts: Dict[str, int] = {}
    for sent in re.split(r"(?<=[.!?])\s+", plot or ""):
        words = re.findall(r"[A-Za-z][A-Za-z'\-]+", sent)
        for i, w in enumerate(words):
            if i == 0 or not w[0].isupper() or w in _STOP or len(w) < 3:
                continue
            w = w.rstrip("'s").rstrip("'")
            counts[w] = counts.get(w, 0) + 1
    names = [w for w, n in sorted(counts.items(), key=lambda x: -x[1]) if n >= 2]
    return names[:limit]


def weight(line: Line, names: Sequence[str]) -> float:
    """0..1: how much a line matters for the story: names it, asks, shouts, or is a long line."""
    t = line.text
    w = 0.3
    low = t.lower()
    if any(re.search(r"\b" + re.escape(n.lower()) + r"\b", low) for n in names):
        w += 0.35
    if line.question:
        w += 0.15
    if t.endswith("!") or (t.isupper() and len(t) > 3):
        w += 0.15
    if len(t.split()) >= 8:
        w += 0.05
    return min(1.0, w)


def exchanges(lines: Sequence[Line]) -> List[Tuple[float, float]]:
    """A question and the line that answers it, as one span (both or neither)."""
    out = []
    for q, nxt in zip(lines, lines[1:]):
        if q.question and 0 <= nxt.start - q.end <= ANSWER_GAP and not nxt.question:
            out.append((q.start, nxt.end))
    return out
