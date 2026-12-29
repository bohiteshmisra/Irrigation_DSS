"""Reference data every installation needs. Safe to run again: existing rows are left as edited."""
from sqlalchemy import select

from .models import (AlertRule, Crop, CropCoefficient, DataSource, IrrigationUnit, KpiDefinition, RateItem, Setting)

FAO = "FAO-56 general values, to be replaced by state values"
SETTINGS = {
    "canal_status": ({"tail_fed_ratio": 0.9, "short_ratio": 0.7}, "Share of design discharge below which a tail is short, or any reach is short"),
    "groundwater": ({"alpha": 0.05, "falling_m_per_year": 0.2, "waterlogged_m": 2.0, "waterlogging_risk_m": 3.0,
                     "max_well_distance_m": 6000, "min_wells": 3}, "Water table thresholds; depths in metres below ground"),
    "land": ({"area_tolerance_pct": 5.0}, "Record and map area may differ by this percentage before review"),
    "crop": ({"min_confidence": 0.6}, "Satellite classes below this confidence are shown as unconfirmed"),
    "roadmap_weights": ({"discharge": 20, "cca": 15, "gap": 15, "tail_shortage": 15, "losses": 10, "structure_condition": 10,
                         "power_network": 10, "access_security": 5}, "SCADA site scoring weights"),
}
K = [  # code, en, hi, formula, unit, source, frequency, owner, higher is better
    ("TAIL_FEED", "Tail-feeding percentage", "टेल फीडिंग प्रतिशत", "Tails receiving design supply ÷ total tails × 100", "%", "Gauge readings", "10-day", "executive_engineer", True),
    ("POTENTIAL", "Potential utilised against created", "सृजित क्षमता का उपयोग", "Irrigated area recorded ÷ potential created × 100", "%", "Irrigated area record, outlets", "Season", "executive_engineer", True),
    ("SUPPLY_DEMAND", "Supply against demand ratio", "आपूर्ति और मांग अनुपात", "Supply at outlets ÷ demand at outlets", "ratio", "Gauge readings, demand run", "10-day", "executive_engineer", True),
    ("CONVEYANCE", "Conveyance efficiency", "संवहन दक्षता", "Reach outflow ÷ reach inflow × 100", "%", "Gauge readings", "10-day", "executive_engineer", True),
    ("EQUITY", "Head-to-tail equity ratio", "हेड-टेल समानता अनुपात", "Supply per ha to the last minor ÷ supply per ha to the first minor", "ratio", "Gauge readings", "10-day", "executive_engineer", True),
    ("ROSTER", "Roster compliance", "रोस्टर अनुपालन", "Canal days run as rostered ÷ canal days rostered × 100", "%", "Approved roster, gauge readings", "10-day", "executive_engineer", True),
    ("PRODUCTIVITY", "Water productivity", "जल उत्पादकता", "Yield ÷ water supplied", "kg/m³", "Field yield, gauge readings", "Season", "me_analyst", True),
    ("GW_CHANGE", "Change in water table", "जल स्तर में परिवर्तन", "Mean change in pre-monsoon depth on the year before", "m", "Observation wells", "Year", "me_analyst", False),
    ("ASSET_AVAIL", "Asset availability", "परिसंपत्ति उपलब्धता", "Working time ÷ total time × 100", "%", "Work orders", "Month", "executive_engineer", True),
    ("MTTR", "Mean time to repair", "औसत मरम्मत समय", "Breakdown hours ÷ breakdowns repaired", "hours", "Work orders", "Month", "executive_engineer", False),
    ("PHYSICAL", "Physical progress of works", "कार्यों की भौतिक प्रगति", "Σ(physical % × sanctioned cost) ÷ Σ sanctioned cost", "%", "Works register", "Month", "executive_engineer", True),
    ("FINANCIAL", "Financial progress of works", "कार्यों की वित्तीय प्रगति", "Amount spent ÷ sanctioned cost × 100", "%", "Works register", "Month", "executive_engineer", True),
    ("COMPLETENESS", "Data completeness", "डेटा पूर्णता", "Gauge readings received ÷ expected × 100", "%", "Gauge readings", "10-day", "me_analyst", True),
    ("TIMELINESS", "Data timeliness", "डेटा समयबद्धता", "Readings entered by the next day ÷ readings × 100", "%", "Gauge readings", "10-day", "me_analyst", True),
]
RULES = [
    ("TAIL", "Tail shortage", "टेल पर कमी", {"ratio": 0.7}, "high", "executive_engineer", 48),
    ("LOSS", "Abnormal loss", "असामान्य हानि", {"eff": 0.8}, "medium", "executive_engineer", 72),
    ("BREACH", "Possible breach", "संभावित कटान", {"eff": 0.65, "drop": 0.2}, "high", "executive_engineer", 6),
    ("WATERLOG", "Waterlogging", "जलभराव", {}, "medium", "me_analyst", 720),
    ("FALLING", "Falling water table", "गिरता जल स्तर", {}, "medium", "me_analyst", 720),
    ("SENSOR", "Sensor failure", "सेंसर विफलता", {"silent_hours": 3}, "low", "scada_operator", 24),
    ("OVERDUE", "Overdue data", "विलंबित डेटा", {"max_days": 2}, "low", "junior_engineer", 48),
]
W = {"nursery": 1.2, "initial": 1.2, "development": 1.1, "mid": 1.5, "late": 0.7}
CROPS = [  # code, en, hi, paddy, stage lengths (days), Kc initial, mid, end
    ("wheat", "Wheat", "गेहूँ", False, (15, 30, 45, 30), 0.40, 1.15, 0.30),
    ("mustard", "Mustard", "सरसों", False, (20, 30, 45, 25), 0.35, 1.10, 0.35),
    ("potato", "Potato", "आलू", False, (25, 30, 30, 20), 0.50, 1.15, 0.75),
    ("gram", "Gram", "चना", False, (20, 30, 45, 25), 0.40, 1.00, 0.35),
    ("sugarcane", "Sugarcane", "गन्ना", False, (35, 60, 180, 90), 0.40, 1.25, 0.75),
    ("paddy", "Paddy", "धान", True, (30, 30, 40, 20), 1.05, 1.20, 0.75),
    ("maize", "Maize", "मक्का", False, (20, 30, 40, 20), 0.30, 1.20, 0.60),
    ("bajra", "Pearl millet", "बाजरा", False, (15, 25, 30, 20), 0.30, 1.00, 0.30),
    ("moong", "Green gram", "मूँग", False, (15, 20, 20, 10), 0.40, 1.05, 0.60),
]
RATES = [("SURVEY", "Site survey and rating curve", "site", 0), ("RTU", "RTU with solar power and communication", "no.", 1),
         ("FLOW", "Flow sensor", "no.", 1), ("LEVEL", "Level sensor", "no.", 1), ("GATEPOS", "Gate position sensor", "no.", 1),
         ("MOTOR", "Motorised gate actuator with manual override", "no.", 2), ("CIVIL", "Civil and security works", "site", 2),
         ("HMI", "Operator workstation and SCADA software share", "site", 2)]
