"""10-day supply forecast. Uses the approved model, otherwise the same period last year."""
from datetime import timedelta

import numpy as np
from sklearn.linear_model import RidgeCV
from sqlalchemy import select

from .ml import LAG, _supply_fit, supply_series
from .models import ModelVersion


def supply_forecast(db) -> dict:
    try:
        s, end, syn, src = supply_series(db)
    except ValueError as e:
        return {"available": False, "reason": str(e)}
    out = {"available": True, "reach": src.code, "from": (end + timedelta(days=1)).isoformat(), "days": 10,
           "is_synthetic": syn, "design_cumec": src.design_discharge_cumec}
    m = db.scalar(select(ModelVersion).where(ModelVersion.use_case == "supply_forecast", ModelVersion.status == "approved")
                  .order_by(ModelVersion.id.desc()).limit(1))
    base = float(s[-LAG]) if len(s) >= LAG and not np.isnan(s[-LAG]) else None
    if m:
        try:
            X, Xo, yo, err, _ = _supply_fit(s)
            if not np.isnan(X[-1]).any():
                v = float(RidgeCV(np.logspace(-3, 3, 13)).fit(Xo, yo).predict(X[-1:])[0])
                lo, hi = np.quantile(err, [0.1, 0.9])
                return {**out, "method": f"model {m.version}", "value": round(max(v, 0), 3),
                        "interval_80": [round(max(v + lo, 0), 3), round(v + hi, 3)],
                        "drivers": {"last_10_days": round(float(s[-1]), 2), "same_period_last_year": base and round(base, 2)}}
        except ValueError:
            pass
    if base is None:
        return {"available": False, "reason": "Less than one year of readings at the source reach"}
    return {**out, "method": "baseline: same period last year", "value": round(base, 3), "interval_80": None,
            "drivers": {"last_10_days": None if np.isnan(s[-1]) else round(float(s[-1]), 2)}}
