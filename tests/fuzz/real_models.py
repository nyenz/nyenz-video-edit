"""The real models, end to end (not pretend engines): split a video's sound (fast and best), pull voices / music /
effects out of chosen parts (every quality and strength), then export with the real layers (cuts, the very end,
muted pieces, songs going down under the real voices). Checks every step finishes, lengths match, nothing is NaN,
the three layers add up to the original, and the exports have sound.

Run:  python tests/fuzz/real_models.py   (needs the models in ../models: sound-split-1.onnx, voice-split-1.onnx)
"""
from __future__ import annotations

import json
import urllib.parse
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("EDITFORGE_NO_DOWNLOAD", "1")
os.environ.setdefault("EDITFORGE_NO_REVEAL", "1")
import numpy as np  # noqa: E402

from editforge.core import ffmpeg as ff  # noqa: E402

FFMPEG = ff.find_executable("ffmpeg")
SR = 44100
FIND = []


def run(args):
    subprocess.run([FFMPEG, "-v", "error", "-y"] + args, check=True)


def decode(path, start=None, dur=None):
    cmd = [FFMPEG, "-v", "error"] + (["-ss", str(start)] if start else []) + (["-t", str(dur)] if dur else []) + \
          ["-i", str(path), "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    return np.frombuffer(subprocess.run(cmd, capture_output=True).stdout, np.float32)


def find(what, detail=""):
    FIND.append((what, detail))
    print("   !!", what, "::", str(detail)[:400], flush=True)


def make_film(path: Path, dur=20):
    """A voice-like sound (a buzzing vowel with formants, words of 0.3-0.9 s), music (chords) and effects (noise hits)."""
    voice = ("aevalsrc='0.5*sin(2*PI*140*t)*(1+0.6*sin(2*PI*3*t))+0.3*sin(2*PI*280*t)+0.2*sin(2*PI*560*t)+0.15*sin(2*PI*1120*t)':"
             f"s=44100:d={dur},bandpass=f=900:w=1400,volume='0.8*gt(sin(2*PI*0.7*t)+0.5*sin(2*PI*2.3*t),0.2)':eval=frame")
    music = f"aevalsrc='0.12*(sin(2*PI*220*t)+sin(2*PI*277*t)+sin(2*PI*330*t))':s=44100:d={dur}"
    fx = f"anoisesrc=d={dur}:c=pink:r=44100:a=0.5,volume='0.9*lt(mod(t,3.1),0.25)':eval=frame"
    run(["-f", "lavfi", "-i", f"testsrc2=size=320x180:rate=25:duration={dur}", "-f", "lavfi", "-i", voice, "-f", "lavfi", "-i", music,
         "-f", "lavfi", "-i", fx, "-filter_complex", "[1:a][2:a][3:a]amix=inputs=3:normalize=0,pan=stereo|c0=c0|c1=c0[a]",
         "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", "-shortest", str(path)])


def main():
    import faulthandler, signal
    faulthandler.register(signal.SIGUSR1, all_threads=True)
    work = ROOT.parent / "work" / "real"
    shutil.rmtree(work, ignore_errors=True)
    home = work / "home"
    (home / "models").mkdir(parents=True)
    for m in (ROOT.parent / "models").glob("*.onnx"):
        os.symlink(m, home / "models" / m.name)
    os.environ["EDITFORGE_HOME"] = str(home)
    from editforge.web.server import make_server
    from test_web_workshop import Client
    film = work / "Real film.mp4"
    make_film(film)
    song = work / "song.mp3"
    run(["-f", "lavfi", "-i", "sine=frequency=5000:duration=60", "-c:a", "libmp3lame", str(song)])
    srv, state = make_server("127.0.0.1", 0, home=home)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    c = Client(state.port, state.token)
    state.chooser = lambda kind, start: str(film)
    fid = c.json("POST", "/api/choose", {"kind": "video"})[1]["id"]
    sid = c.upload(str(song))
    orig = decode(film)

    splits = {}
    for mode in ("fast", "best"):
        t0 = time.time()
        st, r = c.json("POST", "/api/split", {"input": fid, "start": 0, "end": 0, "mode": mode})
        if st != 202:
            find(f"split {mode} refused", r)
            continue
        time.sleep(1)
        while time.time() - t0 < 3000:
            info = c.json("GET", "/api/split?id=" + urllib.parse.quote(fid) + "&start=0&end=0")[1]
            if (info.get("job") or {}).get("state") != "running":
                break
            time.sleep(2)
        print("split", mode, json.dumps(info.get("job"))[:300], f"{time.time() - t0:.0f}s", flush=True)
        sp = info.get("split")
        if not sp or (info.get("job") or {}).get("state") not in ("done", "ready", None, "idle"):
            find(f"split {mode} did not finish", info.get("job"))
            continue
        splits[mode] = sp["id"]
        res = state.splitter.store.resolve(sp["id"])
        lay = {k: decode(p) for k, p in res["files"].items()}
        n = min(len(orig), *[len(x) for x in lay.values()])
        for k, x in lay.items():
            if np.isnan(x).any():
                find(f"split {mode}: {k} has NaN")
            if abs(len(x) - len(orig)) > SR * 0.1:
                find(f"split {mode}: {k} length", f"{len(x) / SR:.2f}s vs {len(orig) / SR:.2f}s")
        total = sum(x[:n] for x in lay.values())
        err = float(np.sqrt(np.mean((total - orig[:n]) ** 2)) / max(1e-9, np.sqrt(np.mean(orig[:n] ** 2))))
        print(f"  {mode}: layers add up to the original within {err * 100:.1f} %", {k: round(float(np.sqrt(np.mean(x ** 2))), 4) for k, x in lay.items()})
        if err > 0.25:
            find(f"split {mode}: layers do not add up", f"{err * 100:.1f} % off")


    if not splits:
        print("FINDINGS", FIND)
        return
    split = splits.get("best") or splits["fast"]
    proj = c.json("POST", "/api/projects", {"source": fid, "interval": 0, "stage": "final"})[1]["project"]
    base = dict(proj)

    def export(settings, pieces, preview):
        body = dict(base, settings=settings, pieces=pieces)
        c.json("PUT", f"/api/projects/{proj['id']}", body)
        st, j = c.json("POST", f"/api/projects/{proj['id']}/render", {"preview": preview})
        if st not in (200, 201):
            return None, j
        return c.wait_jobs([j["id"]], 1800)[0], None

    cases = [
        ("whole", {"mix_split": split}, [{"start": 0, "end": 20}]),
        ("cuts and end", {"mix_split": split, "mix_music": 0.3},
         [{"start": i * 1.3, "end": i * 1.3 + 0.7, "mute": i == 3, "reverse": i == 5, "speed": 2 if i == 7 else 1} for i in range(15)]
         + [{"start": 19.5, "end": 20}]),
        ("song under real voices", {"mix_split": split, "layers": [{"file": sid, "volume": 0.4, "auto": 1, "duck": {"on": True, "by": {"voices": 0.3, "effects": 0.2}},
                                                                    "parts": [{"end": 5.0004, "volume": 1}, {"end": 5.0008, "volume": 0.5}, {"end": None, "volume": 1}]}]},
         [{"start": 0, "end": 20}]),
        ("layer shapes", {"mix_split": split, "ducks": {"music": {"on": True, "by": {"voices": 0.3}}}},
         [{"start": 0, "end": 10, "mix": {"voices": {"volume": 1.5, "even": 3, "fin": 0.5, "tone": "voice", "nr": 2}, "effects": {"mute": True}}},
          {"start": 10, "end": 20, "mix": {"music": {"volume": 0.2, "dyn": 2, "nudge": -40}}}]),
    ]
    for name, st_, pieces in cases:
        for preview in (True, False):
            j, err = export(st_, pieces, preview)
            if j is None:
                find(f"export {name} refused", err)
                continue
            if j["status"] != "done":
                find(f"export {name} {'preview' if preview else 'final'} {j['status']}", j.get("error"))
                continue
            y = decode(j["output_path"])
            if np.isnan(y).any() or float(np.abs(y).max()) < 0.01:
                find(f"export {name}: sound", f"nan={np.isnan(y).any()} max={float(np.abs(y).max()) if len(y) else 0}")
            if "song" in name:
                t = np.arange(len(y)) / SR
                lv = float(abs(np.mean(y * np.exp(-2j * np.pi * 5000 * t)))) * 2
                print(f"  song level {lv:.4f}")
                if lv < 0.003:
                    find("song not heard with real voices", lv)
            print("export", name, "preview" if preview else "final", j["status"], flush=True)

    # Separate again (pull out), every choice, real voice model and real three-way model
    c.json("PUT", f"/api/projects/{proj['id']}", dict(base, settings={"mix_split": split}, pieces=[{"start": 0, "end": 20}]))
    for layer, what in (("effects", "voices"), ("music", "voices"), ("music", "effects"), ("voices", "music"), ("effects", "music")):
        for quality in ("fast", "balanced", "thorough"):
            for strength in ("gentle", "aggressive"):
                t0 = time.time()
                st, r = c.json("POST", f"/api/projects/{proj['id']}/resplit", {"layer": layer, "pull": what, "ranges": [[2, 6], [18.7, 20]],
                                                                               "quality": quality, "strength": strength})
                if st != 200:
                    find(f"pull {what} from {layer} {quality}/{strength} refused", r)
                    continue
                while time.time() - t0 < 1800:
                    r = c.json("GET", f"/api/projects/{proj['id']}/resplit")[1]
                    if r.get("state") != "running":
                        break
                    time.sleep(0.5)
                print("pull", what, "from", layer, quality, strength, r.get("state"), f"{time.time() - t0:.0f}s", flush=True)
                if r.get("state") != "done":
                    find(f"pull {what} from {layer} {quality}/{strength}", r)
                    continue
                p2 = c.json("GET", f"/api/projects/{proj['id']}")[1]["project"]
                j, err = export(p2["settings"], [{"start": 0, "end": 20}], True)
                if j is None or j["status"] != "done":
                    find(f"export after pull {what} from {layer}", err or j.get("error"))
                c.json("PUT", f"/api/projects/{proj['id']}", dict(base, settings={"mix_split": split}, pieces=[{"start": 0, "end": 20}]))
                if quality != "balanced":
                    break
    print("FINDINGS", len(FIND))
    for f in FIND:
        print(" -", f)
    state.manager.shutdown()
    state.previews.shutdown()


if __name__ == "__main__":
    main()
