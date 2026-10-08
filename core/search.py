"""ค้นหาสัญญาตามเรื่องที่สนใจ (คำค้นในชื่อโครงการ / คู่สัญญา)"""
import io
import re

import pandas as pd

from .data_io import THAI_DIGITS

# ชุดคำค้นตั้งต้น — แก้ไข/เพิ่มได้ในแอป (บันทึกไว้ใน config/criteria.json)
DEFAULT_TOPICS = {
    "จ้างที่ปรึกษา/ศึกษา/วิจัย": ["ที่ปรึกษา", "consult", "จ้างศึกษา", "วิจัย", "ประเมินผล", "วิเคราะห์ข้อมูล", "จ้างออกแบบ"],
    "ผลิตสื่อการเรียนการสอน": ["สื่อการเรียน", "สื่อการสอน", "สื่อการศึกษา", "บทเรียน", "e-learning"],
    "ผลิตสื่อประชาสัมพันธ์/โฆษณา": ["ประชาสัมพันธ์", "โฆษณา", "ผลิตสื่อ", "เผยแพร่", "สื่อออนไลน์"],
    "พัฒนาระบบสารสนเทศ/ซอฟต์แวร์": ["พัฒนาระบบ", "พัฒนาเว็บไซต์", "ซอฟต์แวร์", "software", "แอปพลิเคชัน", "application"],
    "เช่า/บำรุงรักษาระบบคอมพิวเตอร์": ["บำรุงรักษาระบบ", "เช่าระบบ", "เช่าใช้ระบบ", "คลาวด์", "cloud", "data center",
                                       "แม่ข่าย", "server", "เครือข่าย", "network", "firewall", "ลิขสิทธิ์"],
    "อินเทอร์เน็ต/โทรคมนาคม": ["อินเทอร์เน็ต", "อินเตอร์เน็ต", "สัญญาณ", "โทรศัพท์"],
    "ครุภัณฑ์คอมพิวเตอร์": ["คอมพิวเตอร์", "computer", "โน้ตบุ๊ก", "notebook", "แท็บเล็ต"],
    "ครุภัณฑ์การศึกษา/ห้องปฏิบัติการ": ["ห้องปฏิบัติการ", "ชุดฝึก", "ชุดปฏิบัติการ", "ห้องเรียน", "ครุภัณฑ์"],
    "ก่อสร้าง/ปรับปรุงอาคาร": ["ก่อสร้าง", "ปรับปรุงอาคาร", "ซ่อมแซมอาคาร", "ปรับปรุงห้อง"],
    "เช่าอาคาร/สถานที่": ["เช่าอาคาร", "เช่าสำนักงาน", "เช่าพื้นที่"],
    "จ้างเหมาทำความสะอาด/รักษาความปลอดภัย": ["ทำความสะอาด", "รักษาความปลอดภัย", "รปภ"],
    "จัดอบรม/สัมมนา/ประชุมวิชาการ": ["อบรม", "สัมมนา", "ประชุมวิชาการ", "จัดงาน", "นิทรรศการ"],
    "วัสดุ/ถ่ายเอกสาร/สิ่งพิมพ์": ["วัสดุ", "ถ่ายเอกสาร", "จ้างพิมพ์", "สิ่งพิมพ์", "พิมพ์หนังสือ"],
}

_SPACE = re.compile(r"[\s\u200b\u200c\u200d\ufeff]+")


def norm(text) -> str:
    """ทำให้เทียบข้อความได้: ตัวพิมพ์เล็ก เลขไทย->อารบิก ตัดช่องว่าง และรวม 'ํา' ที่พิมพ์แยกเป็น 'ำ'"""
    if text is None or (isinstance(text, float) and pd.isna(text)):
        return ""
    s = str(text).translate(THAI_DIGITS).lower()
    s = s.replace("\u0e4d\u0e32", "\u0e33")
    return _SPACE.sub("", s)


def parse_keywords(text: str) -> list:
    """แยกคำค้นด้วยการขึ้นบรรทัดใหม่ หรือเครื่องหมาย , ;"""
    parts = re.split(r"[\n,;]+", text or "")
    seen, out = set(), []
    for p in parts:
        p = p.strip()
        if p and norm(p) not in seen:
            seen.add(norm(p))
            out.append(p)
    return out


