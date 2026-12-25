"""Words turned into the picture model's numbers (CLIP's text half, OpenAI ViT-B/32, 8-bit), so a sentence of the plot can be
looked for in the pictures of a clip: "a man lights a fire" finds the shot with the fire. Ships inside the app."""

from __future__ import annotations

import gzip
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

START, END, MOST = 49406, 49407, 77
_PAT = re.compile(r"'s|'t|'re|'ve|'m|'ll|'d|[^\W\d_]+|\d|(?:[^\s\w]|_)+", re.I)


def _models() -> Path:
    return Path(__file__).resolve().parent.parent / "models"


def available() -> bool:
    try:
        import onnxruntime  # noqa: F401
    except ImportError:
        return False
    return (_models() / "clip_text.onnx").is_file() and (_models() / "clip_words.json.gz").is_file()


@lru_cache(maxsize=1)
def _words() -> Tuple[Dict[str, int], Dict[Tuple[str, str], int], Dict[int, str]]:
    with gzip.open(_models() / "clip_words.json.gz", "rt", encoding="utf-8") as f:
        d = json.load(f)
    keep = list(range(33, 127)) + list(range(161, 173)) + list(range(174, 256))
    letters = {b: chr(b) for b in keep}
    letters.update({b: chr(256 + n) for n, b in enumerate(b for b in range(256) if b not in letters)})
    return {w: i for i, w in enumerate(d["vocab"])}, {tuple(m.split()): i for i, m in enumerate(d["merges"])}, letters      # type: ignore[misc]


def tokens(text: str) -> List[int]:
    vocab, merges, letters = _words()
    ids: List[int] = []
    for w in _PAT.findall(" ".join(text.lower().split())):
        parts = [letters[b] for b in w.encode("utf-8")]
        parts[-1] += "</w>"
        while len(parts) > 1:
            rank, i = min((merges.get((a, b), 1 << 30), i) for i, (a, b) in enumerate(zip(parts, parts[1:])))
            if rank == 1 << 30:
                break
            parts[i:i + 2] = [parts[i] + parts[i + 1]]
        ids += [vocab[p] for p in parts if p in vocab]
    return [START] + ids[:MOST - 2] + [END]


@lru_cache(maxsize=1)
def _model() -> Any:
    from ..accel import Session
    return Session(_models() / "clip_text.onnx")


def embed(texts: Sequence[str]) -> Any:
    """One row of 512 numbers a text, each of length 1: the same space as analysis.onscreen's picture numbers."""
    import numpy as np
    out = []
    for t in texts:
        y = _model().run(None, {"input_ids": np.array([tokens(t)], np.int64)})[0][0]
        out.append(y / max(1e-6, float(np.linalg.norm(y))))
    return np.asarray(out, np.float32) if out else np.zeros((0, 512), np.float32)
