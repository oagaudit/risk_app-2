"""
แอปประเมินความเสี่ยงเพื่อคัดเลือกหน่วยรับตรวจ (ปม.1) และสัญญา (ปม.2)
การตรวจสอบการจัดให้ได้มาซึ่งทรัพย์สินและการบริหารทรัพย์สินของรัฐ

วิธีรัน:  streamlit run app.py
"""
import copy
import hashlib
import io
import json
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from core import data_io as dio
from core.criteria import (AMOUNT_PRESETS, DEFAULT_CONFIG, LEVELS_3, PM1_FACTORS, PM1_KEYS, PM2_FACTORS,
                           PM2_KEYS, ensure_topics, load_config, save_config, validate_pm2_values)
from core.export import build_workbook
from core import search as srch
from core import tagging as tg
from core.sample_data import sample_excel_bytes
from core.scoring import (compute_pm1_auto, compute_pm2_auto, draft_pm1_summary, draft_pm2_summary,
                          pm1_scores, pm2_scores)

st.set_page_config(page_title="ประเมินความเสี่ยง ปม.1 / ปม.2", page_icon="📋", layout="wide")
st.markdown(
    """<style>
    @import url('https://fonts.googleapis.com/css2?family=Sarabun:wght@400;600&display=swap');
    html, body, [class*="css"], .stMarkdown, .stDataFrame { font-family: 'Sarabun', sans-serif; }
    div[data-testid="stMetricValue"] { font-size: 1.6rem; }
    </style>""",
    unsafe_allow_html=True,
)

from core.paths import IS_FROZEN, WORK_DIR

STORE_PATH = WORK_DIR / "inputs.json"
TOP_COLOR = "#FDE9D9"


# ====================================================================== สถานะ
class NamedBytes(io.BytesIO):
    def __init__(self, data, name):
        super().__init__(data)
        self.name = name


def load_store():
    store = {"pm1": {}, "pm2": {}, "pm1_summary": "", "pm2_summary": "", "tags_manual": {}}
    if STORE_PATH.exists():
        try:
            store.update(json.loads(STORE_PATH.read_text(encoding="utf-8")))
        except Exception:
            pass
    store["tags_manual"] = tg.clean_manual(store.get("tags_manual"))  # ซ่อมค่าว่างที่บันทึกไว้จากเวอร์ชันก่อน
    return store


def save_store():
    STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STORE_PATH.write_text(json.dumps(st.session_state.store, ensure_ascii=False, indent=1, default=str),
                          encoding="utf-8")


DATASET_PATH = STORE_PATH.parent / "dataset.pkl"
META_PATH = STORE_PATH.parent / "dataset_meta.json"


def load_dataset():
    """ชุดข้อมูลสัญญาที่สะสมจากการอัปโหลดทีละหน่วยงาน (เก็บไว้ในเครื่อง ปิดแอปแล้วไม่หาย)"""
    meta = {"agencies": {}, "method_map": {}, "fund_map": {}}
    data = None
    try:
        if DATASET_PATH.exists():
            data = pd.read_pickle(DATASET_PATH)
        if META_PATH.exists():
            meta.update(json.loads(META_PATH.read_text(encoding="utf-8")))
    except Exception:
        pass
    return data, meta


