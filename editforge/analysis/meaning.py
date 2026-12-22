"""What the lines mean: which ones carry the story.

A small language network (all-MiniLM-L6-v2, Apache 2.0, in the app: models/minilm.onnx) turns every line into numbers that
say what it is about: two lines about the same thing get numbers close together, whatever words they use. From that:

    * the lines the rest of the talk is about (LexRank: a line is important when it is like many others, which are important)
    * lines that match the film's plot (from Wikipedia, when the film was recognised)
    * a line that says again what was just said (it can go first)
    * small talk ("Yeah." "What?" "Okay.") does not count as story
English lines only: for another language the lines are judged as before (names, questions, shouts).
"""

from __future__ import annotations

import re
import threading
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SMALL = {"yeah", "yes", "no", "ok", "okay", "oh", "uh", "um", "hey", "hi", "hello", "what", "huh", "right", "well", "so", "ah", "hmm", "mm",
         "sure", "fine", "good", "please", "thanks", "thank", "you", "sorry", "bye", "goodbye", "wow", "alright", "all", "come", "on", "go", "now"}
ENGLISH = {"the", "you", "to", "a", "i", "it", "is", "and", "of", "that", "what", "in", "this", "me", "have", "we", "not", "do", "be", "are",
           "my", "on", "your", "for", "with", "no", "he", "was", "but", "they", "she", "just", "can", "don't", "it's", "i'm"}


def _models() -> Path:
    return Path(__file__).resolve().parent.parent / "models"


def available() -> bool:
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
    except ImportError:
        return False
    return (_models() / "minilm.onnx").is_file() and (_models() / "minilm_vocab.txt").is_file()


@lru_cache(maxsize=1)
def _vocab() -> Dict[str, int]:
    return {w: i for i, w in enumerate((_models() / "minilm_vocab.txt").read_text(encoding="utf-8").splitlines())}


@lru_cache(maxsize=1)
def _session() -> Any:
    import onnxruntime as ort
    o = ort.SessionOptions()
    o.log_severity_level = 3
    return ort.InferenceSession(str(_models() / "minilm.onnx"), o, providers=["CPUExecutionProvider"])


def tokens(text: str, limit: int = 128) -> List[int]:
    """BERT's word pieces (lower case, no accents)."""
    v = _vocab()
    t = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")
    ids = [v["[CLS]"]]
    for word in re.findall(r"[^\W_]+|[^\w\s]|_", t):
        start, pieces = 0, []
        while start < len(word):
            end = len(word)
            while end > start:
                p = ("##" if start else "") + word[start:end]
                if p in v:
                    break
                end -= 1
            if end == start:
                pieces = [v["[UNK]"]]
                break
            pieces.append(v[p])
            start = end
        ids += pieces
    return ids[:limit - 1] + [v["[SEP]"]]


def embed(texts: Sequence[str]) -> Any:
    """One row of 384 numbers per text, each of length 1."""
    import numpy as np
    out = []
    sess = _session()
    names = {i.name for i in sess.get_inputs()}
    for i in range(0, len(texts), 32):
        ids = [tokens(t) for t in texts[i:i + 32]]
        n = max(len(x) for x in ids)
        x = np.zeros((len(ids), n), np.int64)
        m = np.zeros((len(ids), n), np.int64)
        for k, row in enumerate(ids):
            x[k, :len(row)], m[k, :len(row)] = row, 1
        feed = {"input_ids": x, "attention_mask": m, "token_type_ids": np.zeros_like(x)}
        y = sess.run(None, {k: v for k, v in feed.items() if k in names})[0]
        e = (y * m[:, :, None]).sum(1) / np.maximum(1, m.sum(1, keepdims=True))
        out.append(e / np.maximum(1e-6, np.linalg.norm(e, axis=1, keepdims=True)))
    return np.concatenate(out) if out else np.zeros((0, 384), np.float32)


def small_talk(text: str) -> bool:
    ws = re.findall(r"[a-z']+", text.lower())
    return len(ws) <= 5 and all(w in SMALL for w in ws)


def english(texts: Sequence[str]) -> bool:
    ws = [w for t in texts for w in re.findall(r"[^\W\d_']+(?:'[a-z]+)?", t.lower())]
    return len(ws) < 6 or sum(1 for w in ws if w in ENGLISH) / len(ws) >= 0.15


def weigh(texts: Sequence[str], plot: str = "", cancel: Optional[threading.Event] = None) -> Optional[List[float]]:
    """0..1 for every line: how much of the story it carries. None when it cannot be judged here."""
    if not available() or not texts or not english(texts):
        return None
    import numpy as np
    E = embed(texts)
    n = len(texts)
    S = np.clip(E @ E.T, 0, 1)
    # LexRank: a walk from line to line, more often to lines alike; lines often visited are what the talk is about
    A = np.where(S >= 0.2, S, 0.0)
    np.fill_diagonal(A, 0.0)
    A = A / np.maximum(1e-9, A.sum(1, keepdims=True))
    A[A.sum(1) == 0] = 1.0 / n
    r = np.full(n, 1.0 / n)
    for _ in range(50):
        r = 0.15 / n + 0.85 * (r @ A)
    order = r.argsort().argsort() / max(1, n - 1)       # its place among the lines, 0..1
    match = np.zeros(n)
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", plot or "") if len(s.split()) >= 4][:120]
    if sents:
        match = np.clip((E @ embed(sents).T).max(1) / 0.6, 0, 1)
    out = []
    for i, t in enumerate(texts):
        words = len(t.split())
        full = min(1.0, words / 8.0)                     # a full sentence tells more than two words
        v = 0.25 + 0.30 * float(order[i]) + 0.25 * full + (0.35 * float(match[i]) if sents else 0.15 * float(order[i]))
        if t.rstrip().endswith(("?", "!")):
            v += 0.08
        if i and float(S[i, max(0, i - 6):i].max()) >= 0.85:
            v -= 0.25                                    # said a moment ago already
        if small_talk(t):
            v = min(v, 0.25)
        out.append(round(max(0.05, min(1.0, v)), 3))
    return out
