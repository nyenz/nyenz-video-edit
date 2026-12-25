# Changelog

## 1.51.0 — The app reads up on the movie, makes a story plan, and says why
**Automation**
* **It reads up on the movie by itself**, in Wikipedia, Wikidata, Wikiquote and the fan wikis (TVmaze for an episode): the plot, the
  main characters and their actors, the lines people remember. Free, no account; once per movie, then kept. What every place gave,
  or that it gave nothing or could not be reached, is shown.
* **The story plan**: where the clip is in the plot, who matters (faces matched with the actors' photos, which are only looked at and
  never saved), the moments and remembered lines that count more. When the app has the whole movie it lays all of it next to the plot
  to find the place. When it can only guess, it says so, asks you, and uses nothing of the guess until you say yes.
* **You can change the plan**: main or side characters, moments on or off, another place in the plot. While it waits for your choices,
  or later with Run again with these changes; the finished one stays as it is.
* Remembered lines and the plot's clearest moments are in every version, for a quarter of the length at most.
* **Why**: every piece has a job (opening, build-up, epic moment, clash, reaction, story, ending) and a reason, in Automation and on the
  Edit page when you press a piece. What was left out is named too.
* A movie nobody knows: judged by who is seen most, what is said and what happens, and the app says so.
* **Short clips reach the length**: a clip of 3:30 to 4:00 gives about 1:30. The best of what was left out comes back in, still
  nothing over 3 s. A shorter clip gives a shorter, tight short. The length to expect is told before you start, and what was done to
  reach it after.
* **Fewer good lines lost**: a line whose silent part was cut counted as broken and was left out as a whole. Now only what can be heard counts.
* A movie is also recognised when Wikipedia's search is busy.

## 1.50.0 — Automation keeps to your way of cutting, and Back goes where you were
**Automation, Edit: your method from the first cut to the last**
* The director is gone. It picked the edit again from the whole clip, so Odd and Even were mixed (about half of each came from the
  other one) and pieces ran on for up to a minute. Now the steps are: Odd / Even, extend only where needed, **too long**, joined
  again and every 4th second out, **too long** again, length. No later step may choose sections again.
* **Nothing runs on for more than 2.5 s, 3 at the very most**, also when the movie itself changes shot in between. Talk gets micro
  cuts in its pauses, never in a word; the rest gets a real cut, best on a shot change.
* **The best starting point**: 20 starts of the first section are tried to the very end, and the best is used for both versions.
* **The 4th second slides a little**, off a word or a hit and onto the weakest moment near it. A line is finished or left out as a
  whole, a question stays with its answer, and the version that holds most of a line gets it.
* The default length is 1:30 to 1:40. A clip that is too short gives a shorter short and says how much clip it needs; nothing is
  borrowed from the other version. "Marks out of 100" are gone: the last step says whether the rules were kept.

**Automation, Final**: the edit is put back together before it is tracked. Pieces of one shot are one scene, however many small cuts
are in it: the camera is planned once for each and goes on through a micro cut, and its brightness stays the same. Tracking in the
normal Final does the same. Captions go on over small cuts.
* **No lost lines in old or noisy films**: when splitting the sound loses more than a fifth of the talk, the movie's own sound is used,
  and the step says so. (A 1968 film: words heard wrongly in the finished short went from 46 to 29 %; the untouched film gives 25 %.)

**Everywhere**
* **Back returns to the page you came from, as you left it**: the same tab, scroll, moment and zoom, also from Odd to Even and back.
* **Back to Edit** on every Final. The Final stays; when its cuts differ you choose which ones to use. Sending it to Final again can
  put the new cuts in the same Final, with its sound, picture and song settings.
* **Play a scene** before you choose Must keep, Keep or Skip.
* Right-click, **Cut in a pattern**: keep half a second, cut 3 frames, again and again. Your own numbers stay until you change them.
* Right-click, **Remove micro pauses**: the tiny silences between words, every um and uh, and doubled words.

## 1.49.0 — A faster engine for the AI, with the same results or better
Every step was measured on real films before and after, and the results compared (numbers in BENCHMARKS.md).
* **Separating the voices is 2.2 times faster**, who is talking 1.7 times, who is who 2.4 times, finding faces 1.8 times. The
  heavy AI models now run on OpenVINO (Intel, free, inside the app); if it cannot run, the old engine does the work.
* **Your graphics chip can help** (Intel): the first time a heavy job starts, the app checks once, in a program of its own, if
  the chip is faster and gives the same answers. Only then is it used, and the step says so. If it ever fails, the processor
  goes on from there.
* **Who is who is more exact**: the full-precision face model replaces the 8-bit one.
* The whole movie at a glance, listening, naming sounds and looking at pictures do several things at a time: 1.4 to 2.4 times
  faster, every value the same.
* **Old and noisy films**: with the voices separated, the app listened to the voices alone to find who talks and where, and the
  splitter loses part of the talk of such films. Now it listens to both: in five minutes of a 1968 film it hears 167 s of talk
  instead of 82 s, and sees 74 s of talking faces instead of 55 s. A modern film stays as good or a little better.
* The app's own check also splits a sound and compares the two engines before every release.

## 1.48.0 — Faster everywhere, a director for Edit, and Automation makes the Final by itself
**Fixed first**
* **Speech to text did not work in the installed app.** A part it uses had changed; every file failed, and the app said "no
  words found" instead of showing the error. The sound now goes in directly, errors are shown, and every build really runs
  each AI reader once (also inside the installed app) before it is published.
* Undo steps made just before closing the page are kept. Clicks in the sound where two moments meet are gone (5 ms fades,
  only where the video really jumps). A Final or automation cut off by closing the app can be started again.
* Face following uses the newer face finder that is already in the app (YuNet); the old one is gone.

**Faster, same picture and sound**
* Tall videos with a blurred background: the picture work is about 4.8 times faster on 4K shorts, with the same picture
  (every mask shape is compared with the old way in the tests) and half the memory. It also uses all cores.
* Automation works from a small copy; shots are found in one pass; calm stretches are skipped by the shot AI (same cuts).
* "Who is talking" looks for faces on every third picture: about 3 times faster.
* Home and Activity no longer read every project from disk again and again.

**Automation, Edit** (22 to 24 steps, folded; open them to see what each found)
* The whole movie is seen at a glance first, so the best parts are chosen by picture as well as sound.
* Voices are separated first (can be switched off). Speech to text reads the whole sound and the voices alone, and keeps the
  surer one stretch by stretch: fewer word mistakes than either (0.22 against 0.29 and 0.30 on a real film).
* What the words mean: lines that carry the story weigh more than small talk (English). Who is who: main characters and what
  their faces show. Scenes are grouped by what they show, so a talk that cuts back and forth stays one scene.
* **The director** weighs the whole edit at once: whole sentences, questions with their answers, hits with their reaction, a
  strong start and end, no stutters. A second opinion marks both ways out of 100 and keeps the better one. Odd and Even are
  kept different. Cuts move to quiet moments and faces are held a moment after a line.

**Automation, Final** (new: its own tab; the normal Final page is not changed)
* Make Final on a version: tall picture, soft strip, a camera that holds still, pans or follows and cuts between speakers,
  captions, voices / music / effects balanced, your song with its strongest part (or yours), looped on the beat, cuts on the
  beat, loudness for YouTube, and a last look for black pictures, silence and wrong length.
* It makes a small preview and waits. Nothing is made in full quality until you press Approve.
* Final settings: your own defaults, several sets, or copied from one of your shorts. Lowering the song under voices is off
  until you switch it on.

## 1.47.0 — Four AI helpers inside the app: every cut, who is talking, what is on screen, sharpen
All four run on your computer from the app's own files (no internet, no outside service), each with a free licence
(MIT or BSD) listed in editforge/models/README.md.
* **Every cut** (TransNetV2, in "Find the scenes"): a network trained only to find where one shot ends finds soft cuts
  (fades, dissolves) and fast ones. It works together with the old finder: on a fast fight scene each caught real cuts
  the other missed (9 more found in the Riddick short), so both are used.
* **Who is talking** (new step; YuNet faces + LR-ASD): faces are followed and their lips matched to the sound. A face
  listening while someone else talks off screen counts as a reaction. In Final's automation the window follows the face
  that is talking.
* **See what is on screen** (new step; CLIP): one picture a shot says what kind of scene it is: a fight, a gunfight, an
  explosion, a chase, crying, laughing, a kiss, talking, a big view, an empty room, credits, a logo. Action and feeling
  raise a scene's importance; empty pictures lower it; **credits, studio logos and title cards are never used** (with
  the sentence said under them, so no line is cut).
* **Sharpen the picture** (Export, Off by default, slow): Real-ESRGAN puts back detail lost when a wide movie is
  enlarged to fill a tall short. Only the sharp strip is worked on; the normal video is always kept next to the
  "(sharp)" one, and if sharpening stops or fails you get the normal video with the reason shown.
* The viewer check counts a sentence as cut only when its words are cut (not the silence around them).

