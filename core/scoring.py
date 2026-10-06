"""คำนวณระดับความเสี่ยงอัตโนมัติและคะแนนรวม ตามแบบ ปม.1 / ปม.2"""
import pandas as pd

from .criteria import PM1_KEYS, PM2_KEYS, PM1_FACTORS, level_from_value

BUDGET = {"เงินงบประมาณ", "งบกลาง"}
NON_BUDGET = {"เงินนอกงบประมาณ"}
OTHER = {"เงินอื่น ๆ (กู้/สะสม)"}


def _bracket(value, bounds) -> int:
    """ระดับ 1-5: 1 + จำนวนเกณฑ์ที่ค่าเกิน"""
    return 1 + sum(value > b for b in bounds)


def _dup_level(count, mid_min, high_over, levels=(1, 3, 5)):
    if count > high_over:
        return levels[2]
    if count >= mid_min:
        return levels[1]
    return levels[0]


def vendor_counts(contracts: pd.DataFrame) -> pd.Series:
    """จำนวนสัญญาต่อ (หน่วยงาน, คู่สัญญา)"""
    c = contracts[contracts["vendor_key"] != ""]
    return c.groupby(["agency", "vendor_key"]).size()


# ================================================================ ปม.1
def compute_pm1_auto(contracts: pd.DataFrame, cfg: dict, agency_funds: dict = None) -> pd.DataFrame:
    """agency_funds = {หน่วยงาน: [กลุ่มแหล่งเงินที่ผู้ประเมินระบุตอนนำเข้า]} ใช้ร่วมกับปัจจัยข้อ 4"""
    p = cfg["pm1"]
    agency_funds = agency_funds or {}
    f1_opts = PM1_FACTORS[0]["options"]
    rows = []
    for agency, g in contracts.groupby("agency", sort=False):
        amounts = g["amount"].astype(float)
        notes = []

        # ปัจจัย 1
        per_contract = amounts.map(lambda a: _bracket(a, p["f1_bounds"]))
        if p["f1_mode"] == "max":
            f1 = _bracket(amounts.max(), p["f1_bounds"])
        else:
            vc = per_contract.value_counts()
            f1 = int(max(vc[vc == vc.max()].index))  # เสมอกันเลือกช่วงวงเงินสูงกว่า

        # ปัจจัย 2
        n = len(g)
        f2 = _bracket(n, p["f2_bounds"])

        # ปัจจัย 4
        cats = set(g["fund_cat"]) | set(agency_funds.get(agency, []))
        groups = sum(bool(cats & s) for s in (BUDGET, NON_BUDGET, OTHER))
        f4 = {0: 1, 1: 1, 2: 3}.get(groups, 5)

        # ปัจจัย 6
        mc = g["method_cat"]
        S = (mc == "คัดเลือก").any()
        P = ((mc == "เฉพาะเจาะจง") & (amounts > p["specific_threshold"])).any()
        D = (mc == "ดำเนินการเอง/นวัตกรรม").any()
        if S and P and D:
            f6 = 5
        elif S and P:
            f6 = 4
        elif P:
            f6 = 3
        elif S:
            f6 = 2
        else:
            f6 = 1
        if D and f6 < 5:
            notes.append("พบวิธีดำเนินการเอง/นวัตกรรม แต่ไม่ครบเงื่อนไขระดับ 5 ควรพิจารณาปรับ")

        # ปัจจัย 7
        vc = g[g["vendor_key"] != ""].groupby("vendor_key")
        top_vendor, top_count = "-", 0
        if len(vc):
            sizes = vc.size().sort_values(ascending=False)
            top_count = int(sizes.iloc[0])
            top_vendor = g.loc[g["vendor_key"] == sizes.index[0], "vendor"].iloc[0]
        f7 = _dup_level(top_count, p["dup_mid_min"], p["dup_high_over"])

        rows.append({
            "agency": agency,
            "f1": f1, "f2": f2, "f3": 3, "f4": f4, "f5": 1, "f6": f6, "f7": f7,
            "n_contracts": n,
            "total_amount": amounts.sum(),
            "f1_desc": f1_opts.get(f1, ""),
            "fund_desc": ", ".join(sorted(cats)),
            "method_desc": ", ".join(f"{k} {v}" for k, v in mc.value_counts().items()),
            "top_vendor": top_vendor,
            "top_vendor_count": top_count,
            "auto_note": "; ".join(notes),
        })
    return pd.DataFrame(rows)