def search(contracts: pd.DataFrame, keywords: list, exclude: list = None, mode: str = "any",
           fields=("project",)) -> pd.DataFrame:
    """คืนสัญญาที่ตรงคำค้น พร้อมคอลัมน์ matched = คำที่พบ"""
    if contracts is None or contracts.empty or not keywords:
        return contracts.iloc[0:0].assign(matched="") if contracts is not None else pd.DataFrame()
    kws = [(k, norm(k)) for k in keywords if norm(k)]
    exc = [norm(k) for k in (exclude or []) if norm(k)]
    text = contracts[list(fields)].astype(str).agg(" ".join, axis=1).map(norm)
    matched = text.map(lambda t: [k for k, nk in kws if nk in t])
    if mode == "all":
        keep = matched.map(len) == len(kws)
    else:
        keep = matched.map(len) > 0
    if exc:
        keep &= ~text.map(lambda t: any(e in t for e in exc))
    out = contracts[keep].copy()
    out["matched"] = matched[keep].map(", ".join)
    return out


def summarize_by_agency(found: pd.DataFrame) -> pd.DataFrame:
    if found.empty:
        return pd.DataFrame(columns=["agency", "n", "total", "max", "vendors", "top_vendor", "methods"])
    rows = []
    for ag, g in found.groupby("agency"):
        vc = g.groupby("vendor_key")["vendor"].agg(["first", "size"]).sort_values("size", ascending=False)
        top = f"{vc.iloc[0]['first']} ({vc.iloc[0]['size']})" if len(vc) else "-"
        rows.append({
            "agency": ag, "n": len(g), "total": g["amount"].sum(), "max": g["amount"].max(),
            "vendors": g["vendor_key"].nunique(), "top_vendor": top,
            "methods": ", ".join(f"{k} {v}" for k, v in g["method_cat"].value_counts().items()),
        })
    return pd.DataFrame(rows).sort_values("total", ascending=False).reset_index(drop=True)


def results_excel(title: str, keywords: list, summary: pd.DataFrame, found: pd.DataFrame) -> bytes:
    from openpyxl.styles import Alignment, Font, PatternFill
    font = Font(name="TH SarabunIT๙", size=14)
    bold = Font(name="TH SarabunIT๙", size=14, bold=True)
    head = PatternFill("solid", fgColor="DCE6F1")

    s = summary.rename(columns={"agency": "หน่วยงาน", "n": "จำนวนสัญญา", "total": "วงเงินรวม (บาท)",
                                "max": "วงเงินสูงสุด (บาท)", "vendors": "จำนวนคู่สัญญา",
                                "top_vendor": "คู่สัญญาที่พบบ่อย (จำนวนสัญญา)", "methods": "วิธีจัดหา"})
    cols = ["agency"] + (["main_tag"] if "main_tag" in found else []) + [
        "project", "contract_no", "date", "vendor", "amount", "method_cat", "matched"]
    d = found[cols].copy()
    d["date"] = d["date"].map(lambda x: None if x is None or pd.isna(x) else pd.Timestamp(x).to_pydatetime())
    d = d.sort_values(["agency", "amount"], ascending=[True, False]).rename(columns={
        "agency": "หน่วยงาน", "main_tag": "หมวดเรื่อง", "project": "ชื่อโครงการ", "contract_no": "เลขที่สัญญา", "date": "วันที่ลงนาม",
        "vendor": "คู่สัญญา", "amount": "วงเงิน (บาท)", "method_cat": "วิธีจัดหา", "matched": "คำที่พบ"})

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for name, df, widths in [("สรุปรายหน่วยงาน", s, [45, 12, 18, 18, 12, 45, 45]),
                                 ("รายการสัญญา", d, [35, 26, 70, 14, 13, 40, 18, 22, 20][:len(d.columns)] if "หมวดเรื่อง" in d else [35, 70, 14, 13, 40, 18, 22, 20])]:
            df.to_excel(xw, sheet_name=name, index=False, startrow=2)
            ws = xw.sheets[name]
            ws["A1"] = f"ผลการค้นหาเรื่อง: {title}"
            ws["A2"] = "คำค้น: " + ", ".join(keywords)
            ws["A1"].font, ws["A2"].font = bold, font
            for row in ws.iter_rows(min_row=3, max_row=ws.max_row):
                for cell in row:
                    cell.font = bold if cell.row == 3 else font
                    cell.alignment = Alignment(vertical="top", wrap_text=True)
                    if cell.row == 3:
                        cell.fill = head
                    hdr = ws.cell(3, cell.column).value or ""
                    if "บาท" in hdr and cell.row > 3:
                        cell.number_format = "#,##0.00"
                    if hdr == "วันที่ลงนาม" and cell.row > 3:
                        cell.number_format = "dd/mm/yyyy"
            for i, w in enumerate(widths, start=1):
                ws.column_dimensions[ws.cell(3, i).column_letter].width = w
            ws.freeze_panes = "A4"
            ws.auto_filter.ref = f"A3:{ws.cell(3, len(df.columns)).column_letter}{max(4, ws.max_row)}"
    return buf.getvalue()
