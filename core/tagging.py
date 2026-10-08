"""จัดหมวดเรื่อง (แท็ก) ให้สัญญาแต่ละรายการ + ตัดคำหาคำที่พบบ่อยเพื่อช่วยตั้งหมวดใหม่

หลักการ: ใช้กฎคำค้นของแต่ละหมวด (ชุดเดียวกับหน้า "ค้นหาตามเรื่อง")
- หมวดหลัก = หมวดแรกในตารางที่ตรง (เรียงลำดับความสำคัญได้)
- หมวดทั้งหมด = ทุกหมวดที่ตรง คั่นด้วย " | "
ผลลัพธ์อธิบายได้ว่าติดหมวดเพราะคำไหน เหมาะกับงานตรวจสอบ
"""
import io
import re
from collections import Counter

import pandas as pd

from .search import norm

UNTAGGED = "ยังไม่จัดหมวด"

# ------------------------------------------------------------ กฎของหมวด
def topic_keywords(v) -> list:
    return list(v.get("keywords", [])) if isinstance(v, dict) else list(v or [])


def topic_excludes(v) -> list:
    return list(v.get("exclude", [])) if isinstance(v, dict) else []


def make_topic(keywords, exclude):
    """เก็บแบบรายการคำ ถ้าไม่มีคำยกเว้น (เข้ากันได้กับไฟล์ตั้งค่าเดิม)"""
    return {"keywords": keywords, "exclude": exclude} if exclude else keywords


def compile_rules(topics: dict) -> list:
    rules = []
    for name, v in topics.items():
        kws = [(k, norm(k)) for k in topic_keywords(v) if norm(k)]
        exc = [norm(k) for k in topic_excludes(v) if norm(k)]
        if kws:
            rules.append((name, kws, exc))
    return rules


# ------------------------------------------------------------ ทำความสะอาดชื่อโครงการ
_PREFIX = re.compile(r"^\s*(ประกวดราคา|ประกาศเชิญชวน|ประกาศ|e-bidding)\s*", re.I)
_METHOD_TAIL = re.compile(r"\s*(โดย|ด้วย)?วิธี(ประกวดราคา|เฉพาะเจาะจง|คัดเลือก|ประกาศ|ตลาด|สอบราคา|e-|ดำเนินการเอง|การจัดหา).*$")


def clean_subject(project) -> str:
    """ตัดคำนำหน้า 'ประกวดราคา' และวลีวิธีจัดหาท้ายชื่อ เหลือแต่ชื่องาน"""
    s = "" if project is None or (isinstance(project, float) and pd.isna(project)) else str(project)
    s = _PREFIX.sub("", s)
    s = _METHOD_TAIL.sub("", s)
    return re.sub(r"\s+", " ", s).strip()


def procurement_type(subject: str) -> str:
    s = norm(subject)
    if s.startswith("ซื้อ"):
        return "ซื้อ"
    if s.startswith("เช่า"):
        return "เช่า"
    if s.startswith("จ้างก่อสร้าง") or s.startswith("ก่อสร้าง"):
        return "จ้างก่อสร้าง"
    if s.startswith("จ้างที่ปรึกษา"):
        return "จ้างที่ปรึกษา"
    if s.startswith("จ้างออกแบบ") or s.startswith("จ้างควบคุมงาน"):
        return "จ้างออกแบบ/ควบคุมงาน"
    if s.startswith("จ้าง"):
        return "จ้างทำของ/บริการ"
    return "อื่น ๆ"


# ------------------------------------------------------------ ติดแท็ก
def contract_key(r) -> str:
    """รหัสอ้างอิงสัญญา (ใช้ร่วมกับ ปม.2) สำหรับจำหมวดที่ผู้ใช้กำหนดเอง"""
    return f"{r['agency']}|{r['contract_no']}|{str(r['project'])[:80]}|{float(r['amount']):.2f}"


def clean_manual(manual) -> dict:
    """เก็บเฉพาะหมวดที่เป็นข้อความจริง (ตัดค่าว่าง/NaN ที่อาจหลุดมาจากตาราง)"""
    if not isinstance(manual, dict):
        return {}
    return {str(k): v.strip() for k, v in manual.items() if isinstance(v, str) and v.strip()}


def tag_contracts(contracts: pd.DataFrame, topics: dict, manual: dict = None) -> pd.DataFrame:
    """manual = {รหัสสัญญา: หมวด} ที่ผู้ประเมินกำหนดเอง จะใช้แทนผลจากกฎคำค้น"""
    manual = clean_manual(manual)
    c = contracts.copy()
    c["subject"] = c["project"].map(clean_subject)
    c["ptype"] = c["subject"].map(procurement_type)
    rules = compile_rules(topics)
    texts = c["subject"].map(norm)
    tags, hits = [], []
    for t in texts:
        found, words = [], []
        for name, kws, exc in rules:
            m = [k for k, nk in kws if nk in t]
            if m and not any(e in t for e in exc):
                found.append(name)
                words += m
        tags.append(found)
        hits.append(", ".join(dict.fromkeys(words)))
    c["main_tag"] = [f[0] if f else UNTAGGED for f in tags]
    c["tags"] = [" | ".join(f) if f else UNTAGGED for f in tags]
    c["n_tags"] = [len(f) for f in tags]
    c["tag_hits"] = hits
    c["tag_source"] = ["กฎคำค้น" if f else "" for f in tags]
    c["key"] = c.apply(contract_key, axis=1) if len(c) else pd.Series(dtype=str)
    if manual:
        for i in c.index[c["key"].isin(manual.keys())]:
            m = manual[c.at[i, "key"]]
            rule_tags = [t for t in tags[c.index.get_loc(i)] if t != m]
            c.at[i, "main_tag"] = m
            c.at[i, "tags"] = " | ".join([m] + rule_tags)
            c.at[i, "n_tags"] = 1 + len(rule_tags)
            c.at[i, "tag_source"] = "กำหนดเอง"
    return c


