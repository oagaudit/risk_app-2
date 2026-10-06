"""อ่านไฟล์ Excel ข้อมูลสัญญา จับคู่คอลัมน์ และจัดกลุ่มวิธีจัดหา/แหล่งเงิน"""
import re
from datetime import datetime, date

import pandas as pd

THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")

# ฟิลด์มาตรฐานที่แอปใช้ -> (ชื่อที่แสดง, จำเป็นหรือไม่, คำค้นสำหรับเดาคอลัมน์)
FIELDS = {
    "agency":      ("หน่วยรับตรวจ / หน่วยงาน", False, ["ชื่อกรม", "หน่วยรับตรวจ", "ชื่อหน่วยงาน", "ส่วนราชการ", "หน่วยงาน", "dept"]),
    "project":     ("ชื่อโครงการ / รายการสัญญา", True, ["ชื่อโครงการ", "โครงการ", "รายการ", "project"]),
    "contract_no": ("เลขที่สัญญา", False, ["เลขที่สัญญา", "contract"]),
    "date":        ("วันที่ลงนามสัญญา", False, ["วันที่ลงนาม", "วันที่สัญญา", "date"]),
    "vendor":      ("ชื่อคู่สัญญา / ผู้รับจ้าง", True, ["ชื่อนิติบุคคล", "คู่สัญญา", "ผู้รับจ้าง", "ผู้ชนะ", "ผู้ประกอบการ", "ผู้ขาย", "vendor", "winner"]),
    "vendor_id":   ("เลขประจำตัวผู้เสียภาษีของคู่สัญญา", False, ["เลขประจำตัวผู้เสียภาษีอากร(ผู้ขาย", "เลขประจำตัวผู้เสียภาษีคู่สัญญา", "tax id"]),
    "amount":      ("วงเงินตามสัญญา (บาท)", True, ["จำนวนเงินตามสัญญา", "วงเงินตามสัญญา", "ราคาที่ตกลง", "มูลค่าสัญญา", "วงเงิน", "จำนวนเงิน", "amount", "price"]),
    "method":      ("วิธีการจัดหา (ไม่มี = ดึงจากชื่อโครงการ)", False, ["วิธีการจัดหา", "วิธีจัดหา", "วิธีการจัดซื้อ", "method"]),
    "fund":        ("แหล่งที่มาของเงิน", False, ["แหล่งที่มาของเงิน", "แหล่งเงิน", "ประเภทงบ", "fund", "budget"]),
    "control_no":  ("เลขคุมสัญญา (ใช้ตัดรายการซ้ำ)", False, ["เลขคุมสัญญา"]),
    "cancel_date": ("วันที่ยกเลิกสัญญา", False, ["วันที่ยกเลิกสัญญา", "ยกเลิก"]),
}

ALL_KEYWORDS = [kw for _, _, kws in FIELDS.values() for kw in kws]

METHOD_CATS = ["ดำเนินการเอง/นวัตกรรม", "เฉพาะเจาะจง", "คัดเลือก", "เชิญชวนทั่วไป/e-bidding", "อื่น ๆ"]
FUND_CATS = ["เงินงบประมาณ", "งบกลาง", "เงินนอกงบประมาณ", "เงินอื่น ๆ (กู้/สะสม)"]


# ------------------------------------------------------------ อ่านไฟล์
def list_sheets(file) -> list:
    name = getattr(file, "name", str(file)).lower()
    if name.endswith(".csv"):
        return ["(CSV)"]
    file.seek(0) if hasattr(file, "seek") else None
    return pd.ExcelFile(file).sheet_names


def _read(file, sheet, header, nrows=None, dtype=None):
    if hasattr(file, "seek"):
        file.seek(0)
    name = getattr(file, "name", str(file)).lower()
    if name.endswith(".csv"):
        return pd.read_csv(file, header=header, nrows=nrows, encoding="utf-8-sig", dtype=dtype)
    return pd.read_excel(file, sheet_name=sheet, header=header, nrows=nrows, dtype=dtype)


