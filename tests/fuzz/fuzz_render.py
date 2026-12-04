"""Render fuzzer: thousands of random (also odd) projects through the real server, every one checked.

Every project is made from random settings over everything the app offers (pieces, speed, reverse, effects, colour,
zoom, follow, place and track paths, frame, shapes, export sizes, qualities, transitions, fades, texts, captions,
loudness, made for, sound clean-up, split mix, per-piece mixes and shapes, ducks, volume lines, songs with parts,
moves, fades, levels, tones, mutes and solos ...), with tiny gaps, equal times and edge values on purpose.

Each render is checked:
  * every FFmpeg command and filter script the app writes: no division by a written zero, no nan / inf
  * the job ends 'done' (a failure is a finding, with its message)
  * the file: a video stream of the planned size, the planned length, a sound stream
  * the sound: no NaN, not silent when something should be heard, and every song / layer that should be heard is heard

Run:  python tests/fuzz/fuzz_render.py --n 300 --seed 1 [--keep] [--only 17]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("EDITFORGE_NO_DOWNLOAD", "1")
os.environ.setdefault("EDITFORGE_NO_REVEAL", "1")

import numpy as np  # noqa: E402

from editforge import project as P  # noqa: E402
from editforge import splitter as SP  # noqa: E402
from editforge.core import ffmpeg as ff  # noqa: E402
from editforge.core.fingerprint import file_fingerprint  # noqa: E402
from editforge.dsl.registry import EFFECT_NAMES, XFADE  # noqa: E402

FFMPEG = ff.find_executable("ffmpeg")
FFPROBE = ff.find_executable("ffprobe")
SR = 44100
DUR = 12.0
TONES = {"voices": 300, "music": 1000, "effects": 3000}
SONG_HZ = [5000, 6500, 8000]

# ------------------------------------------------------------------ every FFmpeg command is looked at
BAD = [(re.compile(r"/\s*\(?\s*-?0(?:\.0*)?(?![0-9.eE])"), "divides by a written zero"),
       (re.compile(r"(?<![A-Za-z_])(?:nan|-?inf)(?![A-Za-z_])", re.I), "nan or inf in an expression")]
SEEN: list = []                     # (issue, snippet) of the current render
FAILS: list = []                    # FFmpeg's own words when a command failed
_lock = threading.Lock()


def _scan_text(text: str, where: str) -> None:
    for rx, what in BAD:
        for m in rx.finditer(text):
            a = max(0, m.start() - 90)
            with _lock:
                SEEN.append((what, where, text[a: m.end() + 40]))


def _install_spy() -> None:
    import editforge.core.ffmpeg as core
    real = core.run_ffmpeg

    def spy(args, *a, cwd=None, **k):
        args = list(args)
        for i, x in enumerate(args):
            s = str(x)
            if i and args[i - 1] in ("-filter_complex", "-vf", "-af", "-lavfi", "-filter:v", "-filter:a"):
                _scan_text(s, "graph")
            if i and args[i - 1] in ("-filter_complex_script", "-/filter_complex", "-/vf", "-/af"):
                p = Path(cwd or ".") / s if not os.path.isabs(s) else Path(s)
                try:
                    _scan_text(p.read_text(encoding="utf-8", errors="replace"), f"script {p.name}")
                except OSError:
                    pass
        res = real(args, *a, cwd=cwd, **k)
        rc = getattr(res, "returncode", 0)
        if rc not in (0, None):
            err = (getattr(res, "stderr_tail", "") or "")
            lines = [x for x in err.splitlines() if x.strip()][-6:]
            graph = ""
            for i, x in enumerate(args):
                if i and args[i - 1] in ("-filter_complex_script", "-/filter_complex"):
                    try:
                        graph = (Path(cwd or ".") / str(x)).read_text(errors="replace")
                        dump = Path(os.environ.get("FUZZ_DUMP", "/tmp")) / f"failgraph-{os.getpid()}-{len(FAILS)}.txt"
                        dump.write_text(graph + "\n\nARGS: " + " ".join(map(str, args)))
                        graph = graph[:3000]
                    except OSError:
                        pass
            with _lock:
                FAILS.append(" | ".join(lines)[-900:] + ("\n      GRAPH: " + graph.replace("\n", " ")[:2500] if graph else ""))
        return res

    import importlib
    for name in ("editforge.render.engine", "editforge.web.server", "editforge.web.preview", "editforge.combine",
                 "editforge.analysis.loudness", "editforge.analysis.beats", "editforge.analysis.silence", "editforge.analysis.scenes"):
        mod = importlib.import_module(name)
        if hasattr(mod, "run_ffmpeg"):
            mod.run_ffmpeg = spy
    core.run_ffmpeg = spy


# ------------------------------------------------------------------ media
def run(args):
    subprocess.run([FFMPEG, "-v", "error", "-y"] + args, check=True)


def make_media(d: Path) -> dict:
    d.mkdir(parents=True, exist_ok=True)
    clip = d / "Film (2019) clip.mp4"
    # voices come and go (pulses with tiny gaps and odd lengths) so going-down curves get many close points
    vexpr = "gt(sin(2*PI*t*1.37)+0.4*sin(2*PI*t*5.3),0.15)"
    if not clip.exists():
        run(["-f", "lavfi", "-i", f"testsrc2=size=320x180:rate=25:duration={DUR}",
             "-f", "lavfi", "-i", f"sine=frequency={TONES['voices']}:duration={DUR}",
             "-f", "lavfi", "-i", f"sine=frequency={TONES['music']}:duration={DUR}",
             "-f", "lavfi", "-i", f"sine=frequency={TONES['effects']}:duration={DUR}",
             "-filter_complex", f"[1:a]volume='{vexpr}':eval=frame[v];[v][2:a][3:a]amix=inputs=3:normalize=0,volume=0.3,pan=stereo|c0=c0|c1=c0[a]",
             "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest", str(clip)])
    songs = []
    specs = [("Song one (official).mp3", SONG_HZ[0], 60, ["-c:a", "libmp3lame", "-b:a", "160k"]),
             ("short loop.wav", SONG_HZ[1], 4, ["-c:a", "pcm_s16le"]),
             ("third.m4a", SONG_HZ[2], 40, ["-c:a", "aac"])]
    for name, hz, dur, codec in specs:
        p = d / name
        if not p.exists():
            run(["-f", "lavfi", "-i", f"sine=frequency={hz}:duration={dur}", "-af", "volume=0.6", "-ac", "2", "-ar", "44100"] + codec + [str(p)])
        songs.append(str(p))
    srt = d / "words.srt"
    srt.write_text("1\n00:00:00,500 --> 00:00:02,000\nHello there\n\n2\n00:00:03,000 --> 00:00:05,500\nSecond line, with 'quotes' & more\n\n"
                   "3\n00:00:07,000 --> 00:00:07,040\nx\n", encoding="utf-8")
    return {"clip": str(clip), "songs": songs, "srt": str(srt)}


def make_split(home: Path, clip: str) -> str:
    fp = file_fingerprint(clip)
    store = SP.SplitStore(home)
    folder = store.folder(fp, 0.0, DUR)
    if not (folder / "voices.flac").exists():
        folder.mkdir(parents=True, exist_ok=True)
        vexpr = "gt(sin(2*PI*t*1.37)+0.4*sin(2*PI*t*5.3),0.15)"
        for name, hz in TONES.items():
            af = (f"volume='{vexpr}':eval=frame," if name == "voices" else "") + "volume=0.3,pan=stereo|c0=c0|c1=c0"
            run(["-f", "lavfi", "-i", f"sine=frequency={hz}:duration={DUR}", "-af", af, "-c:a", "flac", str(folder / (name + ".flac"))])
        store.write_meta(folder, 0.0, DUR, 1.0, "fast")
    return f"{fp}/{folder.name}"


# ------------------------------------------------------------------ random projects
def odd_time(r: random.Random, lo: float, hi: float) -> float:
    """Mostly ordinary times, sometimes the edges, and times a hair apart."""
    c = r.random()
    if c < 0.08:
        return lo
    if c < 0.16:
        return hi
    return round(r.uniform(lo, hi), r.choice([1, 2, 3, 4]))


def gen_line(r: random.Random, total: float, low_ok: bool) -> list:
    pts, t = [], 0.0
    for _ in range(r.randint(1, 30)):
        t += r.choice([0.0, 0.0001, 0.0004, 0.0009, 0.001, 0.02, 0.3, 1.1, 2.5])
        g = r.choice([0.0, 0.05, 0.3, 0.7, 1.0, 1.5, 2.0]) if low_ok else r.choice([0.4, 0.7, 1.0, 1.5, 2.0])
        pts.append([round(t, 4), g])
    return pts


def gen_shape(r: random.Random) -> dict:
    sh = {}
    if r.random() < 0.3:
        sh["even"] = r.choice([1, 2, 3, 4, 1234])
    if r.random() < 0.3:
        sh["fin"] = r.choice([0.04, 0.05, 0.06, 0.5, 3, 10])
    if r.random() < 0.3:
        sh["fout"] = r.choice([0.04, 0.05, 0.06, 0.5, 3, 10])
    if r.random() < 0.2:
        sh["tone"] = r.choice(list(P.TONES))
    if r.random() < 0.15:
        sh["hp"] = r.choice(P.HP_CHOICES)
    if r.random() < 0.15:
        sh["lp"] = r.choice(P.LP_CHOICES)
    if r.random() < 0.15:
        sh["dyn"] = r.choice(list(P.DYN))
    if r.random() < 0.15:
        sh["nr"] = r.choice(list(P.NR))
    if r.random() < 0.15:
        sh["nudge"] = r.choice([-2000, -40, -1, 1, 15, 500, 2000])
    return sh


def gen_pieces(r: random.Random) -> list:
    n = r.choice([1, 1, 2, 3, 5, 8, 13, 25, 40])
    cuts = sorted({0.0, DUR} | {odd_time(r, 0.0, DUR) for _ in range(n - 1)})
    if r.random() < 0.2:                               # slivers: cuts a hair apart
        x = round(r.uniform(1, DUR - 1), 3)
        cuts = sorted(set(cuts) | {x, x + 0.04, x + 0.0401, x + 0.05})
    out = []
    for a, b in zip(cuts, cuts[1:]):
        p = {"start": a, "end": b}
        if r.random() < 0.15:
            p["off"] = True
        if r.random() < 0.25:
            p["speed"] = r.choice([0.1, 0.25, 0.5, 0.75, 1.5, 2, 3, 4, 8, 16])
        if r.random() < 0.15:
            p["reverse"] = True
        if r.random() < 0.1:
            p["mute"] = True
        if r.random() < 0.2:
            p["volume"] = r.choice([0.0, 0.2, 0.5, 2.0, 5.0])
        if r.random() < 0.25:
            p["fx"] = r.sample(list(EFFECT_NAMES), r.randint(1, 3))
        if r.random() < 0.2:
            p["zoom"] = {"mode": r.choice(P.ZOOM_MODES), "amount": r.choice([1.0, 1.01, 1.3, 2, 4])}
        if r.random() < 0.25:
            p["color"] = {k: r.choice(v) for k, v in {"brightness": [-1, -0.2, 0, 0.3, 1], "contrast": [0, 0.5, 1, 2, 3],
                                                     "saturation": [0, 0.5, 1, 3], "warmth": [-1, -0.3, 0, 0.5, 1]}.items()}
        if r.random() < 0.1:
            path, t = [], a
            for _ in range(r.randint(2, 12)):
                path.append([round(t, 3), r.random(), r.random()])
                t += r.choice([0.0, 0.001, 0.2, 0.7])
            p["follow"] = {"mode": "object", "zoom": r.choice([1.1, 1.6, 4]), "path": path}
        if r.random() < 0.15:
            pl = {"x": r.choice([-2, -0.3, 0, 0.2, 2]), "y": r.choice([-2, 0, 0.4]), "scale": r.choice([0.1, 0.5, 1, 1.5, 4]),
                  "rotate": r.choice([-180, -45, 0, 30, 90, 180])}
            if r.random() < 0.5:
                tr, t = [], 0.0
                for _ in range(r.randint(2, 40)):
                    tr.append([round(t, 4), round(r.uniform(-0.5, 0.5), 4), round(r.uniform(-0.5, 0.5), 4)])
                    t += r.choice([0.0, 0.00001, 0.00004, 0.0001, 0.04, 0.3])
                pl["track"] = {"path": tr, "found": r.random(), "axes": r.choice(["x", "xy"])}
            p["place"] = pl
        if r.random() < 0.2:
            p["mix"] = {k: dict({"volume": r.choice([0, 0.3, 1, 2, 5]), "mute": r.random() < 0.2}, **gen_shape(r))
                        for k in r.sample(list(P.MIX_LAYERS), r.randint(1, 3))}
        if r.random() < 0.2:
            p.update(gen_shape(r))
        out.append(p)
    if all(p.get("off") for p in out):
        out[0]["off"] = False
    return out


def gen_frame(r: random.Random) -> dict:
    return {"ratio": r.choice(list(P.FRAME_RATIOS)), "bg": r.choice(P.FRAME_BGS), "blur": r.choice([0, 10, 50, 100]),
            "scale": r.choice([0.1, 0.6, 1, 1.4, 4]), "x": r.choice([-2, -0.2, 0, 0.3, 2]), "y": r.choice([-1, 0, 0.5]),
            "rotate": r.choice([-180, -10, 0, 45, 180]), "edge": r.choice([0, 0.6, 30, 100]),
            "mask": {"shape": r.choice(P.MASK_SHAPES), "x": r.random(), "y": r.random(), "w": r.choice([0.02, 0.3, 1, 2]),
                     "h": r.choice([0.02, 0.35, 1, 2]), "feather": r.choice([0, 20, 100]), "invert": r.random() < 0.3,
                     "rot": r.choice([0, 30, -90])}}


def gen_song(r: random.Random, fid: str, total: float) -> dict:
    x = {"file": fid, "volume": r.choice([0.0, 0.05, 0.3, 0.5, 1.0, 2.0, 5.0])}
    if r.random() < 0.1:
        x["mute"] = True
    if r.random() < 0.08:
        x["solo"] = True
    if r.random() < 0.35:
        parts, t = [], 0.0
        for _ in range(r.randint(1, 30)):
            t += r.choice([0.0001, 0.0004, 0.021, 0.03, 0.25, 0.9, 2.0])
            q = {"end": round(t, 4), "volume": r.choice([0.0, 0.2, 0.63, 1.0, 2.0])}
            if r.random() < 0.15:
                q["mute"] = True
            q.update(gen_shape(r))
            if r.random() < 0.2:
                q["from"] = r.choice([0, 0.0004, 3.3, 59.99, 100])
            if r.random() < 0.1:
                q["even"] = 0
            parts.append(q)
        parts.append({"end": None, "volume": r.choice([0.3, 1.0])})
        x["parts"] = parts
    if r.random() < 0.4:
        x["duck"] = {"on": True, "by": {k: r.choice([0.0, 0.1, 0.35, 1.0]) for k in r.sample(list(P.MIX_LAYERS), r.randint(1, 3))}}
    if r.random() < 0.2:
        x["start"] = r.choice([0.05, 1.5, 59.9, 3000])
    if r.random() < 0.4:
        x["auto"] = r.choice([1, 2, 3, 4, 1234])
    for k in ("fade_in", "fade_out"):
        if r.random() < 0.3:
            x[k] = r.choice([0, 0.001, 0.04, 0.5, 10])
    if r.random() < 0.3:
        x["vline"] = gen_line(r, total, low_ok=r.random() < 0.3)
    if r.random() < 0.25:
        x["shape"] = gen_shape(r)
    return x


def gen_project(r: random.Random, media_ids: dict, split_id: str) -> tuple:
    pieces = gen_pieces(r)
    total = sum((p["end"] - p["start"]) / p.get("speed", 1.0) for p in pieces if not p.get("off"))
    st = {"shape": r.choice(list(P.SHAPES)), "quality": r.choice(list(P.QUALITIES)),
          "export_size": r.choice(["source", "source", "source", "1080", "4k"]), "made_for": r.choice(list(P.MADE_FOR)),
          "loudness_step": r.randint(-3, 3)}
    if r.random() < 0.3:
        st["transition"] = r.choice(list(XFADE))
        st["transition_s"] = r.choice([0.1, 0.3, 1.0, 3.0])
    for k in ("fade_in", "fade_out"):
        if r.random() < 0.25:
            st[k] = r.choice([0.001, 0.04, 0.5, 3.0, 10.0])
    if r.random() < 0.15:
        st["original_sound"] = False
    if r.random() < 0.15:
        st["even_loudness"] = True
    if r.random() < 0.15:
        st["noise"] = r.choice(list(P.NOISE_LEVELS))
    if r.random() < 0.1:
        st["vocals"] = r.choice(list(P.VOCALS))
    for k in ("voice_boost", "compress"):
        if r.random() < 0.1:
            st[k] = True
    for k in ("bass", "treble"):
        if r.random() < 0.1:
            st[k] = r.choice([-12, -3, 4, 12])
    if r.random() < 0.6:
        st["mix_split"] = split_id
        for k in P.MIX_LAYERS:
            if r.random() < 0.4:
                st["mix_" + k] = r.choice([0.0, 0.02, 0.44, 1.0, 2.0, 5.0])
        if r.random() < 0.3:
            st["ducks"] = {k: {"on": True, "by": {o: r.choice([0.1, 0.35]) for o in P.MIX_LAYERS if o != k}}
                           for k in r.sample(list(P.MIX_LAYERS), r.randint(1, 2))}
    if r.random() < 0.15:
        st["mute"] = r.sample(list(P.SOUND_KEYS[:4]), r.randint(1, 2))
    if r.random() < 0.1:
        st["solo"] = r.sample(list(P.SOUND_KEYS[:4]), 1)
    if r.random() < 0.2:
        st["vline"] = {k: gen_line(r, total, low_ok=r.random() < 0.3) for k in r.sample(["original", "voices", "music", "effects"], r.randint(1, 2))}
    songs = []
    for i in range(r.choice([0, 1, 1, 1, 2, 3])):
        songs.append(gen_song(r, media_ids["songs"][i], total))
    st["layers"] = songs
    if r.random() < 0.08:
        st["music"] = media_ids["songs"][0]
        st["music_volume"] = r.choice([0.1, 0.5, 1.0])
        st["duck"] = r.random() < 0.5
    if r.random() < 0.2:
        st["frame"] = gen_frame(r)
    if r.random() < 0.15:
        st["captions"] = media_ids["srt"]
        st["caption_style"] = r.choice(list(P.CAPTION_STYLES))
        st["caption_position"] = r.choice(["top", "center", "bottom"])
        st["caption_size"] = r.choice(list(P.CAPTION_SIZES))
        if r.random() < 0.3:
            st["caption_height"] = r.choice([0, 6, 90])
    if r.random() < 0.15:
        st["follow_who"] = r.choice(list(P.FOLLOW_WHO))
        st["follow_feel"] = r.choice(list(P.FOLLOW_FEELS))
        st["follow_room"] = r.random() < 0.5
    texts = []
    for _ in range(r.choice([0, 0, 1, 3])):
        a = odd_time(r, 0, total + 2)
        texts.append({"text": r.choice(["Hi", "Two words", "Quote ' and : colon", "100% \\ back\\slash", "Ünïcödé ✓ 日本"]),
                      "start": a, "end": r.choice([0, a + 0.001, a + 0.04, a + 2, a + 50]),
                      "position": r.choice(P.TEXT_POSITIONS), "size": r.choice(list(P.TEXT_SIZES)),
                      "color": r.choice(list(P.TEXT_COLORS)), "box": r.random() < 0.5})
    preview = r.random() < 0.5
    return {"pieces": pieces, "settings": st, "texts": texts}, preview


# ------------------------------------------------------------------ what should be heard
def expected_heard(proj: dict) -> dict:
    """Sources that must be heard in the result (only where nothing could make them quiet on purpose)."""
    st = proj["settings"]
    exp = {}
    live = [p for p in proj["pieces"] if not p["off"]]
    simple_sound = (st["noise"] == "off" and st["vocals"] == "keep" and not st["solo"] and not st["vline"]
                    and st["fade_in"] < 1 and st["fade_out"] < 1)
    solo_layer = any(x.get("solo") for x in st["layers"])
    for i, x in enumerate(st["layers"]):
        if x["mute"] or (solo_layer and not x["solo"]) or st["solo"]:
            continue
        if x["volume"] < 0.2 or x.get("vline") or x.get("start", 0) > 3000 - 1:
            continue
        parts = x.get("parts") or []
        if parts and not any(not q["mute"] and q["volume"] >= 0.2 and (q["end"] is None or q["end"] > 0.6) for q in parts):
            continue
        if parts and any(q["volume"] < 0.2 or q["mute"] for q in parts):
            # a part could cover nearly all of the video; only check when the loud parts are long enough
            loud = 0.0
            prev = 0.0
            tot = proj["_total"]
            for q in parts:
                e = tot if q["end"] is None else min(tot, q["end"])
                if not q["mute"] and q["volume"] >= 0.2:
                    loud += max(0.0, e - prev)
                prev = max(prev, e)
            if loud < 1.0:
                continue
        dk = (x.get("duck") or {}).get("by") or {}
        if any(v < 0.1 for v in dk.values()):
            continue
        if proj["_total"] < 1.2:
            continue
        exp[f"song{i}"] = SONG_HZ[i]
    if (st["original_sound"] and simple_sound and "original" not in st["mute"] and proj["_total"] >= 1.2
            and sum((p["end"] - p["start"]) / p["speed"] for p in live if not p["mute"] and p["volume"] >= 0.2 and not p.get("mix")) >= 1.0):
        for k, hz in TONES.items():
            if k == "voices":
                continue                                  # it comes and goes; songs and the steady layers are the check
            if st["mix_split"] and (st["mix_" + k] < 0.2 or k in st["mute"] or st["ducks"].get(k)):
                continue
            exp[k] = hz
    return exp


def tone_peak(y: np.ndarray, hz: float, win: float = 0.5) -> float:
    n = int(SR * win)
    best = 0.0
    t = np.arange(n) / SR
    ph = np.exp(-2j * np.pi * hz * t)
    for k in range(0, max(1, len(y) - n + 1), n // 2):
        seg = y[k: k + n]
        if len(seg) < n // 2:
            break
        best = max(best, float(abs(np.mean(seg * ph[: len(seg)]))) * 2)
    return best


def probe(path: str) -> dict:
    out = subprocess.run([FFPROBE, "-v", "error", "-show_streams", "-show_format", "-of", "json", path], capture_output=True, text=True)
    return json.loads(out.stdout or "{}")


def decode(path: str) -> np.ndarray:
    raw = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


# ------------------------------------------------------------------ one case
def check_case(c, state, base_proj, media_ids, split_id, seed: int, log) -> list:
    r = random.Random(seed)
    raw, preview = gen_project(r, media_ids, split_id)
    body = dict(base_proj, pieces=raw["pieces"], settings=raw["settings"], texts=raw["texts"])
    st, saved = c.json("PUT", f"/api/projects/{base_proj['id']}", body)
    findings = []
    if st != 200:
        return [("save refused", json.dumps(saved)[:300])]
    proj = c.json("GET", f"/api/projects/{base_proj['id']}")[1]["project"]
    proj["_total"] = sum((p["end"] - p["start"]) / p["speed"] for p in proj["pieces"] if not p["off"])
    SEEN.clear()
    FAILS.clear()
    st, job = c.json("POST", f"/api/projects/{base_proj['id']}/render", {"preview": preview})
    if st not in (200, 201, 202):
        msg = json.dumps(job)[:400]
        return [("render refused", msg)]
    job = c.wait_jobs([job["id"]], 3000)[0]
    for what, where, snip in list(SEEN):
        findings.append((f"command {what}", f"{where}: ...{snip}..."))
    if job["status"] != "done":
        findings.append(("job " + job["status"], (job.get("error") or "") + " | " + str(job.get("hint") or "")[:300]))
        for x in FAILS[:2]:
            findings.append(("ffmpeg said", x))
        return findings
    out = job["output_path"]
    info = probe(out)
    vs = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
    aus = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    if not vs:
        findings.append(("no picture", out))
    if not aus:
        findings.append(("no sound stream", out))
    dur = float(info.get("format", {}).get("duration") or 0)
    planned = float((job.get("result") or {}).get("duration") or 0)
    if planned and abs(dur - planned) > 0.15 + 0.02 * planned:
        findings.append(("length differs from plan", f"file {dur:.3f}s, plan {planned:.3f}s"))
    if raw["settings"].get("transition") in (None, "none") and proj["_total"] > 0.3:
        if abs(dur - proj["_total"]) > 0.25 + 0.03 * proj["_total"]:
            findings.append(("length differs from pieces", f"file {dur:.3f}s, pieces {proj['_total']:.3f}s"))
    if vs:
        w, h = int(vs[0]["width"]), int(vs[0]["height"])
        if w % 2 or h % 2 or w < 16 or h < 16:
            findings.append(("odd picture size", f"{w}x{h}"))
    if aus:
        y = decode(out)
        if np.isnan(y).any():
            findings.append(("sound has NaN", f"{np.isnan(y).mean():.3f} of samples"))
        y = np.nan_to_num(y)
        exp = expected_heard(proj)
        if exp and float(np.abs(y).max()) < 1e-4:
            findings.append(("silent export", f"should hear {sorted(exp)}"))
        else:
            for name, hz in exp.items():
                lv = tone_peak(y, hz)
                if lv < 5e-4:
                    findings.append((f"{name} not heard", f"{hz} Hz level {lv:.6f}"))
    return findings


# ------------------------------------------------------------------ the other ways a file is made
def check_clipset(c, fid, media, split_id, seed):
    """A clip project with random clips (several parts, speed, colour, sound, shape ...): every clip is made and checked."""
    from editforge import clipsets as CS
    r = random.Random(seed)
    cid = c.json("POST", "/api/clipsets", {"source": fid, "name": f"Fuzz {seed}"})[1]["clipset"]["id"]
    cs = c.json("GET", f"/api/clipsets/{cid}")[1]["clipset"]
    clips = []
    for k in range(r.randint(1, 4)):
        parts, t = [], r.uniform(0, 3)
        for _ in range(r.randint(1, 4)):
            a = round(t + r.choice([0.0, 0.01, 0.5, 1.3]), r.choice([1, 2, 3]))
            b = round(a + r.choice([0.04, 0.05, 0.3, 1.0, 2.5]), 3)
            if b <= DUR:
                parts.append({"start": a, "end": b})
            t = b
        st = {"shape": r.choice(CS.SHAPES), "quality": r.choice(list(P.QUALITIES)), "fade_in": r.choice([0, 0.001, 0.3, 5]),
              "fade_out": r.choice([0, 0.04, 1, 10]), "noise": r.choice(list(P.NOISE_LEVELS)), "vocals": r.choice(list(P.VOCALS)),
              "voice_boost": r.random() < 0.2, "compress": r.random() < 0.2, "bass": r.choice([0, -6, 6]), "treble": r.choice([0, 4])}
        if r.random() < 0.5:
            st.update({"mix_split": split_id, "mix_voices": r.choice([0, 1, 2]), "mix_music": r.choice([0, 0.5, 1]), "mix_effects": r.choice([0, 1])})
        clips.append({"name": r.choice(["A", "Clip: 2", "Ünï / x", "  "]) + str(k), "parts": parts,
                      "color": {"brightness": r.choice([-0.5, 0, 0.4]), "contrast": r.choice([0.5, 1, 2]), "saturation": r.choice([0, 1, 2])},
                      "speed": r.choice([0.25, 0.5, 1, 1.5, 4]), "volume": r.choice([0, 0.5, 1, 4]), "mute": r.random() < 0.15, "settings": st})
    st_, saved = c.json("PUT", f"/api/clipsets/{cid}", dict(cs, clips=clips))
    if st_ != 200:
        return [("clipset save refused", json.dumps(saved)[:300])]
    cs = c.json("GET", f"/api/clipsets/{cid}")[1]["clipset"]
    SEEN.clear()
    FAILS.clear()
    st_, res = c.json("POST", f"/api/clipsets/{cid}/make", {})
    if st_ not in (200, 201, 202):
        return [("clips make refused", json.dumps(res)[:300])]
    findings = []
    jobs = [j for j in c.json("GET", "/api/jobs")[1]["jobs"] if (j.get("group") == "clip")]
    ids = [j["id"] for j in jobs if j["status"] in ("queued", "running")]
    done = c.wait_jobs(ids, 3000) if ids else []
    for what, where, snip in list(SEEN):
        findings.append((f"command {what}", f"{where}: ...{snip}..."))
    by_name = {}
    for j in done:
        by_name[j.get("title") or j["id"]] = j
    for j in done:
        if j["status"] != "done":
            findings.append(("clip job " + j["status"], (j.get("error") or "")[:300]))
            for x in FAILS[:1]:
                findings.append(("ffmpeg said", x))
            continue
        info = probe(j["output_path"])
        dur = float(info.get("format", {}).get("duration") or 0)
        planned = float((j.get("result") or {}).get("duration") or 0)
        if planned and abs(dur - planned) > 0.15 + 0.02 * planned:
            findings.append(("clip length differs from plan", f"file {dur:.3f}s, plan {planned:.3f}s"))
        y = decode(j["output_path"])
        if np.isnan(y).any():
            findings.append(("clip sound has NaN", j["output_path"]))
    expected = [CS.clip_length(x) for x in cs["clips"]]
    got = sorted(float((j.get("result") or {}).get("duration") or 0) for j in done if j["status"] == "done")
    if len(done) != len(cs["clips"]):
        findings.append(("clip count", f"{len(done)} jobs for {len(cs['clips'])} clips"))
    elif got and any(abs(a - b) > 0.06 + 0.041 * 4 for a, b in zip(sorted(expected), got)):     # each part is whole frames
        findings.append(("clip lengths", f"want {sorted(round(x, 3) for x in expected)} got {[round(x, 3) for x in got]}"))
    return findings


def check_quick_clips(c, fid, seed):
    """The Clips page's quick cuts: one file per marked part, or one joined file."""
    r = random.Random(seed)
    clips = []
    for k in range(r.randint(1, 5)):
        a = round(r.uniform(0, DUR - 0.1), r.choice([1, 2, 3]))
        clips.append({"start": a, "end": round(min(DUR + 1, a + r.choice([0.04, 0.05, 0.3, 2, 30])), 3), "name": r.choice(["x", "a/b", "", "Ü"])})
    join = r.random() < 0.4
    SEEN.clear(); FAILS.clear()
    st_, res = c.json("POST", "/api/clips", {"input": fid, "clips": clips, "join": join, "quality": r.choice(["best", "high", "small"])})
    if st_ not in (200, 201):
        if st_ == 400 and "too short" in str(res.get("error")):
            return []                      # a clip past the end: the app answers that clearly (expected)
        return [("quick clips refused", json.dumps(res)[:300])]
    findings = []
    for j in c.wait_jobs(res["jobs"], 900):
        if j["status"] != "done":
            findings.append(("quick clip " + j["status"], (j.get("error") or "")[:300]))
            for x in FAILS[:1]:
                findings.append(("ffmpeg said", x))
            continue
        y = decode(j["output_path"])
        if not len(y) or np.isnan(y).any():
            findings.append(("quick clip sound", f"{len(y)} samples, nan {np.isnan(y).any() if len(y) else '-'}"))
    return findings


