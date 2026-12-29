"""PDF, Word and Excel exports in English and Hindi. Synthetic data always carries the demo label."""
import io
from datetime import datetime
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from fpdf import FPDF
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select

FONTS = Path(__file__).resolve().parents[1] / "assets"
MIME = {"pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
L = {
    "en": {"org": "Irrigation and Water Resources Department, Uttar Pradesh", "month": "Monthly report",
           "season": "Seasonal report", "division": "Division review report", "period": "Period", "to": "to",
           "generated": "Generated", "demo": "DEMO DATA: synthetic figures, not department records",
           "kpis": "Key performance indicators", "kpi": "Indicator", "value": "Value", "unit": "Unit", "target": "Target",
           "baseline": "Baseline", "status": "Status", "met": "Met", "missed": "Not met", "na": "-", "note": "Note",
           "alerts": "Open alerts", "alert": "Alert", "severity": "Severity", "raised": "Raised",
           "tails": "Tail status", "reach": "Reach", "design": "Design (cumec)", "actual": "Actual (cumec)", "date": "Date",
           "works": "Works progress", "work": "Work", "physical": "Physical %", "financial": "Financial %",
           "none": "None", "formula": "Formula", "high": "High", "medium": "Medium", "low": "Low", "nodata": "No data"},
    "hi": {"org": "सिंचाई एवं जल संसाधन विभाग, उत्तर प्रदेश", "month": "मासिक प्रतिवेदन", "season": "मौसमी प्रतिवेदन",
           "division": "खण्ड समीक्षा प्रतिवेदन", "period": "अवधि", "to": "से", "generated": "तैयार किया गया",
           "demo": "प्रदर्शन डेटा: कृत्रिम आँकड़े, विभागीय अभिलेख नहीं", "kpis": "मुख्य निष्पादन संकेतक", "kpi": "संकेतक",
           "value": "मान", "unit": "इकाई", "target": "लक्ष्य", "baseline": "आधार", "status": "स्थिति", "met": "पूर्ण",
           "missed": "अपूर्ण", "na": "-", "note": "टिप्पणी", "alerts": "खुली चेतावनियाँ", "alert": "चेतावनी",
           "severity": "गंभीरता", "raised": "दिनांक", "tails": "टेल की स्थिति", "reach": "खंड", "design": "अभिकल्पित (क्यूमेक)",
           "actual": "वास्तविक (क्यूमेक)", "date": "दिनांक", "works": "कार्यों की प्रगति", "work": "कार्य",
           "physical": "भौतिक %", "financial": "वित्तीय %", "none": "कोई नहीं", "formula": "सूत्र", "high": "उच्च",
           "medium": "मध्यम", "low": "निम्न", "nodata": "डेटा नहीं"},
}


def num(v):
    if v is None:
        return "-"
    if isinstance(v, (int, float)):
        return f"{v:,.2f}" if abs(v) < 1000 else f"{v:,.0f}"
    return str(v)


def content(db, unit, kind, a, b, kpis, lang) -> dict:
    from ..api.canals import reach_table
    from ..models import Alert, IrrigationUnit, Work
    from types import SimpleNamespace
    t, sub = L[lang], select(IrrigationUnit.id).where(IrrigationUnit.path.like(unit.path + "%"))
    nm = "name_" + lang
    secs = [(t["kpis"], [t["kpi"], t["value"], t["unit"], t["baseline"], t["target"], t["status"]],
             [[k[nm], num(k["value"]), k["unit"], num(k["baseline"]), num(k["target"]), t[k["status"]]] for k in kpis],
             [5, 2, 2, 2, 2, 2])]
    tails = [x for x in reach_table(db, SimpleNamespace(unit_path=unit.path)) if x["is_tail"]]
    secs.append((t["tails"], [t["reach"], t["design"], t["actual"], t["date"]],
                 [[x["code"], num(x["design_discharge_cumec"]), num(x["q_head"]), x["reading_date"] or t["nodata"]] for x in tails],
                 [3, 3, 3, 3]))
    if kind == "division":
        w = db.scalars(select(Work).where(Work.unit_id.in_(sub)).order_by(Work.name)).all()
        secs.append((t["works"], [t["work"], t["physical"], t["financial"], t["date"]],
                     [[x.name, num(x.physical_pct), num(100 * x.spent_inr / x.sanctioned_inr), x.as_of.isoformat()] for x in w],
                     [6, 2, 2, 2]))
    al = db.scalars(select(Alert).where(Alert.status != "closed", Alert.unit_id.in_(sub)).order_by(Alert.raised_at.desc()).limit(60)).all()
    secs.append((t["alerts"], [t["alert"], t["severity"], t["raised"]],
                 [[getattr(x, "text_" + lang), t[x.severity], x.raised_at.date().isoformat()] for x in al], [8, 2, 2]))
    sep = f"{a} {t['to']} {b}" + (" तक" if lang == "hi" else "")
    return {"title": t[kind], "org": t["org"], "unit": getattr(unit, nm), "period": f"{t['period']}: {sep}",
            "generated": f"{t['generated']}: {datetime.now():%Y-%m-%d %H:%M}", "sections": secs, "demo": t["demo"],
            "none": t["none"], "kpis": kpis, "t": t, "nm": nm}


class PDF(FPDF):
    def __init__(self, demo: str | None, footer: str):
        super().__init__("P", "mm", "A4")
        self.demo, self.foot = demo, footer
        for fam, f in (("sans", "NotoSans"), ("deva", "NotoSansDevanagari")):
            self.add_font(fam, "", FONTS / f"{f}-Regular.ttf")
            self.add_font(fam, "B", FONTS / f"{f}-Bold.ttf")
        self.set_fallback_fonts(["deva"], exact_match=False)
        self.set_text_shaping(True)  # joins Devanagari letters correctly
        self.set_auto_page_break(True, 18)

    def header(self):
        if self.demo:
            self.set_font("sans", "B", 9)
            self.set_text_color(160, 40, 0)
            self.cell(0, 6, self.demo, align="C", new_x="LMARGIN", new_y="NEXT")
            self.set_text_color(0)

    def footer(self):
        self.set_y(-14)
        self.set_font("sans", "", 8)
        self.set_text_color(90)
        self.cell(0, 6, f"{self.foot}  |  {self.page_no()}/{{nb}}", align="C")
        self.set_text_color(0)


def to_pdf(c, demo) -> bytes:
    p = PDF(c["demo"] if demo else None, c["org"])
    p.add_page()
    p.set_font("sans", "", 10)
    p.cell(0, 6, c["org"], new_x="LMARGIN", new_y="NEXT")
    p.set_font("sans", "B", 16)
    p.cell(0, 10, f"{c['title']}: {c['unit']}", new_x="LMARGIN", new_y="NEXT")
    p.set_font("sans", "", 10)
    p.cell(0, 6, f"{c['period']}    {c['generated']}", new_x="LMARGIN", new_y="NEXT")
    for title, head, rows, widths in c["sections"]:
        p.ln(5)
        p.set_font("sans", "B", 12)
        p.cell(0, 8, title, new_x="LMARGIN", new_y="NEXT")
        p.set_font("sans", "", 9)
        if not rows:
            p.cell(0, 6, c["none"], new_x="LMARGIN", new_y="NEXT")
            continue
        with p.table(col_widths=widths, line_height=6, text_align="LEFT", borders_layout="HORIZONTAL_LINES") as tb:
            for r in [head] + rows:
                tr = tb.row()
                for v in r:
                    tr.cell(str(v))
    return bytes(p.output())


def _doc(demo: str | None) -> Document:
    d = Document()
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Nirmala UI", Pt(10.5)  # ships with Windows; covers Latin and Devanagari
    rf = st.element.get_or_add_rPr().get_or_add_rFonts()
    for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rf.set(qn(a), "Nirmala UI")
    if demo:
        h = d.sections[0].header.paragraphs[0].add_run(demo)
        h.bold, h.font.color.rgb = True, RGBColor(160, 40, 0)
    return d


def _table(d, head, rows):
    t = d.add_table(rows=1, cols=len(head), style="Light Grid Accent 1")
    for c, h in zip(t.rows[0].cells, head):
        c.text = str(h)
    for r in rows:
        for c, v in zip(t.add_row().cells, r):
            c.text = str(v)


def _save(x) -> bytes:
    b = io.BytesIO()
    x.save(b)
    return b.getvalue()


def to_docx(c, demo) -> bytes:
    d = _doc(c["demo"] if demo else None)
    d.add_paragraph(c["org"])
    d.add_heading(f"{c['title']}: {c['unit']}", 0)
    d.add_paragraph(f"{c['period']}    {c['generated']}")
    for title, head, rows, _ in c["sections"]:
        d.add_heading(title, 1)
        if rows:
            _table(d, head, rows)
        else:
            d.add_paragraph(c["none"])
    return _save(d)


def _sheet(wb, title, demo, head, rows, widths=None):
    ws = wb.create_sheet(title[:31])
    if demo:
        ws.append([demo])
        ws["A1"].font = Font(bold=True, color="A02800")
    ws.append(head)
    k = ws.max_row
    for c in ws[k]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F4E79")
        c.alignment = Alignment(wrap_text=True, vertical="top")
    for r in rows:
        # text from users must not become a live formula
        ws.append(["'" + v if isinstance(v, str) and v[:1] in "=+@" else v for v in r])
    for i in range(len(head)):
        ws.column_dimensions[get_column_letter(i + 1)].width = (widths or {}).get(i, 18)
    ws.freeze_panes = f"A{k + 1}"
    return ws, k


def to_xlsx(c, demo) -> bytes:
    wb, t = Workbook(), c["t"]
    wb.remove(wb.active)
    label = c["demo"] if demo else None
    _sheet(wb, t["kpis"], label, [t["kpi"], t["value"], t["unit"], t["baseline"], t["target"], t["status"], t["formula"], t["note"]],
           [[k[c["nm"]], k["value"], k["unit"], k["baseline"], k["target"], t[k["status"]], k["formula"], k["note"]] for k in c["kpis"]],
           {0: 40, 6: 60, 7: 50})
    for title, head, rows, _ in c["sections"][1:]:
        out = [[float(v.replace(",", "")) if isinstance(v, str) and v.replace(",", "").replace(".", "", 1).isdigit() else v for v in r] for r in rows]
        _sheet(wb, title, label, head, out, {0: 60 if title == t["alerts"] else 30})
    return _save(wb)


def build_report(db, unit, kind, a, b, kpis, fmt, lang, demo) -> bytes:
    c = content(db, unit, kind, a, b, kpis, lang)
    return {"pdf": to_pdf, "docx": to_docx, "xlsx": to_xlsx}[fmt](c, demo)


# ---------- SCADA roadmap for DPR use ----------
def roadmap_docx(s) -> bytes:
    p, r = s["params"], s["result"]
    d = _doc(L["en"]["demo"] if s["is_synthetic"] else None)
    d.add_heading(f"SCADA roadmap: {s['name']}", 0)
    d.add_paragraph(f"{len(r['sites'])} sites over {p['years']} year(s). Prepared by {s['created_by']} on {s['recorded_at'][:10]}.")
    if r["missing_rates"]:
        d.add_paragraph("Cost is incomplete. No rate has been entered for: " + ", ".join(r["missing_rates"]) + ".").runs[0].bold = True
    d.add_heading("Stages", 1)
    _table(d, ["Stage", "Scope", "Move on when"], [[f"{x['stage']}. {x['name']}", x["scope"], x["gate"]] for x in r["stages"]])
    d.add_heading("Sites and timeline", 1)
    _table(d, ["Rank", "Site", "Type", "Score", "Year"], [[i, x["name"], x["kind"].replace("_", " "), x["score"], x["year"]] for i, x in enumerate(r["sites"], 1)])
    d.add_heading("Bill of quantities", 1)
    _table(d, ["Item", "Unit", "Qty", "Rate (INR)", "Amount (INR)", "O&M a year (INR)"],
           [[x["description"], x["unit"], num(x["quantity"]), num(x["rate_inr"]), num(x["amount_inr"]), num(x["om_inr_year"])] for x in r["boq"]])
    d.add_paragraph(f"Capital cost: INR {r['capex_inr']:,.0f}. O&M: INR {r['om_inr_year']:,.0f} a year.")
    _table(d, ["Year", "Capital (INR)"], [[i, num(c)] for i, c in enumerate(r["capex_by_year"], 1)])
    d.add_heading("Expected water saving", 1)
    d.add_paragraph(f"{r['saving_m3_low']:,.0f} to {r['saving_m3_high']:,.0f} m³ a year. This uses an assumed saving of "
                    f"{p['saving_low']:.0%} to {p['saving_high']:.0%} on {p['volume_m3_year']:,.0f} m³ a year, "
                    f"for the {r['coverage']:.0%} of candidate command area these sites serve.")
    if r["economics"]:
        e = r["economics"]
        d.add_heading("Economics", 1)
        d.add_paragraph(f"Value of water INR {p['value_per_m3']}/m³, discount rate {p['discount']:.0%}, life {p['life_years']} years.")
        _table(d, ["Case", "Low saving", "High saving"], [["Benefit-cost ratio", e["low"]["bcr"], e["high"]["bcr"]],
               ["Net present value (INR)", num(e["low"]["npv_inr"]), num(e["high"]["npv_inr"])]]
               + [[f"BCR, {x['case'].lower()}", x["low"], x["high"]] for x in e["sensitivity"]])
    for h, k in (("Dependencies", "dependencies"), ("Risks", "risks")):
        d.add_heading(h, 1)
        for x in r[k]:
            d.add_paragraph(x, style="List Bullet")
    return _save(d)


def roadmap_xlsx(s) -> bytes:
    p, r = s["params"], s["result"]
    demo = L["en"]["demo"] if s["is_synthetic"] else None
    wb = Workbook()
    wb.remove(wb.active)
    ws, k = _sheet(wb, "BOQ", demo, ["Code", "Item", "Unit", "Stage", "Quantity", "Rate (INR)", "Amount (INR)", "O&M a year (INR)"], [], {1: 44})
    for i, x in enumerate(r["boq"], k + 1):
        om = x["om_inr_year"] / x["amount_inr"] if x["amount_inr"] else 0
        ws.append([x["code"], x["description"], x["unit"], x["stage"], x["quantity"], x["rate_inr"],
                   f"=E{i}*F{i}" if x["rate_inr"] is not None else "rate not entered", f"=G{i}*{om}" if x["rate_inr"] is not None else None])
    n = ws.max_row
    ws.append(["", "Total", "", "", "", "", f"=SUM(G{k + 1}:G{n})", f"=SUM(H{k + 1}:H{n})"])
    for col in "FGH":
        for row in range(k + 1, n + 2):
            ws[f"{col}{row}"].number_format = "#,##0"
    _sheet(wb, "Sites", demo, ["Rank", "Code", "Site", "Type", "Score", "Year", "CCA (ha)"],
           [[i, x["code"], x["name"], x["kind"], x["score"], x["year"], x["cca_ha"]] for i, x in enumerate(r["sites"], 1)], {2: 36})
    e = r["economics"]
    rows = [["Sites", p["n_sites"]], ["Years", p["years"]], ["Volume (m3 a year)", p["volume_m3_year"]],
            ["Saving low", p["saving_low"]], ["Saving high", p["saving_high"]], ["Saving low (m3)", r["saving_m3_low"]],
            ["Saving high (m3)", r["saving_m3_high"]], ["Value per m3 (INR)", p["value_per_m3"]], ["Discount rate", p["discount"]],
            ["Life (years)", p["life_years"]]]
    if e:
        rows += [["BCR low", e["low"]["bcr"]], ["BCR high", e["high"]["bcr"]]]
        rows += [[f"BCR, {x['case']} ({k2})", x[k2]] for x in e["sensitivity"] for k2 in ("low", "high")]
    _sheet(wb, "Assumptions and economics", demo, ["Item", "Value"], rows, {0: 40})
    return _save(wb)
