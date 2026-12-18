"""What is said: subtitles inside the movie, a subtitle file next to it, lines moved onto a clip, questions and answers."""

from __future__ import annotations

import subprocess

from editforge.analysis import words as W
from editforge.core.ffmpeg import get_tools

SRT = """1
00:00:01,000 --> 00:00:02,500
<i>Where is Riddick?</i>

2
00:00:03,000 --> 00:00:04,000
- He's gone.

3
00:00:10,000 --> 00:00:12,000
Riddick! Get down!
"""


def make_movie(tmp_path, with_subs=True):
    srt = tmp_path / "s.srt"
    srt.write_text(SRT, encoding="utf-8")
    out = tmp_path / "Movie.mkv"
    args = [get_tools().ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=160x90:r=10:d=14", "-f", "lavfi",
            "-i", "anullsrc=r=16000:cl=mono"]
    if with_subs:
        args += ["-i", str(srt), "-map", "0:v", "-map", "1:a", "-map", "2:s", "-c:s", "srt", "-metadata:s:s:0", "language=eng"]
    args += ["-t", "14", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(out)]
    subprocess.run(args, check=True)
    return out


def test_subtitles_inside_the_movie_are_read(tmp_path):
    movie = make_movie(tmp_path)
    lines = W.read_embedded(str(movie), tmp_path / "cache.json")
    assert [l.text for l in lines] == ["Where is Riddick?", "He's gone.", "Riddick! Get down!"]
    assert lines[0].question and abs(lines[0].start - 1.0) < 0.1          # (the test file's sound starts 0.064 s early)
    assert (tmp_path / "cache.json").is_file()                              # read once


def test_a_subtitle_file_next_to_the_video_is_read(tmp_path):
    movie = make_movie(tmp_path, with_subs=False)
    (tmp_path / "Movie.en.srt").write_text(SRT, encoding="utf-8")
    lines, how = W.get_lines(str(movie), 0, 14)
    assert how == "subtitle file" and len(lines) == 3


def test_a_made_clip_gets_the_movies_lines_on_its_own_clock(tmp_path):
    movie = make_movie(tmp_path)
    lines, how = W.get_lines(str(tmp_path / "missing-clip.mp4"), 0, 10, movie=str(movie), parts=[(9.0, 13.0), (0.5, 2.5)])
    assert how == "subtitles"
    assert [(round(l.start, 1), l.text) for l in lines] == [(1.1, "Riddick! Get down!"), (4.6, "Where is Riddick?")]


def test_speech_to_text_is_the_last_resort(tmp_path):
    from editforge.analysis.speech import Word
    movie = make_movie(tmp_path, with_subs=False)
    fake = lambda p, a, b: [Word("Who", 1.0, 1.2), Word("are", 1.2, 1.4), Word("you?", 1.4, 1.7), Word("Nobody.", 2.0, 2.5)]
    lines, how = W.get_lines(str(movie), 0, 14, whisper=fake)
    assert how == "speech to text" and [l.text for l in lines] == ["Who are you?", "Nobody."]


def test_questions_and_answers_and_story_names():
    lines = [W.Line(1, 2.5, "Where is Riddick?"), W.Line(3, 4, "He's gone."), W.Line(10, 12, "Riddick! Get down!")]
    assert W.exchanges(lines) == [(1, 4)]
    names = W.key_names("Riddick is stranded. The mercenaries hunt Riddick. Then Santana wants Riddick dead. Johns and Santana argue.")
    assert names[:2] == ["Riddick", "Santana"]
    assert W.weight(lines[2], names) > W.weight(W.Line(0, 1, "okay"), names)
