# Model files that ship inside the app

* `vittrack.onnx`: VitTrack, the neural object tracker of the OpenCV model zoo (`object_tracking_vittrack_2023sep.onnx`),
  Apache License 2.0, https://github.com/opencv/opencv_zoo/tree/main/models/object_tracking_vittrack. Used through
  `cv2.TrackerVit` (OpenCV 4.9 and newer). SHA-256 2990f0b7cd44d92afa48cd97db6de7be113fc1d9594fddb74e2725c10478e91d.
* `silero_vad.onnx`: Silero VAD, the voice activity detector of the Silero Team (`src/silero_vad/data/silero_vad.onnx` of
  https://github.com/snakers4/silero-vad), MIT License, Copyright (c) 2020-present Silero Team (the full text is in
  `silero_vad.LICENSE` next to it). Used by "Finish the sentences" to hear where talking stops.
* `yamnet.onnx`: YAMNet (Google, tensorflow/models `research/audioset/yamnet`, by Manoj Plakal and Dan Ellis), the
  AudioSet sound-event classifier (521 kinds of sound), as converted to ONNX with float16 weights by audiojs
  (https://huggingface.co/audiojs/yamnet), Apache License 2.0 (`yamnet.LICENSE`). SHA-256
  0a1f3b050ebfdfa651e78fb12714c3c1fe750ceebd58529818a1ddddec515688. `yamnet_labels.txt` holds its class names in order.
  Used by Automation's "Hear what happens": speech, music, gunshots, explosions, screams, crashes, laughter, silence.
* `yunet.onnx`: YuNet face detector (Shiqi Yu, OpenCV Zoo `face_detection_yunet_2023mar`), MIT License (`yunet.LICENSE`).
  SHA-256 8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4. Finds the faces for "Who is talking".
* `lrasd_audio_frontend.onnx`, `lrasd_visual_frontend.onnx`, `lrasd_av_backend.onnx`: LR-ASD / Light-ASD active speaker
  detection (Junhua Liao et al., https://github.com/Junhua-Liao/LR-ASD, MIT, `lrasd.LICENSE`), as converted to ONNX by
  DeepTalk-ASD (huyyxy, MIT, `lrasd-onnx.LICENSE`). SHA-256 a1b55df7…, 13ec6c03…, af8e213b… Says which face is talking.
* `clip_vision.onnx`: CLIP ViT-B/32 image encoder (OpenAI, MIT, `clip.LICENSE`), 8-bit, as converted by Xenova
  (https://huggingface.co/Xenova/clip-vit-base-patch32). `clip_labels.json`: the scene kinds, turned into CLIP's numbers
  once with its text encoder (`tools/make_clip_labels.py`). Used by "See what is on screen".
* `clip_text.onnx`: the other half of the same model, CLIP ViT-B/32's text encoder (OpenAI, MIT, `clip.LICENSE`), 8-bit, as
  converted by Xenova (same page). SHA-256 73baab855d406190da9faa498cfedf65f15cf309f4cc7385b7b032e6d08e5c3a.
  `clip_words.json.gz`: its word list. Used by "The story plan": it finds what the plot tells in the pictures.
* `realesr_general_x4v3.onnx`: Real-ESRGAN realesr-general-x4v3 (Xintao Wang et al., BSD 3-Clause,
  `realesrgan.LICENSE`). SHA-256 09b757accd747d7e423c1d352b3e8f23e77cc5742d04bae958d4eb8082b76fa4. Used by Export's
  "Sharpen the picture".
* `sface.onnx`: SFace face recognition (Yaoyao Zhong et al., OpenCV Zoo `face_recognition_sface_2021dec`, full precision,
  SHA-256 0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79), Apache License 2.0 (`apache-2.0.LICENSE`). Its
  numbers are stored in 16 bits by `tools/slim_model.py` (SHA-256 ffcb7cf51d45ef1043c8b4c8c09957f37f89fcc8234bee21370488bac47d2614).
  Used by Automation's "Who is who". Until 1.48 this was the 8-bit version: 317 of 38,781 pairs of faces were judged
  differently from the full model, now 2.
* `expression.onnx`: facial expression recognition (OpenCV Zoo `facial_expression_recognition_mobilefacenet_2022july`),
  Apache License 2.0. SHA-256 4f61307602fc089ce20488a31d4e4614e3c9753a7d6c41578c854858b183e1a9. Used by "Who is who":
  what a face shows (anger, fear, joy, sadness, surprise).
* `minilm.onnx`, `minilm_vocab.txt`: all-MiniLM-L6-v2 (sentence-transformers, 8-bit), Apache License 2.0. SHA-256
  afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1. Used by "What the words mean" (English only).
* `selftest_speech.flac`: six seconds of real speech (from Silero VAD's test file, MIT, see `silero_vad.LICENSE`). The
  app's own check (`--selftest`) runs every AI reader on it.

TransNetV2 (every cut, hard or soft; MIT) is not in this folder: the installer puts it, Whisper and the voice splitter in
the app's own models folder (see `editforge/modelpack.py`).

**The engine.** The heavy models run with OpenVINO (Intel, Apache License 2.0, https://github.com/openvinotoolkit/openvino) when it
is in the app, else with onnxruntime (MIT). See `editforge/accel.py`.
