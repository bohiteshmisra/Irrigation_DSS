"""Telemetry simulator. Everything it writes is flagged synthetic. Returns ground-truth fault labels for evaluation."""
from datetime import timedelta

import numpy as np

FAULTS = ["spike", "flatline", "gap", "breach"]


def simulate(design_q, fsd, start, steps, minutes=15, seed=0, fault_rate=0.004):
    """Yield dicts: ts, flow, level, gate, fault (truth label or None)."""
    rng = np.random.default_rng(seed)
    out, base, fault, left = [], 0.75, None, 0
    noise = 0.0
    for i in range(steps):
        ts = start + timedelta(minutes=minutes * i)
        base += rng.normal(0, 0.004) + (0.75 - base) * 0.01
        noise = 0.7 * noise + rng.normal(0, 0.008)
        ratio = float(np.clip(base + 0.03 * np.sin(2 * np.pi * i * minutes / 1440) + noise, 0.05, 1.05))
        if fault is None and rng.random() < fault_rate:
            fault = FAULTS[rng.integers(len(FAULTS))]
            left = {"spike": 1, "flatline": 24, "gap": int(rng.integers(3, 16)), "breach": 20}[fault]
            held = out[-1] if out else None
        rec = {"ts": ts, "flow": round(design_q * ratio, 3), "level": round(fsd * ratio ** 0.6, 3),
               "gate": round(100 * ratio, 1), "fault": fault}
        if fault == "spike":
            rec["flow"] = round(design_q * float(rng.choice([0.01, 1.9])), 3)
        elif fault == "flatline" and held and held.get("flow") is not None:
            rec["flow"], rec["level"] = held["flow"], held["level"]
        elif fault == "breach":
            rec["flow"] = round(rec["flow"] * 0.55, 3)
        elif fault == "gap":
            rec["flow"] = rec["level"] = rec["gate"] = None
        out.append(rec)
        if fault:
            left -= 1
            if left <= 0:
                fault = None
    return out
