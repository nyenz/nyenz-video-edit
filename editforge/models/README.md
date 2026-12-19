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
* `transnetv2.onnx`: TransNetV2 (Tomáš Souček and Jakub Lokoč, https://github.com/soCzech/TransNetV2), the shot
  boundary network, as converted to ONNX by elya5 (https://huggingface.co/elya5/transnetv2), MIT License
  (`transnetv2.LICENSE`). SHA-256 c4d54a682bace32f25136ef83ca2c9d403e8f8193775efeb995172a0d95a8e0c.
  Used by Automation's "Find the scenes": every cut, hard or soft (fades, dissolves), on its exact frame.
* `yunet.onnx`: YuNet face detector (Shiqi Yu, OpenCV Zoo `face_detection_yunet_2023mar`), MIT License (`yunet.LICENSE`).
  SHA-256 8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4. Finds the faces for "Who is talking".
* `lrasd_audio_frontend.onnx`, `lrasd_visual_frontend.onnx`, `lrasd_av_backend.onnx`: LR-ASD / Light-ASD active speaker
  detection (Junhua Liao et al., https://github.com/Junhua-Liao/LR-ASD, MIT, `lrasd.LICENSE`), as converted to ONNX by
  DeepTalk-ASD (huyyxy, MIT, `lrasd-onnx.LICENSE`). SHA-256 a1b55df7…, 13ec6c03…, af8e213b… Says which face is talking.
* `clip_vision.onnx`: CLIP ViT-B/32 image encoder (OpenAI, MIT, `clip.LICENSE`), 8-bit, as converted by Xenova
  (https://huggingface.co/Xenova/clip-vit-base-patch32). `clip_labels.json`: the scene kinds, turned into CLIP's numbers
  once with its text encoder (`tools/make_clip_labels.py`). Used by "See what is on screen".
* `realesr_general_x4v3.onnx`: Real-ESRGAN realesr-general-x4v3 (Xintao Wang et al., BSD 3-Clause,
  `realesrgan.LICENSE`). SHA-256 09b757accd747d7e423c1d352b3e8f23e77cc5742d04bae958d4eb8082b76fa4. Used by Export's
  "Sharpen the picture".