def check_combine(c, fid, other, seed):
    from editforge import combine as CB
    r = random.Random(seed)
    o = {"mode": r.choice(CB.MODES), "transition": r.choice(["none"] + list(XFADE)), "transition_s": r.choice([0.1, 0.5, 5.0]),
         "corner": r.choice(list(CB.CORNERS)), "size": r.choice([0.1, 0.3, 0.9]), "opacity": r.choice([0.05, 0.5, 1]),
         "sound": r.choice(list(CB.SOUNDS)), "length": r.choice(["shortest", "longest"]), "quality": r.choice(list(CB.QUALITY_CRF))}
    a, b = (fid, other) if r.random() < 0.5 else (other, fid)
    SEEN.clear(); FAILS.clear()
    st_, res = c.json("POST", "/api/combine", {"a": a, "b": b, "options": o})
    if st_ not in (200, 201):
        return [("combine refused", json.dumps(res)[:300])]
    j = c.wait_jobs([res["id"]], 900)[0]
    if j["status"] != "done":
        return [("combine " + j["status"], (j.get("error") or "")[:300] + " " + json.dumps(o))] + [("ffmpeg said", x) for x in FAILS[:1]]
    info = probe(j["output_path"])
    dur = float(info.get("format", {}).get("duration") or 0)
    if dur < 0.5:
        return [("combine too short", f"{dur} {json.dumps(o)}")]
    return []


