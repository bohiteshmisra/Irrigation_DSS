"""Mann-Kendall test with tie correction, and Sen's slope."""
from math import sqrt

import numpy as np
from scipy.stats import norm


def mann_kendall(years, values, alpha: float = 0.05) -> dict:
    y, v = np.asarray(years, float), np.asarray(values, float)
    order = np.argsort(y)
    y, v = y[order], v[order]
    n = len(v)
    if n < 4:
        return {"n": n, "trend": "insufficient_data", "p": None, "slope": None}
    i, j = np.triu_indices(n, 1)
    s = float(np.sign(v[j] - v[i]).sum())
    _, ties = np.unique(v, return_counts=True)
    var = (n * (n - 1) * (2 * n + 5) - sum(t * (t - 1) * (2 * t + 5) for t in ties)) / 18
    z = 0.0 if s == 0 or var <= 0 else (s - np.sign(s)) / sqrt(var)
    p = float(2 * (1 - norm.cdf(abs(z))))
    dt = y[j] - y[i]
    slope = float(np.median((v[j] - v[i])[dt > 0] / dt[dt > 0])) if (dt > 0).any() else 0.0
    # depth below ground: a rising number means a falling water table
    trend = "no_trend" if p >= alpha else ("falling" if slope > 0 else "rising")
    return {"n": n, "s": s, "z": round(float(z), 3), "p": round(p, 4), "slope": round(slope, 3), "trend": trend}
