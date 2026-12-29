"""Alert rules. Each run opens new alerts, refreshes evidence, and never duplicates an open alert."""
from datetime import date, timedelta
from types import SimpleNamespace

from sqlalchemy import select

from .models import Alert, AlertRule, CanalReach, IrrigationUnit, ScadaSite, Telemetry, User
from .security import now


def _candidates(db):
    from .api.canals import latest, reach_table
    from .api.water import wells_table
    root = SimpleNamespace(unit_path="/")
    rules = {x.code: x for x in db.scalars(select(AlertRule).where(AlertRule.enabled))}
    prm = {k: v.params for k, v in rules.items()}
    today = date.today()
    g = latest(db)
    prev = latest(db, today - timedelta(days=3))
    for x in reach_table(db, root):
        q, base = g.get(x["id"]), {"reach": x["code"], "date": x["reading_date"], "q_head": x["q_head"],
                                   "design": x["design_discharge_cumec"]}
        def out(rule, en, hi, **ev):
            return rule, f"{rule}:{x['code']}", x["unit_id"], x["id"], en, hi, {**base, **ev}, x["is_synthetic"]
        if q is None:
            if "OVERDUE" in rules:
                yield out("OVERDUE", f"No gauge reading for {x['code']} in the last 7 days",
                          f"{x['code']} की पिछले 7 दिनों से गेज रीडिंग नहीं मिली")
            continue
        age = (today - q.reading_date).days
        if "OVERDUE" in rules and age > prm["OVERDUE"]["max_days"]:
            yield out("OVERDUE", f"Gauge reading for {x['code']} is {age} days old", f"{x['code']} की गेज रीडिंग {age} दिन पुरानी है")
        ratio = q.q_head_cumec / x["design_discharge_cumec"]
        if "TAIL" in rules and x["is_tail"] and x["state"] != "closed" and ratio < prm["TAIL"]["ratio"]:
            yield out("TAIL", f"Tail {x['code']} receives {ratio:.0%} of design supply",
                      f"टेल {x['code']} को अभिकल्पित आपूर्ति का {ratio:.0%} मिल रहा है", ratio=round(ratio, 3))
        if q.q_tail_cumec is not None and q.q_head_cumec > 0.05 * x["design_discharge_cumec"]:
            eff = q.q_tail_cumec / q.q_head_cumec
            p = prev.get(x["id"])
            was = p.q_tail_cumec / p.q_head_cumec if p and p.q_tail_cumec is not None and p.q_head_cumec else None
            if "BREACH" in rules and was and eff < prm["BREACH"]["eff"] and was - eff > prm["BREACH"]["drop"]:
                yield out("BREACH", f"Possible breach on {x['code']}: outflow fell to {eff:.0%} of inflow",
                          f"{x['code']} पर संभावित कटान: बहिर्वाह अंतर्वाह का {eff:.0%} रह गया", efficiency=round(eff, 3), before=round(was, 3))
            elif "LOSS" in rules and eff < prm["LOSS"]["eff"]:
                yield out("LOSS", f"High loss on {x['code']}: {1 - eff:.0%} of inflow",
                          f"{x['code']} पर अधिक हानि: अंतर्वाह का {1 - eff:.0%}", efficiency=round(eff, 3))
    for w in wells_table(db, root):
        ev = {"well": w["code"], "pre_monsoon": w["pre_latest"], "year": w["pre_year"], "trend": w["trend"]}
        if "WATERLOG" in rules and "waterlogged" in w["flags"]:
            yield ("WATERLOG", f"WATERLOG:{w['code']}", w["unit_id"], None, f"Waterlogging at well {w['code']}",
                   f"कूप {w['code']} पर जलभराव", ev, w["is_synthetic"])
        if "FALLING" in rules and "falling" in w["flags"]:
            yield ("FALLING", f"FALLING:{w['code']}", w["unit_id"], None,
                   f"Water table at well {w['code']} is falling {w['trend']['slope']:.2f} m a year",
                   f"कूप {w['code']} पर जल स्तर प्रति वर्ष {w['trend']['slope']:.2f} मी गिर रहा है", ev, w["is_synthetic"])
    if "SENSOR" in rules:
        t = now()
        for s in db.scalars(select(ScadaSite).where(ScadaSite.stage >= 1)):
            last = db.scalars(select(Telemetry).where(Telemetry.site_id == s.id, Telemetry.metric == "flow",
                                                      Telemetry.ts > t - timedelta(days=30))
                              .order_by(Telemetry.ts.desc()).limit(8)).all()
            silent = not last or (t - last[0].ts) > timedelta(hours=prm["SENSOR"]["silent_hours"])
            bad = len(last) == 8 and all(x.quality_status != "good" for x in last)
            if silent or bad:
                why = ("no data", "डेटा नहीं") if silent else ("bad readings", "त्रुटिपूर्ण रीडिंग")
                yield ("SENSOR", f"SENSOR:{s.code}", s.unit_id, s.reach_id, f"Sensor fault at {s.code}: {why[0]}",
                       f"{s.code} पर सेंसर त्रुटि: {why[1]}",
                       {"site": s.code, "last": last[0].ts.isoformat() if last else None,
                        "flags": [x.quality_status for x in last]}, s.is_synthetic)


def evaluate(db) -> dict:
    rules = {x.code: x for x in db.scalars(select(AlertRule))}
    live = {a.dedup_key: a for a in db.scalars(select(Alert).where(Alert.status != "closed"))}
    recent = set(db.scalars(select(Alert.dedup_key).where(Alert.status == "closed", Alert.recorded_at > now() - timedelta(days=1))))
    new = 0
    for rule, key, unit, reach, en, hi, ev, syn in _candidates(db):
        if key in live:
            a = live[key]
            a.text_en, a.text_hi, a.evidence = en, hi, ev
        elif key not in recent:
            r = rules[rule]
            db.add(Alert(rule_code=rule, dedup_key=key, unit_id=unit, reach_id=reach, severity=r.severity,
                         owner_role=r.owner_role, text_en=en, text_hi=hi, evidence=ev, source="alert rules",
                         quality_status="good", is_synthetic=syn, escalate_at=now() + timedelta(hours=r.escalate_hours)))
            new += 1
    esc = 0
    for a in db.scalars(select(Alert).where(Alert.status == "open", Alert.escalate_at < now())):
        a.status, a.owner_role = "escalated", "chief_engineer"
        esc += 1
    db.flush()
    return {"new": new, "escalated": esc}


__all__ = ["evaluate", "CanalReach", "IrrigationUnit", "User"]