def pm1_scores(levels: pd.DataFrame, weights) -> pd.DataFrame:
    df = levels.copy()
    for k, w in zip(PM1_KEYS, weights):
        df[f"{k}_w"] = df[k].astype(float) * w
    df["total"] = df[[f"{k}_w" for k in PM1_KEYS]].sum(axis=1).round(2)
    df["rank"] = df["total"].rank(method="min", ascending=False).astype(int)
    return df.sort_values(["rank", "agency"]).reset_index(drop=True)


# ================================================================ ปม.2
def contract_key(row) -> str:
    return f"{row['agency']}|{row['contract_no']}|{str(row['project'])[:80]}|{float(row['amount']):.2f}"


def compute_pm2_auto(selected: pd.DataFrame, all_contracts: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    p = cfg["pm2"]
    counts = vendor_counts(all_contracts)
    rows = []
    for _, r in selected.iterrows():
        a = float(r["amount"])
        fc = r["fund_cat"]
        g1 = "สูง" if fc in NON_BUDGET | OTHER else ("กลาง" if fc == "งบกลาง" else "ต่ำ")
        g2 = "สูง" if a > p["amount_high_over"] else ("กลาง" if a >= p["amount_mid_min"] else "ต่ำ")
        mc = r["method_cat"]
        g4 = "สูง" if mc == "ดำเนินการเอง/นวัตกรรม" else (
            "กลาง" if mc == "เฉพาะเจาะจง" and a > p["specific_threshold"] else "ต่ำ")
        dup = int(counts.get((r["agency"], r["vendor_key"]), 0)) if r["vendor_key"] else 0
        g8 = _dup_level(dup, p["dup_mid_min"], p["dup_high_over"], levels=("ต่ำ", "กลาง", "สูง"))
        rows.append({
            "key": contract_key(r),
            "agency": r["agency"],
            "project": r["project"],
            "contract_no": r["contract_no"],
            "vendor": r["vendor"],
            "amount": a,
            "date": r["date"],
            "dup_count": dup,
            "g1": g1, "g2": g2, "g3": "ต่ำ", "g4": g4,
            "g5": "ต่ำ", "g6": "ต่ำ", "g7": "ต่ำ", "g8": g8,
        })
    return pd.DataFrame(rows)


def pm2_scores(levels: pd.DataFrame, values: dict) -> pd.DataFrame:
    df = levels.copy()
    for k in PM2_KEYS:
        df[f"{k}_v"] = df[k].map(values).astype(float)
    df["sum"] = df[[f"{k}_v" for k in PM2_KEYS]].sum(axis=1).round(2)
    df["avg"] = (df["sum"] / len(PM2_KEYS)).round(4)
    df["level"] = df["avg"].map(level_from_value)
    df["rank"] = df["sum"].rank(method="min", ascending=False).astype(int)
    return df.sort_values(["rank", "amount"], ascending=[True, False]).reset_index(drop=True)


# ================================================================ สรุปความเห็น (ร่าง)
def draft_pm1_summary(scores: pd.DataFrame, top_n: int) -> str:
    if scores.empty:
        return ""
    top = scores.head(top_n)
    parts = [f"{r.agency} (ค่าคะแนน {r.total:.2f})" for r in top.itertuples()]
    order = " และ ".join(f"{i + 1}" for i in range(len(parts)))
    return (
        "จากการประเมินความเสี่ยงเพื่อคัดเลือกหน่วยรับตรวจที่อยู่ในความรับผิดชอบ พบว่า "
        + " และ ".join(parts)
        + f" มีค่าระดับความเสี่ยงสูงเป็นอันดับ {order} ตามลำดับ "
        "จึงเห็นควรคัดเลือกเป็นหน่วยรับตรวจสำหรับการตรวจสอบการจัดให้ได้มาซึ่งทรัพย์สินและการบริหารทรัพย์สินของรัฐ"
    )


def draft_pm2_summary(scores: pd.DataFrame, top_n: int) -> str:
    if scores.empty:
        return ""
    top = scores.head(top_n)
    agencies = " และ ".join(dict.fromkeys(top["agency"]))
    return (
        f"จากการประเมินความเสี่ยงเพื่อคัดเลือกสัญญา เพื่อการตรวจสอบการจัดให้ได้มาซึ่งทรัพย์สินและการบริหารทรัพย์สินของรัฐ "
        f"ของ {agencies} พบ {len(top)} สัญญาที่มีค่าความเสี่ยงสูงสุด "
        "ซึ่งควรได้รับการตรวจสอบการปฏิบัติตามกฎหมายต่อไป"
    )