def read_meta(file, sheet) -> dict:
    """อ่านหัวรายงานของไฟล์ e-GP เช่น 'คำค้น สำนักงาน...' และช่วงวันที่ค้นหา"""
    raw = _read(file, sheet, header=None, nrows=10)
    meta = {}
    for v in raw.iloc[:, 0].dropna().astype(str):
        t = v.strip()
        if t.startswith("คำค้น"):
            meta["agency"] = t.replace("คำค้น", "", 1).strip()
        elif t.startswith("วันที่เริ่มสัญญา"):
            meta["period"] = re.sub(r"\s+", " ", t)
        elif t.startswith("พบ"):
            meta["found"] = re.sub(r"\s+", " ", t)
    return meta


def detect_header_row(file, sheet) -> int:
    """หาแถวหัวตาราง (เริ่มนับ 1) จาก 30 แถวแรก โดยดูว่าแถวใดมีคำค้นมากที่สุด"""
    raw = _read(file, sheet, header=None, nrows=30)
    best_row, best_score = 0, -1
    for i, row in raw.iterrows():
        cells = [str(v) for v in row if pd.notna(v)]
        score = sum(any(kw.lower() in c.lower() for kw in ALL_KEYWORDS) for c in cells)
        if score > best_score:
            best_row, best_score = i, score
    return int(best_row) + 1


def read_table(file, sheet, header_row: int) -> pd.DataFrame:
    df = _read(file, sheet, header=header_row - 1, dtype=str)
    df.columns = [re.sub(r"\s+", " ", str(c)).strip() for c in df.columns]
    df = df.dropna(how="all")
    df = df.loc[:, ~df.columns.str.startswith("Unnamed")] if len(df.columns) else df
    return df.reset_index(drop=True)


def guess_mapping(columns) -> dict:
    """เดาคอลัมน์จากคำค้น โดยไม่เอาคอลัมน์รหัส/เลขประจำตัว มาเป็นชื่อ (ยกเว้นคำค้นระบุเอง)"""
    mapping, used = {}, set()
    for field, (_, _, kws) in FIELDS.items():
        for kw in kws:  # คำค้นเรียงจากเฉพาะเจาะจงไปกว้าง
            code_ok = any(w in kw for w in ("รหัส", "เลข"))
            hit = next((c for c in columns if c not in used and kw.lower() in c.lower()
                        and (code_ok or not any(w in c for w in ("รหัส", "เลขประจำตัว")))), None)
            if hit:
                mapping[field] = hit
                used.add(hit)
                break
    return mapping


# ------------------------------------------------------------ แปลงค่า
def to_number(v):
    if pd.isna(v):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).translate(THAI_DIGITS).replace(",", "")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group()) if m else None


THAI_MONTHS = {
    "มกราคม": 1, "กุมภาพันธ์": 2, "มีนาคม": 3, "เมษายน": 4, "พฤษภาคม": 5, "มิถุนายน": 6,
    "กรกฎาคม": 7, "สิงหาคม": 8, "กันยายน": 9, "ตุลาคม": 10, "พฤศจิกายน": 11, "ธันวาคม": 12,
    "ม.ค.": 1, "ก.พ.": 2, "มี.ค.": 3, "เม.ย.": 4, "พ.ค.": 5, "มิ.ย.": 6,
    "ก.ค.": 7, "ส.ค.": 8, "ก.ย.": 9, "ต.ค.": 10, "พ.ย.": 11, "ธ.ค.": 12,
}


def to_date(v):
    """รองรับทั้ง datetime และข้อความ เช่น 17/03/2568, 2025-03-17 (ปี พ.ศ. แปลงเป็น ค.ศ.)"""
    if v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NaT:
        return None
    if isinstance(v, (datetime, date, pd.Timestamp)):
        d = pd.Timestamp(v)
    else:
        s = str(v).translate(THAI_DIGITS).strip()
        if s in ("", "-", "nan", "None"):
            return None
        m = re.match(r"(\d{1,2})\s*([ก-ฮะ-์.]+)\s*(\d{4})", s)  # 23 มกราคม 2569
        if m and m.group(2) in THAI_MONTHS:
            yy = int(m.group(3))
            try:
                return pd.Timestamp(yy - 543 if yy > 2400 else yy, THAI_MONTHS[m.group(2)], int(m.group(1)))
            except ValueError:
                return None
        m = re.match(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})", s)
        if m:
            dd, mm, yy = map(int, m.groups())
            if yy > 2400:
                yy -= 543
            try:
                return pd.Timestamp(yy, mm, dd)
            except ValueError:
                return None
        d = pd.to_datetime(s, errors="coerce")
        if pd.isna(d):
            return None
    if d.year > 2400:
        try:
            d = d.replace(year=d.year - 543)
        except ValueError:
            return None
    return d