def check_scripts(c, state, fid, media, seed):
    """Every example script of the Advanced page, with a random preset, quality, fast cuts and preview."""
    import shutil
    from editforge.presets.presets import PRESETS
    md = Path(state.media)
    md.mkdir(parents=True, exist_ok=True)
    if not (md / "song.mp3").exists():
        shutil.copy(media["songs"][0], md / "song.mp3")
        shutil.copy(media["srt"], md / "talk.srt")
        run(["-f", "lavfi", "-i", "color=c=red@0.5:s=120x60,format=rgba", "-frames:v", "1", str(md / "logo.png")])
    r = random.Random(seed)
    ex = c.json("GET", "/api/examples")[1]["examples"]
    e = ex[seed % len(ex)]
    o = {"preset": r.choice([None] + [p.name for p in PRESETS]), "quality": r.choice([None, "low", "medium", "high", "max"]),
         "fast_cuts": r.random() < 0.3, "preview": r.random() < 0.4}
    SEEN.clear(); FAILS.clear()
    st_, res = c.json("POST", "/api/jobs", {"script": e["script"], "input": fid, "options": {k: v for k, v in o.items() if v is not None}})
    if st_ not in (200, 201):
        if st_ == 400 and "cannot be used here" in str(res.get("error")):
            return []                       # fast cuts with picture changes: the app says so clearly
        return [("script refused", e["name"] + " " + json.dumps(o) + " :: " + json.dumps(res)[:300])]
    j = c.wait_jobs([res["id"]], 900)[0]
    f = [(f"command {w}", f"{e['name']}: {wh}: {sn}") for w, wh, sn in SEEN]
    if j["status"] != "done":
        f.append(("script " + j["status"], e["name"] + " " + json.dumps(o) + " :: " + (j.get("error") or "")[:300]))
        f += [("ffmpeg said", x) for x in FAILS[:1]]
    else:
        y = decode(j["output_path"])
        if len(y) and np.isnan(y).any():
            f.append(("script sound NaN", e["name"]))
    return f


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--only", type=int, default=None)
    ap.add_argument("--work", default=str(ROOT.parent / "work" / "fuzz"))
    ap.add_argument("--report", default=None)
    ap.add_argument("--mode", default="project", choices=["project", "clips", "quick", "combine", "script", "all"])
    a = ap.parse_args()
    work = Path(a.work).resolve()
    home = work / "home"
    os.environ["EDITFORGE_HOME"] = str(home)
    import shutil
    (home / "models").mkdir(parents=True, exist_ok=True)
    for m in Path(os.environ.get("FUZZ_MODELS", str(ROOT.parent / "models"))).glob("*.onnx"):   # tracking models, if there
        if not (home / "models" / m.name).exists():
            shutil.copy(m, home / "models" / m.name)
    from editforge.web.server import make_server
    from test_web_workshop import Client
    _install_spy()
    media = make_media(work / "media")
    srv, state = make_server("127.0.0.1", 0, home=home)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    c = Client(state.port, state.token)
    split_id = make_split(Path(state.home), media["clip"])
    state.chooser = lambda kind, start: media["clip"]
    fid = c.json("POST", "/api/choose", {"kind": "video"})[1]["id"]
    ids = {"songs": [c.upload(s) for s in media["songs"]], "srt": c.upload(media["srt"])}
    other = Path(work / "media" / "second.mp4")
    if not other.exists():
        run(["-f", "lavfi", "-i", "testsrc=size=240x320:rate=30:duration=5", "-f", "lavfi", "-i", "sine=frequency=700:duration=5",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(other)])
    other_id = c.upload(str(other))
    seeds = [a.only] if a.only is not None else list(range(a.seed, a.seed + a.n))
    report = Path(a.report or work / f"report-{a.seed}.jsonl")
    bad = 0
    t0 = time.time()
    for k, seed in enumerate(seeds):
        mode = a.mode if a.mode != "all" else ["project", "project", "project", "clips", "quick", "combine", "script"][seed % 7]
        try:
            if mode == "project":
                st, r = c.json("POST", "/api/projects", {"source": fid, "interval": 0, "stage": random.Random(seed).choice(["edit", "final", "studio"])})
                base = r["project"]
                f = check_case(c, state, base, ids, split_id, seed, print)
                c.json("DELETE", f"/api/projects/{base['id']}")
            elif mode == "clips":
                f = check_clipset(c, fid, media, split_id, seed)
            elif mode == "script":
                f = check_scripts(c, state, fid, media, seed)
            elif mode == "quick":
                f = check_quick_clips(c, fid, seed)
            else:
                f = check_combine(c, fid, other_id, seed)
        except Exception:
            f = [("harness error", traceback.format_exc()[-800:])]
        with report.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"seed": seed, "findings": f}) + "\n")
        if f:
            bad += 1
        print(f"[{k + 1}/{len(seeds)}] seed {seed}: " + ("ok" if not f else "; ".join(x[0] for x in f)), f"({time.time() - t0:.0f}s)", flush=True)
        for x in f:
            print("     ", x[0], "::", x[1][:500], flush=True)
        # keep the disk small: remove finished files
        for j in c.json("GET", "/api/jobs")[1]["jobs"]:
            if j["status"] in ("done", "failed", "cancelled"):
                c.json("DELETE", f"/api/jobs/{j['id']}")
    print(f"done: {len(seeds) - bad} ok, {bad} with findings")
    state.manager.shutdown()
    state.previews.shutdown()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