# ------------------------------------------------------------ ตัดคำหาคำที่พบบ่อย
DOMAIN_STOP = {
    "ประกวดราคา", "จ้าง", "ซื้อ", "เช่า", "เหมา", "จำนวน", "รายการ", "โครงการ", "ประจำปี", "ปีงบประมาณ",
    "งบประมาณ", "พ.ศ.", "พ.ศ", "สำนักงาน", "ด้วย", "วิธี", "โดย", "อิเล็กทรอนิกส์", "ตำบล", "อำเภอ", "จังหวัด",
    "เขต", "แขวง", "ชุด", "หลัง", "แห่ง", "งาน", "บริการ", "ระบบ", "ของ", "และ", "สำหรับ", "เพื่อ", "ใน", "ที่",
    "การ", "ความ", "พร้อม", "ภายใน", "ประจำ", "กรุงเทพมหานคร", "อาคาร", "ห้อง", "เมือง", "ถนน", "ชั้น",
    "แห่งชาติ", "e-bidding", "bidding", "ปี", "ราย", "ครั้ง", "ต่อ", "อายุ", "โครง",
}

try:  # ตัดคำภาษาไทยด้วย PyThaiNLP ถ้าติดตั้งไว้ ไม่มีก็ใช้วิธีแยกแบบง่าย
    from pythainlp.corpus import thai_stopwords
    from pythainlp.tokenize import word_tokenize as _tok

    _STOP = set(thai_stopwords()) | DOMAIN_STOP
    HAS_THAI_NLP = True
except Exception:  # pragma: no cover
    _tok = None
    _STOP = DOMAIN_STOP
    HAS_THAI_NLP = False

_THAI = re.compile(r"[ก-๙]")


_LOCATION = re.compile(r"(ตำบล|แขวง|อำเภอ|เขต\s*[\d๐-๙]|จังหวัด|ถนน|ต\.|อ\.|จ\.).*$")


def _keep(t: str) -> bool:
    if not t or t.lower() in _STOP or t in _STOP or re.fullmatch(r"[\d.,๐-๙\-x×]+", t):
        return False
    if re.fullmatch(r"[ก-ฮ]{3,6}", t):  # ชื่อย่อ เช่น สปสช สพฐ ไม่บอกเรื่องของงาน
        return False
    if _THAI.search(t):
        return len(t) >= 2
    return len(t) >= 3


def tokenize(text: str, keep_gaps: bool = False) -> list:
    """ตัดคำ ตัดชื่อสถานที่ท้ายข้อความ และคำทั่วไป; keep_gaps=True คืน None แทนคำที่ตัดทิ้ง"""
    text = _LOCATION.sub("", text or "")
    text = re.sub(r"[()\[\]\"“”'‘’:;/\\,]+", " ", text)
    toks = _tok(text, engine="newmm", keep_whitespace=False) if _tok is not None else text.split()
    out = []
    for t in toks:
        t = t.strip(" .-_")
        if _keep(t):
            out.append(t)
        elif keep_gaps:
            out.append(None)
    return out


def frequent_terms(subjects, extra_stop=(), top=40, min_docs=2) -> pd.DataFrame:
    """คำและวลี (2 คำติดกัน) ที่พบในหลายสัญญา — ใช้ช่วยตั้งหมวดใหม่"""
    extra = set(extra_stop)
    uni, bi, example = Counter(), Counter(), {}
    for s in subjects:
        seq = [None if t in extra else t for t in tokenize(s, keep_gaps=True)]
        toks = [t for t in seq if t]
        phrases = set()
        for a, b in zip(seq, seq[1:]):  # วลี = 2 คำที่อยู่ติดกันจริงในชื่อโครงการ
            if not a or not b:
                continue
            joiner = "" if _THAI.search(a[-1:]) and _THAI.search(b[:1]) else " "
            phrases.add(a + joiner + b)
        for g in set(toks):
            uni[g] += 1
            example.setdefault(g, s)
        for g in phrases:
            bi[g] += 1
            example.setdefault(g, s)
    rows = [{"คำ": k, "จำนวนสัญญา": v, "ชนิด": "วลี", "ตัวอย่าง": example[k][:90]}
            for k, v in bi.items() if v >= min_docs]
    covered = {}  # คำเดี่ยวที่อยู่ในวลีซึ่งพบจำนวนเท่ากัน ไม่ต้องแสดงซ้ำ
    for r in rows:
        for k, v in uni.items():
            if v == r["จำนวนสัญญา"] and k in r["คำ"]:
                covered[k] = True
    rows += [{"คำ": k, "จำนวนสัญญา": v, "ชนิด": "คำ", "ตัวอย่าง": example[k][:90]}
             for k, v in uni.items() if v >= min_docs and k not in covered]
    df = pd.DataFrame(rows, columns=["คำ", "จำนวนสัญญา", "ชนิด", "ตัวอย่าง"])
    if df.empty:
        return df
    return df.sort_values(["จำนวนสัญญา", "ชนิด"], ascending=[False, False]).head(top).reset_index(drop=True)