def save_dataset():
    STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
    if ss.contracts_base is None or ss.contracts_base.empty:
        ss.contracts_base = None
        DATASET_PATH.unlink(missing_ok=True)
    else:
        ss.contracts_base.to_pickle(DATASET_PATH)
    meta = {"agencies": ss.agency_info, "method_map": ss.method_map, "fund_map": ss.fund_map}
    META_PATH.write_text(json.dumps(meta, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    refresh_dataset()


def refresh_dataset():
    """อัปเดตลายเซ็นชุดข้อมูล (ใช้เป็น key ของตาราง) และตารางจัดกลุ่มวิธีจัดหา/แหล่งเงิน"""
    base = ss.contracts_base
    if base is None:
        ss.data_sig = ""
        return
    sig = f"{sorted(ss.agency_info)}{len(base)}{base['amount'].sum():.2f}"
    ss.data_sig = hashlib.md5(sig.encode()).hexdigest()[:10]
    for m in base["method"].unique():
        ss.method_map.setdefault(m, dio.classify_method(m))
    for x in base["fund"].unique():
        ss.fund_map.setdefault(x, dio.classify_fund(x))


ss = st.session_state
ss.setdefault("cfg", load_config())
ss.setdefault("store", load_store())
if "contracts_base" not in ss:
    _data, _meta = load_dataset()
    ss.contracts_base = _data
    ss.agency_info = _meta["agencies"]
    ss.method_map = _meta["method_map"]
    ss.fund_map = _meta["fund_map"]
    ss.data_sig = ""
    refresh_dataset()
ss.setdefault("upload_counter", 0)
ss.setdefault("flash", None)
ss.setdefault("fy_filter", "ทั้งหมด")
ss.setdefault("pm2_params", {"agencies": None, "min_amount": 0.0, "top_k": 30, "keyword": ""})
ss.pm2_params.setdefault("keyword", "")
cfg = ensure_topics(ss.cfg)


def persistent_widget(widget_fn, label, state_dict, field, **kwargs):
    """วิดเจ็ตที่จำค่าได้แม้สลับหน้า (Streamlit จะล้างค่าวิดเจ็ตที่ไม่ได้แสดง)"""
    wkey = f"w_{field}"
    if wkey not in ss:
        ss[wkey] = state_dict[field]
    if "options" in kwargs and isinstance(ss[wkey], list):  # ตัดค่าที่ไม่อยู่ในตัวเลือกแล้วออก
        ss[wkey] = [v for v in ss[wkey] if v in kwargs["options"]]
    val = widget_fn(label, key=wkey, **kwargs)
    state_dict[field] = val
    return val


def get_contracts():
    """ข้อมูลสัญญาหลังกรองปีงบประมาณและจัดกลุ่มวิธีจัดหา/แหล่งเงิน"""
    base = ss.contracts_base
    if base is None:
        return None
    c = base
    if ss.fy_filter != "ทั้งหมด":
        c = c[c["fiscal_year"] == int(ss.fy_filter)]
    c = dio.apply_categories(c, ss.method_map, ss.fund_map)
    return tg.tag_contracts(c, cfg.get("topics", {}), ss.store.get("tags_manual"))  # เพิ่มคอลัมน์หมวดเรื่อง


def highlight_top(df, rank_col, n):
    return df.style.apply(
        lambda r: [f"background-color: {TOP_COLOR}" if r[rank_col] <= n else "" for _ in r], axis=1)


# ====================================================================== ปม.1 helpers
def pm1_levels(contracts):
    funds = {a: v.get("funds", []) for a, v in ss.agency_info.items()}
    auto = compute_pm1_auto(contracts, cfg, funds)
    auto["order"] = range(len(auto))
    levels = auto.copy()
    levels["note"] = ""
    store = ss.store["pm1"]
    for i, r in levels.iterrows():
        for k, v in store.get(r["agency"], {}).items():
            if k in PM1_KEYS:
                levels.at[i, k] = int(v)
            elif k == "note":
                levels.at[i, "note"] = v
    return auto, levels


def pm1_current_scores():
    c = get_contracts()
    if c is None or c.empty:
        return None
    _, levels = pm1_levels(c)
    return pm1_scores(levels, cfg["pm1"]["weights"])


def save_overrides(section, edited, auto, keys, manual_keys, id_col, cast=lambda v: v):
    """บันทึกเฉพาะค่าที่กรอกเอง + ค่าอัตโนมัติที่ผู้ใช้ปรับแก้"""
    store = ss.store[section]
    auto_idx = auto.set_index(id_col)
    changed = False
    for _, r in edited.iterrows():
        rid = r[id_col]
        d = {}
        for k in keys:
            v = r[k]
            if v is None or (not isinstance(v, str) and pd.isna(v)):
                continue
            v = cast(v)
            if k in manual_keys or v != cast(auto_idx.at[rid, k]):
                d[k] = v
        note = r.get("note")
        if isinstance(note, str) and note.strip():
            d["note"] = note.strip()
        if store.get(rid) != (d or None):
            changed = True
            if d:
                store[rid] = d
            else:
                store.pop(rid, None)
    if changed:
        save_store()


# ====================================================================== ปม.2 helpers
def pm2_selection(contracts, pm1_sc):
    p = ss.pm2_params
    agencies = p["agencies"]
    if agencies is None:
        agencies = list(pm1_sc.head(cfg["pm1"]["select_top_n"])["agency"]) if pm1_sc is not None else []
        p["agencies"] = agencies
    sel = contracts[contracts["agency"].isin(agencies) & (contracts["amount"] >= p["min_amount"])]
    kws = srch.parse_keywords(p.get("keyword", ""))
    if kws:  # กรองเฉพาะสัญญาเรื่องที่สนใจ
        sel = srch.search(sel, kws).drop(columns="matched")
    if p["top_k"]:
        sel = sel.sort_values("amount", ascending=False).groupby("agency", sort=False).head(int(p["top_k"]))
    return sel


def pm2_levels(selected, contracts):
    auto = compute_pm2_auto(selected, contracts, cfg)
    levels = auto.copy()
    levels["note"] = ""
    store = ss.store["pm2"]
    for i, r in levels.iterrows():
        for k, v in store.get(r["key"], {}).items():
            if k in PM2_KEYS:
                levels.at[i, k] = v
            elif k == "note":
                levels.at[i, "note"] = v
    return auto, levels


def pm2_current_scores():
    c = get_contracts()
    if c is None or c.empty:
        return None
    sel = pm2_selection(c, pm1_current_scores())
    if sel.empty:
        return None
    _, levels = pm2_levels(sel, c)
    return pm2_scores(levels, cfg["pm2"]["values"])


# ====================================================================== Sidebar
st.sidebar.title("ประเมินความเสี่ยง")
st.sidebar.caption("การตรวจสอบการจัดให้ได้มาซึ่งทรัพย์สินและการบริหารทรัพย์สินของรัฐ")
PAGES = ["1. นำเข้าข้อมูล", "2. ปม.1 คัดเลือกหน่วยรับตรวจ", "3. ปม.2 คัดเลือกสัญญา", "4. ส่งออกรายงาน",
         "5. ตั้งค่าเกณฑ์", "6. ค้นหาตามเรื่อง", "7. จัดหมวดเรื่องสัญญา (Tag)"]
page = st.sidebar.radio("ขั้นตอน", PAGES, label_visibility="collapsed")
st.sidebar.divider()
if ss.contracts_base is not None:
    _c = get_contracts()
    st.sidebar.success(f"ชุดข้อมูล: {_c['agency'].nunique()} หน่วยงาน · {len(_c):,} สัญญา")
    st.sidebar.write(f"ปีงบประมาณข้อมูล: {ss.fy_filter}")
else:
    st.sidebar.info("ยังไม่ได้นำเข้าข้อมูล")
st.sidebar.caption(f"{cfg['org']['office']} · ปีงบประมาณ {cfg['org']['fiscal_year']}")
if IS_FROZEN:  # โปรแกรมที่ build แล้วไม่มีหน้าต่าง Terminal ให้ปิด จึงมีปุ่มปิดโปรแกรม
    st.sidebar.caption(f"ข้อมูลเก็บที่ {WORK_DIR.parent}")
    if st.sidebar.button("ปิดโปรแกรม"):
        st.sidebar.warning("ปิดโปรแกรมแล้ว ปิดแท็บเบราว์เซอร์นี้ได้เลย")
        import os
        import threading
        threading.Timer(1.0, lambda: os._exit(0)).start()


# ====================================================================== หน้า 1
def _import_one_file(up_bytes, up_name):
    """ส่วนอ่านไฟล์ 1 ไฟล์ -> ตรวจ -> เพิ่มเข้าชุดข้อมูล"""
    f = NamedBytes(up_bytes, up_name)
    try:
        sheets = dio.list_sheets(f)
    except Exception as e:
        st.error(f"เปิดไฟล์ไม่ได้: {e}")
        return
    sheet = sheets[0] if len(sheets) == 1 else st.selectbox("ชีตที่มีข้อมูล", sheets)
    sh = sheet if sheet != "(CSV)" else 0
    meta = dio.read_meta(f, sh)
    auto_hdr = dio.detect_header_row(f, sh)
    df = dio.read_table(f, sh, auto_hdr)
    cols = list(df.columns)
    guess = dio.guess_mapping(cols)
    is_egp = {"control_no", "vendor_id"} <= set(guess)
    if is_egp:
        st.success("พบรูปแบบไฟล์ “ข้อมูลสัญญา” จากระบบ e-GP — จับคู่คอลัมน์ให้อัตโนมัติแล้ว")
    if meta:
        st.caption(" · ".join(v for k, v in meta.items() if k != "agency"))

    missing_req = [k for k, v in dio.FIELDS.items() if v[1] and k not in guess]
    with st.expander("ดูข้อมูลดิบและจับคู่คอลัมน์", expanded=bool(missing_req)):
        hdr = st.number_input("หัวตารางอยู่แถวที่", 1, 50, auto_hdr, key=f"hdr_{up_name}")
        if hdr != auto_hdr:
            df = dio.read_table(f, sh, int(hdr))
            cols = list(df.columns)
            guess = dio.guess_mapping(cols)
        st.dataframe(df.head(5), width="stretch", hide_index=True)
        NONE = "— ไม่มีข้อมูลนี้ —"
        mapping = {}
        grid = st.columns(2)
        for i, (field, (label, req, _)) in enumerate(dio.FIELDS.items()):
            opts = ([] if req else [NONE]) + cols
            default = guess.get(field)
            sel = grid[i % 2].selectbox(f"{label}{' *' if req else ''}", opts,
                                        index=opts.index(default) if default in opts else 0,
                                        key=f"map_{up_name}_{hdr}_{field}")
            if sel != NONE:
                mapping[field] = sel

    # ---- หน่วยงาน: 1 ไฟล์ = 1 หน่วยงาน (หรือไฟล์รวมหลายหน่วยงาน)
    agency_col = mapping.get("agency")
    n_ag = df[agency_col].dropna().nunique() if agency_col else 0
    multi = st.checkbox("ไฟล์นี้มีหลายหน่วยงานรวมกัน (แยกตามคอลัมน์หน่วยงาน)",
                        value=(not meta.get("agency") and n_ag > 1), key=f"multi_{up_name}",
                        disabled=not agency_col)
    c1, c2 = st.columns([3, 2])
    agency_name = None
    if not multi:
        default_name = meta.get("agency") or (
            df[agency_col].dropna().astype(str).str.strip().mode().iat[0] if n_ag else Path(up_name).stem)
        agency_name = c1.text_input("ชื่อหน่วยรับตรวจ", default_name, key=f"agname_{up_name}",
                                    help="ดึงจากบรรทัด “คำค้น” ของไฟล์ e-GP แก้ได้ (ใช้ชื่อเดิมเพื่ออัปเดตข้อมูลหน่วยงานเดิม)")
    funds = c2.multiselect("แหล่งเงินที่ใช้จัดหา (ปม.1 ข้อ 4)", dio.FUND_CATS, ["เงินงบประมาณ"],
                           key=f"funds_{up_name}",
                           help="ไฟล์ e-GP ไม่มีข้อมูลแหล่งเงิน ให้ระบุเอง รายการแรก = แหล่งเงินตั้งต้นของทุกสัญญา "
                                "(แก้รายสัญญาได้ใน ปม.2 ข้อ 1)")
    c1, c2 = st.columns(2)
    excl = c1.checkbox("ไม่นับสัญญาที่ถูกยกเลิก", True, key=f"excl_{up_name}", disabled="cancel_date" not in mapping)
    dedup = c2.checkbox("ตัดรายการซ้ำ (เลขคุมสัญญาเดียวกัน)", True, key=f"dedup_{up_name}")

    if [k for k, v in dio.FIELDS.items() if v[1] and k not in mapping]:
        st.error("ยังจับคู่คอลัมน์ที่จำเป็น (*) ไม่ครบ")
        return
    contracts, info = dio.build_contracts(df, mapping, None if multi else agency_name,
                                          funds[0] if funds else None, excl, dedup)
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("รายการในไฟล์", info["rows"])
    m2.metric("ตัดรายการซ้ำ", info["duplicates"])
    m3.metric("สัญญายกเลิก", info["cancelled"])
    m4.metric("สัญญาที่ใช้ประเมิน", len(contracts))
    if info["no_amount"]:
        st.warning(f"มี {info['no_amount']} แถวที่อ่านวงเงินไม่ได้ จึงไม่ถูกนำเข้า")
    if contracts["date"].isna().all() and "date" in mapping:
        st.warning("อ่านวันที่ไม่ได้ — ตรวจคอลัมน์วันที่")
    st.caption("วิธีจัดหาที่พบ: " + ", ".join(f"{k} ({v})" for k, v in contracts["method"].value_counts().items()))

    names = list(contracts["agency"].unique())
    existing = [n for n in names if n in ss.agency_info]
    if existing:
        st.warning(f"มีข้อมูลของ {', '.join(existing)} อยู่แล้ว — กดปุ่มด้านล่างจะแทนที่ข้อมูลเดิม")
    label = "เพิ่มหน่วยงานนี้เข้าชุดข้อมูล" if len(names) == 1 else f"เพิ่ม {len(names)} หน่วยงานเข้าชุดข้อมูล"
    if st.button(label, type="primary", disabled=contracts.empty):
        base = ss.contracts_base
        if base is not None:
            base = base[~base["agency"].isin(names)]
        ss.contracts_base = pd.concat([base, contracts], ignore_index=True) if base is not None else contracts
        for n in names:
            g = contracts[contracts["agency"] == n]
            ss.agency_info[n] = {
                "funds": funds, "file": up_name, "period": meta.get("period", ""),
                "n": int(len(g)), "amount": float(g["amount"].sum()),
                "loaded": pd.Timestamp.now().strftime("%d/%m/%Y %H:%M"),
            }
        ss.pm2_params["agencies"] = None
        save_dataset()
        ss.upload_counter += 1  # ล้างช่องอัปโหลด พร้อมรับไฟล์หน่วยงานถัดไป
        ss.flash = f"เพิ่ม {', '.join(names)} แล้ว ({len(contracts)} สัญญา) — อัปโหลดไฟล์หน่วยงานถัดไปได้เลย"
        st.rerun()


def page_import():
    st.header("1. นำเข้าข้อมูลสัญญา (ทีละหน่วยงาน)")
    if ss.flash:
        st.success(ss.flash)
        ss.flash = None

    # ---------------- หน่วยงานที่นำเข้าแล้ว
    st.subheader("หน่วยงานในชุดข้อมูล")
    if not ss.agency_info:
        st.info("ยังไม่มีข้อมูล อัปโหลดไฟล์ “ข้อมูลสัญญา” จากระบบ e-GP ทีละหน่วยงานด้านล่าง")
    else:
        tbl = pd.DataFrame([{"หน่วยรับตรวจ": a, "สัญญา": v.get("n"), "วงเงินรวม (บาท)": v.get("amount"),
                             "แหล่งเงิน": ", ".join(v.get("funds", [])), "ไฟล์": v.get("file"),
                             "ช่วงข้อมูล": v.get("period", ""), "นำเข้าเมื่อ": v.get("loaded")}
                            for a, v in ss.agency_info.items()])
        st.dataframe(tbl, hide_index=True, width="stretch",
                     column_config={"วงเงินรวม (บาท)": st.column_config.NumberColumn(format="%,.2f")})
        with st.expander("แก้ไขแหล่งเงิน / ลบหน่วยงาน"):
            c1, c2 = st.columns([3, 2])
            ag = c1.selectbox("หน่วยงาน", list(ss.agency_info), key="edit_ag")
            nf = c2.multiselect("แหล่งเงินที่ใช้จัดหา", dio.FUND_CATS, ss.agency_info[ag].get("funds", []),
                                key=f"edit_funds_{ag}")
            b1, b2, b3 = st.columns(3)
            if b1.button("บันทึกแหล่งเงิน"):
                ss.agency_info[ag]["funds"] = nf
                base = ss.contracts_base
                if nf:  # เปลี่ยนแหล่งเงินตั้งต้นของสัญญาในหน่วยงานนี้
                    base.loc[base["agency"] == ag, "fund"] = nf[0]
                save_dataset()
                st.rerun()
            if b2.button("ลบหน่วยงานนี้"):
                ss.agency_info.pop(ag, None)
                ss.contracts_base = ss.contracts_base[ss.contracts_base["agency"] != ag]
                ss.pm2_params["agencies"] = None
                save_dataset()
                st.rerun()
            confirm = b3.checkbox("ยืนยันล้างทั้งหมด")
            if b3.button("ล้างชุดข้อมูลทั้งหมด", disabled=not confirm):
                ss.agency_info, ss.contracts_base = {}, None
                ss.pm2_params["agencies"] = None
                save_dataset()
                st.rerun()

    # ---------------- เพิ่มหน่วยงาน
    st.subheader("เพิ่มหน่วยงาน")
    c1, c2 = st.columns([3, 1])
    up = c1.file_uploader("ไฟล์ข้อมูลสัญญาของ 1 หน่วยงาน (.xlsx, .xls, .csv)", type=["xlsx", "xls", "csv"],
                          key=f"up_{ss.upload_counter}")
    c2.write("")
    c2.write("")
    use_sample = c2.toggle("ใช้ข้อมูลตัวอย่าง", key=f"sample_{ss.upload_counter}",
                           help="ข้อมูลสมมติ 15 หน่วยงานในไฟล์เดียว สำหรับทดลองระบบ")
    if up is not None:
        _import_one_file(up.getvalue(), up.name)
    elif use_sample:
        _import_one_file(sample_excel_bytes(), "ข้อมูลสัญญาตัวอย่าง.xlsx")
    with st.expander("รองรับไฟล์แบบไหนบ้าง"):
        st.markdown(
            "- **ไฟล์ “ข้อมูลสัญญา” จาก e-GP** (ค้นหาด้วยชื่อหน่วยงานและช่วงวันที่) — อ่านได้ทันที "
            "ชื่อหน่วยงานดึงจากบรรทัด “คำค้น” วิธีจัดหาดึงจากท้ายชื่อโครงการ คู่สัญญาเทียบด้วยเลขประจำตัวผู้เสียภาษี "
            "และตัดรายการที่เลขคุมสัญญาซ้ำ\n"
            "- **ไฟล์รูปแบบอื่น** 1 แถว = 1 สัญญา ต้องมีอย่างน้อย ชื่อโครงการ คู่สัญญา วงเงิน "
            "แล้วจับคู่คอลัมน์เองในส่วน “ดูข้อมูลดิบและจับคู่คอลัมน์”")
        st.download_button("ดาวน์โหลดแม่แบบไฟล์นำเข้า", dio.template_bytes(), "แม่แบบนำเข้าข้อมูลสัญญา.xlsx")

    if ss.contracts_base is None:
        return
    base = ss.contracts_base
    st.divider()
    st.subheader("ตรวจสอบชุดข้อมูล")
    years = sorted(y for y in base["fiscal_year"].dropna().unique())
    if years:
        opts = ["ทั้งหมด"] + [str(int(y)) for y in years]
        if ss.fy_filter not in opts:
            ss.fy_filter = "ทั้งหมด"
        ss.fy_filter = st.selectbox("กรองตามปีงบประมาณของวันที่ลงนาม", opts, index=opts.index(ss.fy_filter),
                                    help="ไฟล์ e-GP ที่ค้นหาตามช่วงวันที่ 1 ปีอยู่แล้ว ใช้ “ทั้งหมด” ได้")
    c = get_contracts()
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("จำนวนสัญญา", f"{len(c):,}")
    m2.metric("หน่วยงาน", c["agency"].nunique())
    m3.metric("วงเงินรวม (ล้านบาท)", f"{c['amount'].sum() / 1e6:,.2f}")
    m4.metric("คู่สัญญา (ไม่ซ้ำ)", c.loc[c["vendor_key"] != "", "vendor_key"].nunique())

    st.markdown("**การจัดกลุ่มวิธีจัดหาและแหล่งเงิน** — ระบบจัดกลุ่มจากข้อความให้อัตโนมัติ ตรวจและแก้ไขได้")
    c1, c2 = st.columns(2)
    with c1:
        mt = pd.DataFrame({"วิธีจัดหา (ในไฟล์)": list(ss.method_map), "กลุ่ม": list(ss.method_map.values())})
        mt["จำนวน"] = mt["วิธีจัดหา (ในไฟล์)"].map(base["method"].value_counts()).fillna(0).astype(int)
        mt = mt[mt["จำนวน"] > 0]
        ed = st.data_editor(mt, hide_index=True, width="stretch", key=f"mm_{ss.data_sig}",
                            disabled=["วิธีจัดหา (ในไฟล์)", "จำนวน"],
                            column_config={"กลุ่ม": st.column_config.SelectboxColumn(options=dio.METHOD_CATS, required=True)})
        new_m = dict(zip(ed["วิธีจัดหา (ในไฟล์)"], ed["กลุ่ม"]))
    with c2:
        ft = pd.DataFrame({"แหล่งเงิน (ในไฟล์)": list(ss.fund_map), "กลุ่ม": list(ss.fund_map.values())})
        ft["จำนวน"] = ft["แหล่งเงิน (ในไฟล์)"].map(base["fund"].value_counts()).fillna(0).astype(int)
        ft = ft[ft["จำนวน"] > 0]
        ed = st.data_editor(ft, hide_index=True, width="stretch", key=f"fm_{ss.data_sig}",
                            disabled=["แหล่งเงิน (ในไฟล์)", "จำนวน"],
                            column_config={"กลุ่ม": st.column_config.SelectboxColumn(options=dio.FUND_CATS, required=True)})
        new_f = dict(zip(ed["แหล่งเงิน (ในไฟล์)"], ed["กลุ่ม"]))
    if any(ss.method_map.get(k) != v for k, v in new_m.items()) or any(ss.fund_map.get(k) != v for k, v in new_f.items()):
        ss.method_map.update(new_m)
        ss.fund_map.update(new_f)
        META_PATH.write_text(json.dumps({"agencies": ss.agency_info, "method_map": ss.method_map,
                                         "fund_map": ss.fund_map}, ensure_ascii=False, indent=1), encoding="utf-8")

    with st.expander("ดูข้อมูลสัญญาทั้งหมด"):
        show = c[["agency", "main_tag", "project", "contract_no", "date", "vendor", "amount", "method_cat", "fund_cat"]]
        st.dataframe(show.rename(columns={"agency": "หน่วยงาน", "main_tag": "หมวด", "project": "โครงการ", "contract_no": "เลขที่",
                                          "date": "วันที่ลงนาม", "vendor": "คู่สัญญา", "amount": "วงเงิน",
                                          "method_cat": "วิธีจัดหา", "fund_cat": "แหล่งเงิน"}),
                     width="stretch", hide_index=True,
                     column_config={"วงเงิน": st.column_config.NumberColumn(format="%,.2f"),
                                    "วันที่ลงนาม": st.column_config.DateColumn(format="DD/MM/YYYY")})
    st.info("เพิ่มหน่วยงานครบแล้ว ไปที่ “2. ปม.1 คัดเลือกหน่วยรับตรวจ” ที่แถบด้านซ้าย")


# ====================================================================== หน้า 2
def page_pm1():
    st.header("2. แบบ ปม.1 — ประเมินความเสี่ยงเพื่อคัดเลือกหน่วยรับตรวจ")
    c = get_contracts()
    if c is None or c.empty:
        st.info("กรุณานำเข้าข้อมูลที่หน้า “1. นำเข้าข้อมูล” ก่อน")
        return
    p = cfg["pm1"]
    auto, levels = pm1_levels(c)

    with st.expander("เกณฑ์ ปม.1 และน้ำหนัก"):
        for f, w in zip(PM1_FACTORS, p["weights"]):
            st.markdown(f"**{f['title']}** — น้ำหนัก {w} · {'คำนวณอัตโนมัติจากข้อมูล' if f['auto'] else 'ผู้ประเมินกรอกเอง'}")
            st.caption(" | ".join(f"{k} = {v}" for k, v in f["options"].items()))

    st.markdown("**ระดับความเสี่ยงรายปัจจัย** — ข้อ 3 และ 5 ต้องกรอกเอง ส่วนข้ออื่นคำนวณให้แล้วแต่ปรับแก้ได้ "
                "(ระบบบันทึกให้อัตโนมัติ)")
    colcfg = {"agency": st.column_config.TextColumn("หน่วยรับตรวจ", width="large"),
              "note": st.column_config.TextColumn("หมายเหตุ/เหตุผลการปรับ", width="medium")}
    for f in PM1_FACTORS:
        colcfg[f["key"]] = st.column_config.SelectboxColumn(
            f["short"] + ("" if f["auto"] else " ✎"), options=list(f["options"]), required=True,
            help=f["title"] + "\n\n" + "\n".join(f"{k} = {v}" for k, v in f["options"].items()))
    view = levels[["agency"] + PM1_KEYS + ["note"]]
    edited = st.data_editor(view, hide_index=True, width="stretch", column_config=colcfg,
                            disabled=["agency"], key=f"pm1_{ss.data_sig}_{ss.fy_filter}")
    save_overrides("pm1", edited, auto, PM1_KEYS, {"f3", "f5"}, "agency", cast=int)

    c1, c2 = st.columns([1, 4])
    if c1.button("คืนค่าอัตโนมัติ"):
        for ag in levels["agency"]:
            d = ss.store["pm1"].get(ag, {})
            for k in ["f1", "f2", "f4", "f6", "f7"]:
                d.pop(k, None)
        save_store()
        ss.pop(f"pm1_{ss.data_sig}_{ss.fy_filter}", None)
        st.rerun()
    c2.caption("✎ = ผู้ประเมินกรอกเอง · ปุ่ม “คืนค่าอัตโนมัติ” จะลบเฉพาะค่าที่ปรับแก้ในข้อ 1, 2, 4, 6, 7")

    merged = edited.merge(auto[["agency", "order", "n_contracts", "total_amount", "f1_desc", "fund_desc",
                                "method_desc", "top_vendor", "top_vendor_count", "auto_note"]], on="agency")
    scores = pm1_scores(merged, p["weights"])
    if abs(sum(p["weights"]) - 1) > 1e-6:
        st.warning(f"ผลรวมน้ำหนักปัจจุบัน = {sum(p['weights']):.2f} (ตามแบบควรเท่ากับ 1.00)")

    st.subheader("ผลการประเมินและลำดับความเสี่ยง")
    top_n = p["select_top_n"]
    res = scores[["rank", "agency"] + [f"{k}_w" for k in PM1_KEYS] + ["total"]].rename(
        columns={"rank": "ลำดับ", "agency": "หน่วยรับตรวจ", "total": "รวมผลการประเมิน",
                 **{f"{k}_w": f["short"] for k, f in zip(PM1_KEYS, PM1_FACTORS)}})
    c1, c2 = st.columns([3, 2])
    c1.dataframe(highlight_top(res, "ลำดับ", top_n).format(precision=2), hide_index=True, width="stretch")
    chart = scores.assign(**{"ชื่อ": scores["agency"].str.slice(0, 35),
                             "สถานะ": ["คัดเลือก" if r <= top_n else "ไม่คัดเลือก" for r in scores["rank"]]})
    fig = px.bar(chart.iloc[::-1], x="total", y="ชื่อ", orientation="h", color="สถานะ",
                 color_discrete_map={"คัดเลือก": "#C0504D", "ไม่คัดเลือก": "#8EA9C1"},
                 labels={"total": "คะแนนรวม", "ชื่อ": ""}, height=max(320, 28 * len(chart)))
    fig.update_layout(margin=dict(l=0, r=10, t=10, b=0), legend_title_text="", xaxis_range=[0, 5])
    c2.plotly_chart(fig, width="stretch")
    st.caption(f"แถวที่ไฮไลต์ = {top_n} อันดับแรกที่เสนอคัดเลือก (ปรับจำนวนได้ที่หน้าตั้งค่าเกณฑ์)")

    st.subheader("รายละเอียดที่มาของคะแนน")
    ag = st.selectbox("เลือกหน่วยรับตรวจ", list(scores["agency"]))
    r = scores[scores["agency"] == ag].iloc[0]
    g = c[c["agency"] == ag]
    m1, m2, m3 = st.columns(3)
    m1.metric("จำนวนสัญญา", f"{r['n_contracts']:,}")
    m2.metric("วงเงินรวม (ล้านบาท)", f"{r['total_amount'] / 1e6:,.2f}")
    m3.metric("คู่สัญญาที่ซ้ำมากที่สุด", f"{r['top_vendor_count']} สัญญา")
    st.markdown(f"- ช่วงวงเงินที่พบบ่อยที่สุด: **{r['f1_desc']}**\n"
                f"- แหล่งเงินที่พบ: {r['fund_desc']}\n- วิธีจัดหาที่พบ: {r['method_desc']}\n"
                f"- คู่สัญญาที่ซ้ำมากที่สุด: {r['top_vendor']}")
    if r["auto_note"]:
        st.warning(r["auto_note"])
    vc = g[g["vendor_key"] != ""].groupby("vendor_key").agg(
        vendor=("vendor", "first"), n=("vendor", "size"), total=("amount", "sum")
    ).sort_values("n", ascending=False).head(10)
    vc = vc.rename(columns={"vendor": "คู่สัญญา", "n": "จำนวนสัญญา", "total": "วงเงินรวม"})
    st.dataframe(vc, hide_index=True, width="stretch",
                 column_config={"วงเงินรวม": st.column_config.NumberColumn(format="%,.2f")})

    st.subheader("สรุปความเห็น")
    draft = draft_pm1_summary(scores, top_n)
    text = st.text_area("แก้ไขข้อความได้ (บันทึกอัตโนมัติ)", ss.store.get("pm1_summary") or draft, height=110)
    if text != (ss.store.get("pm1_summary") or draft):
        ss.store["pm1_summary"] = text
        save_store()
    if st.button("ใช้ร่างสรุปที่ระบบสร้างใหม่", key="redraft1"):
        ss.store["pm1_summary"] = ""
        save_store()
        st.rerun()


# ====================================================================== หน้า 3
def page_pm2():
    st.header("3. แบบ ปม.2 — ประเมินความเสี่ยงเพื่อคัดเลือกสัญญา/งาน/โครงการ")
    c = get_contracts()
    if c is None or c.empty:
        st.info("กรุณานำเข้าข้อมูลที่หน้า “1. นำเข้าข้อมูล” ก่อน")
        return
    p2 = cfg["pm2"]
    pm1_sc = pm1_current_scores()
    if ss.pm2_params["agencies"] is None:
        pm2_selection(c, pm1_sc)
    all_ag = list(pm1_sc["agency"]) if pm1_sc is not None else sorted(c["agency"].unique())
    ss.pm2_params["agencies"] = [a for a in ss.pm2_params["agencies"] if a in all_ag]

    if ss.pm2_params.get("from_search"):
        st.info(ss.pm2_params.pop("from_search"))
    c1, c2, c3 = st.columns([3, 1, 1])
    with c1:
        persistent_widget(st.multiselect, "หน่วยรับตรวจที่คัดเลือกจาก ปม.1 (เรียงตามคะแนน)", ss.pm2_params,
                          "agencies", options=all_ag)
        persistent_widget(st.text_input, "กรองเฉพาะเรื่อง (คำค้นในชื่อโครงการ คั่นด้วย , — เว้นว่าง = ทุกเรื่อง)",
                          ss.pm2_params, "keyword", placeholder="เช่น ที่ปรึกษา, สื่อการเรียน")
    with c2:
        persistent_widget(st.number_input, "วงเงินขั้นต่ำ (บาท)", ss.pm2_params, "min_amount",
                          min_value=0.0, step=100000.0, format="%.0f")
    with c3:
        persistent_widget(st.number_input, "สัญญาวงเงินสูงสุดต่อหน่วยงาน (0 = ทั้งหมด)", ss.pm2_params, "top_k",
                          min_value=0, step=10)
    sel = pm2_selection(c, pm1_sc)
    if sel.empty:
        st.info("ยังไม่มีสัญญาตามเงื่อนไข เลือกหน่วยรับตรวจหรือปรับตัวกรอง")
        return
    st.caption(f"เกณฑ์วงเงิน ({p2['amount_preset']}): สูง > {p2['amount_high_over']:,.0f} บาท · "
               f"กลาง ≥ {p2['amount_mid_min']:,.0f} บาท · ค่าความเสี่ยง สูง {p2['values']['สูง']} / "
               f"กลาง {p2['values']['กลาง']} / ต่ำ {p2['values']['ต่ำ']}")

    auto, levels = pm2_levels(sel, c)
    with st.expander("เกณฑ์ ปม.2"):
        for f in PM2_FACTORS:
            st.markdown(f"**{f['title']}** — {'คำนวณอัตโนมัติ' if f['auto'] else 'ผู้ประเมินกรอกเอง'}")
            st.caption(" | ".join(f"{k}: {v}" for k, v in f["options"].items()))

    st.markdown("**ระดับความเสี่ยงรายสัญญา** — ข้อ 3, 5, 6, 7 ต้องพิจารณากรอกเอง (ค่าเริ่มต้น = ต่ำ)")
    colcfg = {
        "agency": st.column_config.TextColumn("หน่วยงาน", width="small"),
        "project": st.column_config.TextColumn("สัญญา/โครงการ", width="large"),
        "amount": st.column_config.NumberColumn("วงเงิน", format="%,.0f"),
        "vendor": st.column_config.TextColumn("คู่สัญญา"),
        "dup_count": st.column_config.NumberColumn("สัญญาของคู่สัญญารายนี้", help="จำนวนสัญญาของคู่สัญญารายนี้ในหน่วยงานเดียวกัน"),
        "note": st.column_config.TextColumn("หมายเหตุ"),
    }
    for f in PM2_FACTORS:
        colcfg[f["key"]] = st.column_config.SelectboxColumn(
            f["short"] + ("" if f["auto"] else " ✎"), options=LEVELS_3, required=True,
            help=f["title"] + "\n\n" + "\n".join(f"{k}: {v}" for k, v in f["options"].items()))
    view = levels[["key", "agency", "project", "amount", "vendor", "dup_count"] + PM2_KEYS + ["note"]]
    ed_key = "pm2_" + hashlib.md5(f"{ss.data_sig}{ss.fy_filter}{list(view['key'])}".encode()).hexdigest()[:10]
    edited = st.data_editor(view, hide_index=True, width="stretch", column_config=colcfg,
                            column_order=[k for k in view.columns if k != "key"],
                            disabled=["agency", "project", "amount", "vendor", "dup_count"], key=ed_key)
    save_overrides("pm2", edited, auto, PM2_KEYS, {"g3", "g5", "g6", "g7"}, "key")

    scores = pm2_scores(edited.merge(auto[["key", "contract_no", "date"]], on="key"), p2["values"])
    top_n = p2["select_top_n"]
    st.subheader("ผลการประเมินและลำดับความเสี่ยง")
    res = scores[["rank", "agency", "project", "amount"] + [f"{k}_v" for k in PM2_KEYS] + ["sum", "avg", "level"]]
    res = res.rename(columns={"rank": "ลำดับ", "agency": "หน่วยงาน", "project": "สัญญา", "amount": "วงเงิน",
                              "sum": "รวม", "avg": "เฉลี่ย", "level": "ระดับ",
                              **{f"{k}_v": f["short"] for k, f in zip(PM2_KEYS, PM2_FACTORS)}})
    st.dataframe(highlight_top(res, "ลำดับ", top_n).format(precision=2, subset=[c for c in res.columns if c not in ("ลำดับ", "หน่วยงาน", "สัญญา", "ระดับ", "วงเงิน")])
                 .format("{:,.0f}", subset=["วงเงิน"]),
                 hide_index=True, width="stretch")
    lv = scores["level"].value_counts().reindex(LEVELS_3, fill_value=0)
    m1, m2, m3 = st.columns(3)
    m1.metric("ระดับสูง (เฉลี่ย > 0.70)", int(lv["สูง"]))
    m2.metric("ระดับกลาง", int(lv["กลาง"]))
    m3.metric("ระดับต่ำ", int(lv["ต่ำ"]))

    st.subheader("สรุปความเห็น")
    draft = draft_pm2_summary(scores, top_n)
    text = st.text_area("แก้ไขข้อความได้ (บันทึกอัตโนมัติ)", ss.store.get("pm2_summary") or draft, height=110)
    if text != (ss.store.get("pm2_summary") or draft):
        ss.store["pm2_summary"] = text
        save_store()
    if st.button("ใช้ร่างสรุปที่ระบบสร้างใหม่", key="redraft2"):
        ss.store["pm2_summary"] = ""
        save_store()
        st.rerun()


# ====================================================================== หน้า 4
def page_export():
    st.header("4. ส่งออกรายงานแบบ ปม.1 / ปม.2 (Excel)")
    org = cfg["org"]
    c1, c2 = st.columns(2)
    org["office"] = c1.text_input("สำนัก", org["office"])
    org["fiscal_year"] = c2.number_input("ประจำปีงบประมาณ", 2560, 2600, int(org["fiscal_year"]))
    c1, c2 = st.columns(2)
    org["assessor"] = c1.text_input("ชื่อผู้ประเมิน", org["assessor"])
    org["assessor_pos"] = c1.text_input("ตำแหน่งผู้ประเมิน", org["assessor_pos"])
    org["reviewer"] = c2.text_input("ชื่อผู้สอบทาน", org["reviewer"])
    org["reviewer_pos"] = c2.text_input("ตำแหน่งผู้สอบทาน", org["reviewer_pos"])
    if st.button("บันทึกข้อมูลผู้ประเมินเป็นค่าเริ่มต้น"):
        save_config(cfg)
        st.success("บันทึกแล้ว")

    c = get_contracts()
    if c is None or c.empty:
        st.info("กรุณานำเข้าข้อมูลที่หน้า “1. นำเข้าข้อมูล” ก่อน")
        return
    pm1 = pm1_current_scores()
    pm2 = pm2_current_scores()
    s1 = ss.store.get("pm1_summary") or draft_pm1_summary(pm1, cfg["pm1"]["select_top_n"])
    s2 = ss.store.get("pm2_summary") or (draft_pm2_summary(pm2, cfg["pm2"]["select_top_n"]) if pm2 is not None else "")
    st.markdown(f"ไฟล์จะประกอบด้วยชีต **ปม.1** ({len(pm1)} หน่วยงาน), "
                f"**ปม.2** ({0 if pm2 is None else len(pm2)} สัญญา), **เกณฑ์** และ **ข้อมูลประกอบ** "
                "— ในไฟล์มีสูตรคำนวณ แก้ระดับความเสี่ยงใน Excel แล้วผลรวมจะคำนวณใหม่เอง")
    data = build_workbook(cfg, pm1, s1, pm2, s2, c, cfg["pm1"]["weights"])
    st.download_button("ดาวน์โหลดไฟล์ Excel", data,
                       f"ผลประเมินความเสี่ยง_ปม1_ปม2_{org['fiscal_year']}.xlsx", type="primary")

    st.divider()
    st.markdown("**สำรอง/ย้ายงาน** — ค่าที่กรอกเอง (ปม.1 ข้อ 3, 5 / ปม.2 ข้อ 3, 5, 6, 7) "
                "ถูกบันทึกไว้ที่ `work/inputs.json` อัตโนมัติ")
    c1, c2 = st.columns(2)
    c1.download_button("ดาวน์โหลดไฟล์งาน (.json)",
                       json.dumps(ss.store, ensure_ascii=False, indent=1, default=str).encode("utf-8"),
                       "งานประเมินความเสี่ยง.json")
    upj = c2.file_uploader("เปิดไฟล์งาน (.json)", type=["json"])
    if upj is not None and c2.button("โหลดไฟล์งานนี้"):
        ss.store = json.loads(upj.getvalue().decode("utf-8"))
        save_store()
        st.success("โหลดแล้ว")


# ====================================================================== หน้า 6
def page_search():
    st.header("6. ค้นหาสัญญาตามเรื่องที่สนใจ")
    st.caption("ค้นจากชื่อโครงการในชุดข้อมูลทุกหน่วยงานที่นำเข้า เช่น จ้างที่ปรึกษา หรือผลิตสื่อการเรียนการสอน "
               "เพื่อดูว่าหน่วยงานใดมีเรื่องนั้น จำนวนเท่าไร วงเงินเท่าไร")
    c = get_contracts()
    if c is None or c.empty:
        st.info("กรุณานำเข้าข้อมูลที่หน้า “1. นำเข้าข้อมูล” ก่อน")
        return
    topics = cfg["topics"]
    ss.setdefault("search_state", {"topic": "— พิมพ์คำค้นเอง —", "keywords": "", "exclude": "", "mode": "any",
                                   "fields": ["ชื่อโครงการ"], "agencies": [], "min_amount": 0.0})
    stt = ss.search_state

    # ---------------- เงื่อนไขค้นหา
    CUSTOM = "— พิมพ์คำค้นเอง —"
    c1, c2 = st.columns([2, 3])
    opts = [CUSTOM] + list(topics)
    topic = c1.selectbox("เรื่องที่บันทึกไว้", opts, index=opts.index(stt["topic"]) if stt["topic"] in opts else 0,
                         help="เลือกชุดคำค้นที่บันทึกไว้ หรือพิมพ์คำค้นเอง")
    if topic != stt["topic"]:
        stt["topic"] = topic
        if topic != CUSTOM:
            stt["keywords"] = "\n".join(tg.topic_keywords(topics[topic]))
            stt["exclude"] = ", ".join(tg.topic_excludes(topics[topic]))
            ss.pop("s_exclude", None)
        ss.pop("kw_box", None)
    kw_text = c2.text_area("คำค้น (บรรทัดละคำ หรือคั่นด้วย ,)", stt["keywords"], height=110, key="kw_box",
                           help="ใส่หลายคำแทนคำพ้องหรือคำที่สะกดต่างกัน เช่น สื่อการเรียน / สื่อการสอน / ผลิตสื่อ "
                                "ไม่สนใจช่องว่างและตัวพิมพ์เล็ก-ใหญ่")
    stt["keywords"] = kw_text

    def sw(col, fn, label, field, **kw):  # วิดเจ็ตที่จำค่าได้เมื่อสลับหน้า
        key = f"s_{field}"
        if key not in ss:
            ss[key] = stt[field]
        stt[field] = col(label, key=key, **kw) if fn is None else fn(label, key=key, **kw)

    with st.expander("ตัวกรองเพิ่มเติม"):
        c1, c2 = st.columns(2)
        sw(c1.radio, None, "เงื่อนไข", "mode", options=["any", "all"], horizontal=True,
           format_func={"any": "พบคำใดคำหนึ่ง", "all": "ต้องพบทุกคำ"}.get)
        sw(c2.multiselect, None, "ค้นในช่อง", "fields", options=["ชื่อโครงการ", "ชื่อคู่สัญญา"])
        stt["fields"] = stt["fields"] or ["ชื่อโครงการ"]
        sw(c1.text_input, None, "ไม่เอารายการที่มีคำ (คั่นด้วย ,)", "exclude", placeholder="เช่น ห้องประชุม")
        sw(c2.number_input, None, "วงเงินขั้นต่ำ (บาท)", "min_amount", min_value=0.0, step=100000.0, format="%.0f")
        all_ag = sorted(c["agency"].unique())
        if "s_agencies" in ss:
            ss["s_agencies"] = [a for a in ss["s_agencies"] if a in all_ag]
        stt["agencies"] = [a for a in stt["agencies"] if a in all_ag]
        sw(st.multiselect, None, "เฉพาะหน่วยงาน (เว้นว่าง = ทุกหน่วยงาน)", "agencies", options=all_ag)

    keywords = srch.parse_keywords(kw_text)
    if not keywords:
        st.info("เลือกเรื่องที่บันทึกไว้ หรือพิมพ์คำค้นอย่างน้อย 1 คำ")
        _topic_manager(topics, keywords)
        return

    base = c[c["amount"] >= stt["min_amount"]]
    if stt["agencies"]:
        base = base[base["agency"].isin(stt["agencies"])]
    fields = [{"ชื่อโครงการ": "project", "ชื่อคู่สัญญา": "vendor"}[f] for f in stt["fields"]]
    found = srch.search(base, keywords, srch.parse_keywords(stt["exclude"]), stt["mode"], fields)
    summary = srch.summarize_by_agency(found)

    # ---------------- ผลลัพธ์
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("สัญญาที่พบ", f"{len(found):,}")
    m2.metric("หน่วยงานที่มีเรื่องนี้", f"{len(summary)} / {c['agency'].nunique()}")
    m3.metric("วงเงินรวม (ล้านบาท)", f"{found['amount'].sum() / 1e6:,.2f}")
    m4.metric("คู่สัญญา (ไม่ซ้ำ)", found["vendor_key"].nunique() if not found.empty else 0)
    if found.empty:
        st.warning("ไม่พบสัญญาที่ตรงกับคำค้น ลองใช้คำที่สั้นลงหรือเพิ่มคำพ้อง")
        _topic_manager(topics, keywords)
        return
    title = stt["topic"] if stt["topic"] != CUSTOM else ", ".join(keywords)

    st.subheader("สรุปรายหน่วยงาน")
    c1, c2 = st.columns([3, 2])
    c1.dataframe(summary.rename(columns={"agency": "หน่วยงาน", "n": "สัญญา", "total": "วงเงินรวม",
                                         "max": "วงเงินสูงสุด", "vendors": "คู่สัญญา",
                                         "top_vendor": "คู่สัญญาที่พบบ่อย", "methods": "วิธีจัดหา"}),
                 hide_index=True, width="stretch",
                 column_config={"วงเงินรวม": st.column_config.NumberColumn(format="%,.0f"),
                                "วงเงินสูงสุด": st.column_config.NumberColumn(format="%,.0f")})
    chart = summary.assign(**{"ชื่อ": summary["agency"].str.slice(0, 35), "ล้านบาท": summary["total"] / 1e6})
    fig = px.bar(chart.iloc[::-1], x="ล้านบาท", y="ชื่อ", orientation="h", text="n",
                 labels={"ชื่อ": "", "ล้านบาท": "วงเงินรวม (ล้านบาท)"}, height=max(260, 34 * len(chart)),
                 color_discrete_sequence=["#1F4E79"])
    fig.update_traces(texttemplate="%{text} สัญญา", textposition="outside", cliponaxis=False)
    fig.update_layout(margin=dict(l=0, r=40, t=10, b=0))
    c2.plotly_chart(fig, width="stretch")

    st.subheader("รายการสัญญาที่พบ")
    show = found.sort_values("amount", ascending=False)[
        ["agency", "project", "contract_no", "date", "vendor", "amount", "method_cat", "matched"]]
    st.dataframe(show.rename(columns={"agency": "หน่วยงาน", "project": "ชื่อโครงการ", "contract_no": "เลขที่",
                                      "date": "วันที่ลงนาม", "vendor": "คู่สัญญา", "amount": "วงเงิน",
                                      "method_cat": "วิธีจัดหา", "matched": "คำที่พบ"}),
                 hide_index=True, width="stretch", height=420,
                 column_config={"วงเงิน": st.column_config.NumberColumn(format="%,.2f"),
                                "วันที่ลงนาม": st.column_config.DateColumn(format="DD/MM/YYYY"),
                                "ชื่อโครงการ": st.column_config.TextColumn(width="large")})

    c1, c2 = st.columns(2)
    c1.download_button("ดาวน์โหลดผลค้นหา (Excel)", srch.results_excel(title, keywords, summary, found),
                       f"ค้นหา_{title[:30]}.xlsx", type="primary")
    if c2.button("นำไปประเมินใน ปม.2 (เฉพาะหน่วยงานและเรื่องนี้)"):
        ss.pm2_params["agencies"] = list(summary["agency"])
        ss.pm2_params["keyword"] = ", ".join(keywords)
        for k in ("w_agencies", "w_keyword"):
            ss.pop(k, None)
        ss.pm2_params["from_search"] = f"กรองจากหน้าค้นหา: เรื่อง “{title}” ใน {len(summary)} หน่วยงาน"
        c2.success("ตั้งค่าแล้ว ไปที่ “3. ปม.2 คัดเลือกสัญญา” ที่แถบด้านซ้าย")
    _topic_manager(topics, keywords)


def _topic_manager(topics, keywords):
    with st.expander("บันทึก / ลบ ชุดคำค้น"):
        c1, c2 = st.columns([3, 1])
        name = c1.text_input("ชื่อเรื่อง", placeholder="เช่น จ้างที่ปรึกษา", key="topic_name")
        c2.write("")
        c2.write("")
        if c2.button("บันทึกคำค้นปัจจุบัน", disabled=not (name.strip() and keywords)):
            topics[name.strip()] = tg.make_topic(keywords, srch.parse_keywords(ss.search_state.get("exclude", "")))
            save_config(cfg)
            ss.search_state["topic"] = name.strip()
            st.rerun()
        if topics:
            c1, c2 = st.columns([3, 1])
            dl = c1.selectbox("ลบเรื่อง", list(topics), key="topic_del")
            c2.write("")
            c2.write("")
            if c2.button("ลบ"):
                topics.pop(dl, None)
                save_config(cfg)
                st.rerun()
        st.caption("ชุดคำค้นบันทึกไว้ในเครื่อง ใช้ได้ทั้งหน้าค้นหาและตัวกรองใน ปม.2")



# ====================================================================== หน้า 7
def page_tags():
    st.header("7. จัดหมวดเรื่องของสัญญา (Tag)")
    c = get_contracts()
    if c is None or c.empty:
        st.info("กรุณานำเข้าข้อมูลที่หน้า “1. นำเข้าข้อมูล” ก่อน")
        return
    topics = cfg["topics"]
    if ss.get("tag_flash"):
        st.success(ss.pop("tag_flash"))

    # ---------------- แถบสถานะ + ดาวน์โหลด (อยู่บนสุด ใช้บ่อยที่สุด)
    n_tag = int((c["main_tag"] != tg.UNTAGGED).sum())
    left = len(c) - n_tag
    c1, c2 = st.columns([3, 2])
    with c1:
        st.progress(n_tag / len(c), text=f"ติดหมวดแล้ว {n_tag:,} จาก {len(c):,} สัญญา ({n_tag / len(c):.0%})"
                                        + (f" — เหลือ {left:,} สัญญา" if left else " — ครบทุกสัญญา"))
        st.caption(f"หมวดอัตโนมัติจากคำค้น {int((c['tag_source'] == 'กฎคำค้น').sum()):,} · "
                   f"กำหนดเอง {int((c['tag_source'] == 'กำหนดเอง').sum()):,} · มีหมวดทั้งหมด {len(topics)} หมวด")
    c2.download_button("ดาวน์โหลด Excel สัญญาพร้อมหมวด", tg.tagged_excel(c, topics), "สัญญาพร้อมหมวดเรื่อง.xlsx",
                       type="primary", width="stretch",
                       help="ชีต “สัญญาพร้อมหมวด” ใช้ตัวกรองที่คอลัมน์ “หมวดหลัก” บน Excel ได้ทันที")

    t1, t2, t3, t4 = st.tabs(["① จัดหมวดสัญญาที่เหลือ", "② สร้างหมวดจากคำที่พบบ่อย",
                              "③ กฎคำค้นทั้งหมด", "④ ภาพรวมและรายการ"])
    with t1:
        _tags_assign(c, topics)
    with t2:
        _tags_from_terms(c, topics)
    with t3:
        _tags_rules(topics)
    with t4:
        _tags_overview(c)


def _tags_assign(c, topics):
    """ติ๊กเลือกสัญญา → เลือกหมวด/พิมพ์หมวดใหม่ → กดปุ่ม (ไม่ต้องมีคำค้น)"""
    st.markdown("**ติ๊กเลือกสัญญา แล้วใส่หมวดที่ด้านล่างตาราง** — ใช้กับสัญญาที่ระบบจับหมวดไม่ได้ หรือจัดหมวดผิด "
                "หมวดที่กำหนดเองจะใช้แทนหมวดอัตโนมัติเสมอ")
    manual = ss.store.setdefault("tags_manual", {})
    ss.setdefault("assign_ver", 0)
    ss.setdefault("assign_default", False)

    c1, c2, c3 = st.columns([2, 2, 3])
    show = c1.radio("แสดง", ["ยังไม่จัดหมวด", "กำหนดเองแล้ว", "ทั้งหมด"], horizontal=True, key="assign_show")
    ags = c2.multiselect("หน่วยงาน", sorted(c["agency"].unique()), key="assign_ag", placeholder="ทุกหน่วยงาน")
    find = c3.text_input("ค้นหาคำในชื่องาน", key="assign_find", placeholder="เช่น สอบบัญชี")
    v = c
    if show == "ยังไม่จัดหมวด":
        v = v[v["main_tag"] == tg.UNTAGGED]
    elif show == "กำหนดเองแล้ว":
        v = v[v["tag_source"] == "กำหนดเอง"]
    if ags:
        v = v[v["agency"].isin(ags)]
    if find.strip():
        v = srch.search(v, srch.parse_keywords(find)).drop(columns="matched")
    if v.empty:
        st.success("ไม่มีสัญญาที่ยังไม่จัดหมวด" if show == "ยังไม่จัดหมวด" else "ไม่พบสัญญาตามเงื่อนไข")
        return

    v = v.sort_values("amount", ascending=False)
    tbl = pd.DataFrame({
        "เลือก": ss.assign_default, "key": v["key"].values, "หน่วยงาน": v["agency"].values,
        "ชื่องาน": v["subject"].values, "วงเงิน": v["amount"].values,
        "หมวดตอนนี้": v["main_tag"].values, "ที่มา": v["tag_source"].replace("", "-").values,
    })
    b1, b2, _ = st.columns([1, 1, 4])
    if b1.button(f"เลือกทั้งหมด ({len(tbl)})"):
        ss.assign_default, ss.assign_ver = True, ss.assign_ver + 1
        st.rerun()
    if b2.button("ล้างที่เลือก"):
        ss.assign_default, ss.assign_ver = False, ss.assign_ver + 1
        st.rerun()
    ekey = f"assign_{ss.assign_ver}_" + hashlib.md5("|".join(tbl["key"]).encode()).hexdigest()[:8]
    ed = st.data_editor(tbl, hide_index=True, width="stretch", key=ekey, height=min(420, 40 + 36 * len(tbl)),
                        column_order=["เลือก", "หน่วยงาน", "ชื่องาน", "วงเงิน", "หมวดตอนนี้", "ที่มา"],
                        disabled=["หน่วยงาน", "ชื่องาน", "วงเงิน", "หมวดตอนนี้", "ที่มา"],
                        column_config={"เลือก": st.column_config.CheckboxColumn(width="small"),
                                       "หน่วยงาน": st.column_config.TextColumn(width="small"),
                                       "ชื่องาน": st.column_config.TextColumn(width="large"),
                                       "ที่มา": st.column_config.TextColumn(width="small"),
                                       "วงเงิน": st.column_config.NumberColumn(format="%,.0f")})
    picked = list(ed.loc[ed["เลือก"].fillna(False).astype(bool), "key"])

    # ---------------- ใส่หมวด
    with st.container(border=True):
        st.markdown(f"**ใส่หมวดให้สัญญาที่เลือก: {len(picked)} รายการ**")
        NEW = "➕ สร้างหมวดใหม่…"
        c1, c2 = st.columns(2)
        choice = c1.selectbox("หมวด", [NEW] + list(topics), key="assign_cat",
                              index=1 if topics else 0)
        new_name = c2.text_input("ชื่อหมวดใหม่", key="assign_new", placeholder="เช่น สวัสดิการรักษาพยาบาล",
                                 disabled=choice != NEW)
        cat = new_name.strip() if choice == NEW else choice
        kw = st.text_input("คำค้นสำหรับสัญญาในอนาคต (ไม่บังคับ)", key="assign_kw",
                           placeholder="เช่น สวัสดิการรักษาพยาบาล — ใส่แล้วสัญญาใหม่ที่มีคำนี้จะติดหมวดนี้อัตโนมัติ")
        b1, b2 = st.columns([1, 1])
        if b1.button("ใส่หมวด", type="primary", disabled=not (picked and cat), width="stretch"):
            if cat not in topics:  # หมวดใหม่ ไม่ต้องมีคำค้นก็ได้
                topics[cat] = []
            kws = srch.parse_keywords(kw)
            if kws:
                old = topics[cat]
                topics[cat] = tg.make_topic(list(dict.fromkeys(tg.topic_keywords(old) + kws)), tg.topic_excludes(old))
            save_config(cfg)
            for k in picked:
                manual[k] = cat
            save_store()
            ss.assign_default, ss.assign_ver = False, ss.assign_ver + 1
            ss.pop("assign_new", None)
            ss.pop("assign_kw", None)
            ss.tag_flash = f"ใส่หมวด “{cat}” ให้ {len(picked)} สัญญาแล้ว"
            st.rerun()
        n_manual = sum(k in manual for k in picked)
        if b2.button(f"ยกเลิกหมวดที่กำหนดเอง ({n_manual})", disabled=not n_manual, width="stretch",
                     help="สัญญาจะกลับไปใช้หมวดอัตโนมัติจากคำค้น"):
            for k in picked:
                manual.pop(k, None)
            save_store()
            ss.assign_default, ss.assign_ver = False, ss.assign_ver + 1
            ss.tag_flash = f"ยกเลิกหมวดที่กำหนดเอง {n_manual} สัญญาแล้ว"
            st.rerun()
        if not picked:
            st.caption("ติ๊กช่อง “เลือก” ในตารางด้านบนอย่างน้อย 1 รายการ")


def _tags_from_terms(c, topics):
    """ตัดคำหาคำที่พบบ่อย → เลือกคำ → ดูตัวอย่างผล → บันทึกเป็นกฎ"""
    st.markdown("**สร้างกฎคำค้นจากคำที่พบบ่อย** — เหมาะกับเรื่องที่มีหลายสัญญา ระบบจะติดหมวดให้อัตโนมัติทุกครั้งที่นำเข้าข้อมูล")
    scope = st.radio("ตัดคำจาก", ["สัญญาที่ยังไม่จัดหมวด", "สัญญาทั้งหมด"], horizontal=True, key="terms_scope")
    src = c[c["main_tag"] == tg.UNTAGGED] if scope == "สัญญาที่ยังไม่จัดหมวด" else c
    terms = tg.frequent_terms(src["subject"], tg.agency_stopwords(c["agency"].unique()), top=40) \
        if not src.empty else pd.DataFrame(columns=["คำ"])
    if not tg.HAS_THAI_NLP:
        st.caption("ยังไม่ได้ติดตั้ง PyThaiNLP จึงแยกคำแบบง่าย (pip install pythainlp เพื่อตัดคำภาษาไทยได้แม่นขึ้น)")
    c1, c2 = st.columns([3, 2])
    if terms.empty:
        c1.info("ไม่พบคำที่ซ้ำกันตั้งแต่ 2 สัญญาขึ้นไป พิมพ์คำเองในช่องด้านขวาได้ "
                "หรือใช้แท็บ ① เพื่อกำหนดหมวดเองรายสัญญา")
    else:
        c1.dataframe(terms, hide_index=True, width="stretch", height=360,
                     column_config={"ตัวอย่าง": st.column_config.TextColumn(width="large")})
    NEW = "➕ สร้างหมวดใหม่…"
    with c2:
        target = st.selectbox("บันทึกคำเข้าหมวด", [NEW] + list(topics), key="new_tag_target")
        name = st.text_input("ชื่อหมวดใหม่", key="new_tag_name", placeholder="เช่น ผู้สอบบัญชี",
                             disabled=target != NEW)
        name = name if target == NEW else target
        picks = st.multiselect("เลือกคำจากตาราง", list(terms["คำ"]) if not terms.empty else [], key="new_tag_words")
        extra = st.text_input("หรือพิมพ์คำเอง (คั่นด้วย ,)", key="new_tag_extra")
        kws = picks + srch.parse_keywords(extra)
        if st.button("บันทึกคำค้น", type="primary", disabled=not (name.strip() and kws), width="stretch"):
            old = topics.get(name.strip(), [])
            topics[name.strip()] = tg.make_topic(list(dict.fromkeys(tg.topic_keywords(old) + kws)),
                                                 tg.topic_excludes(old))
            save_config(cfg)
            for k in ("new_tag_name", "new_tag_words", "new_tag_extra", "rules_editor", "new_tag_target"):
                ss.pop(k, None)
            ss.tag_flash = f"บันทึกคำค้น {', '.join(kws)} เข้าหมวด “{name.strip()}” แล้ว"
            st.rerun()
    if kws:  # ดูก่อนบันทึก ว่าคำที่เลือกจะไปติดสัญญาไหนบ้าง
        prev = srch.search(c, kws)
        st.markdown(f"**ตัวอย่างผล:** คำที่เลือกจะติดหมวดนี้ให้ **{len(prev)} สัญญา** — ตรวจว่าตรงเรื่องจริงก่อนบันทึก")
        if len(prev):
            other = int(prev["main_tag"].ne(tg.UNTAGGED).sum())
            if other:
                st.warning(f"{other} สัญญาในนี้มีหมวดอยู่แล้ว ถ้าคำที่เลือกเป็นคำทั่วไป (เช่น ชื่อย่อหน่วยงาน) "
                           "จะทำให้ติดหมวดผิด")
            st.dataframe(prev[["agency", "main_tag", "matched", "subject"]].rename(columns={
                "agency": "หน่วยงาน", "main_tag": "หมวดปัจจุบัน", "matched": "คำที่ตรง", "subject": "ชื่องาน"}),
                hide_index=True, width="stretch", height=min(400, 40 + 35 * len(prev)),
                column_config={"ชื่องาน": st.column_config.TextColumn(width="large")})


def _tags_rules(topics):
    st.markdown("**กฎคำค้นของทุกหมวด** — แก้ในตารางแล้วกด “บันทึก”")
    st.caption("ลำดับ: สัญญาที่ตรงหลายหมวด จะได้หมวดหลักเป็นหมวดที่ลำดับน้อยกว่า · คำยกเว้น: ชื่องานที่มีคำนี้จะไม่ติดหมวดนั้น · "
               "หมวดที่ไม่มีคำค้น = ใช้กำหนดเองรายสัญญาเท่านั้น · เพิ่มแถวที่ท้ายตาราง ลบโดยเลือกแถวแล้วกดไอคอนถังขยะ")
    rules = pd.DataFrame([{"ลำดับ": i + 1, "หมวด": n, "คำค้น": ", ".join(tg.topic_keywords(v)),
                           "คำยกเว้น": ", ".join(tg.topic_excludes(v))} for i, (n, v) in enumerate(topics.items())])
    ed = st.data_editor(rules, num_rows="dynamic", hide_index=True, width="stretch", key="rules_editor",
                        column_config={
                            "ลำดับ": st.column_config.NumberColumn(width="small", min_value=1, step=1),
                            "หมวด": st.column_config.TextColumn(width="medium", required=True),
                            "คำค้น": st.column_config.TextColumn("คำค้น (คั่นด้วย ,)", width="large"),
                            "คำยกเว้น": st.column_config.TextColumn("คำยกเว้น (คั่นด้วย ,)")})
    b1, b2 = st.columns([1, 2])
    if b1.button("บันทึกกฎคำค้น", type="primary"):
        ed = ed.copy()
        ed["หมวด"] = ed["หมวด"].map(lambda x: x.strip() if isinstance(x, str) else "")
        ed = ed[ed["หมวด"] != ""]
        ed["ลำดับ"] = pd.to_numeric(ed["ลำดับ"], errors="coerce").fillna(999)
        new = {}
        for _, r in ed.sort_values("ลำดับ", kind="stable").iterrows():
            kws = srch.parse_keywords(r["คำค้น"] if isinstance(r["คำค้น"], str) else "")
            exc = srch.parse_keywords(r["คำยกเว้น"] if isinstance(r["คำยกเว้น"], str) else "")
            new[r["หมวด"]] = tg.make_topic(kws, exc)  # หมวดที่ไม่มีคำค้นก็เก็บไว้ (ใช้กำหนดเอง)
        cfg["topics"] = new or cfg["topics"]
        save_config(cfg)
        ss.pop("rules_editor", None)
        ss.tag_flash = "บันทึกกฎคำค้นแล้ว"
        st.rerun()
    if b2.button("เพิ่มหมวดเริ่มต้นที่ขาดไปกลับมา", help="ไม่ลบหมวดที่สร้างเอง"):
        for n, v in srch.DEFAULT_TOPICS.items():
            topics.setdefault(n, v)
        save_config(cfg)
        ss.pop("rules_editor", None)
        st.rerun()


def _tags_overview(c):
    summ = c.groupby("main_tag").agg(n=("amount", "size"), total=("amount", "sum"),
                                     agencies=("agency", "nunique")).sort_values("total", ascending=False)
    c1, c2 = st.columns([2, 3])
    c1.dataframe(summ.reset_index().rename(columns={"main_tag": "หมวดหลัก", "n": "สัญญา", "total": "วงเงินรวม",
                                                    "agencies": "หน่วยงาน"}),
                 hide_index=True, width="stretch",
                 column_config={"วงเงินรวม": st.column_config.NumberColumn(format="%,.0f")})
    chart = summ.reset_index().assign(**{"ล้านบาท": summ["total"].values / 1e6})
    fig = px.bar(chart.iloc[::-1], x="ล้านบาท", y="main_tag", orientation="h", text="n",
                 labels={"main_tag": "", "ล้านบาท": "วงเงินรวม (ล้านบาท)"}, height=max(280, 30 * len(chart)),
                 color_discrete_sequence=["#1F4E79"])
    fig.update_traces(texttemplate="%{text} สัญญา", textposition="outside", cliponaxis=False)
    fig.update_layout(margin=dict(l=0, r=50, t=10, b=0))
    c2.plotly_chart(fig, width="stretch")

    st.markdown("**หมวดเรื่อง × หน่วยงาน**")
    metric = st.radio("แสดง", ["จำนวนสัญญา", "วงเงิน (ล้านบาท)"], horizontal=True, label_visibility="collapsed",
                      key="pv_metric")
    pv = pd.pivot_table(c, index="main_tag", columns="agency", values="amount",
                        aggfunc="count" if metric == "จำนวนสัญญา" else "sum", fill_value=0)
    if metric != "จำนวนสัญญา":
        pv = (pv / 1e6).round(2)
    st.dataframe(pv, width="stretch")

    st.markdown("**รายการสัญญาพร้อมหมวด**")
    c1, c2, c3 = st.columns(3)
    f_tag = c1.multiselect("หมวด", list(summ.index), key="ov_tag")
    f_ag = c2.multiselect("หน่วยงาน", sorted(c["agency"].unique()), key="ov_ag")
    f_type = c3.multiselect("ประเภทการจัดหา", sorted(c["ptype"].unique()), key="ov_type")
    v = c
    if f_tag:
        v = v[v["tags"].map(lambda t: any(x in t.split(" | ") for x in f_tag))]
    if f_ag:
        v = v[v["agency"].isin(f_ag)]
    if f_type:
        v = v[v["ptype"].isin(f_type)]
    st.dataframe(v[["agency", "main_tag", "tags", "tag_hits", "tag_source", "ptype", "subject", "vendor", "amount"]]
                 .rename(columns={"agency": "หน่วยงาน", "main_tag": "หมวดหลัก", "tags": "หมวดทั้งหมด",
                                  "tag_hits": "คำที่พบ", "tag_source": "ที่มา", "ptype": "ประเภท",
                                  "subject": "ชื่องาน", "vendor": "คู่สัญญา", "amount": "วงเงิน"}),
                 hide_index=True, width="stretch", height=380,
                 column_config={"วงเงิน": st.column_config.NumberColumn(format="%,.0f"),
                                "ชื่องาน": st.column_config.TextColumn(width="large")})


# ====================================================================== หน้า 5
def page_settings():
    st.header("5. ตั้งค่าเกณฑ์การประเมิน")
    st.caption("แนวทางอนุญาตให้ปรับเกณฑ์ได้ตามความเหมาะสม โดยเสนอผู้อำนวยการสำนักให้ความเห็นชอบ")
    new = copy.deepcopy(cfg)
    p1, p2 = new["pm1"], new["pm2"]

    st.subheader("แบบ ปม.1")
    cols = st.columns(7)
    for i, f in enumerate(PM1_FACTORS):
        p1["weights"][i] = cols[i].number_input(f"น้ำหนัก ข้อ {i + 1}", 0.0, 1.0, float(p1["weights"][i]), 0.05,
                                                help=f["title"])
    total_w = sum(p1["weights"])
    (st.success if abs(total_w - 1) < 1e-6 else st.warning)(f"ผลรวมน้ำหนัก = {total_w:.2f}")
    mode_opts = {"mode": "ช่วงวงเงินที่มีจำนวนสัญญามากที่สุด", "max": "ใช้วงเงินของสัญญาที่สูงที่สุด"}
    p1["f1_mode"] = st.radio("วิธีตีความปัจจัยข้อ 1", list(mode_opts), format_func=mode_opts.get,
                             index=list(mode_opts).index(p1["f1_mode"]), horizontal=True)
    c1, c2 = st.columns(2)
    b = c1.text_input("ข้อ 1: ขอบเขตวงเงิน (ล้านบาท คั่นด้วย ,)",
                      ", ".join(f"{x / 1e6:g}" for x in p1["f1_bounds"]))
    b2 = c2.text_input("ข้อ 2: ขอบเขตจำนวนสัญญา (คั่นด้วย ,)", ", ".join(str(x) for x in p1["f2_bounds"]))
    try:
        p1["f1_bounds"] = [float(x) * 1e6 for x in b.split(",")][:4]
        p1["f2_bounds"] = [int(x) for x in b2.split(",")][:4]
    except ValueError:
        st.error("รูปแบบตัวเลขไม่ถูกต้อง")
    c1, c2, c3 = st.columns(3)
    p1["specific_threshold"] = c1.number_input("เฉพาะเจาะจงนับเมื่อวงเงินเกิน (บาท)", 0, None,
                                               int(p1["specific_threshold"]), 100000)
    p1["dup_high_over"] = c2.number_input("คู่สัญญาซ้ำ: ระดับสูงเมื่อเกิน (สัญญา)", 2, 100, int(p1["dup_high_over"]))
    p1["select_top_n"] = c3.number_input("จำนวนหน่วยรับตรวจที่เสนอคัดเลือก", 1, 50, int(p1["select_top_n"]))

    st.subheader("แบบ ปม.2")
    c1, c2, c3 = st.columns(3)
    for col, lv in zip((c1, c2, c3), LEVELS_3):
        p2["values"][lv] = col.number_input(f"ค่าความเสี่ยงระดับ{lv}", 0.0, 1.0, float(p2["values"][lv]), 0.01)
    preset = st.radio("เกณฑ์วงเงิน (ข้อ 2)", list(AMOUNT_PRESETS) + ["กำหนดเอง"],
                      index=(list(AMOUNT_PRESETS) + ["กำหนดเอง"]).index(p2["amount_preset"]), horizontal=True)
    p2["amount_preset"] = preset
    c1, c2 = st.columns(2)
    if preset in AMOUNT_PRESETS:
        p2["amount_mid_min"], p2["amount_high_over"] = AMOUNT_PRESETS[preset]
        c1.write(f"กลาง: ตั้งแต่ {p2['amount_mid_min']:,.0f} บาท")
        c2.write(f"สูง: มากกว่า {p2['amount_high_over']:,.0f} บาท")
    else:
        p2["amount_mid_min"] = c1.number_input("กลาง: ตั้งแต่ (บาท)", 0, None, int(p2["amount_mid_min"]), 100000)
        p2["amount_high_over"] = c2.number_input("สูง: มากกว่า (บาท)", 0, None, int(p2["amount_high_over"]), 100000)
    c1, c2 = st.columns(2)
    p2["dup_high_over"] = c1.number_input("คู่สัญญาซ้ำ: ระดับสูงเมื่อเกิน (สัญญา) ", 2, 100, int(p2["dup_high_over"]))
    p2["select_top_n"] = c2.number_input("จำนวนสัญญาที่เสนอคัดเลือก", 1, 100, int(p2["select_top_n"]))

    errs = validate_pm2_values(p2["values"])
    for e in errs:
        st.error(e)
    c1, c2 = st.columns([1, 4])
    if c1.button("บันทึกเกณฑ์", type="primary", disabled=bool(errs)):
        ss.cfg = new
        save_config(new)
        st.success("บันทึกเกณฑ์แล้ว ผลการประเมินทุกหน้าจะคำนวณใหม่")
    if c2.button("คืนค่าเกณฑ์ตามแนวทาง"):
        ss.cfg = copy.deepcopy(DEFAULT_CONFIG) | {"org": cfg["org"], "topics": cfg["topics"]}
        save_config(ss.cfg)
        st.rerun()


{PAGES[0]: page_import, PAGES[1]: page_pm1, PAGES[2]: page_pm2, PAGES[3]: page_export,
 PAGES[4]: page_settings, PAGES[5]: page_search, PAGES[6]: page_tags}[page]()
