"""เกณฑ์การประเมินความเสี่ยงตามแนวทาง ปม.1 และ ปม.2 + การโหลด/บันทึกค่าตั้งค่า"""
import copy
import json
from pathlib import Path

from .paths import CONFIG_DIR

CONFIG_PATH = CONFIG_DIR / "criteria.json"

LEVELS_3 = ["สูง", "กลาง", "ต่ำ"]

DEFAULT_CONFIG = {
    "org": {
        "office": "สำนักตรวจเงินแผ่นดินที่ 9",
        "fiscal_year": 2569,
        "assessor": "",
        "assessor_pos": "",
        "reviewer": "",
        "reviewer_pos": "ผู้อำนวยการกลุ่ม",
    },
    "pm1": {
        # น้ำหนักปัจจัย 1-7 ตามแบบ ปม.1
        "weights": [0.1, 0.1, 0.1, 0.1, 0.2, 0.2, 0.2],
        # ปัจจัย 1: "mode" = ช่วงวงเงินที่มีจำนวนสัญญามากที่สุด, "max" = ใช้สัญญาที่วงเงินสูงสุด
        "f1_mode": "mode",
        "f1_bounds": [5_000_000, 10_000_000, 50_000_000, 100_000_000],
        "f2_bounds": [50, 100, 150, 200],
        "dup_mid_min": 2,   # ซ้ำตั้งแต่ 2 สัญญา = ระดับกลาง
        "dup_high_over": 5,  # ซ้ำมากกว่า 5 สัญญา = ระดับสูง
        "specific_threshold": 500_000,
        "select_top_n": 2,
        # เกณฑ์ข้อ 1-2 แยกตามขนาดหน่วยรับตรวจ (กลุ่มใหญ่ใช้เกณฑ์เดิมตามแนวทาง)
        "size_adjust": {
            "enabled": False,
            "basis": "count",                       # "count" = จำนวนสัญญาในปี, "amount" = วงเงินรวม
            "no_decrease": True,                    # ระดับที่ได้ต้องไม่ต่ำกว่าเกณฑ์เดิม (ปรับขึ้นได้อย่างเดียว)
            "f1_stat": "median",                    # ข้อ 1 ในเกณฑ์แยกขนาด: "median" ค่ากลาง | "mode" ช่วงที่พบบ่อยสุด
            "count_cuts": [50, 150],                # เล็ก ≤ 50 · กลาง 51–150 · ใหญ่ > 150 สัญญา
            "amount_cuts": [100_000_000, 1_000_000_000],  # เล็ก ≤ 100 ลบ. · กลาง ≤ 1,000 ลบ. · ใหญ่ > 1,000 ลบ.
            "f1": {"เล็ก": [2_000_000, 3_000_000, 5_000_000, 10_000_000],
                   "กลาง": [3_000_000, 5_000_000, 10_000_000, 50_000_000]},
            "f2": {"เล็ก": [10, 20, 30, 40],
                   "กลาง": [70, 90, 110, 130]},
        },
    },
    "pm2": {
        # ค่าความเสี่ยงของแต่ละระดับ (สูง > 0.70, กลาง 0.31-0.70, ต่ำ <= 0.30)
        "values": {"สูง": 1.0, "กลาง": 0.7, "ต่ำ": 0.3},
        "amount_preset": "มาตรฐาน",
        "amount_mid_min": 100_000_000,
        "amount_high_over": 500_000_000,
        "specific_threshold": 500_000,
        "dup_mid_min": 2,
        "dup_high_over": 5,
        "select_top_n": 5,
    },
}

AMOUNT_PRESETS = {
    "มาตรฐาน": (100_000_000, 500_000_000),
    "หน่วยงานขนาดเล็ก": (2_000_000, 5_000_000),
}

