"""Where a clip is in a movie, by its sound (the landmark fingerprint)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from editforge.analysis import fingerprint as F
from editforge.core.ffmpeg import get_tools

SPEECH = Path(__file__).resolve().parent / "data" / "speech_silero.flac"


@pytest.fixture(scope="module")
def movie(tmp_path_factory):
    """60 s: 30 s of real speech, then noise music-like sound, so every part sounds different."""
    d = tmp_path_factory.mktemp("fp")
    out = d / "movie.wav"
    subprocess.run([get_tools().ffmpeg, "-v", "error", "-y", "-i", str(SPEECH), "-f", "lavfi", "-i",
                    "sine=frequency=330:duration=30,aformat=sample_fmts=fltp", "-f", "lavfi", "-i", "anoisesrc=d=30:c=pink:a=0.2",
                    "-filter_complex", "[1][2]amix=inputs=2,volume=2[m];[0]aresample=16000,aformat=channel_layouts=mono[s];"
                    "[m]aresample=16000,aformat=channel_layouts=mono[m2];[s][m2]concat=n=2:v=0:a=1[a]", "-map", "[a]", str(out)], check=True)
    return out


def edit_of(src, parts, out):
    chain = ";".join(f"[0:a]atrim={a}:{b},asetpts=PTS-STARTPTS[a{i}]" for i, (a, b) in enumerate(parts))
    joins = "".join(f"[a{i}]" for i in range(len(parts)))
    subprocess.run([get_tools().ffmpeg, "-v", "error", "-y", "-i", str(src), "-filter_complex",
                    f"{chain};{joins}concat=n={len(parts)}:v=0:a=1[o]", "-map", "[o]", "-c:a", "aac", str(out)], check=True)
    return out


def test_a_clip_is_found_where_it_came_from(movie, tmp_path):
    idx = F.Index.build(str(movie), tmp_path / "fp.npz")
    clip = edit_of(movie, [(7.0, 19.0)], tmp_path / "clip.m4a")
    spans = F.where(F.locate(idx, str(clip), window=2.0, hop=1.0))
    assert len(spans) == 1 and abs(spans[0][0] - 7.0) < 0.15 and abs(spans[0][1] - 19.0) < 0.4
    assert (tmp_path / "fp.npz").is_file()
    again = F.Index.build(str(movie), tmp_path / "fp.npz")                   # read back, not made again
    assert len(again.h) == len(idx.h)


def test_an_edit_of_several_parts_is_placed_part_by_part(movie, tmp_path):
    idx = F.Index.build(str(movie))
    parts = [(2.0, 6.0), (12.0, 15.0), (20.0, 27.0)]
    spans = F.where(F.locate(idx, str(edit_of(movie, parts, tmp_path / "e.m4a")), window=1.0, hop=0.5))
    assert len(spans) == 3
    for (a, b), (x, y) in zip(parts, spans):
        assert abs(a - x) < 0.4 and abs(b - y) < 0.4


def test_a_sound_from_elsewhere_is_not_found(movie, tmp_path):
    idx = F.Index.build(str(movie))
    other = tmp_path / "other.wav"
    subprocess.run([get_tools().ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=1234:duration=8", str(other)], check=True)
    assert F.locate(idx, str(other)) == []
