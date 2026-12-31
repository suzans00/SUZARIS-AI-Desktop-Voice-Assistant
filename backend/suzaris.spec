# PyInstaller recipe for the backend that ships inside the Windows app.
import sys

from PyInstaller.utils.hooks import collect_all, collect_data_files

datas, binaries, hidden = [], [], ["uvicorn.lifespan.on", "uvicorn.protocols.websockets.websockets_impl"]
for package in ("sherpa_onnx", "faster_whisper", "ctranslate2", "onnxruntime"):
    found = collect_all(package)
    datas += found[0]
    binaries += found[1]
    hidden += found[2]
datas += collect_data_files("certifi")
if sys.platform == "win32":
    hidden += ["win32com.shell.shell", "win32com.shell.shellcon", "win32timezone", "pythoncom", "pywintypes"]

analysis = Analysis(["main.py"], pathex=["."], datas=datas, binaries=binaries, hiddenimports=hidden,
                    excludes=["tkinter", "matplotlib", "pytest", "IPython", "torch", "tensorflow"])
exe = EXE(PYZ(analysis.pure), analysis.scripts, exclude_binaries=True, name="suzaris-backend", console=False,
          icon=None)
COLLECT(exe, analysis.binaries, analysis.datas, name="suzaris-backend")
