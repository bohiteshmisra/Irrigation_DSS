"""Question assistant. Matches a question to an approved read-only query. It never generates figures."""
import re
from datetime import timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..config import settings
from ..models import Alert, Asset, CanalReach, DemandRun, GaugeReading, IrrigationUnit, WorkOrder
from .canals import reach_table
from .common import Ctx, Depends, Session, audit, date, get_db, get_setting, need, now, scoped, select
from .water import wells_table

r = APIRouter(prefix="/assistant", tags=["assistant"])


def days_in(q: str) -> int:
    m = re.search(r"(\d{1,3})\s*(day|दिन)", q)
    if m:
        return min(max(int(m[1]), 1), 365)
    if re.search(r"month|महीने|माह", q):
        return 30
    if re.search(r"today|आज", q):
        return 1
    return 7


def tail_short(db, c, q):
    n, th = days_in(q), get_setting(db, "canal_status")["tail_fed_ratio"]
    since = date.today() - timedelta(days=n)
    none = re.search(r"\bno\b|zero|not get|did not|नहीं|शून्य", q) is not None
    rows = db.execute(scoped(select(CanalReach, GaugeReading).join(GaugeReading, GaugeReading.reach_id == CanalReach.id)
                             .where(CanalReach.is_tail, GaugeReading.reading_date > since), CanalReach, c)).all()
    by = {}
    for x, g in rows:
        by.setdefault(x.code, (x, []))[1].append(g)
    out = []
    for code, (x, gs) in sorted(by.items()):
        mean = sum(g.q_head_cumec for g in gs) / len(gs)
        ratio = mean / x.design_discharge_cumec
        if (none and ratio < 0.02) or (not none and ratio < th):
            out.append({"reach": code, "canal": x.canal_code, "mean_cumec": round(mean, 3),
                        "design_cumec": x.design_discharge_cumec, "share_of_design": f"{ratio:.0%}", "readings": len(gs),
                        "latest": max(g.reading_date for g in gs).isoformat()})
    what = ("no tail supply", "कोई टेल आपूर्ति नहीं") if none else ("short tail supply", "कम टेल आपूर्ति")
    if not by:
        return None
    return (f"{len(out)} of {len(by)} tails had {what[0]} in the last {n} days.",
            f"पिछले {n} दिनों में {len(by)} में से {len(out)} टेल पर {what[1]} रही।", out, "gauge_reading")


def reach_status(db, c, q):
    rows = [x for x in reach_table(db, c) if x["state"] not in ("ok",)]
    out = [{"reach": x["code"], "status": x["state"], "q_head_cumec": x["q_head"],
            "design_cumec": x["design_discharge_cumec"], "latest": x["reading_date"]} for x in rows]
    return f"{len(out)} reaches need attention.", f"{len(out)} खंडों पर ध्यान देना आवश्यक है।", out, "canal_reach, gauge_reading"


def falling(db, c, q):
    ws = wells_table(db, c)
    if not ws:
        return None
    wet = re.search(r"waterlog|जलभराव", q)
    pick = [w for w in ws if any(f.startswith("waterlog") for f in w["flags"])] if wet else [w for w in ws if "falling" in w["flags"]]
    out = [{"well": w["code"], "block": w["block_en"], "depth_mbgl": w["pre_latest"], "year": w["pre_year"],
            "slope_m_per_year": w["trend"]["slope"], "p_value": w["trend"]["p"]} for w in pick]
    if wet:
        return f"{len(out)} of {len(ws)} wells show waterlogging or its risk.", f"{len(ws)} में से {len(out)} कूपों पर जलभराव या उसका जोखिम है।", out, "water_level"
    return (f"The water table is falling at {len(out)} of {len(ws)} wells.",
            f"{len(ws)} में से {len(out)} कूपों पर जल स्तर गिर रहा है।", out, "water_level")


def open_alerts(db, c, q):
    rows = db.scalars(scoped(select(Alert).where(Alert.status != "closed"), Alert, c).order_by(Alert.raised_at.desc())).all()
    out = [{"alert": a.text_en, "severity": a.severity, "raised": a.raised_at.date().isoformat(), "status": a.status} for a in rows[:50]]
    return f"{len(rows)} alerts are open.", f"{len(rows)} चेतावनियाँ खुली हैं।", out, "alert"


def demand(db, c, q):
    from .crop import run_detail
    run = db.scalar(scoped(select(DemandRun), DemandRun, c).order_by(DemandRun.id.desc()).limit(1))
    if not run:
        return None
    d = run_detail(run.id, "canal", c, db)
    out = [{"canal": x["code"], "area_ha": round(x["area_ha"], 1), "net_mm": round(x["net_mm"], 1),
            "gross_m3": round(x["gross_m3"]), "cusec": round(x["cusec"], 1), "from": run.period_start.isoformat(),
            "days": run.days} for x in d["rows"]]
    t = d["total"]
    return (f"Gross requirement is {t['gross_m3']:,.0f} m³ ({t['cusec']:.1f} cusec) for {run.days} days from {run.period_start}.",
            f"{run.period_start} से {run.days} दिनों के लिए सकल आवश्यकता {t['gross_m3']:,.0f} घन मी ({t['cusec']:.1f} क्यूसेक) है।",
            out, f"demand_run {run.id}")


