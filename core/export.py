"""ส่งออกผลการประเมินเป็น Excel ตามรูปแบบแบบ ปม.1 / ปม.2 (มีสูตรคำนวณในไฟล์)"""
import io

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as L
from openpyxl.worksheet.datavalidation import DataValidation

from .criteria import PM1_FACTORS, PM2_FACTORS, PM1_KEYS, PM2_KEYS, bracket_labels

FONT = "TH SarabunIT๙"
F = Font(name=FONT, size=14)
FB = Font(name=FONT, size=14, bold=True)
FT = Font(name=FONT, size=16, bold=True)
FIN = Font(name=FONT, size=14, color="0000FF")  # ค่าที่กรอก/ปรับได้
THIN = Side(style="thin", color="000000")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD_FILL = PatternFill("solid", fgColor="DCE6F1")
TOP_FILL = PatternFill("solid", fgColor="FDE9D9")
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT = Alignment(horizontal="left", vertical="top", wrap_text=True)



def dense_rank(cell: str, rng: str) -> str:
    """อันดับแบบไม่ข้ามลำดับ: คะแนนเท่ากันได้อันดับเดียวกัน อันดับถัดไปเรียงต่อ (1, 1, 2, 3)"""
    return f"=SUMPRODUCT(({rng}>{cell})/COUNTIF({rng},{rng}))+1"

def _title(ws, lines, last_col, form_code):
    for i, text in enumerate(lines, start=1):
        ws.merge_cells(start_row=i, start_column=1, end_row=i, end_column=last_col - 1)
        c = ws.cell(i, 1, text)
        c.font = FT if i <= 2 else FB
        c.alignment = Alignment(horizontal="center")
    c = ws.cell(1, last_col, form_code)
    c.font = FB
    c.border = BOX
    c.alignment = CENTER


def _box(ws, r1, c1, r2, c2, value=None, font=FB, fill=HEAD_FILL, align=CENTER):
    if (r1, c1) != (r2, c2):
        ws.merge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)
    cell = ws.cell(r1, c1, value)
    cell.font, cell.alignment = font, align
    for r in range(r1, r2 + 1):
        for c in range(c1, c2 + 1):
            ws.cell(r, c).border = BOX
            if fill:
                ws.cell(r, c).fill = fill
    return cell


