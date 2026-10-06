"""ตำแหน่งเก็บข้อมูลของแอป

- รันจากโค้ด (streamlit run app.py)  -> เก็บในโฟลเดอร์โปรเจกต์ (work/, config/)
- รันจากโปรแกรมที่ build แล้ว        -> เก็บที่ Documents/RiskAssessment ของผู้ใช้
  (ไฟล์โปรแกรมถูกแตกไว้ในโฟลเดอร์ชั่วคราว ถ้าเก็บข้อมูลไว้ตรงนั้นจะหายเมื่อปิดโปรแกรม)
- กำหนดเองได้ด้วยตัวแปรแวดล้อม RISKAPP_DATA
"""
import os
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
IS_FROZEN = getattr(sys, "frozen", False) or os.environ.get("RISKAPP_FROZEN") == "1"


def data_dir() -> Path:
    if os.environ.get("RISKAPP_DATA"):
        d = Path(os.environ["RISKAPP_DATA"])
    elif IS_FROZEN:
        d = Path.home() / "Documents" / "RiskAssessment"
    else:
        d = PROJECT_DIR
    (d / "work").mkdir(parents=True, exist_ok=True)
    (d / "config").mkdir(parents=True, exist_ok=True)
    return d


DATA_DIR = data_dir()
WORK_DIR = DATA_DIR / "work"
CONFIG_DIR = DATA_DIR / "config"