def broken(db, c, q):
    rows = db.execute(scoped(select(WorkOrder, Asset).join(Asset, Asset.id == WorkOrder.asset_id)
                             .where(WorkOrder.status == "open", WorkOrder.kind == "breakdown"), WorkOrder, c)).all()
    out = [{"asset": a.code, "name": a.name, "since": w.opened_at.date().isoformat(), "command_ha": a.command_ha} for w, a in rows]
    return f"{len(out)} assets are broken down.", f"{len(out)} परिसंपत्तियाँ खराब हैं।", out, "work_order"


INTENTS = [
    ("tail_supply", r"tail|टेल", tail_short),
    ("groundwater", r"water ?table|ground ?water|wells?\b|waterlog|भूजल|जल स्तर|जलस्तर|जलभराव|कूप", falling),
    ("breakdowns", r"break ?down|broken|pumps?\b|assets?\b|खराब|पंप", broken),
    ("demand", r"demand|requirement|how much water|need|मांग|माँग|आवश्यकता|कितना पानी", demand),
    ("alerts", r"alerts?|warning|चेतावनी|अलर्ट", open_alerts),
    ("reach_status", r"silt|breach|closed|condition|short|status|reach|canal|नहर|सिल्ट|कटान|बंद|स्थिति", reach_status),
]
EXAMPLES = {"en": ["Which minors in my division had no tail supply last week?", "Where is the water table falling?",
                   "What is the water requirement?", "Which pumps are broken down?", "Which reaches are silted or closed?"],
            "hi": ["पिछले सप्ताह किन अल्पिकाओं की टेल पर पानी नहीं पहुँचा?", "जल स्तर कहाँ गिर रहा है?",
                   "जल की आवश्यकता कितनी है?", "कौन से पंप खराब हैं?", "नहरों की स्थिति क्या है?"]}


class Ask(BaseModel):
    question: str = Field(min_length=3, max_length=500)


@r.get("/examples")
def examples(c: Ctx = Depends(need("view"))):
    return EXAMPLES


@r.post("/ask")
def ask(b: Ask, c: Ctx = Depends(need("view")), db: Session = Depends(get_db)):
    if not settings().assistant_enabled:
        raise HTTPException(503, "The assistant is switched off")
    q = b.question.lower()
    # refuse questions that name a unit or canal outside the user's jurisdiction
    outside = db.scalars(select(IrrigationUnit).where(~IrrigationUnit.path.like(c.unit_path + "%"))).all()
    mine = db.get(IrrigationUnit, c.user.unit_id)
    named = [u for u in outside if (u.name_en.lower() in q or u.name_hi in b.question or
                                    re.search(rf"(?<![\w-]){re.escape(u.code.lower())}(?![\w-])", q))
             and not mine.path.startswith(u.path)]
    own = set(db.scalars(scoped(select(CanalReach.canal_code), CanalReach, c)))
    named += [k for k in set(db.scalars(select(CanalReach.canal_code))) - own
              if re.search(rf"(?<![\w.]){re.escape(k.lower())}(?![\w])", q)]
    audit(db, c.user.username, "assistant_question", detail_question=b.question, refused=bool(named))
    db.commit()
    base = {"as_of": now().isoformat(), "records": [], "source": None, "intent": None}
    if named:
        return {**base, "refused": True, "answer_en": "That unit is outside your jurisdiction, so I cannot answer about it.",
                "answer_hi": "वह इकाई आपके अधिकार क्षेत्र से बाहर है, इसलिए मैं उसके बारे में उत्तर नहीं दे सकता।"}
    for name, pat, fn in INTENTS:
        if re.search(pat, q):
            res = fn(db, c, q)
            if res is None:
                return {**base, "intent": name, "answer_en": "Data is not available for this question.",
                        "answer_hi": "इस प्रश्न के लिए डेटा उपलब्ध नहीं है।"}
            en, hi, rec, src = res
            return {**base, "intent": name, "answer_en": en, "answer_hi": hi, "records": rec[:100], "source": src,
                    "scope_en": mine.name_en, "scope_hi": mine.name_hi}
    return {**base, "answer_en": "I can answer about tail supply, reach status, the water table, water requirement, "
                                 "alerts and breakdowns. Please rephrase.",
            "answer_hi": "मैं टेल आपूर्ति, नहर स्थिति, जल स्तर, जल आवश्यकता, चेतावनी और खराबी के बारे में उत्तर दे सकता हूँ। "
                         "कृपया प्रश्न दोबारा लिखें।"}