# ---------------------------------------------------------------- ปม.1
PM1_FACTORS = [
    {"key": "f1", "title": "1. จำนวนสัญญาที่มีความถี่สูงสุดตามวงเงินสัญญา", "short": "1.วงเงินที่พบบ่อย",
     "auto": True,
     "options": {1: "1–5 ล้านบาท", 2: "5–10 ล้านบาท", 3: "10–50 ล้านบาท", 4: "50–100 ล้านบาท", 5: "100 ล้านบาทขึ้นไป"}},
    {"key": "f2", "title": "2. จำนวนสัญญาที่ได้รับภายใน 1 ปี", "short": "2.จำนวนสัญญา",
     "auto": True,
     "options": {1: "1–50 สัญญา", 2: "51–100 สัญญา", 3: "101–150 สัญญา", 4: "151–200 สัญญา", 5: "200 สัญญาขึ้นไป"}},
    {"key": "f3", "title": "3. ผลการตรวจสอบสัญญาปีที่แล้ว", "short": "3.ผลตรวจปีก่อน",
     "auto": False, "default": 3,
     "options": {1: "ไม่มีข้อบกพร่อง", 2: "มีข้อบกพร่อง แต่ไม่มีความเสียหาย", 3: "ไม่ได้เข้าตรวจสอบ",
                 4: "มีข้อบกพร่อง และมีความเสียหาย", 5: "มีข้อบกพร่อง และทุจริต"}},
    {"key": "f4", "title": "4. แหล่งที่มาของเงินที่ใช้ในการจัดหา", "short": "4.แหล่งเงิน",
     "auto": True,
     "options": {1: "เงินงบประมาณ", 3: "เงินงบประมาณ และเงินนอกงบประมาณ",
                 5: "เงินงบประมาณ เงินนอกงบประมาณ และเงินอื่น ๆ"}},
    {"key": "f5", "title": "5. มีเรื่องร้องเรียน หรือปรากฏข่าวการดำเนินการที่ไม่ปกติ", "short": "5.ร้องเรียน/ข่าว",
     "auto": False, "default": 1,
     "options": {1: "ไม่มีเรื่องร้องเรียน และไม่ปรากฏข่าว", 3: "มีเรื่องร้องเรียน หรือปรากฏข่าว",
                 5: "มีเรื่องร้องเรียน และปรากฏข่าว"}},
    {"key": "f6", "title": "6. การจัดหาโดยวิธีคัดเลือก / เฉพาะเจาะจง (เกิน 500,000 บาท) / ดำเนินการเอง / ส่งเสริมนวัตกรรม",
     "short": "6.วิธีจัดหา", "auto": True,
     "options": {1: "ไม่มีการจัดหาด้วยวิธีดังกล่าว", 2: "มีวิธีคัดเลือก", 3: "มีวิธีเฉพาะเจาะจง",
                 4: "มีวิธีคัดเลือกและเฉพาะเจาะจง", 5: "มีคัดเลือก เฉพาะเจาะจง และดำเนินการเอง/นวัตกรรม"}},
    {"key": "f7", "title": "7. ความถี่ของคู่สัญญาที่มีชื่อซ้ำกัน", "short": "7.คู่สัญญาซ้ำ",
     "auto": True,
     "options": {1: "ไม่มีคู่สัญญาที่มีชื่อซ้ำกัน", 3: "ซ้ำกัน 2–5 สัญญา", 5: "ซ้ำกันมากกว่า 5 สัญญา"}},
]