def fiscal_year_be(d):
    """ปีงบประมาณ (พ.ศ.) : 1 ต.ค. – 30 ก.ย."""
    if d is None or pd.isna(d):
        return None
    return d.year + (1 if d.month >= 10 else 0) + 543


_VENDOR_NOISE = [
    "บริษัท", "บจก.", "บมจ.", "จำกัด", "(มหาชน)", "มหาชน", "ห้างหุ้นส่วนจำกัด", "ห้างหุ้นส่วนสามัญ",
    "หจก.", "ร้าน", "co.,ltd.", "co., ltd.", "co.ltd", "company limited", "limited", "ltd.", "ltd",
]


def normalize_vendor(name) -> str:
    if name is None or (isinstance(name, float) and pd.isna(name)):
        return ""
    s = str(name).lower().strip()
    for w in _VENDOR_NOISE:
        s = s.replace(w, " ")
    return re.sub(r"[\s\"'“”.,]+", "", s)


def extract_method(text) -> str:
    """ดึงวลีวิธีจัดหาท้ายชื่อโครงการ เช่น '... ด้วยวิธีประกวดราคาอิเล็กทรอนิกส์ (e-bidding)'"""
    s = "" if text is None or (isinstance(text, float) and pd.isna(text)) else str(text)
    found = re.findall(r"วิธี[^\s(]*(?:\s*\([^)]*\))?", s)
    return found[-1].strip() if found else "ไม่ระบุวิธี"


def classify_method(text) -> str:
    s = "" if pd.isna(text) else str(text).lower()
    if "ดำเนินการเอง" in s or "นวัตกรรม" in s:
        return "ดำเนินการเอง/นวัตกรรม"
    if "เฉพาะเจาะจง" in s or "ตกลงราคา" in s:
        return "เฉพาะเจาะจง"
    if "คัดเลือก" in s:
        return "คัดเลือก"
    if any(k in s for k in ["e-bidding", "ประกวดราคา", "เชิญชวน", "ตลาดอิเล็ก", "e-market", "สอบราคา", "คัดเลือกทั่วไป"]):
        return "เชิญชวนทั่วไป/e-bidding"
    return "อื่น ๆ"


def classify_fund(text) -> str:
    s = "" if pd.isna(text) else str(text).lower()
    if not s.strip():
        return "เงินงบประมาณ"
    if "กู้" in s or "สะสม" in s or "อื่น" in s:
        return "เงินอื่น ๆ (กู้/สะสม)"
    if "นอกงบ" in s or "รายได้" in s or "กองทุน" in s or "เงินบำรุง" in s:
        return "เงินนอกงบประมาณ"
    if "งบกลาง" in s:
        return "งบกลาง"
    return "เงินงบประมาณ"


# ------------------------------------------------------------ สร้างตารางมาตรฐาน
def vendor_key(name, tax_id=None) -> str:
    """ใช้เลขประจำตัวผู้เสียภาษี 13 หลักถ้ามี (แม่นกว่าชื่อ) ไม่งั้นใช้ชื่อที่ตัดคำนำหน้าบริษัท"""
    if tax_id is not None and not (isinstance(tax_id, float) and pd.isna(tax_id)):
        digits = re.sub(r"\D", "", str(tax_id).translate(THAI_DIGITS))
        if len(digits) == 13:
            return "id:" + digits
    n = normalize_vendor(name)
    return "nm:" + n if n else ""


_LEADING_MARKS = re.compile(r"^[\u0E31\u0E34-\u0E3A\u0E47-\u0E4E\s]+")


