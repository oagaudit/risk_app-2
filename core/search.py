"""ค้นหาสัญญาตามเรื่องที่สนใจ (คำค้นในชื่อโครงการ / คู่สัญญา)"""
import io
import re

import pandas as pd

from .data_io import THAI_DIGITS

# ชุดคำค้นตั้งต้น — แก้ไข/เพิ่มได้ในแอป (บันทึกไว้ใน config/criteria.json)
BASE_TOPICS = {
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
    # ---- เพิ่มจากข้อมูล 11 หน่วยรับตรวจ (ต.ค. 2569) — ลำดับมีผล: หมวดเฉพาะก่อน หมวดกว้างไว้ท้าย
    "อาหารเสริม (นม) โรงเรียน": ["อาหารเสริม", "นมโรงเรียน", "นมพาสเจอร์ไรส์", "นมยูเอชที", "นม UHT"],
    "หนังสือเรียน/หนังสือ": ["หนังสือเรียน", "แบบเรียน", "แบบฝึกหัด", "หนังสือพระราชนิพนธ์", "จัดซื้อหนังสือ"],
    "จัดสอบ/ทดสอบทางการศึกษา": ["แบบทดสอบ", "กระดาษคำตอบ", "จัดสอบ", "O-NET", "I-NET", "N-NET", "V-NET",
                                "สอบคัดเลือก", "ประมวลผลคะแนน"],
    "จ้างเหมาบุคลากร": ["จัดหาบุคลากร", "เพื่อปฏิบัติงาน", "บริการพนักงาน", "พนักงานสนับสนุน", "จ้างเหมาบุคคล",
                        "เพื่อดำเนินงาน"],
    "บริการอาคารสถานที่ (ภูมิทัศน์/ซักรีด/ระบบอาคาร)": ["ภูมิทัศน์", "ดูแลสวน", "ซัก อบ รีด", "ซักอบรีด", "รักษาความสะอาด",
                                                       "เครื่องปรับอากาศ", "ลิฟต์", "ดับเพลิง", "กล้องวงจรปิด",
                                                       "เครื่องกำเนิดไฟฟ้า", "building automation", "ระบบลมอัด",
                                                       "ซ่อมแซมโครงสร้าง"],
    "ขนส่ง/คลังสินค้า": ["ขนส่ง", "ขนย้าย", "จัดเก็บ", "คลังสินค้า", "เก็บสินค้า", "กระจายสินค้า"],
    "ยานพาหนะ (ซื้อ/เช่า/จ้างรถ)": ["ซื้อรถ", "เช่ารถ", "รถตู้", "รถยนต์", "รถโดยสาร", "มินิบัส", "รถบรรทุก", "รถ 6 ล้อ",
                                   "รถสวัสดิการ", "รถส่งเสริม"],
    "ยาและเวชภัณฑ์": ["ซื้อยา", "จัดซื้อยา", "ยากลุ่ม", "เวชภัณฑ์", "ยาสมุนไพร", "จ้างผลิตยา", "ยาแช่", "ยาทา", "ยาแผ่น"],
    "บริการทางการแพทย์/ตรวจวิเคราะห์/วิจัยยา": ["ตรวจสุขภาพ", "ตรวจวิเคราะห์", "hospital", "ลูกประคบ", "ทางคลินิก", "ชีวสมมูล"],
    "เชื้อเพลิง/พลังงาน": ["ก๊าซ", "LPG", "เชื้อเพลิง", "น้ำมันเชื้อเพลิง"],
    "แพลตฟอร์ม/ระบบสารสนเทศอื่น": ["แพลตฟอร์ม", "platform", "ระบบสารสนเทศ", "self service", "intrusion", "ปัญญาประดิษฐ์",
                                   "line official", "line oa"],
    "ของที่ระลึก/เครื่องแต่งกาย": ["ของที่ระลึก", "ของตอบแทน", "เข็มเชิดชู", "เข็มที่ระลึก", "โล่", "เกียรติบัตร", "ชุดวอร์ม",
                                   "ตัดเสื้อ", "ตัดชุด", "เครื่องแบบ"],
    "กิจกรรม/โครงการพัฒนาผู้เรียน": ["จัดกิจกรรม", "ศึกษาดูงาน", "camp", "run for", "พัฒนาผู้เรียน", "เด็กและเยาวชน",
                                     "การเรียนการสอน"],
    "เครื่องจักร/ครุภัณฑ์อื่น": ["ซื้อเครื่อง", "ซื้อพร้อมติดตั้ง", "เครื่องจักร", "reactor", "mixer", "isolator", "tank",
                                 "อุปกรณ์", "change part", "กระดาษ", "ตู้เก็บ", "สายพาน", "conveyor", "vacuum", "forming",
                                 "ชุดสาก", "เครื่องชั่ง", "micropipette"],
    "บำรุงรักษา/ซ่อมแซมอื่น": ["บำรุงรักษา", "ซ่อมแซม", "ซ่อมบำรุง"],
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


# ---- รุ่นปรับปรุง (ต.ค. 2569 ชุดที่ 2) — ใช้ทั้งกับค่าเริ่มต้น และปุ่ม "อัปเดตหมวดมาตรฐาน" ในแอป
STANDARD_VERSION = 2
STANDARD_UPDATE_KW = {   # เพิ่มคำค้นเข้าหมวดมาตรฐานที่มีอยู่
 "จ้างที่ปรึกษา/ศึกษา/วิจัย": ["สำรวจความคิดเห็น", "จัดทำยุทธศาสตร์", "จัดทำแผน", "ข้อมูลสภาวะ", "ข้อมูลตลาด", "บ่มเพาะ"],
 "ผลิตสื่อประชาสัมพันธ์/โฆษณา": ["corporate brand", "สื่อสารองค์กร"],
 "พัฒนาระบบสารสนเทศ/ซอฟต์แวร์": ["สิทธิ์การใช้งาน", "license", "ไลเซนส์", "ต่ออายุระบบ", "change request", "พัฒนาดิจิ",
                                  "เอกสารอิเล็กทรอนิกส์", "ลายมือชื่ออิเล็กทรอนิกส์", "ocr", "ซื้อโปรแกรม", "contact center"],
 "ก่อสร้าง/ปรับปรุงอาคาร": ["ตกแต่ง", "ปรับปรุงสวน", "ปูพื้น", "ติดตั้งบัว"],
 "วัสดุ/ถ่ายเอกสาร/สิ่งพิมพ์": ["จัดพิมพ์", "กระดาษ", "สมุด"],
 "ครุภัณฑ์คอมพิวเตอร์": ["ลายนิ้วมือ", "เครื่องสำรองไฟ"],
 "จ้างเหมาบุคลากร": ["outsource", "จัดหาพนักงาน"],
 "บริการอาคารสถานที่ (ภูมิทัศน์/ซักรีด/ระบบอาคาร)": ["hvac", "ระบบอากาศ", "ฉนวน", "alarm", "ระบบแจ้งเตือน", "air audit", "ซักรีด"],
 "ขนส่ง/คลังสินค้า": ["แช่เย็น"],
 "บริการทางการแพทย์/ตรวจวิเคราะห์/วิจัยยา": ["สวัสดิการรักษาพยาบาล", "พัฒนาด้านสุขภาพ"],
 "เชื้อเพลิง/พลังงาน": ["น้ำมันดีเซล", "ดีเซล", "เบนซิน", "แก๊สโซฮอล์"],
 "กิจกรรม/โครงการพัฒนาผู้เรียน": ["active learning", "จัดการเรียนรู้", "นวัตกรรมเพื่อยกระดับ"],
}
DEPRECATED_KW = {"เครื่องจักร/ครุภัณฑ์อื่น": ["กระดาษ"]}   # คำที่เคยใส่ผิดหมวดในรุ่นก่อน
STANDARD_NEW_TOPICS = {  # แทรกก่อนหมวดกว้าง
 "ความมั่นคงปลอดภัยไซเบอร์": ["ไซเบอร์", "cyber", "security operation", "(soc)", "ภัยคุกคาม", "patch management",
                              "endpoint", "ถูกบุกรุก"],
 "ข้อมูลส่วนบุคคล/ธรรมาภิบาลข้อมูล": ["ข้อมูลส่วนบุคคล", "pdpa", "ธรรมาภิบาลข้อมูล"],
 "อุปกรณ์เครือข่ายคอมพิวเตอร์": ["router", "core switch", "switch", "access point", "เครือข่ายหลัก"],
 "ระบบประชุม/ภาพและเสียง/ถ่ายทอด": ["ประชุมทางไกล", "video conference", "streaming", "ภาพและเสียง", "ขยายเสียง",
                                    "เครื่องเสียง", "ดาวเทียม", "ถ่ายทอดสด", "ถ่ายทำ"],
 "เครื่องมือวิทยาศาสตร์/ห้องแล็บ": ["hplc", "ftir", "spectrometer", "สเปกโตร", "สเปคโตร", "โครมาโทกราฟ", "chromatograph",
                                    "dissolution", "ทดสอบการละลาย", "เครื่องชั่ง", "micropipette", "กล้องจุลทรรศน์",
                                    "เครื่องวิเคราะห์", "nmr", "x-ray", "endotoxin", "colony", "laminar", "autoclave",
                                    "freezer", "ตู้แช่แข็ง", "ตู้ควบคุมอุณหภูมิ", "ไทเทรต", "ระเหยสาร", "เครื่องอ่านปฏิกิริยา",
                                    "tlc", "ชุดทดลอง", "เครื่องทดสอบ", "เครื่องวัด", "เก็บตัวอย่าง", "ล้างเครื่องแก้ว",
                                    "ทำความร้อน-เย็น", "ตู้เก็บ reference", "เซลล์เพาะเลี้ยง"],
 "เครื่องจักร/อะไหล่สายการผลิต": ["change part", "ชุดสาก", "forming", "blister", "reactor", "mixer", "tank", "conveyor",
                                  "สายพาน", "vacuum", "isolator", "pulverizer", "compactor", "microfluidizer", "เครื่องเข้าแผง",
                                  "แกรนูล", "จัดเรียงขวด", "ติดเอกสารกำกับ", "canister", "vibrator bowl", "stainless tray",
                                  "อบฆ่าเชื้อ", "โพลีเปปไทด์", "สำหรับการพิมพ์ lot", "พ่นสารละลาย", "เชื่อมต่อสายยาง",
                                  "ผนึกสายยาง", "ป้อนเม็ดยา", "ตรวจสอบความถูกต้องของระบบผลิต", "เครื่องพิมพ์ laser"],
 "วัสดุวิทยาศาสตร์/วัสดุสิ้นเปลือง": ["น้ำยา", "สารเคมี", "reagent", "เลี้ยงเซลล์", "เจลสำหรับแช่แข็ง", "น้ำแข็ง", "กรงเหล็ก"],
 "เฟอร์นิเจอร์/ครุภัณฑ์สำนักงาน": ["เฟอร์นิเจอร์", "ครุภัณฑ์สำนักงาน"],
}
GENERIC = ["เครื่องจักร/ครุภัณฑ์อื่น", "บำรุงรักษา/ซ่อมแซมอื่น"]



def _kw(v):
    return list(v.get("keywords", [])) if isinstance(v, dict) else list(v or [])


def _exc(v):
    return list(v.get("exclude", [])) if isinstance(v, dict) else []


def sync_standard(topics: dict):
    """เติมคำค้นมาตรฐานรุ่นใหม่เข้าหมวดที่มีอยู่ + แทรกหมวดใหม่ไว้ก่อนหมวดกว้าง
    ไม่ลบหมวดหรือคำค้น/คำยกเว้นที่ผู้ใช้ใส่เอง (ยกเว้นคำที่แอปเคยใส่ผิดหมวด)
    คืนค่า (หมวดชุดใหม่, รายชื่อหมวดที่เพิ่ม, {หมวด: คำค้นที่เพิ่ม})"""
    out, updated = {}, {}
    for n, v in topics.items():
        kws, exc = _kw(v), _exc(v)
        kws = [k for k in kws if k not in DEPRECATED_KW.get(n, [])]
        add = [k for k in STANDARD_UPDATE_KW.get(n, []) if norm(k) not in {norm(x) for x in kws}]
        if add:
            updated[n] = add
        kws += add
        out[n] = {"keywords": kws, "exclude": exc} if exc else kws
    added = [n for n in STANDARD_NEW_TOPICS if n not in out]
    items = list(out.items())
    pos = next((i for i, (n, _) in enumerate(items) if n in GENERIC), len(items))
    items = items[:pos] + [(n, list(STANDARD_NEW_TOPICS[n])) for n in added] + items[pos:]
    return dict(items), added, updated


def standard_pending(topics: dict) -> int:
    """จำนวนหมวด/คำค้นมาตรฐานที่ยังไม่ได้อัปเดต (0 = เป็นรุ่นล่าสุดแล้ว)"""
    _, added, updated = sync_standard(topics)
    base_missing = [n for n in BASE_TOPICS if n not in topics]
    return len(added) + len(updated) + len(base_missing)


def update_standard(topics: dict):
    """เพิ่มหมวดมาตรฐานเดิมที่ยังไม่มี (ก่อนหมวดกว้าง) แล้วอัปเดตเป็นรุ่นล่าสุด"""
    items = list(topics.items())
    missing = [(n, v) for n, v in BASE_TOPICS.items() if n not in topics and n not in GENERIC]
    pos = next((i for i, (n, _) in enumerate(items) if n in GENERIC), len(items))
    items = items[:pos] + missing + items[pos:] + [(n, v) for n, v in BASE_TOPICS.items()
                                                  if n in GENERIC and n not in topics]
    new, added, updated = sync_standard(dict(items))
    return new, [n for n, _ in missing] + added + [n for n in GENERIC if n not in topics], updated


DEFAULT_TOPICS = sync_standard(BASE_TOPICS)[0]