## 1.46.0 — Automation hears what happens, sees what moves, and cuts the dead air
Built on research: auto-editor's "first pass" (cut the dead space, keep a small margin around what happens), YAMNet
(Google's AudioSet sound classifier), optical flow (the camera's move is not action) and Murch's reaction shots.
* **Hear what happens** (new step): every half second the sound is named: speech, music, gunshots, explosions, crashes,
  hits, screams, laughter, crying, silence, room tone. A gunshot is a hit even when it is not loud; silence or wind
  alone is "nothing happens". The model (YAMNet, 7.5 MB, Apache 2.0) is inside the app: no internet needed.
* **See what moves** (new step): optical flow on a small copy of the picture, 6 times a second. The camera's own
  move is taken out, so a slow pan over an empty room is not "action", and a person moving in a still shot is.
* **Activity, every quarter second:** talk, named sounds, things moving, and reactions (a face, silent, right after a
  line: Murch's emotion) together say how much happens. Each scene's importance now uses it too.
* **Cut the dead air** (new step): where nothing happens for 0.8 s or more at the start or end of a shot, or for
  2.5 s in its middle, it goes, keeping 0.3 s before and 0.5 s after what happens. Never a word or a hit, never the
  first seconds of a scene (they show the place). A shot that is mostly still but has a live moment keeps that moment.
* When the length is filled, the removed seconds that come back are the ones where most happens.
* The editor's **Improve** menu uses the same hearing and seeing.

## 1.45.0 — Find a clip in its movie by its sound, Compare with my edit, Improve on selected sections
(1.44.0, below, comes in this update too.)
* **Where a clip is in its movie, by its sound:** the landmark fingerprint (the way Shazam finds a song, A. Wang 2003),
  written into the app. A clip from your computer that is cut from a movie you have in Clips is found in it, so that
  movie's subtitles are used for the clip. Each movie is fingerprinted once (kept for next time).
* **Compare with my edit** (on a finished automation): choose your own edit of the same clip or movie. Its sound shows
  which parts you kept; each version shows how alike it is (%), how many of your cuts it matched, and what you kept that
  it left out (and the other way round), with Open. This is how each new version of Automation can be measured
  against your own edits.
* **Improve** (Edit page, right-click on selected sections): **Make it make sense** (whole sentences and answers, hits
  with their run-up, no dead shots, no flashes), **Finish the words**, **Smooth it** (cuts on the shot changes, no
  flashes or glitches), **Tighten** (pauses and dead time out, every word stays), **Let it breathe** (reactions get a
  moment more), **Fit to…** (a number of seconds, with whole pieces only). Only the part around the selection is looked
  at; what is taken out stays as switched-off sections; Ctrl+Z undoes it.

## 1.44.0 — Automation reads what is said, sees who is on screen, asks you when unsure, and makes sense three times
Built on research: Walter Murch's Rule of Six (emotion 51 %, story 23 %, rhythm 10 %), highlight-detection studies
(loudness helps but is not enough; faces and sudden sound after quiet matter) and Shorts retention (most viewers who
leave do so in the first 3 seconds; the end should pay off the start).
* **Read what is said:** the lines of dialogue, from the subtitles inside the movie (most Blu-ray / WEB copies have
  them), or a subtitle file next to the movie (same name, .srt / .en.srt), or speech to text (the captions model on
  your computer). A clip made in the app uses its movie's subtitles, moved onto the clip. A sentence now ends where its
  line ends; a question and its answer are kept together (both or neither).
* **The story's names:** the Wikipedia plot of a recognised movie gives its people and things; lines that name them
  count more.
* **Find the people:** who is on screen, and close-ups (the person finder already in the app, once a second).
* **Scene importance** follows Murch: emotion (loudness, close-ups, hits), story (what is said, questions answered,
  story names), rhythm (motion). Each scene gets a suggestion with its reason: Must keep, Keep or Skip.
* **Your choices:** New automation has **Ask me about scenes: When not sure / Always / Never**. When asked, the run waits
  ("Needs you") and shows each scene with a picture, why, what is said, and Must keep / Keep / Skip; **Go on with these**
  or **Decide for me**. Must keep: always in (even past the length). Skip: never in, with any sentence crossing into it.
  Deciding alone, the app only skips what it is sure of (nothing happens at all); a quiet build-up stays.
* **Length plan:** before cutting, it says how much is worth keeping and what Odd / Even and every 4th second will leave.
* **Make sense, three times:** 1. right after Odd / Even (mends what the 2 s split broke: sentences, questions and
  answers, hits; adds your must-keeps, removes your skips); 2. after every 4th second (flow: dead shots, scene openings,
  flashes, shot changes); 3. the story: a weak start is cut so the first 3 seconds are strong, a weak end is cut, and the
  length is fitted.
* **Viewer check:** each version is checked for a line cut, a flash, a question without its answer, a hit without its
  reaction, a slow start, ending in the middle of a line, and the length; problems show on the version's button.
* **Lengths:** 1:00–1:20, 1:20–1:40, **1:30–1:50 (best, the default)**, 1:40–2:00, 2:00–2:20 (2:20 at most).
* **Recognising the movie is stricter:** the film's title must match the name looked for (a clip called "rid" is no
  longer taken for the film "Muen and Rid").

## 1.43.0 — Automation edits like an editor: it understands the scenes, makes the edit make sense, checks the flow
* **New stages** (in this order): Listen → **Recognise the movie** → Find the scenes → **Understand the scenes** →
  Odd / Even, every 4th second → **Make it make sense** → **Check the flow**.
* **Understand the scenes:** every clip is split into its shots, the shots into places (scenes), and it finds every whole
  sentence, every action hit (a gunshot, a punch, a crash: a sudden loud moment) and every dead shot (nobody talks, no
  hit, and the picture is black, or frozen and quiet). A quiet build-up where something still moves is *not* dead.
* **Make it make sense** (after the Odd / Even and every-4th-second cuts):
  - a sentence is kept whole or left out whole, never cut in the middle;
  - an action hit keeps the moment before it (the aim, the swing) and after it (the reaction);
  - dead shots go; a place that is used gets its opening shot back when the cuts had removed it, so you know where you are;
  - cut points move onto the real shot changes nearby; a flash of a shot (under half a second) at a cut goes, or, when a
    sentence or hit is in it, a little more of that shot is taken;
  - the length is fitted inside your range with whole pieces only (the least important go first); when it is too short,
    the best removed seconds (never dead ones) and whole sentences come back.
* **Check the flow:** each version is checked for sentences still cut, flashes and the length; what is left is shown.
* The removed seconds stay in the Edit page as switched-off sections, so you can put any back by hand.
* **Recognise the movie:** a run now shows what it recognised ("Recognised: Riddick (film)", from Wikipedia) or that it
  did not, and what it looked for. With your own clips it also tries the movie each made clip was cut from and the
  clips' names. **Give its name / Not this movie?** looks up the name you type; Run again then edits with it.
* Built from studying a hand-made short: none of its cuts falls inside a sentence, scenes open on a shot that shows the
  place, and action is cut fast with each hit kept whole.

## 1.42.1 — Stop anything in Activity; Automation has a trash (restore with its projects)
* **Activity: everything that works can be stopped.** "Finding scenes" now has **Stop** (before, only scenes for an
  Edit project could be stopped), and "Making a light copy" has **Pause** (the parts already made are kept; it carries
  on when you open that video again, and until then the original plays). Automations show in Activity too, with
  their step, percent, Stop, and a link to them.
* **Automation has a trash.** Delete moves a run to the trash of Automation *with the projects it made*; **Restore**
  brings both back. **Delete forever** removes the run; its projects then wait in the trash of Edit.
  A run that is still working is stopped first (you are asked).
* **Fixed:** a light copy that crashed in an unexpected way stayed "running" for ever; it now shows as failed.
* **Fixed (data safety):** Edit's "Empty trash" could delete projects of an automation that were not shown in that
  trash. It now only empties what it shows.
* Note: runs deleted in 1.41/1.42.0 are gone, but their projects are in the trash of **Edit**, where you can restore them.

## 1.42.0 — Automation: from your own clips, length ranges, the movie's type, faster scenes, exact progress
* **Start from your own clips.** New automation now asks: *A movie* or *My clips*. With My clips you tick clips you made
  in the app (Made clips) or add videos from your computer; each clip becomes one short, and the Edit steps run on it.
  Nothing is taken from a movie, so a wrong part is never chosen.
* **Length as a range** (0:45–1:00, 1:00–1:30, 1:30–2:00, 2:00–3:00): a short ends anywhere inside it, so good parts
  are not cut and dull ones are not kept only to reach an exact time.
* **The movie's type.** The title and year are read from the file name (Civil.War.2024.1080p... is "Civil War (2024)")
  and Wikipedia is asked what kind of film it is (free, no account). Action: motion and loud moments count more; drama
  and comedy: talking counts more; horror: sudden loud moments. Without internet (or when Wikipedia does not know it)
  the type is guessed from the sound, so a run never waits or fails because of the internet.
