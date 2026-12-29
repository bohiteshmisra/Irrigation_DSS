"""Models. Each is tested against its baseline and registered; one that does not beat the baseline is rejected."""
from collections import defaultdict
from datetime import timedelta

import numpy as np
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.linear_model import RidgeCV
from sklearn.metrics import confusion_matrix, f1_score
from sklearn.model_selection import GroupKFold, GroupShuffleSplit
from sqlalchemy import delete, func, select

from .engine import qc
from .engine.simulator import simulate
from .engine.trends import mann_kendall
from .models import (AdminUnit, CanalReach, Crop, CropSurvey, GaugeReading, ModelVersion, ObservationWell, Parcel,
                     ParcelFeature, WaterLevel)
from .security import now


def register(db, use_case, period, metrics, baseline, beats, synthetic) -> ModelVersion:
    n = db.scalar(select(func.count()).select_from(ModelVersion).where(ModelVersion.use_case == use_case))
    m = ModelVersion(use_case=use_case, version=f"{n + 1}.0", training_period=period, metrics=metrics,
                     baseline_metrics=baseline, beats_baseline=bool(beats), status="candidate" if beats else "rejected",
                     source="model training", quality_status="good", is_synthetic=synthetic)
    db.add(m)
    db.flush()
    return m


# ---------- crop classification ----------
def _crop_data(db, year, season):
    lab = {}
    q = select(CropSurvey).where(CropSurvey.year == year, CropSurvey.season == season,
                                 CropSurvey.origin.in_(("dcs", "field")))
    for x in db.scalars(q):
        if x.parcel_id not in lab or x.origin == "field":
            lab[x.parcel_id] = x.crop_id
    prev = {x.parcel_id: x.crop_id for x in db.scalars(select(CropSurvey).where(
        CropSurvey.year == year - 1, CropSurvey.season == season, CropSurvey.origin == "dcs"))}
    X, y, g, p, ids, syn = [], [], [], [], [], False
    q = (select(ParcelFeature, Parcel.outlet_id).join(Parcel, Parcel.id == ParcelFeature.parcel_id)
         .where(ParcelFeature.year == year, ParcelFeature.season == season).order_by(ParcelFeature.parcel_id))
    for f, outlet in db.execute(q):
        if f.parcel_id in lab and outlet:
            X.append(f.values), y.append(lab[f.parcel_id]), g.append(outlet), p.append(prev.get(f.parcel_id, -1))
            ids.append(f.parcel_id)
            syn |= f.is_synthetic
    if len(X) < 100 or len(set(g)) < 5 or len(set(y)) < 2:
        raise ValueError("Needs at least 100 labelled parcels in 5 outlets and 2 crops, with satellite features")
    return np.array(X, float), np.array(y), np.array(g), np.array(p), ids, syn


def _forest():
    return RandomForestClassifier(n_estimators=200, min_samples_leaf=2, class_weight="balanced", random_state=0, n_jobs=1)


def train_crop(db, year: int, season: str) -> ModelVersion:
    X, y, g, prev, _, syn = _crop_data(db, year, season)
    tr, te = next(GroupShuffleSplit(1, test_size=0.3, random_state=0).split(X, y, g))  # whole outlets held out
    pred = _forest().fit(X[tr], y[tr]).predict(X[te])
    names = dict(db.execute(select(Crop.id, Crop.code)).all())
    labels = sorted(set(y))
    f1 = lambda p: {names[k]: round(float(v), 3) for k, v in
                    zip(labels, f1_score(y[te], p, labels=labels, average=None, zero_division=0))}
    macro = lambda p: round(float(f1_score(y[te], p, labels=labels, average="macro", zero_division=0)), 3)
    m = {"macro_f1": macro(pred), "f1_by_crop": f1(pred), "labels": [names[k] for k in labels],
         "confusion_matrix": confusion_matrix(y[te], pred, labels=labels).tolist(), "test_parcels": len(te),
         "train_parcels": len(tr), "split": "by outlet command (no outlet in both sets)", "year": year, "season": season}
    b = {"name": "last season's crop map", "macro_f1": macro(prev[te]), "f1_by_crop": f1(prev[te])}
    return register(db, "crop_classification", f"{season} {year}", m, b, m["macro_f1"] > b["macro_f1"], syn)