def _footer(ws, row, last_col, summary, org, note=None):
    ws.cell(row, 1, "สรุปความเห็น").font = FB
    ws.merge_cells(start_row=row + 1, start_column=2, end_row=row + 3, end_column=last_col)
    c = ws.cell(row + 1, 2, summary or "")
    c.font, c.alignment = F, LEFT
    ws.row_dimensions[row + 1].height = 30
    ws.cell(row + 4, 1, "หมายเหตุ").font = FB
    ws.cell(row + 5, 2, "ค่าที่แสดงเป็นตัวอักษรสีน้ำเงินสามารถแก้ไขได้ ระบบจะคำนวณผลรวมใหม่อัตโนมัติ").font = F
    if note:
        ws.cell(row + 6, 2, note).font = F
    r = row + 8
    mid = max(3, last_col // 2 + 1)
    rows = [
        ("ผู้ประเมิน" + "." * 50, "ผู้สอบทาน" + "." * 50),
        (f"({org.get('assessor') or ' ' * 40})", f"({org.get('reviewer') or ' ' * 40})"),
        (f"ตำแหน่ง {org.get('assessor_pos') or '.' * 40}", f"ตำแหน่ง {org.get('reviewer_pos') or '.' * 40}"),
        ("วันที่" + "." * 50, "วันที่" + "." * 50),
    ]
    for i, (a, b) in enumerate(rows):
        ws.cell(r + i, 3, a).font = F
        ws.cell(r + i, mid, b).font = F


def _setup_print(ws):
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True


# ------------------------------------------------------------------ ปม.1
def _sheet_pm1(wb, pm1: pd.DataFrame, weights, cfg, summary, top_n, sheet="ปม.1", std=False):
    """std=True: แบบ ปม.1 ตามเกณฑ์เดิม (ข้อ 1-2 ใช้ค่าตามแนวทาง) ไว้ดูคู่กับเกณฑ์ปรับใหม่"""
    if std:
        from .scoring import pm1_scores
        pm1 = pm1_scores(pm1.assign(f1=pm1["f1_std"], f2=pm1["f2_std"]), weights)
    ws = wb.create_sheet(sheet)
    org = cfg["org"]
    n_f = len(PM1_FACTORS)
    last = 2 + n_f * 3 + 2  # + รวม + ลำดับ
    _title(ws, [
        "แบบประเมินความเสี่ยงเพื่อคัดเลือกหน่วยรับตรวจที่อยู่ในเขตอำนาจ",
        "สำหรับการตรวจสอบการจัดให้ได้มาซึ่งทรัพย์สินและการบริหารทรัพย์สินของรัฐ",
        f"{org['office']}",
        f"ประจำปีงบประมาณ {org['fiscal_year']}",
    ], last, "ปม.1")

    h1, h2 = 6, 7
    _box(ws, h1, 1, h2, 1, "ลำดับ")
    _box(ws, h1, 2, h2, 2, "ปัจจัยเสี่ยง\n\nหน่วยรับตรวจ")
    for i, f in enumerate(PM1_FACTORS):
        c = 3 + i * 3
        _box(ws, h1, c, h1, c + 2, f["title"])
        for j, t in enumerate(["ระดับความเสี่ยง", "น้ำหนัก", "ผลการประเมิน"]):
            _box(ws, h2, c + j, h2, c + j, t)
    _box(ws, h1, last - 1, h2, last - 1, "รวมผลการประเมิน")
    _box(ws, h1, last, h2, last, "ลำดับความเสี่ยง")
    ws.row_dimensions[h1].height = 120
    ws.row_dimensions[h2].height = 45

    first = h2 + 1
    data = pm1.sort_values("order").reset_index(drop=True) if "order" in pm1 else pm1
    n = len(data)
    lastrow = first + n - 1
    dv = DataValidation(type="whole", operator="between", formula1="1", formula2="5", allow_blank=False)
    ws.add_data_validation(dv)
    for i, r in data.iterrows():
        row = first + i
        ws.cell(row, 1, i + 1)
        tier_on = cfg["pm1"].get("size_adjust", {}).get("enabled") and "tier" in r and not std
        ws.cell(row, 2, f"{r['agency']} (กลุ่ม{r['tier']})" if tier_on else r["agency"])
        res_cells = []
        for k_i, k in enumerate(PM1_KEYS):
            c = 3 + k_i * 3
            ws.cell(row, c, int(r[k]))
            dv.add(ws.cell(row, c))
            ws.cell(row, c + 1, float(weights[k_i]))
            ws.cell(row, c + 2, f"={L(c)}{row}*{L(c + 1)}{row}")
            res_cells.append(f"{L(c + 2)}{row}")
        ws.cell(row, last - 1, "=ROUND(" + "+".join(res_cells) + ",2)")
        ws.cell(row, last, dense_rank(f"{L(last - 1)}{row}", f"${L(last - 1)}${first}:${L(last - 1)}${lastrow}"))
        is_top = int(r["rank"]) <= top_n
        for c in range(1, last + 1):
            cell = ws.cell(row, c)
            cell.border = BOX
            cell.alignment = LEFT if c == 2 else CENTER
            is_input = 3 <= c < last - 1 and (c - 3) % 3 in (0, 1)
            cell.font = FIN if is_input else (FB if c >= last - 1 else F)
            if is_top:
                cell.fill = TOP_FILL
            if (2 < c < last - 1 and (c - 3) % 3 in (1, 2)) or c == last - 1:
                cell.number_format = "0.00"
        ws.row_dimensions[row].height = 40

    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 38
    for c in range(3, last + 1):
        ws.column_dimensions[L(c)].width = 8.5
    ws.column_dimensions[L(last - 1)].width = 11
    ws.freeze_panes = ws.cell(first, 3)
    note = ("ปัจจัยข้อ 1–2 ใช้เกณฑ์เดิมตามแนวทาง (ชีตนี้ใช้เปรียบเทียบกับชีต “ปม.1 เกณฑ์ปรับใหม่”)"
            if std else _size_note(cfg))
    _footer(ws, lastrow + 2, last, summary, org, note=note)
    _setup_print(ws)


def _size_note(cfg):
    sa = cfg["pm1"].get("size_adjust", {})
    if not sa.get("enabled"):
        return None
    return ("ปัจจัยข้อ 1–2 ใช้เกณฑ์แยกตามขนาดหน่วยรับตรวจ (กลุ่มเล็ก/กลาง/ใหญ่ ระบุในวงเล็บท้ายชื่อหน่วยรับตรวจ) "
            "ตามหมายเหตุท้ายเกณฑ์ ปม.1 รายละเอียดอยู่ในชีต “เกณฑ์” และผลเทียบกับเกณฑ์เดิมอยู่ในชีต “เปรียบเทียบเกณฑ์ข้อ1-2”")


# ------------------------------------------------------------------ ปม.2
def _sheet_pm2(wb, pm2: pd.DataFrame, cfg, summary, top_n):
    ws = wb.create_sheet("ปม.2")
    org = cfg["org"]
    last = 2 + len(PM2_FACTORS) * 2 + 4  # รวม เฉลี่ย ระดับ ลำดับ
    agencies = "/".join(dict.fromkeys(pm2["agency"])) if not pm2.empty else ""
    _title(ws, [
        "แบบประเมินความเสี่ยงเพื่อคัดเลือกสัญญา/ งาน/ โครงการ/ กิจกรรม",
        "การตรวจสอบการจัดให้ได้มาซึ่งทรัพย์สินและการบริหารทรัพย์สินของรัฐ",
        f"{org['office']}",
        f"ชื่อหน่วยรับตรวจ {agencies}",
        f"ประจำปีงบประมาณ {org['fiscal_year']}",
    ], last, "ปม.2")

    h1, h2 = 7, 8
    _box(ws, h1, 1, h2, 1, "ลำดับ")
    _box(ws, h1, 2, h2, 2, "ปัจจัยเสี่ยง\n\nสัญญา/งาน/โครงการ/กิจกรรม")
    for i, f in enumerate(PM2_FACTORS):
        c = 3 + i * 2
        _box(ws, h1, c, h1, c + 1, f["title"])
        _box(ws, h2, c, h2, c, "ระดับความเสี่ยง")
        _box(ws, h2, c + 1, h2, c + 1, "ค่าความเสี่ยง")
    cs = 3 + len(PM2_FACTORS) * 2
    _box(ws, h1, cs, h1, cs + 1, "รวมความเสี่ยงทั้งหมด")
    _box(ws, h2, cs, h2, cs, "รวม")
    _box(ws, h2, cs + 1, h2, cs + 1, "เฉลี่ย")
    _box(ws, h1, cs + 2, h2, cs + 2, "ระดับ")
    _box(ws, h1, cs + 3, h2, cs + 3, "ลำดับความเสี่ยง")
    ws.row_dimensions[h1].height = 75
    ws.row_dimensions[h2].height = 45

    # ค่าความเสี่ยงอ้างอิงจากชีต "เกณฑ์" แถว 3-5 คอลัมน์ B
    hi, md, lo = "'เกณฑ์'!$B$3", "'เกณฑ์'!$B$4", "'เกณฑ์'!$B$5"
    first = h2 + 1
    n = len(pm2)
    lastrow = first + n - 1
    dv = DataValidation(type="list", formula1='"สูง,กลาง,ต่ำ"', allow_blank=False)
    ws.add_data_validation(dv)
    for i, r in pm2.reset_index(drop=True).iterrows():
        row = first + i
        ws.cell(row, 1, i + 1)
        label = r["project"]
        if r.get("contract_no"):
            label += f" สัญญาเลขที่ {r['contract_no']}"
        if pd.notna(r.get("date")) and r.get("date") is not None:
            label += f" ลงวันที่ {pd.Timestamp(r['date']).day}/{pd.Timestamp(r['date']).month}/{pd.Timestamp(r['date']).year + 543}"
        label += f" จำนวนเงินตามสัญญา {r['amount']:,.2f} บาท"
        if r.get("vendor"):
            label += f" คู่สัญญา {r['vendor']}"
        label += f" ({r['agency']})"
        ws.cell(row, 2, label)
        vals = []
        for k_i, k in enumerate(PM2_KEYS):
            c = 3 + k_i * 2
            ws.cell(row, c, r[k])
            dv.add(ws.cell(row, c))
            ref = f"{L(c)}{row}"
            ws.cell(row, c + 1, f'=IF({ref}="สูง",{hi},IF({ref}="กลาง",{md},{lo}))')
            vals.append(f"{L(c + 1)}{row}")
        ws.cell(row, cs, "=ROUND(" + "+".join(vals) + ",2)")
        ws.cell(row, cs + 1, f"={L(cs)}{row}/{len(PM2_KEYS)}")
        avg = f"{L(cs + 1)}{row}"
        ws.cell(row, cs + 2, f'=IF({avg}>0.7,"สูง",IF({avg}>0.3,"กลาง","ต่ำ"))')
        # อันดับแบบไม่ข้าม: คอลัมน์ช่วย (ซ่อน) = 1 ที่คะแนนปรากฏครั้งแรก แล้วนับคะแนนที่สูงกว่า — เร็วแม้มีหลายพันแถว
        tot, rng, hcol = f"{L(cs)}{row}", f"${L(cs)}${first}:${L(cs)}${lastrow}", L(cs + 4)
        ws.cell(row, cs + 4, f"=IF(COUNTIF(${L(cs)}${first}:{tot},{tot})=1,1,0)")
        ws.cell(row, cs + 3, f'=SUMIFS(${hcol}${first}:${hcol}${lastrow},{rng},">"&{tot})+1')
        is_top = n > top_n and int(r["rank"]) <= top_n
        for c in range(1, last + 1):
            cell = ws.cell(row, c)
            cell.border = BOX
            cell.alignment = LEFT if c == 2 else CENTER
            is_input = 3 <= c < cs and (c - 3) % 2 == 0
            cell.font = FIN if is_input else (FB if c >= cs else F)
            if is_top:
                cell.fill = TOP_FILL
            if (c >= 3 and c < cs and (c - 3) % 2 == 1) or c in (cs, cs + 1):
                cell.number_format = "0.00"
        ws.row_dimensions[row].height = 100

    ws.column_dimensions[L(cs + 4)].hidden = True
    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 45
    for c in range(3, last + 1):
        ws.column_dimensions[L(c)].width = 8
    ws.freeze_panes = ws.cell(first, 3)
    _footer(ws, max(lastrow, first) + 2, last, summary, org)
    _setup_print(ws)


# ------------------------------------------------------------------ เกณฑ์
def _criteria_size_block(ws, r, p1):
    """ตารางเกณฑ์ข้อ 1-2 แยกตามขนาด (ถ้าเปิดใช้)"""
    sa = p1.get("size_adjust", {})
    if not sa.get("enabled"):
        return r
    ws.column_dimensions["D"].width = 26
    ws.cell(r, 1, "เกณฑ์ข้อ 1–2 แยกตามขนาดหน่วยรับตรวจ (ปรับตามหมายเหตุท้ายเกณฑ์ ปม.1)").font = FB
    r += 1
    if sa.get("basis", "count") == "count":
        a, b = sa["count_cuts"]
        ws.cell(r, 1, f"แบ่งกลุ่มตามจำนวนสัญญาในปี: เล็ก ≤ {a:,} · กลาง {a + 1:,}–{b:,} · ใหญ่ > {b:,} สัญญา").font = F
    else:
        a, b = [x / 1e6 for x in sa["amount_cuts"]]
        ws.cell(r, 1, f"แบ่งกลุ่มตามวงเงินรวม: เล็ก ≤ {a:,.0f} · กลาง ≤ {b:,.0f} · ใหญ่ > {b:,.0f} ล้านบาท").font = F
    r += 1
    rules = ["กลุ่มใหญ่ใช้เกณฑ์เดิมตามแนวทาง"]
    if sa.get("no_decrease", True):
        rules.append("ระดับที่ได้ต้องไม่ต่ำกว่าเกณฑ์เดิม (ปรับขึ้นได้อย่างเดียว)")
    if sa.get("f1_stat", "median") == "median":
        rules.append("ข้อ 1 ของกลุ่มเล็ก/กลางใช้วงเงินสัญญาตัวกลาง (ค่ามัธยฐาน)")
    ws.cell(r, 1, " · ".join(rules)).font = F
    r += 1
    for key, title, unit, scale in [("f1", "ข้อ 1 วงเงินสัญญา", "ล้านบาท", 1e6), ("f2", "ข้อ 2 จำนวนสัญญาใน 1 ปี", "สัญญา", 1)]:
        ws.cell(r, 1, title).font = FB
        for j, t in enumerate(["ระดับ", "กลุ่มเล็ก", "กลุ่มกลาง", "กลุ่มใหญ่ (เกณฑ์เดิม)"], start=1):
            _box(ws, r + 1, j, r + 1, j, t)
        cols = [bracket_labels(sa[key]["เล็ก"], unit, scale, 1e6 if scale != 1 else 1),
                bracket_labels(sa[key]["กลาง"], unit, scale, 1e6 if scale != 1 else 1),
                bracket_labels(p1[f"{key}_bounds"], unit, scale, 1e6 if scale != 1 else 1)]
        for lv in range(5):
            ws.cell(r + 2 + lv, 1, lv + 1).font = F
            ws.cell(r + 2 + lv, 1).alignment = CENTER
            for j, col in enumerate(cols, start=2):
                c = ws.cell(r + 2 + lv, j, col[lv])
                c.font, c.border = F, BOX
            ws.cell(r + 2 + lv, 1).border = BOX
        r += 8
    return r


def _sheet_compare(wb, pm1: pd.DataFrame, weights, top_n):
    """ผลเทียบเกณฑ์ข้อ 1-2 เดิม vs แยกตามขนาด รายหน่วยรับตรวจ"""
    from .scoring import pm1_compare
    cmp = pm1_compare(pm1, weights)
    ws = wb.create_sheet("เปรียบเทียบเกณฑ์ข้อ1-2")
    ws["A1"], ws["A1"].font = "เปรียบเทียบผลการประเมิน ปม.1: เกณฑ์ข้อ 1–2 เดิม กับเกณฑ์แยกตามขนาดหน่วยรับตรวจ", FT
    ws["A2"], ws["A2"].font = "ข้อ 3–7 ใช้ค่าเดียวกันทั้งสองแบบ · แถวที่ระบายสี = อยู่ในอันดับที่เสนอคัดเลือกตามเกณฑ์แยกขนาด", F
    heads = ["อันดับใหม่", "หน่วยรับตรวจ", "กลุ่ม", "จำนวนสัญญา", "วงเงินรวม (ล้านบาท)", "ข้อ 1 เดิม", "ข้อ 1 ใหม่",
             "ข้อ 2 เดิม", "ข้อ 2 ใหม่", "คะแนนเดิม", "คะแนนใหม่", "ส่วนต่าง", "อันดับเดิม", "อันดับเปลี่ยน"]
    for j, t in enumerate(heads, start=1):
        _box(ws, 4, j, 4, j, t)
    for i, r in enumerate(cmp.itertuples(index=False), start=5):
        vals = [r.rank, r.agency, r.tier, int(r.n_contracts), r.total_amount / 1e6, int(r.f1_std), int(r.f1),
                int(r.f2_std), int(r.f2), float(r.total_std), float(r.total), None, int(r.rank_std), None]
        for j, v in enumerate(vals, start=1):
            c = ws.cell(i, j, v)
            c.font, c.border = F, BOX
            c.alignment = LEFT if j == 2 else CENTER
            if r.rank <= top_n:
                c.fill = TOP_FILL
        ws.cell(i, 12, f"=K{i}-J{i}").number_format = '+0.00;-0.00;0.00'
        ws.cell(i, 14, f"=M{i}-A{i}").number_format = '"▲"0;"▼"0;"–"'
        for j in (10, 11):
            ws.cell(i, j).number_format = "0.00"
        ws.cell(i, 5).number_format = "#,##0.00"
    for j, w in enumerate([10, 45, 8, 12, 16, 9, 9, 9, 9, 11, 11, 10, 11, 12], start=1):
        ws.column_dimensions[L(j)].width = w
    ws.row_dimensions[4].height = 40
    ws.freeze_panes = "C5"
    _setup_print(ws)


def _sheet_criteria(wb, cfg):
    ws = wb.create_sheet("เกณฑ์")
    v = cfg["pm2"]["values"]
    ws["A1"], ws["A1"].font = "ค่าความเสี่ยง (ปม.2) — แก้ไขได้ ชีต ปม.2 จะคำนวณใหม่", FB
    ws["A2"], ws["B2"] = "ระดับ", "ค่าความเสี่ยง"
    for i, lv in enumerate(["สูง", "กลาง", "ต่ำ"], start=3):
        ws.cell(i, 1, lv).font = F
        c = ws.cell(i, 2, float(v[lv]))
        c.font, c.number_format = FIN, "0.00"
    ws["C3"], ws["C4"], ws["C5"] = "ต้องมากกว่า 0.70", "0.31 – 0.70", "ไม่เกิน 0.30"

    r = 8
    ws.cell(r, 1, "เกณฑ์ ปม.1 (ระดับ 1–5)").font = FB
    r += 1
    for k_i, f in enumerate(PM1_FACTORS):
        ws.cell(r, 1, f["title"]).font = FB
        ws.cell(r, 3, f"น้ำหนัก {cfg['pm1']['weights'][k_i]}").font = F
        r += 1
        for lv, desc in f["options"].items():
            ws.cell(r, 1, lv).font = F
            ws.cell(r, 2, desc).font = F
            r += 1
    r = _criteria_size_block(ws, r + 1, cfg["pm1"])
    r += 1
    ws.cell(r, 1, "เกณฑ์ ปม.2 (สูง/กลาง/ต่ำ)").font = FB
    r += 1
    p2 = cfg["pm2"]
    for f in PM2_FACTORS:
        ws.cell(r, 1, f["title"]).font = FB
        r += 1
        opts = dict(f["options"])
        if f["key"] == "g2":
            opts = {"สูง": f"มากกว่า {p2['amount_high_over']:,.0f} บาท",
                    "กลาง": f"ตั้งแต่ {p2['amount_mid_min']:,.0f} – {p2['amount_high_over']:,.0f} บาท",
                    "ต่ำ": f"ต่ำกว่า {p2['amount_mid_min']:,.0f} บาท"}
        for lv, desc in opts.items():
            ws.cell(r, 1, lv).font = F
            ws.cell(r, 2, desc).font = F
            r += 1
    ws.column_dimensions["A"].width = 55
    ws.column_dimensions["B"].width = 60
    ws.column_dimensions["C"].width = 20
    _setup_print(ws)


def _sheet_data(wb, contracts: pd.DataFrame, pm1_detail: pd.DataFrame):
    ws = wb.create_sheet("ข้อมูลประกอบ")
    cols = [("agency", "หน่วยรับตรวจ"), ("main_tag", "หมวดเรื่อง"), ("project", "ชื่อโครงการ"), ("contract_no", "เลขที่สัญญา"),
            ("date", "วันที่"), ("vendor", "คู่สัญญา"), ("amount", "วงเงิน (บาท)"),
            ("method", "วิธีจัดหา (ต้นฉบับ)"), ("method_cat", "กลุ่มวิธีจัดหา"),
            ("fund", "แหล่งเงิน (ต้นฉบับ)"), ("fund_cat", "กลุ่มแหล่งเงิน")]
    cols = [(k, t) for k, t in cols if k in contracts.columns]
    for j, (_, t) in enumerate(cols, start=1):
        _box(ws, 1, j, 1, j, t)
    for i, r in enumerate(contracts.itertuples(index=False), start=2):
        for j, (k, _) in enumerate(cols, start=1):
            v = getattr(r, k)
            if k == "date":
                v = None if v is None or pd.isna(v) else pd.Timestamp(v).to_pydatetime()
            c = ws.cell(i, j, v)
            c.font = F
            if k == "amount":
                c.number_format = "#,##0.00"
            if k == "date":
                c.number_format = "dd/mm/yyyy"
    cols = [(k, t) for k, t in cols if k in contracts.columns]
    widths = [35, 26, 50, 14, 12, 35, 16, 22, 22, 22, 22]
    for j, w in enumerate(widths, start=1):
        ws.column_dimensions[L(j)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{L(len(cols))}{max(2, len(contracts) + 1)}"


def build_workbook(cfg, pm1=None, pm1_summary="", pm2=None, pm2_summary="",
                   contracts=None, weights=None) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    if pm1 is not None and not pm1.empty:
        w, top = weights or cfg["pm1"]["weights"], cfg["pm1"]["select_top_n"]
        if cfg["pm1"].get("size_adjust", {}).get("enabled") and "f1_std" in pm1:
            # เปิดเกณฑ์ปรับใหม่: ได้แบบ ปม.1 สองชีตไว้ดูคู่กัน + ชีตเปรียบเทียบ
            from .scoring import draft_pm1_summary, pm1_scores
            std_scores = pm1_scores(pm1.assign(f1=pm1["f1_std"], f2=pm1["f2_std"]), w)
            _sheet_pm1(wb, pm1, w, cfg, pm1_summary, top, sheet="ปม.1 เกณฑ์ปรับใหม่")
            _sheet_pm1(wb, pm1, w, cfg, draft_pm1_summary(std_scores, top), top, sheet="ปม.1 เกณฑ์เดิม", std=True)
            _sheet_compare(wb, pm1, w, top)
        else:
            _sheet_pm1(wb, pm1, w, cfg, pm1_summary, top)
    if pm2 is not None and not pm2.empty:
        _sheet_pm2(wb, pm2, cfg, pm2_summary, cfg["pm2"]["select_top_n"])
    _sheet_criteria(wb, cfg)
    if contracts is not None and not contracts.empty:
        _sheet_data(wb, contracts, pm1)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
