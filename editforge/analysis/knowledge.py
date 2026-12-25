"""What is known about the movie: read up on in several free places, so nothing hangs on one of them.

    Wikipedia    the plot, the cast with their characters, what was written about its scenes
    Wikidata     the cast again (another list, kept by other people), who is a man or a woman, a photo of each
    Wikiquote    the lines people remember, and who says them
    fan wiki     the film's own page on its Fandom wiki: a second, often longer, plot
    TVmaze       for a series: the episode, the cast and their characters

All are free and need no key. Each place is asked by itself: one that is down, busy or does not know the film never stops the
others, and what every place gave (or why it did not) is kept and shown. A fact counts more the more places have it. The answers
are saved for a month, so a movie is looked up once. Pictures of actors are only looked at in memory and never saved.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

KEEP_DAYS = 30
KEEP_PART = 0.25            # days an answer with a place missing is kept (then the missing one is asked again)
TIMEOUT = 12.0
MOST = 3_000_000            # bytes read of one page
PEOPLE = 24                 # cast members kept
PHOTOS = 10                 # ... whose photo is looked at


class Unreachable(Exception):
    """This place could not be asked (no internet, busy, blocked). The text is for the person."""


# ------------------------------------------------------------------------------------------------ asking
_gate: Dict[str, threading.Lock] = {}
_last: Dict[str, float] = {}
_guard = threading.Lock()


def fetch(url: str, timeout: float = TIMEOUT, tries: int = 3, gap: float = 0.4) -> bytes:
    """One page. Asked politely: one question at a time for each place, a pause between them, and patience when it is busy."""
    from ..version import __version__
    host = urllib.parse.urlparse(url).netloc
    place = "wikimedia" if host.endswith(("wikipedia.org", "wikiquote.org", "wikimedia.org")) else host
    with _guard:
        lock = _gate.setdefault(place, threading.Lock())
    req = urllib.request.Request(url, headers={"User-Agent": f"NyenzEdit/{__version__} (https://github.com/nyenz/nyenz-video-edit)"})
    why = ""
    for n in range(tries):
        with lock:
            wait = _last.get(place, 0.0) + gap - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    return r.read(MOST)
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    raise FileNotFoundError(url) from None
                why = "it is busy" if exc.code in (429, 503) else f"it answered with an error ({exc.code})"
                if exc.code not in (429, 500, 502, 503, 504):
                    break
            except (urllib.error.URLError, OSError, ValueError) as exc:
                why = "no internet" if isinstance(getattr(exc, "reason", None), OSError) or not isinstance(exc, ValueError) else "its answer could not be read"
            finally:
                _last[place] = time.monotonic()
        if n + 1 < tries:
            time.sleep(1.5 * (n + 1) ** 2)
    raise Unreachable(why or "it did not answer")


def _json(url: str, **params: Any) -> Any:
    raw = fetch(url + ("?" + urllib.parse.urlencode(params) if params else ""))
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        raise Unreachable("its answer could not be read") from None


# ------------------------------------------------------------------------------------------------ wiki pages
LANDED: Dict[Tuple[str, str], str] = {}            # (site, the name asked for) -> the page's own name, when the first only points to it


def raw_page(site: str, title: str) -> str:
    """The source text of a wiki page ('' when there is none). The plain address is used, not the API: it is asked far less
    often by everybody, so it answers when the API says 'too many questions'."""
    asked = title
    for _ in range(3):
        try:
            text = fetch(f"{site}?title={urllib.parse.quote(title.replace(' ', '_'), safe='_()!,.:')}&action=raw").decode("utf-8", "replace")
        except FileNotFoundError:
            return ""
        if text.lstrip()[:9].lower() == "<!doctype":
            raise Unreachable("it is busy")
        m = re.match(r"\s*#redirect\s*:?\s*\[\[([^\]|#]+)", text, re.I)
        if not m:
            LANDED[(site, asked)] = title
            return text
        title = m.group(1).strip()
    return ""


_KEEP_IN = ("cast list", "castlist", "cast listing", "ubl", "unbulleted list", "plainlist", "plain list", "nowrap", "nobold", "small", "lang", "transl", "quote",
            "div col", "cquote", "blockquote")


def _templates(t: str) -> str:
    """{{...}} taken out, but for the few that hold plain text."""
    for _ in range(12):
        def one(m: "re.Match[str]") -> str:
            parts = m.group(1).split("|")
            name = parts[0].strip().lower()
            if name.startswith(_KEEP_IN):
                rest = [p for p in parts[1:] if not re.match(r"\s*[\w-]+\s*=", p)] if not name.startswith(("cast", "plain")) else parts[1:]
                return "\n".join(rest)
            if name in ("'", "`", "-", "ndash", "mdash", "spnd", "snd", "spaced ndash"):
                return "'" if name in ("'", "`") else " - "
            return ""
        new = re.sub(r"\{\{([^{}]*)\}\}", one, t)
        if new == t:
            break
        t = new
    return t


def plain(t: str) -> str:
    """Wiki source as plain text; list marks and == headings == stay."""
    t = re.sub(r"<!--.*?-->", "", t, flags=re.S)
    t = re.sub(r"<ref[^>/]*/>|<ref.*?</ref>", "", t, flags=re.S | re.I)
    t = re.sub(r"<(gallery|table|math|imagemap)\b.*?</\1>", "", t, flags=re.S | re.I)
    t = re.sub(r"\{\|.*?\|\}", "", t, flags=re.S)
    t = _templates(t)
    for _ in range(4):                                       # [[File:...[[link]]...]]
        t = re.sub(r"\[\[(?:File|Image|Category|Datei)\s*:[^\[\]]*(?:\[\[[^\[\]]*\]\][^\[\]]*)*\]\]", "", t, flags=re.I)
    t = re.sub(r"\[\[(?:[^\[\]|]*\|)?([^\[\]|]*)\]\]", r"\1", t)
    t = re.sub(r"\[https?://\S+\s+([^\]]*)\]", r"\1", t)
    t = re.sub(r"\[https?://\S+\]", "", t)
    t = re.sub(r"'{2,5}", "", t)
    t = re.sub(r"<br\s*/?>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)
    return html.unescape(t).replace("\xa0", " ")


def sections(raw: str) -> Dict[str, str]:
    """{heading in small letters: its source, with its sub-headings}. '' is the text before the first heading."""
    out: Dict[str, str] = {}
    name, buf = "", []
    for line in raw.split("\n"):
        m = re.match(r"^==([^=].*?)==\s*(?:<!--.*?-->)?\s*$", line)
        if m:
            out[name] = "\n".join(buf)
            name, buf = plain(m.group(1)).strip().lower(), []
        else:
            buf.append(line)
    out[name] = "\n".join(buf)
    return out


def plot_in(raw: str) -> List[str]:
    """The longest plot of a page, sentence by sentence, under whatever heading (and at whatever level) it stands."""
    heads = list(re.finditer(r"^(={2,4})\s*([^=\n].*?)\s*\1\s*$", raw, re.M))
    best: List[str] = []
    for i, h in enumerate(heads):
        name = plain(h.group(2)).strip().lower()
        if not (name in _PLOT or name.startswith(("plot", "synopsis"))):
            continue
        end = next((g.start() for g in heads[i + 1:] if len(g.group(1)) <= len(h.group(1))), len(raw))
        got = sentences(plain(raw[h.end():end]))
        if len(got) > len(best):
            best = got
    return best


def sentences(text: str) -> List[str]:
    text = re.sub(r"^[=*#:;].*$", " ", text, flags=re.M)
    text = " ".join(text.split())
    parts = re.split(r"(?<=[.!?])[\"')\]]*\s+(?=[\"'(]?[A-Z0-9])", re.sub(r"\b(Mr|Mrs|Ms|Dr|St|Lt|Col|Gen|Sgt|Capt|Jr|Sr|vs|No)\.\s", r"\1<dot> ", text))
    return [p.replace("<dot>", ".").strip() for p in parts if len(p.split()) >= 4]


# ------------------------------------------------------------------------------------------------ what is kept
@dataclass
class Person:
    name: str                               # the character ('' when only the actor is known)
    actor: str = ""
    rank: int = 99                          # place in the cast lists (0: first)
    sex: str = ""                           # "m", "f" or ""
    photo: str = ""                         # the address of a photo of the actor
    about: str = ""
    places: List[str] = field(default_factory=list)       # where it was found
    told: float = 0.0                       # 0..1: how much of the story is about this one

    def words(self) -> List[str]:
        """What this character may be called in a line: 'King Leonidas' -> ['king leonidas', 'leonidas']."""
        name = re.sub(r"\(.*?\)|[\"“”].*?[\"“”]", " ", self.name)
        nick = re.findall(r"[\"“']([^\"”']{2,20})[\"”']", self.name)
        parts = [w for w in re.findall(r"[^\W\d_][\w'’-]+", name) if w.lower() not in _TITLES]
        out = {" ".join(name.split()).lower()} | {n.lower() for n in nick}
        out |= {w.lower() for w in parts if len(w) >= 3 and w[0].isupper()}
        return sorted((w for w in out if w.strip()), key=len, reverse=True)


_TITLES = {"mr", "mrs", "ms", "dr", "the", "king", "queen", "captain", "colonel", "general", "sergeant", "detective", "officer", "agent", "lord", "lady", "sir",
           "of", "and", "young", "old", "professor", "doctor", "father", "mother", "uncle", "aunt", "president", "prince", "princess", "chief", "major", "private",
           "man", "woman", "boy", "girl", "voice", "narrator", "himself", "herself", "guard", "soldier", "jr", "sr", "ii", "iii", "i", "a", "an", "de", "la", "von", "van"}


@dataclass
class Quote:
    text: str
    who: str = ""


@dataclass
class Movie:
    title: str
    year: Optional[int] = None
    page: str = ""
    kind: str = ""                                               # "film" or "series"
    line: str = ""                                               # what it is, in one sentence
    plot: List[str] = field(default_factory=list)                # the best plot, sentence by sentence
    plot_from: str = ""
    more: List[str] = field(default_factory=list)                # the other plots' sentences
    people: List[Person] = field(default_factory=list)
    quotes: List[Quote] = field(default_factory=list)
    praise: List[str] = field(default_factory=list)              # what is written about its scenes
    places: List[Dict[str, Any]] = field(default_factory=list)   # [{"name", "ok", "note", "url"}]
    when: float = 0.0

    def known(self) -> bool:
        return bool(self.plot or self.people or self.quotes)

    def main(self) -> List[Person]:
        return [p for p in self.people if p.told >= 0.35]


def load(d: Dict[str, Any]) -> Movie:
    m = Movie(**{k: v for k, v in d.items() if k in Movie.__dataclass_fields__})
    m.people = [Person(**{k: v for k, v in p.items() if k in Person.__dataclass_fields__}) for p in d.get("people") or []]
    m.quotes = [Quote(**{k: v for k, v in q.items() if k in Quote.__dataclass_fields__}) for q in d.get("quotes") or []]
    return m


# ------------------------------------------------------------------------------------------------ the places
WIKI = "https://en.wikipedia.org/w/index.php"
QUOTE = "https://en.wikiquote.org/w/index.php"
_PLOT = ("plot", "synopsis", "plot summary", "story", "plot synopsis", "summary")
_PRAISE = ("reception", "critical reception", "critical response", "legacy", "analysis", "themes", "production", "style", "release", "filming", "cultural impact",
           "historical accuracy", "influence", "interpretation", "design", "stunts", "action sequences")


def cast_lines(text: str) -> List[Tuple[str, str, str]]:
    """'* [[Gerard Butler]] as Leonidas: king of Sparta' -> (actor, character, about), in their order."""
    out = []
    for line in plain(text).split("\n"):
        m = re.match(r"^\s*[*#]+\s*(.+?)\s+(?:as|[-–—])\s+(.+)$", line)
        if not m:
            continue
        actor = m.group(1).strip(" '\"")
        rest = m.group(2).strip()
        cut = re.search(r":\s|,\s|\s[-–—]\s|(?<=[\w)\"”][\w)\"”][\w)\"”])\.\s|\s\(", rest)      # 'Ben. The casting...', not 'Richard B. Riddick'
        if cut and re.search(r"\b(?:Mrs|Prof|Capt|Sgt|Col|Gen|Rev)$", rest[:cut.start()]):
            cut = None
        name, about = (rest[:cut.start()], rest[cut.end():]) if cut else (rest, "")
        name = re.sub(r"\s*\(.*?\)\s*$", "", name).strip(" .'")
        if 2 <= len(actor) <= 45 and 1 <= len(name) <= 60 and len(actor.split()) <= 6:
            out.append((actor, name, about.strip()[:200]))
    return out


def _named_in_plot(m: Movie) -> List[Tuple[str, str]]:
    """'Thom (Vanja Rukavina)' in a plot: the character and the actor."""
    out = []
    for name, actor in re.findall(r"((?:[A-Z][\w'’.-]+ ?){1,3})\s*\(((?:[A-Z][\w'’.-]+ ?){2,4})\)", " ".join(m.plot)):
        if actor.strip() not in [a for _n, a in out]:
            out.append((re.sub(r"^(?:The|A|An|When|After|As|But|And|While|Then|Meanwhile)\s+", "", name.strip()), actor.strip()))
    return out


def _wikipedia(m: Movie) -> str:
    raw = raw_page(WIKI, m.page)
    m.page = LANDED.get((WIKI, m.page), m.page)           # (Wikidata and Wikiquote only know the page's own name)
    if not raw:
        return "no page about it"
    sec = sections(raw)
    lead = sentences(plain(sec.get("", "")))
    if lead and not m.line:
        m.line = lead[0][:240]
    y = re.search(r"\b(19[1-9]\d|20[0-4]\d)\b", m.line)
    if y and not m.year:
        m.year = int(y.group(1))
    m.plot = plot_in(raw)[:160]
    m.plot_from = "Wikipedia" if m.plot else ""
    cast = next((sec[k] for k in sec if k.startswith(("cast", "main cast", "characters", "voice cast"))), "")
    for i, (actor, name, about) in enumerate(cast_lines(cast)[:PEOPLE]):
        m.people.append(Person(name, actor, i, about=about, places=["Wikipedia"]))
    if len(m.people) < 3:
        for name, actor in _named_in_plot(m):
            if not any(_alike(actor, p.actor) for p in m.people):
                m.people.append(Person(name, actor, len(m.people), places=["Wikipedia"]))
    for name, text in sec.items():
        if name.startswith(_PRAISE):
            m.praise += [s for s in sentences(plain(text)) if re.search(r"\b(scene|sequence|battle|fight|moment|shot|ending|opening|climax|line)\b", s, re.I)]
    m.praise = m.praise[:80]
    return ", ".join(x for x in (f"plot ({len(m.plot)} sentences)" if m.plot else "", f"{len(m.people)} characters" if m.people else "",
                                 f"{len(m.praise)} remarks about its scenes" if m.praise else "") if x) or "a page, but no plot or cast in it"


def _wikidata(m: Movie, people: List[Person]) -> str:
    name = m.page.replace('"', "")
    q = ('SELECT ?aLabel ?cLabel ?n ?img ?sex ?ord WHERE { ?art schema:about ?f; schema:isPartOf <https://en.wikipedia.org/>; schema:name "%s"@en. '
         '?f p:P161 ?s. ?s ps:P161 ?a. OPTIONAL { ?s pq:P453 ?c. } OPTIONAL { ?s pq:P4633 ?n. } OPTIONAL { ?s pq:P1545 ?ord. } '
         'OPTIONAL { ?a wdt:P18 ?img. } OPTIONAL { ?a wdt:P21 ?sex. } SERVICE wikibase:label { bd:serviceParam wikibase:language "en". } } LIMIT 120') % name
    rows = (_json("https://query.wikidata.org/sparql", query=q, format="json").get("results") or {}).get("bindings") or []
    seen: Dict[str, Person] = {}
    for b in rows:
        v = lambda k: str((b.get(k) or {}).get("value") or "")
        actor = v("aLabel")
        if not actor or re.fullmatch(r"Q\d+", actor):
            continue
        who = v("cLabel") if not re.fullmatch(r"Q\d+", v("cLabel")) else ""
        p = seen.get(actor)
        if p is None:
            p = seen[actor] = Person(who or v("n"), actor, int(v("ord")) - 1 if v("ord").isdigit() else len(seen), places=["Wikidata"])
        p.sex = p.sex or {"Q6581097": "m", "Q6581072": "f"}.get(v("sex").rsplit("/", 1)[-1], "")
        p.photo = p.photo or v("img").replace("http://", "https://")
    people += list(seen.values())[:60]
    return f"{len(seen)} actor{'s' if len(seen) != 1 else ''}, {sum(1 for p in seen.values() if p.photo)} with a photo" if seen else "it does not list the cast"


def quotes_of(raw: str) -> List[Quote]:
    out: List[Quote] = []
    for name, text in sections(raw).items():
        if name in ("", "cast", "external links", "see also", "references", "notes", "about", "taglines", "tagline", "production", "others about") or name.startswith(("quotes about", "about ")):
            continue
        talk = name in ("dialogue", "dialog", "dialogues", "others", "other", "quotes", "other characters")
        who = "" if talk else name.title()
        sub = who
        for line in text.split("\n"):
            h = re.match(r"^===+\s*(.*?)\s*===+", line)
            if h:
                sub = plain(h.group(1)).strip() or who
                continue
            t = plain(line).strip()
            d = re.match(r"^[:;*]*\s*([A-Z][\w .'’\-&/]{0,40}?)\s*:\s*(.+)$", t)
            if t.startswith((":", ";")) or (talk and d):
                if d:
                    out.append(Quote(_said(d.group(2)), d.group(1).strip()))
            elif re.match(r"^\*[^*]", t):
                out.append(Quote(_said(t.lstrip("* ")), sub))
    return [q for q in out if 3 <= len(q.text.split()) <= 90]


def _said(t: str) -> str:
    return " ".join(re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", t).split()).strip(" \"“”")


def _wikiquote(m: Movie) -> str:
    from .movietype import film_name
    for title in dict.fromkeys((m.page, film_name(m.page) + " (film)", film_name(m.page))):
        raw = raw_page(QUOTE, title)
        if raw and re.search(r"\bfilms?\b|television|series", raw[:3000], re.I) and (not m.year or str(m.year) in raw[:3000]):
            m.quotes = quotes_of(raw)[:300]
            return f"{len(m.quotes)} lines people remember" if m.quotes else "a page, but no lines in it"
    return "no page about it"


def slugs(title: str) -> List[str]:
    """Names its Fandom wiki may have: 'John Wick: Chapter 4' -> johnwick, johnwickchapter4 ..."""
    base = re.sub(r"[^a-z0-9 ]", " ", title.lower().replace("&", " and ").replace("'", ""))
    head = re.sub(r"[^a-z0-9 ]", " ", re.split(r"[:–—]| - ", title.lower().replace("'", ""))[0])
    out = []
    for t in (head, base):
        ws = t.split()
        if ws and ws[-1].isdigit() and len(ws) > 1:
            ws = ws[:-1]
        for w in (ws, ws[1:] if ws[:1] in (["the"], ["a"]) else ws):
            for s in ("".join(w), "-".join(w)):
                if len(s) >= 2 and s not in out:
                    out.append(s)
    return out[:6]


def _by_api(site: str, title: str) -> str:
    for _ in range(3):
        d = _json(site + "/api.php", action="query", prop="revisions", rvprop="content", rvslots="main", titles=title, format="json", formatversion=2)
        pages = (d.get("query") or {}).get("pages") or [{}]
        text = str((((pages[0].get("revisions") or [{}])[0].get("slots") or {}).get("main") or {}).get("content") or "")
        m = re.match(r"\s*#redirect\s*:?\s*\[\[([^\]|#]+)", text, re.I)
        if not m:
            return text
        title = m.group(1).strip()
    return ""


def _fanwiki(m: Movie, names: Sequence[str], more: List[str]) -> str:
    from .movietype import film_name
    title = film_name(m.page) or m.title
    asked = ""
    for slug in slugs(title):
        site = f"https://{slug}.fandom.com"
        try:
            got = _json(site + "/api.php", action="query", list="search", srsearch=f"{title} film plot", srlimit=8, format="json", formatversion=2)
        except (Unreachable, FileNotFoundError) as exc:
            asked = asked or (str(exc) if isinstance(exc, Unreachable) else "")
            continue
        pages = [str(p.get("title") or "") for p in ((got.get("query") or {}).get("search") or [])]
        want = title.lower()
        pages.sort(key=lambda t: (re.sub(r"\s*\((?:film|movie|\d{4}.*)\)$", "", t.lower()) != want, "film" not in t.lower()))
        for page in pages[:3]:
            raw = _by_api(site, page)
            sents = plot_in(raw)
            if len(sents) < 6:
                continue
            low = " ".join(sents).lower()                    # is it about this film? the people in it must be ours
            if names and sum(1 for n in names if n in low) < min(2, len(names)):
                continue
            more += sents[:200]
            return f"another plot ({len(sents)} sentences), from {slug}.fandom.com"
    return "no fan wiki with its plot was found" if not asked else asked


def _tvmaze(m: Movie, episode: Optional[Tuple[int, int]], people: List[Person], more: List[str]) -> str:
    d = _json("https://api.tvmaze.com/singlesearch/shows", q=m.title, embed="cast")
    m.kind, m.title = "series", str(d.get("name") or m.title)
    text = lambda t: " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(t or ""))).split())
    m.line = m.line or (sentences(text(d.get("summary"))) or [""])[0][:240]
    for i, c in enumerate(((d.get("_embedded") or {}).get("cast") or [])[:PEOPLE]):
        a = c.get("person") or {}
        people.append(Person(str((c.get("character") or {}).get("name") or ""), str(a.get("name") or ""), i,
                             {"Male": "m", "Female": "f"}.get(str(a.get("gender") or ""), ""), str((a.get("image") or {}).get("medium") or ""), places=["TVmaze"]))
    note = f"{len(people)} characters"
    if episode:
        try:
            e = _json(f"https://api.tvmaze.com/shows/{d['id']}/episodebynumber", season=episode[0], number=episode[1])
            more += sentences(text(e.get("summary")))
            note += f", the episode “{e.get('name')}”"
        except FileNotFoundError:
            note += ", but not this episode"
    return note


# ------------------------------------------------------------------------------------------------ put together
def _alike(a: str, b: str) -> bool:
    norm = lambda s: re.sub(r"[^a-z ]", "", s.lower()).split()
    x, y = norm(a), norm(b)
    return bool(x and y) and (x == y or (len(set(x) & set(y)) >= 1 and (x[-1] == y[-1] and x[0][0] == y[0][0])))


def merge_people(lists: Sequence[Sequence[Person]]) -> List[Person]:
    """The cast lists as one: the same actor (or character) in two of them is one person, found in two places."""
    out: List[Person] = []
    for people in lists:
        for p in people:
            same = next((q for q in out if (p.actor and q.actor and _alike(p.actor, q.actor)) or
                         (p.name and q.name and not (p.actor and q.actor) and set(p.words()) & set(q.words()))), None)
            if same is None:
                out.append(Person(**asdict(p)))
                continue
            same.name = same.name or p.name
            same.sex, same.photo, same.about = same.sex or p.sex, same.photo or p.photo, same.about or p.about
            same.rank = min(same.rank, p.rank) if same.rank != 99 else p.rank
            same.places = list(dict.fromkeys(same.places + p.places))
    return out


def tell(m: Movie) -> None:
    """How much of the story is about each character: named in the plots, in the lines people remember, place in the cast."""
    texts = [" ".join(m.plot).lower(), " ".join(m.more).lower()]
    says = " | ".join(q.who.lower() for q in m.quotes)
    counts = []
    for p in m.people:
        ws = p.words() if p.name else []
        hit = lambda t: max((len(re.findall(r"(?<!\w)" + re.escape(w) + r"(?!\w)", t)) for w in ws), default=0)
        counts.append((hit(texts[0]), hit(texts[1]), hit(says)))
        for name, k in ((m.plot_from or "Wikipedia", 0), ("fan wiki", 1), ("Wikiquote", 2)):
            if counts[-1][k] and name not in p.places:
                p.places.append(name)
    tops = [max([c[k] for c in counts] or [0]) for k in range(3)]
    for p, c in zip(m.people, counts):
        parts = [(c[k] / tops[k], w) for k, w in ((0, 0.45), (1, 0.25), (2, 0.15)) if tops[k]]
        parts.append((max(0.0, 1.0 - p.rank / 10.0), 0.25 if parts else 1.0))
        p.told = round(sum(v * w for v, w in parts) / sum(w for _v, w in parts) * (0.4 if re.match(r"(?i)(young|old|baby|little|teenage)\b", p.name) else 1.0), 3)
    m.people.sort(key=lambda p: -p.told)
    del m.people[PEOPLE:]


def episode_of(name: str) -> Tuple[str, Optional[Tuple[int, int]]]:
    """'Breaking.Bad.S02E05.720p' -> ('Breaking Bad', (2, 5))."""
    s = re.sub(r"[._]+", " ", name)
    m = re.search(r"^(.*?)[\s\-]*(?:s(\d{1,2})\s?e(\d{1,2})|(\d{1,2})x(\d{2}))\b", s, re.I)
    if not m:
        return "", None
    return m.group(1).strip(" -"), (int(m.group(2) or m.group(4)), int(m.group(3) or m.group(5)))


def find(page: str = "", title: str = "", year: Optional[int] = None, episode: Optional[Tuple[int, int]] = None, cache: Optional[Path] = None,
         tick: Optional[Callable[[float], None]] = None, cancel: Optional[threading.Event] = None) -> Movie:
    """Everything the free places know. ``page``: its Wikipedia page (a film); ``title`` + ``episode``: a series. Never raises for
    a place that does not answer: that is written in ``places``."""
    key = hashlib.sha1(f"v2|{page}|{title}|{episode}".lower().encode()).hexdigest()[:20]
    file = cache / f"know-{key}.json" if cache else None
    if file is not None and file.is_file():
        try:
            m = load(json.loads(file.read_text(encoding="utf-8")))
            whole = all(p["ok"] for p in m.places)
            if time.time() - m.when < (KEEP_DAYS if whole else KEEP_PART) * 86400:
                return m
        except (OSError, ValueError, TypeError, KeyError):
            pass
    m = Movie(title=title or page, year=year, page=page, kind="series" if episode and not page else "film")
    stop = lambda: cancel is not None and cancel.is_set()
    done = [0]

    def ask(name: str, url: str, fn: Callable[[], str]) -> Dict[str, Any]:
        if stop():
            return {"name": name, "ok": False, "note": "stopped", "url": url}
        try:
            note = fn()
            return {"name": name, "ok": True, "got": not note.startswith(("no ", "it does not")), "note": note, "url": url}
        except FileNotFoundError:
            return {"name": name, "ok": True, "got": False, "note": "it does not know this one", "url": url}
        except Unreachable as exc:
            return {"name": name, "ok": False, "note": f"not reached: {exc}", "url": url}
        except Exception as exc:  # noqa: BLE001 - one place with a strange answer never stops the others
            return {"name": name, "ok": False, "note": f"its answer could not be used ({type(exc).__name__})", "url": url}
        finally:
            done[0] += 1
            if tick:
                tick(min(1.0, done[0] / 4))
    q = urllib.parse.quote(page.replace(" ", "_"))
    data: List[Person] = []
    if page:
        with ThreadPoolExecutor(max_workers=2) as pool:      # two places at the same time (the wikis of one house share a door)
            first = ask("Wikipedia", f"https://en.wikipedia.org/wiki/{q}", lambda: _wikipedia(m))
            wd = pool.submit(ask, "Wikidata", "https://www.wikidata.org", lambda: _wikidata(m, data))
            wq = pool.submit(ask, "Wikiquote", f"https://en.wikiquote.org/wiki/{urllib.parse.quote(m.page.replace(' ', '_'))}", lambda: _wikiquote(m))
            second, third = wd.result(), wq.result()
        m.places += [first, second, third]
        names = [w for p in merge_people([m.people, data])[:10] for w in p.words()[-1:]]
        more: List[str] = []
        m.places.append(ask("Fan wiki", "https://www.fandom.com", lambda: _fanwiki(m, names, more)))
        m.more = more
    elif title:
        m.places.append(ask("TVmaze", "https://www.tvmaze.com", lambda: _tvmaze(m, episode, data, m.more)))
        m.plot, m.plot_from, m.more = m.more, "TVmaze" if m.more else "", []
    if not m.plot and m.more:                                # the fan wiki's plot is the only one
        m.plot, m.plot_from, m.more = m.more, "the fan wiki", []
    m.people = merge_people([m.people, data])
    tell(m)
    m.when = time.time()
    if file is not None and not stop() and m.known():
        try:
            from ..core.cache import atomic_write_json
            file.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(file, asdict(m))
        except OSError:
            pass
    return m