def classify_crops(db, year: int, season: str, version: str) -> int:
    """Write the satellite class of each parcel, predicted by folds that never saw its outlet."""
    X, y, g, _, ids, syn = _crop_data(db, year, season)
    pred, conf = np.zeros(len(y), int), np.zeros(len(y))
    for tr, te in GroupKFold(5).split(X, y, g):
        m = _forest().fit(X[tr], y[tr])
        pr = m.predict_proba(X[te])
        pred[te], conf[te] = m.classes_[pr.argmax(1)], pr.max(1)
    db.execute(delete(CropSurvey).where(CropSurvey.origin == "satellite", CropSurvey.year == year,
                                        CropSurvey.season == season))
    area = dict(db.execute(select(Parcel.id, Parcel.record_area_ha)).all())
    db.add_all([CropSurvey(parcel_id=i, year=year, season=season, origin="satellite", crop_id=int(c), area_ha=area[i],
                           confidence=round(float(k), 3), source=f"crop model {version}", quality_status="model",
                           is_synthetic=syn) for i, c, k in zip(ids, pred, conf)])
    return len(ids)


# ---------- supply forecast ----------
def supply_series(db):
    """10-day mean discharge at the source reach, oldest first; the last block ends yesterday or at the last reading."""
    ends = select(CanalReach.to_node_id)
    src = db.scalar(select(CanalReach).where(CanalReach.from_node_id.not_in(ends)).order_by(CanalReach.id).limit(1))
    if not src:
        raise ValueError("No source reach in the network")
    rows = db.execute(select(GaugeReading.reading_date, GaugeReading.q_head_cumec, GaugeReading.is_synthetic)
                      .where(GaugeReading.reach_id == src.id).order_by(GaugeReading.reading_date)).all()
    if not rows:
        raise ValueError("No gauge readings at the source reach")
    end, blocks = rows[-1][0], defaultdict(list)
    for d, q, _ in rows:
        blocks[(end - d).days // 10].append(q)
    n = max(blocks) + 1
    s = [float(np.mean(blocks[k])) if len(blocks.get(k, [])) >= 5 else np.nan for k in range(n)][::-1]
    return np.array(s), end, any(r[2] for r in rows), src


LAG = 36  # 36 blocks of 10 days, about one year


def _supply_xy(s):
    X, y, base = [], [], []
    for t in range(LAG + 1, len(s) + 1):
        f = [s[t - 1], s[t - 2], s[t - 3], s[t - LAG], s[t - LAG - 1]]
        X.append(f), y.append(s[t] if t < len(s) else np.nan), base.append(s[t - LAG])
    return np.array(X), np.array(y), np.array(base)


def _supply_fit(s):
    X, y, base = _supply_xy(s)
    ok = ~np.isnan(X).any(1) & ~np.isnan(y)
    if ok.sum() < 24:
        raise ValueError("Needs about 20 months of gauge readings at the source reach")
    Xo, yo, bo = X[ok], y[ok], base[ok]
    cut = int(len(yo) * 0.7)
    m = RidgeCV(np.logspace(-3, 3, 13)).fit(Xo[:cut], yo[:cut])
    p = m.predict(Xo[cut:])
    return X, Xo, yo, yo[cut:] - p, yo[cut:] - bo[cut:]


def train_supply(db) -> ModelVersion:
    s, end, syn, _ = supply_series(db)
    _, _, yo, em, eb = _supply_fit(s)
    q = np.quantile(em, [0.1, 0.9])
    m = {"mae_cumec": round(float(np.abs(em).mean()), 3), "interval_80_cumec": [round(float(v), 3) for v in q],
         "test_blocks": len(em)}
    b = {"name": "same period last year", "mae_cumec": round(float(np.abs(eb).mean()), 3)}
    return register(db, "supply_forecast", f"to {end}", m, b, m["mae_cumec"] < b["mae_cumec"], syn)


# ---------- water table forecast ----------
def train_water_table(db) -> ModelVersion:
    lv, block, syn = defaultdict(dict), {}, False
    names = dict(db.execute(select(AdminUnit.id, AdminUnit.name_en)).all())
    for w, b, d, v, s in db.execute(select(WaterLevel.well_id, ObservationWell.block_id, WaterLevel.measured_on,
                                           WaterLevel.depth_mbgl, WaterLevel.is_synthetic)
                                    .join(ObservationWell).where(WaterLevel.season == "pre_monsoon")):
        lv[w][d.year], block[w] = v, names.get(b, "-")
        syn |= s
    em, eb = defaultdict(list), defaultdict(list)
    for w, d in lv.items():
        ys = sorted(d)
        for k in range(max(5, len(ys) - 3), len(ys)):
            past = ys[:k]
            sl = mann_kendall(past, [d[y] for y in past])["slope"]
            fit = float(np.median([d[y] + sl * (ys[k] - y) for y in past[-4:]]))
            em[block[w]].append(d[ys[k]] - fit), eb[block[w]].append(d[ys[k]] - d[past[-1]])
    if not em:
        raise ValueError("Needs at least 6 years of pre-monsoon readings per well")
    rm = lambda e: round(float(np.sqrt(np.mean(np.square(e)))), 3)
    am, ab = [x for v in em.values() for x in v], [x for v in eb.values() for x in v]
    m = {"rmse_m": rm(am), "rmse_by_block": {k: rm(v) for k, v in em.items()},
         "interval_80_m": [round(float(v), 3) for v in np.quantile(am, [0.1, 0.9])], "tests": len(am)}
    b = {"name": "seasonal naive (last year's value)", "rmse_m": rm(ab), "rmse_by_block": {k: rm(v) for k, v in eb.items()}}
    return register(db, "water_table_forecast", "all pre-monsoon seasons", m, b, m["rmse_m"] < b["rmse_m"], syn)


# ---------- anomaly detection ----------
def _anom_features(rec, design, fsd):
    f = np.array([np.nan if r["flow"] is None else r["flow"] / design for r in rec])
    lv = np.array([np.nan if r["level"] is None else r["level"] / fsd for r in rec])
    prev = np.r_[f[:1], f[:-1]]
    roll = np.array([np.nanstd(f[max(0, i - 7):i + 1]) if np.isfinite(f[max(0, i - 7):i + 1]).any() else 0 for i in range(len(f))])
    X = np.c_[f, f - prev, roll, f - np.clip(lv, 0, None) ** (1 / 0.6)]
    return np.nan_to_num(X, nan=-1)


def train_anomaly(db) -> ModelVersion:
    """Evaluated on simulated faults only, because no labelled field events exist yet."""
    t0 = now().replace(minute=0, second=0, microsecond=0) - timedelta(days=28)
    runs = [(d, f, simulate(d, f, t0, 28 * 96, seed=k)) for k, (d, f) in enumerate([(8, 1.6), (2.5, 1), (0.9, .6), (5, 1.3)])]
    Xtr = np.vstack([_anom_features(r, d, f) for d, f, r in runs[:2]])
    model = IsolationForest(n_estimators=200, contamination=0.05, random_state=0).fit(Xtr)

    def score(pred, truth, weeks):
        tp, fp, fn = (pred & truth).sum(), (pred & ~truth).sum(), (~pred & truth).sum()
        starts = (fp and (pred & ~truth & ~np.r_[False, (pred & ~truth)[:-1]]).sum())
        p, r = tp / max(tp + fp, 1), tp / max(tp + fn, 1)
        return {"precision": round(float(p), 3), "recall": round(float(r), 3),
                "f1": round(float(2 * p * r / max(p + r, 1e-9)), 3), "false_alarms_per_week": round(float(starts / weeks), 2)}

    pm, pb, tt = [], [], []
    for d, f, r in runs[2:]:
        tt.append(np.array([x["fault"] is not None for x in r]))
        pm.append(model.predict(_anom_features(r, d, f)) == -1)
        fl = qc.check([(x["ts"], x["flow"]) for x in r], (0, 1.2 * d), now=now())
        pb.append(np.array([x[2] != "good" for x in fl]))
    m = score(np.concatenate(pm), np.concatenate(tt), 8)
    b = {"name": "fixed thresholds", **score(np.concatenate(pb), np.concatenate(tt), 8)}
    return register(db, "flow_anomaly", "28 days, simulated", m, b, m["f1"] > b["f1"], True)


TRAINERS = {"crop_classification": train_crop, "supply_forecast": lambda db, **k: train_supply(db),
            "water_table_forecast": lambda db, **k: train_water_table(db),
            "flow_anomaly": lambda db, **k: train_anomaly(db)}
