"""Telemetry quality control. Only flags are produced; raw values are never changed."""
from datetime import timedelta
from statistics import median


def check(readings, limits, *, now, expected_minutes=15, flat_count=12, spike_factor=6.0, last_ts=None):
    """readings: [(ts, value)] sorted by arrival for one site and metric. Returns [(ts, value, flag)]."""
    lo, hi = limits
    span = hi - lo
    out, good = [], []
    run_val, run = None, 0
    for ts, v in readings:
        flag = "good"
        if ts > now + timedelta(minutes=5) or (last_ts and ts <= last_ts):
            flag = "timestamp"
        elif v is None:
            flag = "missing"
        elif not lo <= v <= hi:
            flag = "range"
        else:
            recent = good[-7:]
            if len(recent) >= 5:
                m = median(recent)
                mad = median(abs(r - m) for r in recent)
                if abs(v - m) > max(spike_factor * 1.4826 * mad, 0.15 * span):
                    flag = "spike"
            run = run + 1 if v == run_val else 1
            run_val = v
            if flag == "good" and run >= flat_count and v > lo:
                flag = "flatline"
            if flag == "good":
                good.append(v)
            elif flag == "spike":
                # accept a genuine step change once it persists
                if len(out) >= 2 and all(o[2] == "spike" for o in out[-2:]):
                    good = [v]
        if flag != "timestamp":
            last_ts = ts
        out.append((ts, v, flag))
    return out


def gaps(timestamps, expected_minutes=15, tolerance=2.0):
    limit = timedelta(minutes=expected_minutes * tolerance)
    return [(a, b) for a, b in zip(timestamps, timestamps[1:]) if b - a > limit]
