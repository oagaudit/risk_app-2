"""สร้างโปรแกรมติดตั้ง: python build.py
ต้อง build บนระบบปฏิบัติการเป้าหมาย (Windows -> .exe, macOS -> .app) ข้ามระบบกันไม่ได้
"""
import os
import platform
import shutil
import subprocess
import sys

# หน้าต่าง Command Prompt ของ Windows (ภาษาอังกฤษ) พิมพ์ภาษาไทยไม่ได้ -> บังคับใช้ UTF-8
for _s in (sys.stdout, sys.stderr):
    if _s is not None and hasattr(_s, "reconfigure"):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

NAME = "RiskAssessment"
SEP = os.pathsep  # Windows ';'  macOS/Linux ':'

args = [
    sys.executable, "-m", "PyInstaller", "launcher.py",
    "--name", NAME, "--noconfirm", "--clean", "--onedir",
    "--add-data", f"app.py{SEP}.",
    "--add-data", f"core{SEP}core",
    "--add-data", f".streamlit{SEP}.streamlit",
    "--collect-all", "streamlit",
    "--copy-metadata", "streamlit",
    "--collect-data", "plotly",
    "--hidden-import", "xlrd",
]
# ไลบรารีใหญ่ที่แอปไม่ใช้ (ถ้าเครื่อง build มีติดตั้งไว้ จะไม่ถูกแพ็กเข้าไป)
for mod in ["matplotlib", "scipy", "torch", "tensorflow", "IPython", "jupyter", "notebook",
            "sklearn", "cv2", "PyQt5", "PyQt6", "PySide6", "tkinter", "sympy", "numba", "bokeh"]:
    args += ["--exclude-module", mod]
# PyThaiNLP (ตัดคำภาษาไทย): แนบเฉพาะพจนานุกรมและคำหยุดที่ใช้ ไม่เอาคลังข้อมูลขนาดใหญ่ (~60 MB)
try:
    import pythainlp
    corpus = os.path.join(os.path.dirname(pythainlp.__file__), "corpus")
    for f in ["words_th.txt", "stopwords_th.txt", "default_db.json"]:
        if os.path.exists(os.path.join(corpus, f)):
            args += ["--add-data", f"{os.path.join(corpus, f)}{SEP}pythainlp/corpus"]
    args += ["--collect-submodules", "pythainlp.tokenize", "--collect-submodules", "pythainlp.corpus",
             "--collect-submodules", "pythainlp.util"]
except ImportError:
    print("ไม่พบ pythainlp — โปรแกรมจะใช้การแยกคำแบบง่าย")

if platform.system() == "Darwin":
    args += ["--windowed"]                 # ได้ RiskAssessment.app
if os.path.exists("icon.ico") and platform.system() == "Windows":
    args += ["--icon", "icon.ico"]

subprocess.check_call(args)

# บีบอัดเพื่อแจกจ่าย
out = {"Windows": f"dist/{NAME}", "Darwin": f"dist/{NAME}.app"}.get(platform.system(), f"dist/{NAME}")
zip_name = f"dist/{NAME}-{platform.system()}"
if platform.system() == "Darwin":  # ใช้ ditto เพื่อรักษาสิทธิ์ไฟล์ของ .app
    subprocess.check_call(["ditto", "-c", "-k", "--keepParent", out, zip_name + ".zip"])
else:
    shutil.make_archive(zip_name, "zip", os.path.dirname(out), os.path.basename(out))
print(f"\nเสร็จแล้ว: {zip_name}.zip")
