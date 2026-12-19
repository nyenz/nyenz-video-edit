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