# ---------------------------------------------------------------- ปม.2
PM2_FACTORS = [
    {"key": "g1", "title": "1. แหล่งที่มาของเงินที่ใช้ในการดำเนินการ", "short": "1.แหล่งเงิน", "auto": True,
     "options": {"สูง": "เงินนอกงบประมาณ / เงินสะสม / เงินกู้ / เงินอื่น ๆ",
                 "กลาง": "เงินงบประมาณที่เบิกจ่ายจากงบกลาง", "ต่ำ": "เงินงบประมาณ"}},
    {"key": "g2", "title": "2. วงเงินที่ใช้ในการดำเนินการ", "short": "2.วงเงิน", "auto": True,
     "options": {"สูง": "มากกว่าเกณฑ์สูง", "กลาง": "อยู่ในช่วงเกณฑ์กลาง", "ต่ำ": "ต่ำกว่าเกณฑ์กลาง"}},
    {"key": "g3", "title": "3. ที่มาของสัญญา/งาน/โครงการ/กิจกรรม", "short": "3.ที่มาโครงการ", "auto": False,
     "options": {"สูง": "นโยบายรัฐบาล / ผู้บริหาร / ฝ่ายการเมือง", "กลาง": "ดำเนินการตามแผนยุทธศาสตร์",
                 "ต่ำ": "ดำเนินการตามภารกิจประจำ"}},
    {"key": "g4", "title": "4. วิธีการในการจัดหาพัสดุและบริการ", "short": "4.วิธีจัดหา", "auto": True,
     "options": {"สูง": "ดำเนินการเอง / ส่งเสริมนวัตกรรม", "กลาง": "เฉพาะเจาะจง (เกิน 500,000 บาท)",
                 "ต่ำ": "เชิญชวน / คัดเลือก / เฉพาะเจาะจง (ไม่เกิน 500,000 บาท)"}},
    {"key": "g5", "title": "5. ลักษณะการดำเนินงาน", "short": "5.ลักษณะงาน", "auto": False,
     "options": {"สูง": "ไม่เคยดำเนินการมาก่อน", "กลาง": "เคยดำเนินการ แต่มีปัญหาในทางปฏิบัติ",
                 "ต่ำ": "เคยดำเนินการ และไม่มีปัญหา"}},
    {"key": "g6", "title": "6. ผลกระทบต่อสิ่งแวดล้อม (EIA/IEE)", "short": "6.สิ่งแวดล้อม", "auto": False,
     "options": {"สูง": "มีผลกระทบ และยังไม่ผ่านความเห็นชอบ/ประชาพิจารณ์",
                 "กลาง": "มีผลกระทบ และผ่านความเห็นชอบ/ประชาพิจารณ์แล้ว", "ต่ำ": "ไม่มีผลกระทบ"}},
    {"key": "g7", "title": "7. ความผิดปกติของการดำเนินงาน", "short": "7.ความผิดปกติ", "auto": False,
     "options": {"สูง": "ล่าช้า/ไม่เป็นไปตามแผน และมีข้อมูลความผิดปกติ",
                 "กลาง": "เป็นไปตามแผน แต่มีข้อมูลความผิดปกติ (ร้องเรียน/ข่าว)",
                 "ต่ำ": "เป็นไปตามแผนและสอดคล้องกับเป้าหมาย"}},
    {"key": "g8", "title": "8. สัญญาที่มีคู่สัญญารายเดิมซ้ำกัน", "short": "8.คู่สัญญาซ้ำ", "auto": True,
     "options": {"สูง": "ซ้ำกันมากกว่า 5 สัญญา", "กลาง": "ซ้ำกัน 2–5 สัญญา", "ต่ำ": "ไม่มีคู่สัญญาซ้ำกัน"}},
]

PM1_KEYS = [f["key"] for f in PM1_FACTORS]
PM2_KEYS = [f["key"] for f in PM2_FACTORS]


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> dict:
    from .search import DEFAULT_TOPICS
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["topics"] = copy.deepcopy(DEFAULT_TOPICS)
    if CONFIG_PATH.exists():
        try:
            saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            cfg = _merge(cfg, {k: v for k, v in saved.items() if k != "topics"})
            if isinstance(saved.get("topics"), dict) and saved["topics"]:  # ว่าง = ใช้หมวดเริ่มต้น
                cfg["topics"] = saved["topics"]
        except Exception:
            pass
    return cfg