def _blank(v) -> bool:
    return v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() in ("", "-", "nan", "None")


def build_contracts(df: pd.DataFrame, mapping: dict, agency_name: str = None, default_fund: str = None,
                    exclude_cancelled: bool = True, dedup: bool = True):
    """แปลงตารางดิบเป็นตารางมาตรฐาน คืนค่า (contracts, info)"""
    out = pd.DataFrame(index=df.index)
    for field in FIELDS:
        col = mapping.get(field)
        out[field] = df[col] if col in df.columns else None
    info = {"rows": 0, "cancelled": 0, "duplicates": 0, "no_amount": 0}

    out["project"] = out["project"].fillna("").astype(str).str.strip()
    out = out[out["project"] != ""]                  # ตัดแถวว่าง / แถวหัวตารางย่อย
    info["rows"] = len(out)
    if agency_name:
        out["agency"] = agency_name.strip()
    out["agency"] = out["agency"].fillna("").astype(str).str.strip()
    out["contract_no"] = out["contract_no"].fillna("").astype(str).str.strip().str.replace(_LEADING_MARKS, "", regex=True)
    out["vendor"] = out["vendor"].fillna("").astype(str).str.strip()
    out["amount"] = out["amount"].map(to_number)
    out["date"] = out["date"].map(to_date)
    out["fiscal_year"] = out["date"].map(fiscal_year_be)
    if mapping.get("method"):
        out["method"] = out["method"].fillna("").astype(str).str.strip()
        empty = out["method"] == ""
        out.loc[empty, "method"] = out.loc[empty, "project"].map(extract_method)
    else:
        out["method"] = out["project"].map(extract_method)
    out["fund"] = out["fund"].fillna("").astype(str).str.strip()
    if default_fund:
        out.loc[out["fund"] == "", "fund"] = default_fund
    out["vendor_key"] = [vendor_key(n, t) for n, t in zip(out["vendor"], out["vendor_id"])]

    if exclude_cancelled and mapping.get("cancel_date"):
        cancelled = ~out["cancel_date"].map(_blank)
        info["cancelled"] = int(cancelled.sum())
        out = out[~cancelled]
    if dedup:
        before = len(out)
        if mapping.get("control_no"):
            ctl = out["control_no"].fillna("").astype(str).str.replace(r"\.0$", "", regex=True).str.strip()
            dup = ctl.duplicated() & (ctl != "") & (ctl != "-")
        else:
            dup = out.duplicated(subset=["contract_no", "vendor_key", "amount", "project"])
        out = out[~dup]
        info["duplicates"] = before - len(out)

    out = out[(out["agency"] != "") & (out["agency"].str.lower() != "nan")]
    info["no_amount"] = int(out["amount"].isna().sum())
    out = out[out["amount"].notna()].reset_index(drop=True)
    out["row_id"] = range(1, len(out) + 1)
    return out, info


def apply_categories(contracts: pd.DataFrame, method_map: dict, fund_map: dict) -> pd.DataFrame:
    c = contracts.copy()
    c["method_cat"] = c["method"].map(lambda m: method_map.get(m, classify_method(m)))
    c["fund_cat"] = c["fund"].map(lambda f: fund_map.get(f, classify_fund(f)))
    return c


def template_bytes() -> bytes:
    """แม่แบบไฟล์นำเข้าที่ว่างพร้อมตัวอย่าง 1 แถว"""
    import io
    df = pd.DataFrame([{
        "หน่วยรับตรวจ": "สำนักงานตัวอย่าง",
        "ชื่อโครงการ": "จ้างก่อสร้างอาคารสำนักงาน",
        "เลขที่สัญญา": "1/2568",
        "วันที่ลงนามสัญญา": "17/03/2568",
        "ชื่อคู่สัญญา": "บริษัท ตัวอย่าง จำกัด",
        "วงเงินตามสัญญา": 12687300,
        "วิธีการจัดหา": "e-bidding",
        "แหล่งที่มาของเงิน": "เงินงบประมาณ",
    }])
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    return buf.getvalue()
