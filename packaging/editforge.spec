# PyInstaller recipe for the Windows app. Run from the repository root:
#     pyinstaller packaging/editforge.spec --noconfirm
# FFmpeg (ffmpeg.exe and ffprobe.exe) must be in packaging/ffmpeg/ first; the build workflow downloads it.
import os
from PyInstaller.utils.hooks import collect_all

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
datas = [(os.path.join(ROOT, "editforge", "web", "static"), os.path.join("editforge", "web", "static")),
         (os.path.join(ROOT, "examples"), "examples"),
         (os.path.join(ROOT, "editforge", "models"), os.path.join("editforge", "models"))]     # VitTrack (object tracking)
binaries = []
hidden = ["editforge.web.server", "editforge.cli.main", "editforge.taskbar",
          "win32gui", "win32con", "win32process", "pythoncom", "pywintypes", "win32com.propsys.propsys", "win32com.propsys.pscon"]
ff = os.path.join(SPECPATH, "ffmpeg")
for exe in ("ffmpeg.exe", "ffprobe.exe"):
    if os.path.exists(os.path.join(ff, exe)):
        binaries.append((os.path.join(ff, exe), "ffmpeg"))

# Optional add-ons: included when installed in the build environment.
for pkg in ("faster_whisper", "ctranslate2", "cv2", "onnxruntime"):
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hidden += h
    except Exception as exc:  # noqa: BLE001
        print("skipping", pkg, exc)

# OpenVINO (Intel's engine, for the heavy AI models): the processor and graphics parts, and the reader of our model files.
# The rest (other chips, other file kinds, its converter with its usage reporting) stays out: 60 MB less.
OV_OUT = ("npu", "tensorflow", "pytorch", "paddle", "jax", "gguf", "hetero", "auto_plugin", "auto_batch", "openvino_c.", ".lib", "telemetry", "tools")
ov_in = lambda name: not (name.replace("\\", "/").lower().startswith("openvino") and any(x in name.lower() for x in OV_OUT))
try:
    d, b, h = collect_all("openvino", filter_submodules=lambda n: ov_in(n))
    datas += d; binaries += b; hidden += [x for x in h if ov_in(x)]
except Exception as exc:  # noqa: BLE001
    print("skipping openvino", exc)

a = Analysis([os.path.join(SPECPATH, "editforge_app.py")], pathex=[ROOT], binaries=binaries, datas=datas,
             hiddenimports=hidden, excludes=["matplotlib", "pandas", "IPython", "jupyter", "pytest", "openvino.tools", "openvino_telemetry"], noarchive=False)
a.binaries = [x for x in a.binaries if ov_in(x[0])]
a.datas = [x for x in a.datas if ov_in(x[0])]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="NyenzEdit", icon=os.path.join(SPECPATH, "nyenz-edit.ico"),
          console=False, upx=False, version=os.path.join(SPECPATH, "version_info.txt") if os.path.exists(os.path.join(SPECPATH, "version_info.txt")) else None)
coll = COLLECT(exe, a.binaries, a.datas, name="NyenzEdit", upx=False)