def ensure_topics(cfg: dict) -> dict:
    """กันกรณีกฎการจัดหมวดหาย/ว่าง (เช่น แอปเปิดค้างไว้ตอนอัปเดตโค้ด หรือกดคืนค่าเกณฑ์) -> ใช้หมวดเริ่มต้น"""
    from .search import DEFAULT_TOPICS
    if not isinstance(cfg.get("topics"), dict) or not cfg["topics"]:
        cfg["topics"] = copy.deepcopy(DEFAULT_TOPICS)
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def validate_pm2_values(values: dict) -> list:
    """ตรวจว่าค่าความเสี่ยงอยู่ในช่วงที่แนวทางกำหนด"""
    errs = []
    if not values["สูง"] > 0.70:
        errs.append("ค่าความเสี่ยงระดับสูงต้องมากกว่า 0.70")
    if not 0.31 <= values["กลาง"] <= 0.70:
        errs.append("ค่าความเสี่ยงระดับกลางต้องอยู่ระหว่าง 0.31–0.70")
    if not values["ต่ำ"] <= 0.30:
        errs.append("ค่าความเสี่ยงระดับต่ำต้องไม่เกิน 0.30")
    return errs


# ---------------------------------------------------------------- กลุ่มขนาดหน่วยรับตรวจ (ปม.1 ข้อ 1-2)
TIERS = ["เล็ก", "กลาง", "ใหญ่"]


def size_tier(n_contracts: int, total_amount: float, sa: dict) -> str:
    v, cuts = (n_contracts, sa["count_cuts"]) if sa.get("basis", "count") == "count" else (total_amount, sa["amount_cuts"])
    return TIERS[sum(v > c for c in cuts)]


def tier_bounds(p1: dict, factor: str, tier: str) -> list:
    """ขอบเขตระดับ 1-5 ของข้อ 1 (f1) หรือข้อ 2 (f2) สำหรับกลุ่มนั้น; กลุ่มใหญ่หรือปิดใช้ = เกณฑ์เดิม"""
    sa = p1.get("size_adjust", {})
    if sa.get("enabled") and tier in sa.get(factor, {}):
        return sa[factor][tier]
    return p1[f"{factor}_bounds"]


def bracket_labels(bounds, unit: str, scale: float = 1.0, first_low: float = 1) -> list:
    """ข้อความช่วงของระดับ 1-5 เช่น ['1–2 ล้านบาท', ...]"""
    f = (lambda x: f"{x / scale:,.0f}") if scale != 1 else (lambda x: f"{x:,.0f}")
    lo = [first_low] + [b + (0 if scale != 1 else 1) for b in bounds]
    out = [f"{f(lo[i]) if scale == 1 else f'{lo[i] / scale:,.0f}'}–{f(b)} {unit}" for i, b in enumerate(bounds)]
    out.append(f"มากกว่า {f(bounds[-1])} {unit}")
    return out


def tier_description(sa: dict) -> str:
    if sa.get("basis", "count") == "count":
        a, b = sa["count_cuts"]
        return f"กลุ่มเล็ก ≤ {a:,} สัญญา · กลาง {a + 1:,}–{b:,} · ใหญ่ > {b:,} (ใช้เกณฑ์เดิม)"
    a, b = [x / 1e6 for x in sa["amount_cuts"]]
    return f"กลุ่มเล็ก ≤ {a:,.0f} ล้านบาท · กลาง ≤ {b:,.0f} · ใหญ่ > {b:,.0f} (ใช้เกณฑ์เดิม)"


def tier_table(p1: dict, factor: str):
    """ตารางระดับ 1-5 × กลุ่ม สำหรับข้อ 1 (f1) หรือข้อ 2 (f2)"""
    import pandas as pd
    sa = p1["size_adjust"]
    unit, scale, low = ("ล้านบาท", 1e6, 1e6) if factor == "f1" else ("สัญญา", 1, 1)
    cols = {"เล็ก": sa[factor]["เล็ก"], "กลาง": sa[factor]["กลาง"], "ใหญ่ (เดิม)": p1[f"{factor}_bounds"]}
    return pd.DataFrame({"ระดับ": [1, 2, 3, 4, 5],
                         **{k: bracket_labels(v, unit, scale, low) for k, v in cols.items()}})


def level_from_value(v: float) -> str:
    if v > 0.70:
        return "สูง"
    if v > 0.30:
        return "กลาง"
    return "ต่ำ"