def agency_stopwords(agencies) -> set:
    out = set()
    for a in agencies:
        out |= {t for t in tokenize(a) if t}
    return out


# ------------------------------------------------------------ ส่งออก
TAG_EXPORT_COLS = [
    ("agency", "หน่วยงาน"), ("main_tag", "หมวดหลัก"), ("tags", "หมวดทั้งหมด"), ("tag_hits", "คำที่พบ"),
    ("tag_source", "ที่มาของหมวด"),
    ("ptype", "ประเภทการจัดหา"), ("subject", "ชื่องาน (ตัดคำนำหน้า/วิธีจัดหา)"), ("project", "ชื่อโครงการเต็ม"),
    ("contract_no", "เลขที่สัญญา"), ("date", "วันที่ลงนาม"), ("vendor", "คู่สัญญา"), ("amount", "วงเงิน (บาท)"),
    ("method_cat", "วิธีจัดหา"), ("fund_cat", "แหล่งเงิน"),
]


def tagged_excel(tagged: pd.DataFrame, topics: dict) -> bytes:
    from openpyxl.styles import Alignment, Font, PatternFill
    font = Font(name="TH SarabunIT๙", size=14)
    bold = Font(name="TH SarabunIT๙", size=14, bold=True)
    head = PatternFill("solid", fgColor="DCE6F1")

    d = tagged[[k for k, _ in TAG_EXPORT_COLS]].copy()
    d["date"] = d["date"].map(lambda x: None if x is None or pd.isna(x) else pd.Timestamp(x).to_pydatetime())
    d = d.sort_values(["agency", "main_tag", "amount"], ascending=[True, True, False])
    d.columns = [t for _, t in TAG_EXPORT_COLS]

    pv_n = pd.pivot_table(tagged, index="main_tag", columns="agency", values="amount", aggfunc="count",
                          fill_value=0, margins=True, margins_name="รวม")
    pv_a = pd.pivot_table(tagged, index="main_tag", columns="agency", values="amount", aggfunc="sum",
                          fill_value=0, margins=True, margins_name="รวม")
    rules = pd.DataFrame([{"ลำดับ": i + 1, "หมวด": n, "คำค้น": ", ".join(topic_keywords(v)),
                           "คำยกเว้น": ", ".join(topic_excludes(v))} for i, (n, v) in enumerate(topics.items())])

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        d.to_excel(xw, sheet_name="สัญญาพร้อมหมวด", index=False)
        pv_n.to_excel(xw, sheet_name="จำนวนสัญญาตามหมวด")
        pv_a.to_excel(xw, sheet_name="วงเงินตามหมวด")
        rules.to_excel(xw, sheet_name="กฎการจัดหมวด", index=False)
        for ws in xw.sheets.values():
            for row in ws.iter_rows():
                for cell in row:
                    cell.font = bold if cell.row == 1 else font
                    cell.alignment = Alignment(vertical="top", wrap_text=cell.column <= 7)
                    if cell.row == 1:
                        cell.fill = head
            ws.freeze_panes = "B2" if ws.title != "สัญญาพร้อมหมวด" else "A2"
        ws = xw.sheets["สัญญาพร้อมหมวด"]
        widths = [32, 26, 32, 22, 12, 18, 55, 55, 14, 13, 35, 17, 20, 18]
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[ws.cell(1, i).column_letter].width = w
        for r in range(2, ws.max_row + 1):
            ws.cell(r, 10).number_format = "dd/mm/yyyy"
            ws.cell(r, 12).number_format = "#,##0.00"
        ws.auto_filter.ref = ws.dimensions  # ตัวกรองบน Excel
        for name in ("จำนวนสัญญาตามหมวด", "วงเงินตามหมวด"):
            w2 = xw.sheets[name]
            w2.column_dimensions["A"].width = 34
            for col in range(2, w2.max_column + 1):
                w2.column_dimensions[w2.cell(1, col).column_letter].width = 22
                if name == "วงเงินตามหมวด":
                    for r in range(2, w2.max_row + 1):
                        w2.cell(r, col).number_format = "#,##0.00"
        xw.sheets["กฎการจัดหมวด"].column_dimensions["B"].width = 34
        xw.sheets["กฎการจัดหมวด"].column_dimensions["C"].width = 70
        xw.sheets["กฎการจัดหมวด"].column_dimensions["D"].width = 30
    return buf.getvalue()