* **Scenes are found only in the best parts**, not in the whole movie: the movie is listened to first (seconds), the best
  candidate parts are chosen from that, and only those are looked at for scenes and motion. If the whole movie was
  already looked at before (Separate scenes), that is used at once. Every scene change used is put on its exact frame.
* **Exact progress:** one percent for the whole run, a bar, and the time left ("about 4 min left"); every step shows its
  own percent, and every step now moves (listening in 2-minute steps, scenes by the seconds read, editing per version).

## 1.41.1 — Automation no longer fails with 'Access is denied' on Windows
* **Fixed:** an automation could fail at "Find the scenes" with "[WinError 5] Access is denied". It saved its progress
  to a file every second while the Home page read that same file, and Windows does not let a file be replaced while
  it is being read. Runs now live in memory (the page reads them from there), and a progress save that is blocked is
  simply tried next time.
* **Every save in the app** now tries again for a moment when Windows says "Access is denied" (another part of the app
  or a virus scanner holding the file), instead of failing.

## 1.41.0 — Automation: shorts out of a movie, Clips and Edit done for you
* **New: Automation** (Home, between Final and Studio). Choose a movie, how many shorts and how long each, and press Start.
  The app then, by itself:
  1. listens to the whole movie (talking, loudness) and looks at how much the picture moves;
  2. finds the scenes (the same finder as Separate scenes);
  3. chooses the best parts (most talking, loud moments and action; never the end credits), each starting on a scene cut;
  4. makes a clip project for each part, its Odd and Even versions, removes every 4th second, then **makes it make
     sense**: removed seconds where someone talks or something big happens come back, dull seconds (nobody talks, quiet,
     still) go, sentences cut at an edge are finished, and each version is fitted to the length you chose (a short is
     left shorter rather than filled with dull parts); last, the scenes are separated.
* **Nothing is rendered.** Each short shows its Clip, Odd and Even buttons: open one, play it, change anything, then
  send it to Final as usual. The projects it made are kept under Automation, not in the Edit list.
* It goes on when you leave the page. Stop, Run again and Delete (its projects go to the trash of Edit) are on each one.
  A failed step is shown with its reason.
* Everything runs on your computer (the speech model already in the app): no outside service.
* Home: the five tabs fit in one row; Automation is in the left bar too.

## 1.40.7 — tracking that follows your choice, Finish the sentences, every cut on a beat
* **Tracking follows who you put the frame on.** Move the 9:16 frame onto someone, then Track: it follows that one (it
  used to jump to whoever stood out most, so it looked like a plain zoom). It never zooms more than you chose: only
  just enough to fill the frame. A drag after tracking stays as your own shift, also when you track again.
* **Tracking off for one section:** right-click it, "Tracking off for this section". Track every section then leaves it
  alone; "Track here again" turns it back on.
* **The frame can reach the edge of a wide video.** Its place was kept within 2, but a 9:16 frame on a 16:9 video needs
  2.16: near the edges the export showed a different part than the preview, and dragging stopped short.
* **Finish the sentences** (Edit, left: and right-click any section): sections cut while someone talks get just long
  enough to finish the sentence (at most 1, 2, 3 or 5 s), and can start where the sentence starts. A removed piece next
  to them gives way; a kept one never gets covered. Heard on this computer by Silero VAD (MIT, 2 MB, inside the app).
* **Cuts on the beat: "Every cut on a beat".** For quick cuts: each cut goes to its nearest beat, and a section shorter
  than a beat becomes one beat long, so two cuts never share a beat. "Gentle" is the old way (¼ s at most).

## 1.40.6 — deep test round
Found by a new tester that renders thousands of random projects (every setting, odd values on purpose) and checks every
file, a crawler that clicks every button, tab and menu, and a run with the real sound models. Fixed:
* **Fade in / fade out of the whole video stopped the export** when the fade was longer than the first piece or than the
  video. The fade now carries on smoothly across pieces.
* **A muted piece in a video with split sound (Voices / Music / Effects) stopped the export** ("unconnected output").
* **The last half second of split sound was silent** (FFmpeg can not jump into the end of a FLAC file), and a piece
  there could stop the export ("Invalid data"). Fixed for exports, the level checks and Separate again.
* **Out of memory** in 4K: long reversed pieces are made in short steps; a picture made much bigger in Frame (also while
  Tracking) only scales up the part that can be seen; a piece that still runs out of memory is made again on its own.
* **A few nearly black frames as a piece stopped the export** ("matches no streams").
* **A GIF with a speed ramp or a freeze came out shorter than planned** (its frames are now timed evenly).
* **Sound splitting could use about 6 GB of memory** (a Best split, then Separate again) and an 8 GB PC ran out. The
  sound models now give their memory back after every split: at most about 2 GB now.
* **A right-click menu sometimes did not open** when a list elsewhere was still gliding to the row you chose.
* **Scenes that arrived just after the Edit page opened cleared what you had chosen.**
* **A click after Show in folder, Try again and similar could fail** (the app left a request half read).
* **The Keys window (Clips page) was taller than a laptop screen**; every window now fits and scrolls inside.
* Windows build checks now also render 35 random projects with the app's own FFmpeg.

## 1.40.5 — the missing song, found
* **Fixed: a song was silent in previews and exports** (but played in the app) when two of its volume changes (going
  down under voices, parts, levelling) were less than half a millisecond apart. The volume formula then divided by
  zero, which made the whole song silent. Such tiny steps are now taken as a plain step. The same guard is on part
  fades, sound fades, text fades and tracking paths.

## 1.40.4
* **Songs are mixed from a clean copy**: each song is first turned into a plain lossless sound file (no cover picture,
  no tags, one sample rate), so songs from the internet that are not what their name says (an .mp3 that is really AAC
  or Opus, cover pictures, odd rates) go into previews and exports the same as in the player.
* **Export window shows the sound that goes in**: the video sound (and its split mix), every song with its loudness,
  and a note when a song is muted or Solo is on.
* **Finished exports say which song is in them** ("With song: …").
* **"Watch" on the finished message**: when an export or preview is done, one click plays it.
* **Clip file names no longer say the movie twice** ("Film (2019) - Clip 01" instead of
  "Film (2019)_Film (2019) - Clip 01").

## 1.40.3
* **Exports list scrolls again** (1.40.2 squeezed the cards so the list could not scroll and cards were cut).
* **Export shows what it is doing at once**: the button and a line in the window say "Saving your edit…", then
  "Checking the edit…" for long videos, then "Starting…"; the buttons can not be pressed again meanwhile.
* **A second export of the same project asks first** ("already exporting, start another?"), and pressing Export twice
  opens one window.
* One odd export record can no longer empty the Exports list.

## 1.40.2 — smoother exporting and removing
* **Exports panel no longer jumps**: a running export only changes its bar, percentage and message, so the list keeps its
  place, the bar moves smoothly and a click on Stop is never lost. The list also keeps its scroll place when it changes.
* **Time left counts down steadily**: it is worked out from how fast this export is really going, so it no longer starts
  at a few seconds and climbs when finished pieces are reused (Try again, export again). The bar no longer waits at 80 %
  while the quick joining step runs.
* **One click is one export**: a double click on Export (or the preview button) starts it once.
* **Removing**: the card closes smoothly and a message says it was removed; if it can not be removed (a project still
  uses that video) the card stays and the reason is shown. A removed card never comes back for a moment. Stop and
  Try again can not be pressed twice. On Home, moving several projects to the trash says how many really moved.

## 1.40.1
* **Studio has a Cut tab**: cut into equal pieces, cut at scene changes and keep or remove by a pattern, working on what
  is on the timeline now. Markers move up when a pattern takes pieces out.
* **Songs now show their wave** on their row of the timeline (as loud as they play), also while they are being read.

## 1.40.0 — Studio
* **Studio** (top bar, Home sidebar and its own Home tab, set apart from the three stages): open **any video, also one
  you finished before** (Exports → *Open in Studio*, or Made clips → *Open in Studio*), with every Final tool plus
  precision tools. Its exports go in the **Studio** tab of Exports.
* **Go to an exact time**: type `1:23.40`, `83.4` or a frame number like `2075f`, Enter goes there; the split button
  next to it splits at that time. `,` and `.` step one frame.
* **In / Out** (I and O): mark a part, then **Remove** takes it out and closes the gap (pieces are trimmed or split by
  themselves). Ctrl + Z brings it back.
* **Markers** (M, Shift + M for the next one): drawn on the ruler, a list to jump to, a note on each. They move with
  the video when a part before them is removed. Kept in the project.
* **J / K / L**: back 1 second, pause, play.
* **Colour looks** (every Final project too): Natural, Warm, Cool, Vivid, Muted, Film, Bright, B&W — one click, then
  fine-tune with the sliders. New **Warm or cool** slider.
* **New looks**: **Less grain** (cleans noisy night and phone video) and **Steady shaky** (calms a hand-held shot).

