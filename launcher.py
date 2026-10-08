"""จุดเริ่มของโปรแกรมที่ build ด้วย PyInstaller: เปิด Streamlit แล้วเปิดเบราว์เซอร์ให้อัตโนมัติ"""
import os
import socket
import sys
import threading
import webbrowser
from pathlib import Path

# หน้าต่าง Command Prompt ของ Windows (ภาษาอังกฤษ) พิมพ์ภาษาไทยไม่ได้ -> บังคับใช้ UTF-8
for _s in (sys.stdout, sys.stderr):
    if _s is not None and hasattr(_s, "reconfigure"):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

if False:  # ให้ PyInstaller เห็นไลบรารีที่ app.py ใช้ (app.py ถูกแนบเป็นไฟล์ ไม่ได้ถูกวิเคราะห์)
    import openpyxl, pandas, plotly.express, xlrd  # noqa
    from core import criteria, data_io, export, paths, sample_data, scoring, search, tagging  # noqa
    import pythainlp.tokenize, pythainlp.corpus  # noqa


def base_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def free_port(start=8501) -> int:
    for port in range(start, start + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return start


def selftest():
    """ตรวจว่าโปรแกรมที่ build แล้วมีไลบรารีครบ: RiskAssessment --selftest"""
    sys.path.insert(0, str(base_dir()))
    import openpyxl, pandas, plotly.express, streamlit, xlrd  # noqa
    from core import criteria, data_io, export, sample_data, scoring, search, tagging  # noqa
    from core.paths import DATA_DIR
    toks = tagging.tokenize("จ้างเหมาบำรุงรักษาระบบฐานข้อมูล")
    print("SELFTEST OK", streamlit.__version__, "thai-nlp:", tagging.HAS_THAI_NLP, toks, "data:", DATA_DIR)


def main():
    os.environ.setdefault("RISKAPP_FROZEN", "1" if getattr(sys, "frozen", False) else "0")
    if "--selftest" in sys.argv:
        selftest()
        return
    base = base_dir()
    os.chdir(base)  # ให้ Streamlit อ่าน .streamlit/config.toml ได้
    port = free_port()
    url = f"http://localhost:{port}"
    print(f"กำลังเปิดโปรแกรมประเมินความเสี่ยงที่ {url}  (ปิดหน้าต่างนี้ = ปิดโปรแกรม)")
    threading.Timer(3.0, lambda: webbrowser.open(url)).start()

    from streamlit.web import cli as stcli
    sys.argv = [
        "streamlit", "run", str(base / "app.py"),
        "--global.developmentMode=false",
        "--server.address=localhost",      # เปิดให้เครื่องตัวเองเท่านั้น คนอื่นในเครือข่ายเข้าไม่ได้
        f"--server.port={port}",
        "--server.headless=true",
        "--browser.gatherUsageStats=false",
        "--client.toolbarMode=minimal",   # ซ่อนปุ่ม Deploy
    ]
    sys.exit(stcli.main())


if __name__ == "__main__":
    main()