SOURCES = [("groundwater", "Groundwater levels (CGWB / India-WRIS / UP GWD)", "water_levels"), ("land", "Land records (UP Bhulekh / Bhu Naksha)", "parcels"),
           ("crops", "Crop survey (Digital Crop Survey)", "crop_survey"), ("farmers", "Landholders (AgriStack Farmer Registry)", "landholders"),
           ("weather", "Weather (IMD)", "weather"), ("satellite", "Satellite indices by parcel (Sentinel)", "satellite_features"),
           ("gauges", "Canal gauges", "gauges"), ("scada", "SCADA historian", "telemetry")]


def seed(db):
    def add(model, key, val, **kw):
        if db.scalar(select(model).where(getattr(model, key) == val)) is None:
            o = model(**{key: val}, **kw)
            db.add(o)
            db.flush()
            return o
    for k, (v, d) in SETTINGS.items():
        add(Setting, "key", k, value=v, description=d)
    for c, en, hi, f, u, s, fr, o, h in K:
        add(KpiDefinition, "code", c, name_en=en, name_hi=hi, formula=f, unit=u, data_source=s, frequency=fr, owner_role=o,
            higher_is_better=h, source="system", quality_status="good")
    for c, en, hi, p, sev, o, h in RULES:
        add(AlertRule, "code", c, name_en=en, name_hi=hi, params=p, severity=sev, owner_role=o, escalate_hours=h, source="system")
    for c, en, hi, paddy, ln, ki, km, ke in CROPS:
        x = add(Crop, "code", c, name_en=en, name_hi=hi, is_paddy=paddy, stress_weight=W, source=FAO)
        if x:
            d = 0
            for st, n, a, b in zip(("initial", "development", "mid", "late"), ln, (ki, ki, km, km), (ki, km, km, ke)):
                db.add(CropCoefficient(crop_id=x.id, stage=st, day_from=d, day_to=d + n - 1, kc_start=a, kc_end=b, source=FAO))
                d += n
    for c, d, u, s in RATES:
        add(RateItem, "code", c, description=d, unit=u, stage=s, rate_inr=None, source="system")
    for c, n, k in SOURCES:
        add(DataSource, "code", c, name=n, kind=k, source="system")
    if db.scalar(select(IrrigationUnit).limit(1)) is None:
        u = IrrigationUnit(level="state", code="UP", name_en="Uttar Pradesh", name_hi="उत्तर प्रदेश", path="pending", source="system")
        db.add(u)
        db.flush()
        u.path = f"/{u.id}/"
    db.flush()
