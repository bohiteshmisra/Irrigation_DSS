"""Ordinary kriging (exponential variogram) with IDW as fallback, leave-one-out error and a support mask."""
import numpy as np
from scipy.optimize import curve_fit
from scipy.spatial.distance import cdist


def _vario(h, nugget, psill, rng):
    return nugget + psill * (1 - np.exp(-3 * h / rng))


def fit_variogram(xy, z, bins: int = 8):
    d = cdist(xy, xy)
    i, j = np.triu_indices(len(z), 1)
    h, g = d[i, j], 0.5 * (z[i] - z[j]) ** 2
    hmax = h.max() * 0.6
    edges = np.linspace(0, hmax, bins + 1)
    mids, gam, wt = [], [], []
    for a, b in zip(edges, edges[1:]):
        m = (h > a) & (h <= b)
        if m.sum() >= 3:
            mids.append(h[m].mean()), gam.append(g[m].mean()), wt.append(1 / np.sqrt(m.sum()))
    var = float(np.var(z)) or 1e-6
    if len(mids) < 4:
        raise ValueError("too few well pairs for a variogram")
    p, _ = curve_fit(_vario, mids, gam, p0=[var * 0.05, var, hmax / 2], sigma=wt,
                     bounds=([0, 1e-9, hmax / 50], [var * 2, var * 10, hmax * 5]), maxfev=5000)
    return p


def _krige(xy, z, q, p):
    n = len(z)
    a = np.ones((n + 1, n + 1))
    a[:n, :n] = _vario(cdist(xy, xy), *p)
    np.fill_diagonal(a, 0)
    b = np.ones((n + 1, len(q)))
    b[:n] = _vario(cdist(xy, q), *p)
    w = np.linalg.solve(a, b)
    return w[:n].T @ z, np.sqrt(np.maximum((w * b).sum(0), 0))


def idw(xy, z, q, power=2.0):
    d = np.maximum(cdist(q, xy), 1e-6)
    w = d ** -power
    return (w @ z) / w.sum(1)


def interpolate(xy, z, q, max_distance: float, min_wells: int = 3):
    """Return estimates, standard error, mask (True = supported by enough wells) and a summary."""
    xy, z, q = np.asarray(xy, float), np.asarray(z, float), np.asarray(q, float)
    if len(z) < min_wells:
        raise ValueError(f"At least {min_wells} wells are needed")
    method, params, se = "kriging", None, None
    try:
        if len(z) < 8:
            raise ValueError("fewer than 8 wells")
        params = fit_variogram(xy, z)
        est, se = _krige(xy, z, q, params)
        loo = [_krige(np.delete(xy, k, 0), np.delete(z, k), xy[k:k + 1], params)[0][0] for k in range(len(z))]
        note = ""
    except (ValueError, RuntimeError, np.linalg.LinAlgError) as e:
        method, note = "idw", str(e)
        est = idw(xy, z, q)
        loo = [idw(np.delete(xy, k, 0), np.delete(z, k), xy[k:k + 1])[0] for k in range(len(z))]
    err = np.asarray(loo) - z
    mask = (cdist(q, xy) <= max_distance).sum(1) >= min_wells
    return est, se, mask, {"method": method, "fallback_reason": note, "wells": len(z),
                           "loo_rmse_m": round(float(np.sqrt((err ** 2).mean())), 3),
                           "loo_mae_m": round(float(np.abs(err).mean()), 3), "loo_bias_m": round(float(err.mean()), 3),
                           "variogram": None if params is None or method == "idw" else
                           dict(zip(["nugget", "partial_sill", "range_m"], [round(float(v), 4) for v in params]))}
