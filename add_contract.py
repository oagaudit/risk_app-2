"""เพิ่มสัญญา 1 ฉบับ จากข้อความหน้า 'รายละเอียดสัญญา' ของ e-GP (copy ทั้งหน้าแล้ววางในไฟล์ .txt)
ต่อท้ายไฟล์ 'ข้อมูลสัญญา' (.xlsx) ที่ดาวน์โหลดจาก e-GP ในรูปแบบ 45 คอลัมน์เดียวกัน
ใช้: python add_contract.py <ไฟล์ข้อมูลสัญญา.xlsx> <รายละเอียด.txt> [ไฟล์ผลลัพธ์.xlsx]"""
import copy, re, sys
import openpyxl

def parse(text):
    t = re.sub(r"[  ]*\n(?=\S)", " ", text.replace("\r", ""))  # ต่อป้ายชื่อที่ขึ้นบรรทัดใหม่
    t = re.sub(r"[  ]+", " ", t)
    cells = [c.strip() for c in re.split(r"\t|\n", t) if c.strip()]
    lab = lambda s: re.sub(r"[\s/()]", "", s)
    out = {}
    for i, c in enumerate(cells[:-1]):
        out.setdefault(lab(c), cells[i + 1])
    def g(*names):
        for n in names:
            for k, v in out.items():
                if k.startswith(lab(n)):
                    return v
        return "-"
    m = re.search(r"ระยะเวลารับประกันผลงาน\s+(\d+)\s+ปี\s+(\d+)\s+เดือน\s+(\d+)\s+วัน", t)
    warranty = [int(x) for x in m.groups()] if m else [0, 0, 0]
    return g, warranty

def num(s):
    try: return int(str(s).replace(",", ""))
    except ValueError: return s

def main(xlsx, txt, out=None):
    g, warranty = parse(open(txt, encoding="utf-8").read())
    wb = openpyxl.load_workbook(xlsx); ws = wb.active
    hdr = 6; first = hdr + 2
    rows = [r for r in range(first, ws.max_row + 1) if ws.cell(r, 1).value not in (None, "")]
    last = rows[-1]
    ctl = g("เลขคุมสัญญา")
    for r in rows:
        if str(ws.cell(r, 27).value) == ctl:
            sys.exit(f"มีสัญญาเลขคุม {ctl} อยู่แล้วที่แถว {r} — ไม่เพิ่มซ้ำ")
    # รหัสที่ไม่มีในหน้ารายละเอียด: ดึงจากแถวเดิมที่ชื่อตรงกัน
    def lookup(name_col, code_col, name):
        for r in rows:
            if ws.cell(r, name_col).value == name:
                return ws.cell(r, code_col).value
        return "-"
    ctype, agency = g("ประเภทสัญญา"), g("หน่วยงานภาครัฐที่เป็นผู้ซื้อ")
    new = [len(rows) + 1, g("เลขที่โครงการ"), g("ชื่อโครงการ"), g("เลขที่สัญญา"),
           lookup(6, 5, ctype), ctype, g("จำนวนเงินตามสัญญา"),
           g("วันที่ลงนามในสัญญา"), g("วันที่เริ่มสัญญา"), g("วันที่สิ้นสุดสัญญา"),
           num(g("รหัสที่อยู่สถานที่ทำสัญญา")), g("สถานที่ทำสัญญา"),
           g("เลขประจำตัวผู้เสียภาษีอากรผู้ซื้อ"), lookup(15, 14, agency), agency,
           lookup(17, 16, g("กรม")), g("กรม"), lookup(19, 18, g("กระทรวง")), g("กระทรวง"),
           g("เลขประจำตัวผู้เสียภาษีอากรผู้ขาย"), g("ชื่อนิติบุคคล"), num(g("รหัสที่อยู่สำนักงานใหญ่")),
           g("ที่อยู่สำนักงานใหญ่"), g("ประเภทราคาที่ตกลงรับจ้าง"), g("จำนวนเงินที่ตกลงรับจ้าง"),
           g("จำนวนภาษีมูลค่าเพิ่ม"), ctl, num(g("ค่าอากรแสตมป์").split(".")[0]),
           num(g("เงินเพิ่ม").split(".")[0]), num(g("จำนวนงวดงาน")), num(g("จำนวนงวดการรับเงิน")), 1,
           num(g("อายุสัญญา")), *warranty, g("สิ้นสุดภาระผูกพันแล้ว"), g("วันที่ยกเลิกสัญญา"),
           g("แหล่งข้อมูล"), g("หนังสือมอบอำนาจลงวันที่"), g("ผู้มีอำนาจลงนามผูกพัน"),
           num(g("จำนวนเงินค้ำประกัน").split(".")[0]), g("วันที่ครบกำหนดคืนเงิน"),
           g("ประเภทของหลักประกัน"), "-"]
    r = last + 1
    ws.insert_rows(r) if ws.cell(r, 1).value is not None else None
    for c, v in enumerate(new, 1):
        cell = ws.cell(r, c, v); src = ws.cell(last, c)
        cell._style = copy.copy(src._style)
    ws.row_dimensions[r].height = ws.row_dimensions[last].height
    for rr in range(1, hdr):  # ปรับบรรทัด 'พบ จำนวน N รายการ'
        v = ws.cell(rr, 1).value
        if isinstance(v, str) and "พบ จำนวน" in v:
            ws.cell(rr, 1).value = re.sub(r"\d+", str(len(rows) + 1), v, count=1)
    wb.save(out or xlsx)
    for h, v in zip([ws.cell(hdr, c).value for c in range(1, 46)], new):
        print(f"  {str(h)[:40]:40} = {v}")

if __name__ == "__main__":
    main(*sys.argv[1:])
