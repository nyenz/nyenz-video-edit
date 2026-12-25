"""What kind of movie is it? Asked of Wikipedia by its title (free, no key), else guessed from its sound.

The type changes what Automation looks for: in an action movie motion and loud moments count more, in a drama talking
counts more. When Wikipedia can't be reached (no internet, the site is busy) the sound is used instead, so a run never
waits on the internet for more than a few seconds and never fails because of it.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Sequence, Tuple

API = "https://en.wikipedia.org/w/api.php"
TIMEOUT = 8.0

# what each type cares about: (talking, loudness, motion, talking that is loud)
WEIGHTS: Dict[str, Tuple[float, float, float, float]] = {
    "action": (0.30, 0.35, 0.35, 0.15),
    "horror": (0.35, 0.40, 0.25, 0.20),
    "comedy": (0.60, 0.20, 0.20, 0.15),
    "drama": (0.60, 0.25, 0.15, 0.15),
    "mixed": (0.50, 0.30, 0.20, 0.20),
}
NAMES = {"action": "Action", "horror": "Horror", "comedy": "Comedy", "drama": "Drama", "mixed": "Mixed"}

# words in the Wikipedia text -> type (the first sentence counts 3 times as much as the categories)
WORDS: Sequence[Tuple[str, str]] = (
    ("horror", "horror"), ("slasher", "horror"), ("supernatural", "horror"), ("zombie", "horror"),
    ("action", "action"), ("war film", "action"), ("superhero", "action"), ("martial arts", "action"), ("thriller", "action"),
    ("heist", "action"), ("spy", "action"), ("disaster", "action"), ("adventure", "action"), ("western", "action"),
    ("science fiction", "action"), ("war ", "action"),
    ("comedy", "comedy"), ("comedic", "comedy"), ("satire", "comedy"), ("parody", "comedy"),
    ("drama", "drama"), ("romance", "drama"), ("romantic", "drama"), ("biographical", "drama"), ("musical", "drama"),
    ("mystery", "drama"), ("crime", "drama"), ("coming-of-age", "drama"),
)

_YEAR = re.compile(r"(?<!\d)(19[2-9]\d|20[0-4]\d)(?!\d)")
_JUNK = re.compile(r"\b(?:2160p|1080p|720p|480p|4k|uhd|hdr\d*|x264|x265|h\.?26[45]|hevc|10bit|8bit|web-?dl|webrip|bluray|brrip|bdrip|"
                   r"dvdrip|hdtv|ddp?\d?(?:\.\d)?|aac\d?(?:\.\d)?|ac3|dts|atmos|remux|proper|repack|extended|unrated)\b", re.I)


def parse_title(text: str) -> Tuple[str, Optional[int]]:
    """'Civil.War.2024.1080p.BluRay.DDP5.1.x265-LAMA' -> ('Civil War', 2024). The words before the year are the title."""
    s = re.sub(r"[._]+", " ", str(text or "")).strip()
    s = re.sub(r"\[[^\]]*\]|\{[^}]*\}", " ", s)
    m = None
    for m2 in _YEAR.finditer(s):
        if m2.start() > 0:                       # a title can start with a year-like number ("2012"); the year comes later
            m = m2
            break
    if m:
        title, year = s[:m.start()], int(m.group(1))
    else:
        title, year = _JUNK.split(s)[0], None
    title = re.sub(r"[\s(\-]+$", "", " ".join(title.replace("(", " ").replace(")", " ").split()))
    return (title or " ".join(s.split())[:60]), year


def _get(params: Dict[str, Any], timeout: float) -> Dict[str, Any]:
    from ..version import __version__
    url = API + "?" + urllib.parse.urlencode(dict(params, format="json", formatversion=2))
    req = urllib.request.Request(url, headers={"User-Agent": f"NyenzEdit/{__version__} (https://github.com/nyenz/nyenz-video-edit)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def type_from_text(first: str, cats: Sequence[str]) -> Optional[str]:
    """The type the words point to most (None when no word matches)."""
    score: Dict[str, float] = {}
    first, cat = " " + first.lower() + " ", " " + " | ".join(cats).lower() + " "
    for word, kind in WORDS:
        n = 3 * first.count(word) + cat.count(word)
        if n:
            score[kind] = score.get(kind, 0) + n
    if not score:
        return None
    if score.get("action", 0) and score.get("action", 0) >= max(score.values()) * 0.75:
        return "action"                           # "action comedy", "action drama": the action is what gets clipped
    return max(score, key=lambda k: score[k])


def pick_page(pages: List[Dict[str, Any]], title: str, year: Optional[int]) -> Optional[Dict[str, Any]]:
    """The search result that is this film: it is called a film, has the year (when known) and shares the title's words."""
    words = {w for w in re.findall(r"[a-z0-9]+", title.lower()) if len(w) > 2}
    best, best_score = None, 0.0
    for p in sorted(pages, key=lambda p: p.get("index", 99)):
        text = (p.get("extract") or "")
        first = text.split(". ")[0].lower()
        if " film" not in " " + first and "movie" not in first:
            continue
        sc = 2.0 - 0.1 * p.get("index", 0)
        if year and str(year) in first:
            sc += 2
        name = set(re.findall(r"[a-z0-9]+", film_name(str(p.get("title") or "")).lower()))
        q = set(re.findall(r"[a-z0-9]+", title.lower()))
        alike = len(q & name) / max(1, len(q | name))           # the film's title must be (nearly) the name looked for
        if alike < 0.5 and not (name and name <= q and len(name) >= 2):
            continue
        if words:
            sc += 2 * len(words & name) / len(words)
        if sc > best_score:
            best, best_score = p, sc
    return best