## 1.39.0 — tracking that works for 9:16 (and 4:5, 1:1)
* **Track every section** (Picture → Tracking, or *Make it 9:16 and track*): every section of a tall frame follows the
  most visible person or thing of its shots, by itself. The picture is zoomed to fill the frame, the view moves so the
  subject stays in the middle, and it never shows the picture's edge. When the subject leaves, it moves on to the next
  most visible one. Each shot (between scene changes) looks for its own subject and the view jumps at the cut instead of
  gliding across. Sections tracked by hand (Track something here…) are kept.
* **Choices**: Follow **Auto / People / Faces / Biggest thing**, Feel **Steady / Lively** (smoothed both ways, so it never
  trails behind), and **Space in front**.
* **It uses a detector of people and things** (YOLOX-S from OpenCV's model zoo, Apache-2.0; 36 MB, downloaded during
  setup or the first time). Before, tall shapes only looked for frontal faces and lost everyone else. What it finds is
  saved per video, so a second export does not look again.
* The quick shapes without a frame track too (Tall, the new **Portrait 4:5**, Square → *Tracking*), with a live preview
  in the player, and a section's own Track now works in them (it was left out before).
* Plain tall or square crops no longer run face detection for nothing.

## 1.38.0 — Back, going on after a power cut, faster scene finding, titles by themselves
* **Back** (next to Undo, and in every right-click menu): go back on one kind of change — Cuts, Loudness, Level and
  fades, Shape the sound, Songs, Volume lines, Groups, Words, Picture, Export and more — up to **5 steps each**. Only
  that kind comes back; everything you did since stays. The list is kept with the project, so it is still there after
  the app (or the computer) is closed.
* **Goes on after a power cut or a closed app**:
  * scene finding in a long video is done in parts of 5 minutes, each kept as it is done, and goes on from the last part;
  * the light copy for smooth playback of a long video is made in parts of 2 minutes, kept the same way;
  * exports that were stopped start again by themselves, reusing every piece that was already finished.
* **Scene finding about 40 % faster**: the scene model now uses every processor core (it used only half).
* **Titles by themselves**: a new project or clip set is named from the file name, cleaned up
  (`my_holiday-video.final.1080p` becomes *My holiday video*); exports take that name.

## 1.37.0 — Separate again: choose what to pull out
* **Separate again now asks what to pull out**: on Music you pull out **voices** or **effects**, on Effects **voices** or
  **music**, on Voices **music** or **effects**. What is pulled out **joins its own track** (no extra track any more),
  and the chosen track keeps the rest. The two always add up to what was there.
