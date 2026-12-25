# Benchmarks

## The rule (from the owner of this app)
**Every step must be as fast as it can be, and the quality must be the highest there is.** For every change that is meant to make
something faster:
1. Measure before and after, on a real film.
2. Compare the results of the two: the same edit, the same picture, the same sound. A change that makes a result worse does not
   go in, however fast it is. When a more exact way is also fast enough, the more exact way is used.
3. Add a test that keeps the two ways equal, and write the numbers here.
4. A quicker way that can fail (another engine, the graphics chip) always has the plain way behind it.

## 1.51.0: the story plan
"Night of the Living Dead" (two clips of 6:27) and "Tears of Steel" (4:00); Odd and Even of each. Without the plan / with it:

| | without | with |
|---|---|---|
| Remembered lines kept (3 in one clip) | Odd 0, Even 2 | Odd 3, Even 3 |
| Moments of the plot seen (6, 5 and 8 found) | 30 of 38 | 32 of 38 |
| Longest piece | 2.97 s | 2.91 s |
| Lines left in part | 0 | 0 |
| From the version's own sections | 67 to 85 % | 68 to 83 % |

* The words of four edits heard again by speech to text: 7 to 20 % differ with the micro cuts, 8 to 17 % with the pauses left in.
* Where the clips are in the plot: with the whole film lined up, both clips land within one sentence of the right place. By its own
  words and pictures alone one of three landed wrong, so a clip alone must be much surer, or it is only shown as a guess.
* A 4:00 or 3:30 clip gives 1:30 to 1:31, a 3:00 clip 1:11 to 1:17.
* Time: reading up 2 to 5 s once per movie; the plan 2 to 4 s a clip, and up to 45 s more the first time for the actors' photos. The word half of CLIP adds 65 MB to the app.

## 1.50.0: the method kept to the end
Measured on the finished edits (Odd and Even) of "Night of the Living Dead" (two parts of the 96 min film) and "Tears of Steel" (4 min).

| | 1.49.0 | 1.50.0 |
|---|---|---|
| Longest piece without a cut of ours | 62.8 s | 2.9 s |
| Share of the time in pieces over 2.5 s | 65 to 98 % | a few pieces of 2.5 to 2.9 s |
| Seconds from the version's own sections | 49 to 63 % (chance is 50 %) | 67 to 93 % |
| What Odd and Even share | 46 to 99 % | 9 to 35 % |
| Taken out by the 4th second | mostly put back again | 22 to 26 % |
| Lines left in part | 0 | 0 |
| Trying 20 starting points to the end | - | 4 to 6 s a clip |

Do the micro cuts hurt the words? The kept words of four edits, heard again by speech to text: 10 to 15 % differ with the micro cuts,
12 to 16 % with the same pauses left in. They do not.

## 1.49.0: a faster engine for the AI models, and more done side by side
2 processor threads, no graphics chip, "Night of the Living Dead" (96 min) and "Tears of Steel". Old = 1.48.0.

| step | old | new | the results |
|---|---|---|---|
| Separate voices, music, effects (120 s of sound) | 314 s | 143 s | no sample differs by more than 1 of 32,768 |
| Who is talking (240 s) | 53.6 s | 31.6 s | the same answer for every picture |
| Who is who (200 looks) | 21.5 s | 9.1 s | full-precision model: 2 of 38,781 pairs judged differently from the original, was 317 |
| Find faces (one picture) | 14.4 ms | 8.2 ms | 500 pictures, 373 faces, at most 0.0001 pixels apart |
| The whole movie at a glance (96 min) | 117.6 s | 74.5 s | every value equal |
| Listen (20 min) | 10.4 s | 5.9 s | every value equal |
| Hear what happens (20 min) | 8.6 s | 6.2 s | every value equal |
| **Edit automation, the whole 96 min film** (voices off) | 897 s | 691 s | the four finished edits are the same to the last number |

What was tried and not used: 16-bit sums (AMX) for splitting (4 times as fast, but only 34 dB from the exact answer); OpenVINO for
TransNetV2, Kim Vocal 2 and Real-ESRGAN on the processor (no faster) and for the 8-bit CLIP and MiniLM (other answers).

## Method
`tests/test_robustness.py::test_memory_stays_flat_with_many_cuts` runs `editforge edit` in a child process and samples the resident memory of the
whole process tree (Python + every FFmpeg) every 30 ms, keeping the peak (`PeakMemoryMonitor`, summed RSS, so shared pages are counted more than once - a conservative number).
To benchmark yourself: make a long source with `python tools/make_samples.py`, run `editforge edit script.txt -i long.mp4 --no-resume` and read "peak memory" in the summary line.

## Measured numbers (real runs, in the build sandbox ONLY)
Machine: 1 CPU, 4 GB RAM, FFmpeg 6.1.1 (libx264), software encoder, default `--max-memory 300`. Source: 120 s, H.264, 25 fps.

| source | cuts | output | peak memory (whole tree) | time |
|---|---|---|---|---|
| 640x360 | 6 | 7.2 s | 171 MB | 1.4 s |
| 640x360 | 48 | 57.6 s | 180 MB | 9.1 s |
| 1920x1080 | 6 | 7.2 s | 296 MB | 6.9 s |
| 1920x1080 | 48 | 57.6 s | 297 MB | 52.4 s |

Memory does not grow with the number of cuts. The automated test (640x360, 6 vs 40 cuts) asserts < 300 MB and "40 cuts within 40 MB of 6 cuts".
Before tuning, the same 1080p job measured about 403 MB; the fix was size-dependent x264 settings plus a measured memory model (`core/resources.py`).

## Loading (version 1.5.0, `python tools/bench_app.py film.mkv`)
Sandbox: 2 CPUs, Linux, FFmpeg from the system. Film: 5 min, 1920x1080 H.264 with 5.1 AC-3 sound in .mkv (500 MB). Not a Windows PC.

| step | 1.4.0 | 1.5.0 |
|---|---|---|
| server ready | 0.17 s | 0.18 s |
| first page with its scripts | 87 KB | 27 KB (gzip; then kept by the window) |
| add-on check | 0.19 s | 0.02 s |
| video facts, first time / again | 0.40 s / 0.16 s | 0.27 s / 0.002 s |
| new project / open / autosave | 0.21 / 0.07 / 0.08 s | 0.008 / 0.005 / 0.008 s |
| film plays with sound | 44 s (light copy) | 8 s (quick copy), light copy after 50 s |

The Windows self-test in GitHub Actions prints `TIME` lines (app start to server ready, each page, the add-on check).

## Splitting the sound (version 1.6.0)
Sandbox: 2 CPUs, Linux, onnxruntime on CPU, 44.1 kHz stereo. A 6-second chunk takes about 10 to 14 s (the GRU layers are 80% of it), so *Fast* mode
needs about 2 to 2.5 s of work per second of sound; *Best* about 2.6x more. A 14 s synthetic film split in 48 s through the app. Not measured on a Windows PC.
Quality check (synthetic film with known layers, exported): voices-only export matched the true voices at 0.96 correlation, music-only 0.99, effects-only 0.73.

## Not measured
* No comparison with the four older apps was run (they were not available here), so no speed-up claim is made.
* 4K output: the memory model predicts about 490 MB for one worker; this was not run.
* A 4-hour source was not run. Analysis is streamed and the renderer keeps no per-cut state in memory, but that is a design argument, not a measurement.
* Multi-core speed-up and hardware encoders could not be measured on a 1-CPU machine without a GPU.