def film_name(page: str) -> str:
    """'Riddick (film)' -> 'Riddick'; 'Heat (1995 film)' -> 'Heat'."""
    return re.sub(r"\s*\((?:[^()]*\s)?film\)$", "", str(page or "")).strip()


def from_wikipedia(title: str, year: Optional[int], timeout: float = TIMEOUT) -> Optional[Dict[str, Any]]:
    """{'type', 'how': 'wikipedia', 'page', 'line'} or None (not found, or no internet)."""
    try:
        return lookup(title, year, timeout)
    except Exception:  # noqa: BLE001 - no internet, the site busy, a changed answer: the sound is used instead
        return None


def lookup(title: str, year: Optional[int], timeout: float = TIMEOUT) -> Optional[Dict[str, Any]]:
    """Like from_wikipedia, but an error reaching Wikipedia is raised (so the caller can stop trying other names)."""
    if not title.strip():
        return None
    try:
        return _lookup(title, year, timeout)
    except Exception as exc:  # noqa: BLE001 - the search is asked by the whole world and is often busy: the page itself nearly always answers
        try:
            found = by_address(title, year)
        except Exception:  # noqa: BLE001
            raise exc from None
        if found is None and not isinstance(exc, urllib.error.HTTPError):
            raise
        return found


def by_address(title: str, year: Optional[int]) -> Optional[Dict[str, Any]]:
    """The film's page by the names Wikipedia gives film pages, without the search."""
    from . import knowledge as K
    name = " ".join(w if w.isupper() or (i and w.lower() in ("of", "the", "a", "an", "and", "in", "on", "to", "for", "at", "from")) else w[:1].upper() + w[1:]
                    for i, w in enumerate(title.split()))
    for page in ([f"{name} ({year} film)"] if year else []) + [f"{name} (film)", name]:
        raw = K.raw_page(K.WIKI, page)
        lead = K.sentences(K.plain(K.sections(raw).get("", ""))) if raw else []
        if not lead or not re.search(r"\bfilm\b|\bmovie\b", lead[0], re.I):
            continue
        if year and str(year) not in lead[0] and not any(f"Category:{y} " in raw for y in (year - 1, year, year + 1)):
            continue                                         # (first shown at a festival, a year before the cinemas: the same film)
        kind = type_from_text(lead[0], re.findall(r"\[\[Category:([^\]|]+)", raw))
        if kind:
            return {"type": kind, "how": "wikipedia", "page": K.LANDED.get((K.WIKI, page), page), "line": lead[0][:220]}
    return None


def _lookup(title: str, year: Optional[int], timeout: float) -> Optional[Dict[str, Any]]:
    words = title.split()
    q = " ".join(words[:10]) + (f" {year}" if year else "") + " film"
    data = _get({"action": "query", "generator": "search", "gsrsearch": q, "gsrlimit": 5, "gsrnamespace": 0,
                 "prop": "extracts|categories", "exintro": 1, "explaintext": 1, "exlimit": "max", "cllimit": "max",
                 "clshow": "!hidden", "redirects": 1}, timeout)
    pages = (data.get("query") or {}).get("pages") or []
    if isinstance(pages, dict):
        pages = list(pages.values())
    page = pick_page(pages, title, year)
    if not page:
        return None
    text = page.get("extract") or ""
    first = text.split(". ")[0]
    cats = [str(c.get("title") or "").replace("Category:", "") for c in page.get("categories") or [] if isinstance(c, dict)]
    kind = type_from_text(first, cats)
    if not kind:
        return None
    return {"type": kind, "how": "wikipedia", "page": str(page.get("title") or ""), "line": first[:220]}


def from_sound(speech: Sequence[float], db: Sequence[float]) -> Dict[str, Any]:
    """A guess from the sound only: many loud bursts = action; a lot of talking and few bursts = drama."""
    if not speech:
        return {"type": "mixed", "how": "sound", "page": "", "line": ""}
    talk = sum(1 for s in speech if s >= 0.5) / len(speech)
    s = sorted(db)
    mid = s[len(s) // 2]
    burst = sum(1 for v in db if v > mid + 15) / len(db)
    kind = "action" if burst > 0.06 else "drama" if talk > 0.35 and burst < 0.03 else "mixed"
    return {"type": kind, "how": "sound", "page": "", "line": f"talking {round(talk * 100)} %, loud bursts {round(burst * 100)} %"}


def plot(page: str, timeout: float = TIMEOUT) -> str:
    """The 'Plot' section of a film's Wikipedia page (plain text), or '' (no internet, no such section)."""
    if not page:
        return ""
    try:
        data = _get({"action": "query", "prop": "extracts", "explaintext": 1, "exsectionformat": "wiki", "redirects": 1,
                     "titles": page}, timeout)
    except Exception:  # noqa: BLE001
        return ""
    pages = (data.get("query") or {}).get("pages") or []
    if isinstance(pages, dict):
        pages = list(pages.values())
    text = str((pages[0] if pages else {}).get("extract") or "")
    m = re.search(r"^==\s*(Plot|Synopsis|Plot summary|Story)\s*==\s*$(.*?)(?=^==[^=]|\Z)", text, re.M | re.S | re.I)
    return (m.group(2).strip() if m else "")[:20000]