* **Voices use a model made only for voices** (Kim Vocal 2, from Ultimate Vocal Remover's public models), much more
  thorough than the first split's three-way model. It is downloaded during setup (67 MB), or the first time it is needed.
* **Quality**: Fast, Balanced (each moment heard twice, which takes out the model's own noise) or Thorough. **Strength**:
  Gentle, or Aggressive (goes over what is left once more).
* **After it**: listen to what was taken out, go **back to the version before** (it is kept), or go **again, stronger**.
  It is also in the right-click menu (Separate again → Pull out …).

## 1.36.0 — Level, Find problems, quick fixes, song tools, Made for
* **Level** (was Even out) has four strengths, **Light, Medium, Strong, Max**, and **Custom**: how fast it reacts, how far
  it may lift quiet moments (+3 to +24 dB) and lower loud ones (−6 to −36 dB). It works on any part, group, section, song
  or whole track. **A/B** lets you hear it without Level for a moment. Quiet pauses are never pulled up (no hiss).
* **Find problems** (was Sound check) lists everything that is **too loud, too quiet, silent, noisy or clipped**, in
  small tabs. Click one to go there, **Fix** it, or **Fix all**: Level for loudness, Clean for noise, a little lower and
  Level for clipped spots. Silent stretches can be removed. All show in colour on the Loudness strip.
* **Quick fixes**: **Make voice clear** (low cut, Clear voice, light cleaning, gentle Dynamics, Level on the voices) and
  **Remove silence** (takes the pauses out of the video; you choose how quiet, how long, and how much to keep around
  the words).
* **Song tools**: **Ends with the video** (the song's own ending lands at the video's end) and **Cuts on the beat**
  (every cut between sections moves by at most a quarter second onto a beat).
* **Made for** in Export: YouTube, TikTok, Instagram (−14 LUFS), Podcast (−16) or TV (−23). The finished video is set
  to that level.

## 1.35.0 — parts, groups, volume lines, sub-menus
* **Shape the sound** of any part, group, section or song, in one small card with tabs: **Tone** (Clear voice, Cut
  bass, Bright, Warm, Phone), **Cuts** (low cut against rumble and wind, high cut against hiss), **Dynamics** (gentle or
  strong: peaks down, fuller sound), **Clean** (noise removal) and **Timing** (move the sound a few milliseconds later or
  earlier to fix lip sync). It works on one part only, a group, a whole track or a whole song. You hear it in the player
  (Clean only in the export and the Quick preview file) and it is in the finished video.
* **Volume lines**: on any sound track or song, add dots and drag them up or down to set the loudness at exact moments
  (100 % in the middle, 200 % at the top). Double-click the line for a dot, right-click a dot to remove it, or use
  **Dip here** for a quick 2-second dip.
* **Groups grow**: add more parts to a group later (**Group → Add to 'Group A'**), or take parts out. A part is in one
  group at a time; choosing a group and changing it changes all its parts.
* **Choose parts** by loudness (all loud, all quiet, all silent), **the opposite**, or **by time** (0:10 - 0:25), on
  split tracks and on the plain sound.
* **Right-click menus have sub-menus** (Loudness, Tone, Cuts, Dynamics, Clean, Group, Choose, Volume line), so they
  stay short. The plain Sound track has its own right-click menu now.

## 1.34.0 — every track: Mute, Solo, Lock; loudness to 500 %; Exports in tabs
* **Loudness goes up to 500 %** on every sound: sections, the video's own sound, Voices / Music / Effects and every
  song. It still starts at 100 %. A soft limiter keeps very loud settings clean instead of crackling, in the player and
  in the finished video.
* **Mute, Solo and Lock on every sound track**: the video's own *Sound* track and each split track (Voices, Music,
  Effects, Found again) now have Mute and Solo next to their lock, the same as songs. Mute keeps the track's loudness,
  so unmuting brings it back as it was. Solo is only for listening. A locked track cannot be muted by mistake.
* **Exports has tabs**: Finals, Clips and Previews (Studio later) never show at once. The newest is on top, and what is
  being made comes first. Opening Exports after an export goes straight to its tab; otherwise the last tab you used.
  Find by name, **Rename**, and **Show in folder** for each file.

## 1.33.0 — no quality lost on the way
* **Clips are made almost lossless** (they are edited and made again later, so nothing is lost twice). A clip set to a
  smaller file keeps that.
* **Graphics-card encoding at its best settings** (NVIDIA, Intel, AMD, Apple): the slowest, finest settings and a finer
  quality number, so it looks the same as the software encoder. If a card cannot do them, the software encoder is used.
* **Colours kept**: the finished file says which colours it uses, the same as the original, so players and YouTube
  show them the same.
* **HDR videos (phones) are turned into normal colours** instead of looking grey and washed out.
* **Sound at 320 kbps** in finished videos (was 192), and *Combine* keeps its best quality finer too.

## 1.32.0
* **Solo is only for listening now**: a Solo left on never takes sound out of an export or a Quick preview any more (that
  is why a preview could have only the song). While Solo is on, the player shows **Solo on / Hear all**.
* **Hear the Overall loudness right away**: picking a step in Export plays the video in the player at that loudness, and
  **Listen** plays or stops it. Nothing is made until you press Export (or *Quick preview file*).
* **Full screen in Exports fixed**: the controls stay on screen, Esc leaves it, double-click goes in and out, and the
  list no longer restarts a video you are watching (or throws it out of full screen) while other things update.
* **Fit the whole video** has its own icon now, so it is not mistaken for full screen.
* Esc closes the Export window. The player's controls, the top bar and the Clips page no longer run off the edge or
  wrap on smaller windows.

## 1.31.0
* **Go down under several tracks at once, each with its own level**: a song (or a split track) can now go down under
  Voices, Music and Effects together, for example to 30 % while people talk and to 10 % under effects. Each track has its
  own switch and slider; where two are heard at once, the lower level counts. Older projects keep what they had.
* **Edit the song on its track, like CapCut**:
  * drag a part to move it (its sound goes with it; where it was becomes a silent gap; what it lands on is covered);
  * drag the edge of a part to move the cut (both parts keep their sound in place);
  * **Shift + Delete** (or *Delete, close gap*) takes parts out of the song and moves the rest up; **Delete** leaves a gap;
  * *This part plays the song from*: choose which bit of the song a part plays, without moving it.
* **Even out / Auto level is much stronger**, everywhere it is used (song Auto level, Even out on parts and on split
  tracks): Strong now brings every moment to the usual level, quickly; Gentle does most of the way. Sudden loud bursts
  (shots, shouts, doors) are caught within a tenth of a second. Silence and hiss are still never pulled up.

## 1.30.0
* **Overall loudness** (Export, just before the final video or the Quick preview): seven steps for how loud the whole
  video is. It starts in the middle (**Standard**, the YouTube standard, -14 LUFS); **-1 / -2 / -3** are each 1.5 dB
  quieter and **+1 / +2 / +3** each 1.5 dB louder. Peaks still never go over the limit. The choice is saved with the
  project, and the finished video says whether it came out as you chose.

## 1.29.0
* **A neural scene finder**: TransNetV2, a network trained only to find where one shot ends and the next begins (hard
  cuts, dissolves and fades). It looks at every frame of the video and works together with the old finder: each checks
  the other, so more real scene changes are found and fewer false ones (a flash, a hand in front of the lens, a dip to
  black, a quick move). Hard cuts still land on their exact frame.
* It reads the video only once (the same pass as before) and runs while the video is read.
* **Find scene changes in this section** uses it too, with a lower bar, so softer changes inside a section are found.
* Videos you already opened are looked at again once, with the new finder.
* The model (31 MB) is downloaded once by setup or the update. Until it is there, the old finder is used.

## 1.28.0
* **Zoom in 10 times further**: all the way in, every frame of the video is its own exact picture on the timeline, and
  the ruler shows every frame (with its number). Cut on the exact frame you want (S).
* **Scene changes on the ruler**: small yellow marks show where the scenes change; click one to go there, or press
  **[** and **]** to jump to the previous / next one.
* **Right-click a section**:
  * **Find scene changes in this section**: looks much harder inside that section and cuts it at every scene change it
    finds, each on its exact frame (each part becomes its own scene).
  * **Cut on the exact picture change near here**: finds the exact frame where the picture changes and cuts there.
* **Track** (Final, with a frame such as 9:16): right-click a section, **Track something here…**, drag a box around a
  face, a person or a car. The picture then moves with it, so it stays where you saw it, and never so far that the
  picture's edge shows. **Left–right** (the default) or **Left–right and up–down**; **Track again** / **Stop tracking** on
  the right. Dragging the picture still works: it keeps tracking from the new place.
* **A professional tracker**: VitTrack, a neural tracker (a small vision transformer, shipped inside the app, no download).
  Every frame (25 a second) it finds the thing again from how it looks, also when it turns, grows or shrinks, or gets
  darker. When it is covered or leaves the picture, the position keeps moving the way it moved, the thing is searched
  for at several sizes near where it should be and in the whole frame, and tracking starts again the moment it is back.
  Single-frame jumps are removed. (Tested: a thing that changes size and is fully covered for half a second is found
  again within a few pixels.)

## 1.27.0
* **Fixed: "Found again" was not in the exported video.** Every split track is in the export now, also what Separate
  again found.
* **Separate again is much stronger**: it uses the best setting and goes over the chosen parts twice, so less is missed.
* **What it finds is sorted**: voices go to **Voices found again**, music to **Music found again**, effects to **Effects
  found again**, each its own track with loudness, mute, lock, Even out and Go down. So voices hiding in Effects (or in
  Music) end up as voices. Works on Voices, Music and Effects parts.

## 1.26.0
* **Clean up** (Home, left side, with a count): a list of what you most likely do not need any more, so storage stays free
  and nothing is removed by mistake:
  * a movie whose clips are all made (the clips stay in Made clips),
  * a video whose Odd and Even are both exported (its Edit and Final projects go to the Trash, and its clip file can go;
    the finished videos always stay),
  * older exports of the same project, leftover quick previews, and older clip files nobody uses.
  Nothing is removed until you press **Clear**; **Keep** stops a suggestion.
* **Exports are grouped**: Working now, Finished videos, Clips and Quick previews, each with its own header (quick
  each one can be closed).

## 1.25.0
* **4K export by default**: the export dialog has **Picture size**: 4K (the default), 1440p, 1080p or "As the video". With
  4K + Best quality YouTube streams your video at its highest quality, also to people watching in 1080p. Clips in stage 1
  keep the movie's own size.
* **Sound starts right**: after a split, Music (from the video) is 50 %, Voices 100 % (kept even), Effects 80 %.
  A song you add starts near 20 % (set from its own loudness), goes down to 35 % while people talk, and fades in and out
  over 3 s.
* "Go down while…" starts at 35 % for every track.
* Checked: a louder Effects part does reach the export, and Separate again works on Effects parts (what it finds goes to
  "Found again").

## 1.24.0
* **Follow**: while the video plays, the timeline moves along so the red line always stays in view (it turns a page when
  the line reaches the right edge, like CapCut). The **Follow** button next to the zoom switches it off or on; the app remembers.

## 1.23.0
* **Cleaner**: the "More" menu (Combine, Advanced) is gone. A **Back** button sits at the top left of every page (Alt + Left arrow).
* **Home, one folder per video**: the original, Odd and Even sit together in their video's folder (Edit and Final). Each
  card shows its level: steps 1 2 3 and Final, and what comes next. Folders open and close.
* **Edit, no step twice**: step 1 and step 2 cannot be done a second time, the step to do now is lit, and sending to
  Final a second time opens the same Final project instead of making a copy.
* **Final on Home**: each project is followed by its newest finished video; older exports of the same project are tucked
  behind "Show older".
* **No leftover videos**: quick previews replace each other, and the Sound check deletes its quick version when done.
* **Sound starts right by itself**: after a split, Voices 100 % (kept even), Music 100 %, Effects 80 %. A song you add
  starts near 20 %, set from how loud the song really is, and goes down while people talk.
* **Song starts at**: choose where in the song it begins (type 1:05, or "From here").
* **Go down while…** for every track: your song, Voices, Music, Effects. Each has its own loudness and you choose which
  track it goes down under.
* **Level meter** next to the play buttons: green is right, yellow quiet, red too loud (an estimate of YouTube's level).
* **Captions**: an Auto switch (off to start) and a Height slider with a guide line in the viewer.
* The split explanation is short now.

## 1.22.0
* **Even out** (what most people expect from "normalise"): loud moments go down, quiet moments go up, slowly, so nothing
  distorts, and the parts that are fine are left exactly as they are. **Off / Gentle / Strong**, for:
  * chosen parts of the split tracks (Voices, Music, Effects, Found again),
  * chosen video sections (their own sound, when it is not split),
  * chosen music parts, and **Auto level** for a whole song (on by itself for music you add).
  Also in the right-click menus. A green line on a track part shows it is evened out.
* **Gentle fades**: fade in / fade out (0 to 10 s) for chosen parts of every sound track and video section, and
  "Song fades in / out" for a whole music track. Right-click: "Gentle fade in and out (1 s)".
* **"Normalise" is now called "Same loudness"** (each chosen part up or down as a whole) and **"Keep balance"** (all of
  them by the same amount).
* **Sound check** (Sound panel): makes a quick version of the mix, measures it like YouTube does and shows a **Loudness**
  strip under the tracks: green is right, red too loud, yellow too quiet, with the -14 LUFS line. One button evens out the
  problem spots.
* Loudness sliders move in **1 %** steps.

## 1.21.0
* **Your own music track works like the video now** (Final): click a part of the music track to choose it (Ctrl / Shift for more).
  * **S** cuts the music at the playhead (only the music, the video stays as it is). **Delete** mutes the chosen parts.
  * Each part has its own loudness (up to 200 %), **Normalise** / **Normalise together**, **Join**, and a lock for the track.
  * Right-click a part for all of it.
* **Music goes down while people talk**: switch on **Go down while people talk** (choose a music part). The music goes down
  gradually before each voice and comes back up after. **Music while they talk** sets how low (30 % to start).
  The voices come from the split Voices track (best), or are guessed from the plain sound. Blue dips on the music track show where.
* **YouTube loudness done properly**: every export gets one steady change to -14 LUFS plus a peak limiter. Before, FFmpeg
  often evened the loudness out bit by bit, which could undo quiet and loud moments you made on purpose.
* **Separate again is clear now**: what it takes out of the chosen parts goes to a new track, **Found again (from Music)**, under
  the others, where you can hear it, turn it up or down, mute or lock it.
* **Edit: no more doing a step twice**: the step bar keeps its ticks (step 2 stays ticked after scenes), each version on the
  left and each card on Home shows small **1 2 3** ticks, and pressing a step that is already done asks first.

## 1.20.0
* **Scroll the tracks with the mouse wheel**: over the timeline the wheel moves the tracks up and down when they do not all fit
  (**Shift** + wheel goes left/right, **Ctrl** + wheel zooms).
* **Lock one sound track**: Voices, Music and Effects each have their own lock. A locked track cannot be changed; the others still can.
* **Normalise**: choose parts (or a whole track) and press **Normalise** — each part is set to a steady loudness.
  **Normalise together** keeps their balance and moves them as one. Never louder than 200 %, never clipping.
* **Groups**: choose parts, press **Group these parts** and give it a name. Click the group's name to choose all its parts again;
  **Lock** a group so nothing changes it. Grouped parts get a colour line.
* **Separate again**: when a Music part still has a voice in it, choose those parts and press **Separate again**.
  Only those parts are split once more; what is found is moved to the right tracks. You can undo it.
* **Loudness goes up to 200 %**.

## 1.19.0
* **The split sound is on the timeline** (Final): after Split, **Voices**, **Music** and **Effects** each get their own track under the
  video, with their waveforms.
  * Click a part (it lines up with a video section), **Ctrl + click** for more, **Shift + click** for all in between.
  * Click a track's name for the **whole track**; **Ctrl + click** a second name to choose two tracks together (e.g. Voices + Music).
  * The right side then has **Loudness** and **Mute** for exactly what you chose, **Full loudness** and **Split**.
    **Delete** mutes the chosen parts (it never removes video). Right-click for more.
  * Cut it yourself: **S** splits at the playhead (the video section is cut there too, so they stay lined up).
  * The export and the live sound use each part's own loudness. The sound lock covers these tracks.
* **Different values show as empty boxes**: with several sections chosen (e.g. Ctrl + A), X / Y / Size / Turn stay empty ("—")
  when they differ. Typing a value gives it to all of them and leaves their other values alone (moving no longer copies all four).
* **A new shape starts ready**: choosing 9:16 the first time sets the size to 260 % and soft edges to 17 % (other shapes: soft
  edges 17 %). Blur stays at 50 %.

## 1.18.0
* **Positions work like CapCut.** The "Position for" switch is gone. Press on the picture and drag: only the section showing
  moves (it is chosen by the press, no need to go to the timeline). Ctrl + A on the timeline chooses all sections to move them together.
  Typed X / Y / Size / Turn go to the chosen sections.
* **Reset position**: X = 0, Y = 0, not turned (the size stays), for the section showing or all chosen ones.
* **Lock a track** when you are done with it (lock next to Video and Sound in Final, and on the timeline bar in Edit).
  * Locked video: its sections cannot be trimmed, moved, split, sped up, duplicated or removed. Their positions on the picture
    can still be changed.
  * Locked sound: loudness, mute and the music layers cannot be changed.
  * The lock is saved with the project.

## 1.17.1
* **Click the picture to choose what is showing.** A click on the video picture chooses the section playing there (in Scenes: the
  whole scene) on Edit and Final, and the clip playing there on the Clips page. The playhead stays where it is.
  **Ctrl + click** adds it to the chosen ones. In Final → Picture, the press chooses the section first, so a drag moves that one;
  a click there no longer starts playing.

## 1.17.0
* **Each section can have its own position** (Final → Picture). "Position for: **Whole video** / **Chosen sections**".
  * Click a section (Ctrl + click for more, **Ctrl + A** for all), choose Chosen sections, then drag on the viewer or type numbers.
  * New number boxes: **X** and **Y** in pixels of the finished video (0 = middle), **Size** in %, **Turn** in degrees. Typing a number
    sets it on every chosen section at once.
  * When the playhead is on a section with its own position, the panel says so (Change it / Use the whole video's).
  * The export uses each section's own position.
* **Soft edges for the video layer** (no mask needed): its border fades into the background layer, so no hard line is left.
  The mask's own softness is now called "Soft mask edges".
* **Preview** (top bar, or key **P**): the finished video plays in the full window, live, with the frame, words and music,
  without rendering. Esc closes it. "Make a preview file" makes a small quick file if you want one.
* **The sound track under the video** in Edit and Final: a waveform under every section that moves, speeds up, mutes and
  turns around with it.
* Fixed: the edge distances on the viewer showed minus numbers when the picture was bigger than the frame; those are hidden now.
* Fixed: typing in the Picture panel's boxes could draw the panel twice.

## 1.16.0
* **Work on several projects at once.** Slow work goes on in the background while you open other projects:
  * **Activity** (top right, on every page) lists everything the app is working on, each with its own bar and time left:
    separating scenes, making clips, exporting, light copies, splitting sound. Click one to open its project; **Stop** stops it.
    A message tells you when something is finished, with an **Open** button.
  * Home cards show the bar too ("Separating scenes 45%", "Waiting · 2 in line", "9 scenes separated").
* **Separate scenes in many projects at once:** on Home, hold **Ctrl** and click Edit projects (Shift + click: all in between,
  Ctrl + A: all), then **Separate scenes** in the bar at the bottom (or right-click). They wait in line and are done one after another.
  * The result is put into each project even when its page is closed (and also after the app is closed and opened again).
  * Undo on the Edit page still brings back the cut from before.
* **Separating scenes is quicker:** every picture is read once (the exact frame of each cut no longer needs a second look, which
  took a quarter of a second for every cut), and when a light copy exists it is read instead of the full movie (about 3× quicker).
* **Edit whole scenes on the timeline:** after Separate scenes, a click chooses a whole scene (labelled Scene 1, 2, …).
  * **Ctrl + click** more scenes, **Shift + click** all in between. **Combine** (Ctrl + J) makes them one scene, **Delete** removes them,
    **drag** to move them, **Split** (S) starts a new scene at the playhead, **Duplicate** (Ctrl + D). Right-click for all of it.
  * Switch **Scenes / Sections** on the timeline bar to choose single sections again.

## 1.15.2
* **Deleting a project now frees its space at once.** When you delete a project for good (Trash → Delete forever, or Empty trash)
  and no other project uses that movie, the app's own copies of it are deleted right away: the light copy (often GBs for a long movie),
  the small pictures, and a sent-in copy. Before, they stayed up to a month. A message says how much was freed.
  * Your own movie file is never touched (it is only linked). Made clips stay in Made clips.

## 1.15.1
* **Cut before, Cut after and Split work the way you expect.** A click on a clip on the timeline now puts the playhead where you
  clicked (it jumped to the start of the clip, so there was nothing to cut). Then press the button or Q / W / S.
  Keys also kept doing nothing after you had clicked a button; fixed.
* **Choose more than one clip:** hold **Ctrl** and click clips (in the list or on the timeline); **Shift** + click chooses all in between;
  **Ctrl + A** chooses all. The right side then shows the chosen clips with **Combine into one clip** (Ctrl + J), **Delete** and **Clear choice**.
  Right-click works on them too.
* **Clips never lie on top of each other on the timeline.** Clips that use the same minutes of the movie get their own row.
* **Short names:** the list and the timeline show "Clip 02" instead of the whole movie file name (the full name stays on the made file).

## 1.15.0
* **Made clips have their own place.** Home → Clips now has two tabs: **Clip projects** and **Made clips** (also in the left menu).
  * Every clip you made is there, with a tag: **In use** (an Edit or Final project uses it) or **Not used**. Filter with All / In use / Not used.
  * You can now delete a big Stage 1 project after its clips are made: the clips stay in Made clips, and Edit and Final projects that
    use them keep working.
  * A clip that a project uses cannot be removed by accident (also not from Exports): the app says which project uses it.
  * Right-click a made clip: Watch, New edit project from it, Open the project that uses it, Save a copy, Remove.
* **Cut before / Cut after** (like CapCut's delete left / right): removes what comes before or after the playhead in the clip under it.
  Buttons on the timeline bar and on the right, keys **Q** and **W**. In Stage 1, Edit and Final.
* **Better with the mouse everywhere.**
  * **Right-click menus** on clips, parts, scenes, the marked part, the empty timeline, the picture, project cards, sections,
    words and music layers. Each menu shows its key. Esc or a click outside closes it.
  * Stage 1: **drag a clip** on the timeline to move it to another place in the movie (it keeps its length). **Drag clips and parts**
    in the lists to change their order. Double-click a clip on the timeline to play it.

## 1.14.0
* **Each stage has its own screen now** (before, Edit and Final were the same screen with different buttons).
  * **Clips (1):** marking sits right under the video: **Start**, **End**, the two times, **Add as new clip**. The right side is the
    chosen clip with everything you can do to it on one page (longer / shorter, split, cut out, join, duplicate). No tabs.
  * **Edit (2):** the steps run across the top in order: **1 Odd / Even versions → 2 Remove every 4th second → 3 Separate scenes →
    Send to Final**. Each step shows when it is done (for example "75 seconds taken out", "9 scenes"). The versions of the clip are cards
    on the left (click one to work on it). Click a section and the right side has **Start earlier / End later / Start later / End sooner**
    (0.1, 0.5 or 1 s), never over the next section. Cut and Pattern wait in dropdowns on the left.
  * **Final (3):** three tabs on the left: **Sound** (Loudness always on, Remove noise, Split the sound, your music layers),
    **Picture** (shape, blurred background, size and position, mask, transitions) and **Text**. The right side is the chosen piece.
    The timeline has track names, and every music layer has its own row with **mute** and **solo**.
  * The top bar shows the three stages in order (1 Clips, 2 Edit, 3 Final); Combine and Advanced are under **More**.
* **No more freezing.**
  * The timelines asked for hundreds of small pictures at once, and every button had to wait behind them (17 seconds for
    "Remove every 4th" on a 10-minute clip). Now at most three pictures load at a time and buttons answer at once (0.3 seconds).
  * The small pictures are now made in the same pass as the smooth-playback copy, one per second, so they appear quickly.
  * Background work (the smooth-playback copy and the pictures) runs at low priority, so the app and the computer stay quick.
  * The live blurred background in Final cost about 64 ms per frame (the page stuttered while playing). Now about 10 ms.
## 1.13.0
* **Updates are one click and easy to see.** The top bar always shows your version. When a newer one is out, the button turns blue
  and says **Update to x.y.z**, and a message says so once. Click it, then **Update now**: it downloads and checks the update,
  waits until no video is being made, then the app closes, updates and opens again by itself. No downloading or unzipping by hand.
  * Click the version any time to check right away. The app also checks each time it starts and every few hours while it is open.
  * If an AI model is missing, the update gets it too, with the same progress bar.
* Fixed: after an update the app could open **two** windows. Now it opens once.
* Fixed: if the update could not start, the window kept saying "Updating" forever. Now it says what went wrong, and the app stays open.
## 1.12.0
* **Setup now downloads the AI models, so nothing downloads later.** When you install Nyenz Edit, setup gets the
  **sound-splitting model** (76 MB) and the **captions model** (Whisper base, about 148 MB), checks the size and the SHA-256
  fingerprint of every file, and puts them in place. The scene finder needs no model file.
  * A model that is already there is not downloaded again, so updates are quick.
  * An automatic update from an older version gets the missing models too.
  * If there is no internet at setup, Nyenz Edit still installs and gets the model the first time you use it, as before.
  * Captions use the downloaded model, so the first caption run no longer waits for a download.
## 1.11.0
* **Final stage: sound.** The Final page has real sound tools now.
  * **Remove noise**, **Split the sound** (Voices, Music, Effects) and **Fix loudness** in the Sound tab.
  * **Your own music layers** (Audio tab): add as many as you like (up to 8). Each has its own volume, mute and solo.
    Music never lowers itself under the voice; you set the levels.
  * **YouTube loudness, always.** The finished mix (your video's sound plus every music layer) is set last to **-14 LUFS**
    with a true peak under **-1 dB**, so it is never too loud or too quiet. The viewer shows a live meter, and after the export the
    **measured** number is shown on the finished video (Home, Exports) with a clear OK / not OK.
  * **Honest sound split.** After splitting, the page says how clean the split really is (how much of one layer still leaks into the others) instead of promising perfect.
* **Final stage: picture (like CapCut).**
  * **Move, resize and turn the picture with the mouse** in the viewer: drag it to move, drag a square corner to resize,
    drag the round knob to turn. It snaps to the middle and the edges with dashed guide lines, and turns snap at 0, 45 and 90 degrees.
  * **Grid and edge distances:** a switch shows a grid and how far the picture is from each edge, in pixels of the finished video.
  * **Masks can turn,** and you can drag, resize and turn the mask on the viewer too (choose **Mask** under *Drag on the viewer*).
  * **Seamless soft edges.** The sharp picture on top of the blurred picture now fades out where it stops, so no thin line is left.
    The viewer and the export draw the same thing.

## 1.10.0
* **Edit stage (stage 2) with three buttons.** Open a clip in **Edit** and use the **Sections** tab. Nothing is made (rendered) in this stage.
  1. **Make Odd and Even versions:** cuts the clip into 2 second sections and makes two versions, named from the clip
     (*Clip 01 - Odd* has sections 1, 3, 5 ...; *Clip 01 - Even* has 2, 4, 6 ...). They show under the button: click one to edit it.
     Every section can still be moved, removed or stretched into the gap next to it (never over the next section of the same version).
  2. **1 s sections, remove every 4th:** on the version you have open: 1 second sections with the 4th, 8th, 12th ... taken out
     (1 2 3 *4* 5 6 7 *8* ...), the rest joined. The taken-out sections can be put back. The last short section is kept.
  3. **Separate scenes:** works on the video as it is now (after button 2 or after your own changes). It cuts at the end of each scene and numbers the scenes.
     Joins count too: when removing sections puts two different scenes next to each other, that join is a scene change.
* **A much better scene finder.** It looks at the pictures on both sides of every possible cut instead of only at FFmpeg's score.
  A single flash, a hand across the lens, a dip to black inside one scene, a line of text being typed or a fast zoom are not cuts any more.
  It also finds dissolves and fades through black, and puts each hard cut on the exact frame. Tested on a real 82-second film clip
  (all five known cuts in a fast stretch found to the frame) and on made-up cases for each look-alike. The result is saved once per video.
* **Stage 3 is now its own page: Final.** **Send this version to Final** (top right of the Edit stage) makes a Final project from the version.
  Final has the Audio, Sound, Format, Frame and Text tools; the Edit stage no longer shows them. Home has Clips, Edit and Final, and Final
  lists the Final projects and the videos they made. Older projects open in Edit as before.
* The Edit stage's side panel shows only what belongs there (no sound, colour, effects, zoom or follow); the old Cut and Pattern tools are under **More**.

## 1.9.0
* **Clips page made simple (stage 1).** It does one job: take clips out of a long movie. The Video and Sound tabs are gone from this
  page (they come back in the next stages). Existing clip projects keep opening, and clips you already set up keep their settings.
* **Clip tools** (right side, **Tools** tab): move the start or the end of a part earlier or later by 0.1, 1 or 5 seconds,
  **Split at the playhead** (one clip becomes two), **Cut out the marked part** (the middle is taken out), **Join another clip**,
  **Duplicate**. Pick the part you want to change in the **Parts** tab or by clicking it on the timeline.
* **Names** come by themselves from the movie: *Movie name - Clip 01*, *Clip 02* ... Double-click a name to change it.
* **Three ways to play:** the clip, the chosen part **with 3 seconds around it**, or **all clips** one after the other.
* **Undo and redo** for every change (buttons at the top left, Ctrl+Z, Ctrl+Y). A list of all keys: press **?**.
* **File size** of the made clips: Best, Good or Small. When the clips are made, the page shows how much room they take.
* **Timeline made safer:** the pictures no longer flicker while you scroll; marks snap to a scene only when you are close
  (about 8 pixels), so exact marks are possible when zoomed in; dragging near the edge scrolls the timeline; the mouse wheel
  no longer stops vertical scrolling; the playhead can't be lost; a clip that ends where the movie ends plays and stops correctly;
  after clicking a button the keys (Space, I, O ...) keep working. Tested in a real browser on a 3-minute and a 2-hour movie.

## 1.8.1
* **Proper Nyenz Edit branding on Windows.** The program is now **NyenzEdit.exe** and the installer **NyenzEdit-Setup.exe**, with the
  Nyenz Edit icon in every size Windows uses (16 to 256 px): the installer file, the program, the desktop and Start-menu icons, the
  taskbar, and Settings > Apps (with the uninstaller). Windows shows "Nyenz Edit" by Nyenz, with the version, in Properties > Details
  and Task Manager. The installer has Nyenz Edit pictures on its pages.
* New installs go to `%LOCALAPPDATA%\Programs\Nyenz Edit`; an existing install is updated where it is, and your projects stay.
  A taskbar button pinned before still works.
* The project moved to **github.com/nyenz/nyenz-video-edit**. Older versions still update themselves (the release also carries the
  installer under its old name).

## 1.8.0
* **Frame panel in the Editor** (new button on the left): everything about the picture's place, like CapCut.
  * **Shape of the video:** Original, 16:9, 4:3, 2.35:1, 2:1, 1.85:1, 9:16, 3:4, 1:1, 4:5 and 5.8-inch (tall phone).
  * **Two layers.** Background layer: the same video filling the frame, **blurred** (strength 0-100%), or black or white.
    Video layer on top: **size** (10-400%), **left/right**, **up/down**, **turn** (-180 to 180°), and Fit / Fill / Center / Straight.
  * **Mask** on the video layer: Strip, Side strip, Rectangle, Circle or Split, with size, position, **soft edges** (edge blending
    0-100%) and inside out. The blurred layer shows around it.
  * The viewer shows it live; the export draws it in full quality (a 1080x1920 frame from 1080p).
* **Cut at scene changes** (Editor > Cut): one piece per scene, so a pattern can work on scenes. Works on later steps too.

## 1.7.0
* **Three phases on Home: Clips, Edit, Final.** Each tab has its own projects (and its own trash).
* **Clip projects (phase 1).** Choose a movie and take as many clips out of it as you like. A clip can have **several parts** from
  different places (a scene, then a moment from later), played in the order you choose. Each clip has its own **Video** settings
  (brightness, contrast, colour, speed, shape) and **Sound** settings (volume, sound off, fade in/out, noise, clearer voices, even loudness,
  bass, treble). Saved in the app a moment after every change.
* **Find scenes**: the scene changes are found once and shown under the timeline. Click a scene to mark it, double-click to add it.
  Marks snap to scene changes (switch it off with Snap to scenes).
* **Save & make clips** makes every clip into its own small video. A changed clip shows "Changed: make again".
* **Free up the movie**: when all clips are made, the movie is no longer needed. A sent-in copy is deleted; a movie used where it is on
  your computer is deleted only after you say yes. The clips stay.
* **Edit (phase 2)**: "From a made clip" starts an edit project from a clip. In Steps, **New video from step 1** starts another project
  from your first pattern cut (this project stays as it is).
* **Final (phase 3)**: the videos you export from Edit, with Watch, Save a copy, Open its project and Remove.

## 1.6.0
* **Split the sound into 3 layers: voices, music, effects** (Editor > Sound > *Split the sound*). A free AI model (BandIt Plus, trained on
  film-style sound) pulls people talking, music, and effects (gunshots, fights, cars) apart. Runs on your computer; the 76 MB model is
  downloaded once from GitHub and checked before use. The layers are kept per video, so each video is split only once.
* **3-layer mixer**: volume 0-200% for each layer, mute, and presets (Everything, Voices only, No voices, No music, Music only, Effects only).
  You hear it live while playing, and the export uses the same mix. If all three are at 100% the original sound is used untouched.
* Splits only the part of the video your pieces use (3 s extra on each side), or the whole video. *Fast* (default) or *Best* (about 2.6x slower).
* Needs the `onnxruntime` add-on (included in the installer).

## 1.5.1
* **Own taskbar icon.** The app window was grouped under Microsoft Edge on the taskbar, and pinning it pinned Edge. Now the window has
  its own taskbar button with the Nyenz Edit icon, separate from your normal Edge windows, and pinning it pins Nyenz Edit.
  (If you pinned it before, unpin that old Edge button once and pin the new one.)

## 1.5.0
* **Also called Nyenz Edit.** The window, Home screen and installer icons say Nyenz Edit (the program file is still EditForge.exe,
  so updates replace the old version).
* **Home screen** (CapCut-simple): one big Create project, the three tools, and a projects grid with picture, name and `size | length`,
  newest opened first. Search, grid or list, Trash (undo, empty), and a menu per project: Open, Rename, Duplicate, Move to trash.
  A moved or deleted video shows "Video not found" with **Find it again**. The Clips page moved to `/clips`.
* **No more copies of big videos.** Choose file opens the normal Windows file window and uses the video where it is (linked). Only
  those exact files may be read. Dropped files are still copied, and that copy is deleted with the last project that uses it.
  **Storage** panel with Free up buttons; light copies and pictures unused for a month are cleaned up at start.
* **Steps** in the Editor: pin a result (with hand edits) and add another cut and pattern on top, as many times as you like, with no
  render in between. Pieces always stay ranges of the original video, so extending a cut reaches the original footage (also what an
  earlier step removed) and stops at the next piece. Export cuts the last step from the original once. Steps are saved with the
  project, and can be saved and repeated on another video.
* **Sound clean-up** (Editor, new Sound panel): remove noise (light, medium, strong), remove voices or keep only voices (stereo), clearer voices,
  balance quiet and loud parts, bass and treble.
* **Automatic updates**: a quiet "Update available" button; downloads, checks size and SHA-256, waits for exports, installs silently
  and reopens. Checks at most once a day, "Skip this version", silent when offline. Releases now carry `EditForge-Setup.exe.sha256`.
* **Faster:** pages are gzipped and kept by the window until they change (first screen 87 KB to 27 KB); the add-on check no longer
  loads OpenCV and Whisper (0.19 s to 0.02 s); video facts and fingerprints are remembered (opening a video again: 0.16 s to 0.002 s,
  autosave 0.08 s to 0.01 s); films with Dolby sound play after a quick copy (5 min 1080p film: 44 s to 8 s); a light copy starts as
  soon as a video is added; the Exports list asks less often when nothing is being made.
* Custom dialogs replace the browser's own question boxes. Leaving the Editor right after a change no longer loses it.

## 1.4.0
* **New look.** A dark, calm editing-suite design with real icons, custom menus, switches and sliders everywhere (no plain browser
  controls), and an app icon for the window, the taskbar, the desktop and the browser tab.
* **One-file Windows installer** (`EditForge-Setup.exe`): Python, FFmpeg, face tracking and captions inside. EditForge opens in its own
  window and stops when you close it. Built and tested on Windows by GitHub Actions for every change; tags publish a release.
* **Editor rebuilt like CapCut:** tools on the left, the selected pieces on the right, a real timeline at the bottom.
  Patterns change the timeline and the viewer at once. Drag to move pieces, drag edges to trim or extend, select many (Ctrl, Shift or a box),
  split at the playhead, undo. The viewer plays the edit live, without making a video first. Secondary things (effects, colour, zoom, follow)
  are folded away; music, shape and text are in a separate "Finish" group.
* **Length everywhere:** the finished length is always on screen and updates while you drag; the marked part, each clip, ticked clips
  and the combined result all show their length before anything is made.
* **Clips page:** mark parts by dragging on a timeline strip, tick clips and join just those, see the joined length on the button.
* **Sound from the start:** films with Dolby/DTS sound or formats a browser cannot play get a light copy with normal sound automatically.
* **Combine** shows the finished length and size before combining. A single **Exports** panel on every page.

## 1.3.0
* **Follow** (Editor, step 3): zoom in and keep a face in the middle, or draw a box around any thing and the view follows it.
  Works in the original shape, piece by piece. Faces are now also found when they are small in a wide shot.
* **Words on the picture** (Editor, step 4): add words with a start and end time, place, size, colour and an optional dark box.
* **Captions** (Editor, step 4): automatic from the speech (needs the faster-whisper add-on) or from a subtitle file (.srt or .vtt).
  Captions move with their pieces, also when pieces are moved or repeated.
* **Clip workshop:** joined clips now come out in the order of the list, with Up and Down buttons.
* **Quick play** in the Editor now also shows flip, colour looks, zoom and sound (not backwards and not following).
* **Beat detector:** no longer locks onto quiet off-beat hi-hats, tries half, double and two-thirds tempo for real and keeps the one
  that fits, drops beats counted into silence, and no longer reports a false bar length for music without accents.
  On 48 test tracks from 66 to 195 BPM it now gets 46 right (before: 31).
* Notes from a finished job (for example "no faces were found") are shown under it in the page.
* All tests pass: the five old failures are gone. Two were the beat detector (fixed), one was a test mistake, and two were tests
  that assumed a 1-CPU computer.
* 32 new tests (`tests/test_follow_text.py`).

## 1.2.0
New **Editor** page: a video cut into pieces that you pick and change.
* Cut into pieces of any length (for example 2 seconds), or on every Nth beat of your music.
* Pick pieces by clicking, Shift-clicking a range, "the others", or a pattern ("in every group of 3, pick number 1").
* Change the picked pieces: remove / put back, flip, mirror, upside down, black and white, invert, sepia, blur, sharpen, dark corners,
  speed, backwards, zoom in/out, colour, mute, loudness, start/end earlier or later, move earlier/later, make a copy, clear edits.
* Patterns and hand edits work together, at any time. Undo and redo. Projects are saved on disk as you work.
* Saved patterns: keep a pattern together with its edits and use it again on any project.
* Whole video: shape (original, tall 9:16, square; middle, follow faces, or blurred edges), transitions between pieces, music with
  loudness and "quieter when someone talks", keep or drop the original sound, even loudness, fades, quality.
* Quick preview (small and fast) and full-quality render. "Best" quality now uses a slower, more careful encoder setting.
New **Combine** page: two videos one after the other (with or without a transition), side by side, top and bottom,
small one in a corner, or one over the other.
* Pieces can be re-ordered, repeated and stretched over each other, which the script language cannot do.
* Fixed: "follow faces" stood still for any piece in the middle of a long, steady camera move.
* Jobs started from the page now use up to a quarter of the free memory (300 MB to 4 GB) instead of a fixed 300 MB, so they finish sooner.
* 53 new tests (`tests/test_project.py`, `tests/test_web_editor.py`).

## 1.1.0
New first page: the **Clip workshop**. Play your video, press "Set START here" and "Set END here", collect clips, and make them
(one video per clip, or all joined into one). No typing of commands. The old script page moved to "Advanced".
* Video player with seeking, frame and second steps, keyboard shortcuts, and a bar that shows your clips.
* If the browser cannot play a file, a light 480p copy is made just for watching. Finished clips are always cut from the original.
* Finished videos can be watched in the page and opened again as a new source ("Edit this video").
* Clips are cut frame-exact from the original at "Best" quality by default.
* Fixed: the face add-on crashed with OpenCV 5. EditForge now asks for OpenCV 4 (`pip install "opencv-python-headless<5"`) and
  reports the feature as switched off when version 5 is installed.
* 19 new tests that run the real web server (`tests/test_web_workshop.py`).

## 1.0.0
First release. Engine: bounded-memory piece renderer (MPEG-TS pieces joined by stream copy), exact frame/sample accounting, keyed resume,
atomic writes, line/YAML/JSON scripts with identical features, planner/dry-run, analysis cache, local web page, SQLite job store,
beat/downbeat detection, face tracking (optional OpenCV), captions from a transcript or local Whisper (optional), loudness (two-pass), music ducking.
See SELF_REVIEW.md for what is and is not verified.
