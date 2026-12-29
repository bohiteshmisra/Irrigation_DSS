"""Reference evapotranspiration, FAO Irrigation and Drainage Paper 56."""
from math import acos, cos, exp, pi, radians, sin, sqrt, tan


def extraterrestrial_radiation(lat_deg: float, doy: int) -> float:
    """Ra, MJ/m2/day (FAO-56 eq. 21)."""
    phi = radians(lat_deg)
    dr = 1 + 0.033 * cos(2 * pi * doy / 365)
    delta = 0.409 * sin(2 * pi * doy / 365 - 1.39)
    ws = acos(max(-1.0, min(1.0, -tan(phi) * tan(delta))))
    return 24 * 60 / pi * 0.0820 * dr * (ws * sin(phi) * sin(delta) + cos(phi) * cos(delta) * sin(ws))


def _es(t: float) -> float:
    return 0.6108 * exp(17.27 * t / (t + 237.3))


def penman_monteith(tmin, tmax, rh_mean=None, wind_ms=None, solar_mj=None, *, lat, elevation, doy, ea=None) -> float:
    """ETo in mm/day (FAO-56 eq. 6). Give either mean relative humidity or actual vapour pressure ea (kPa)."""
    tmean = (tmin + tmax) / 2
    es = (_es(tmin) + _es(tmax)) / 2
    if ea is None:
        ea = rh_mean / 100 * es  # eq. 19
    delta = 4098 * _es(tmean) / (tmean + 237.3) ** 2
    pressure = 101.3 * ((293 - 0.0065 * elevation) / 293) ** 5.26
    gamma = 0.000665 * pressure
    ra = extraterrestrial_radiation(lat, doy)
    rso = (0.75 + 2e-5 * elevation) * ra
    rns = 0.77 * solar_mj
    sigma = 4.903e-9
    cloud = 1.35 * min(solar_mj / rso, 1.0) - 0.35
    rnl = sigma * ((tmax + 273.16) ** 4 + (tmin + 273.16) ** 4) / 2 * (0.34 - 0.14 * sqrt(ea)) * cloud
    rn = rns - rnl
    num = 0.408 * delta * rn + gamma * 900 / (tmean + 273) * wind_ms * (es - ea)
    return max(num / (delta + gamma * (1 + 0.34 * wind_ms)), 0.0)


def hargreaves(tmin, tmax, *, lat, doy) -> float:
    """ETo in mm/day (FAO-56 eq. 52). Used only when humidity, wind or radiation is missing."""
    ra = extraterrestrial_radiation(lat, doy)
    return max(0.0023 * ((tmin + tmax) / 2 + 17.8) * sqrt(max(tmax - tmin, 0)) * 0.408 * ra, 0.0)


def daily_eto(w) -> tuple[float, str]:
    """Return (ETo, method) for a weather record."""
    doy = w.obs_date.timetuple().tm_yday
    if None in (w.rh_mean, w.wind_ms, w.solar_mj):
        return hargreaves(w.tmin_c, w.tmax_c, lat=w.lat, doy=doy), "hargreaves"
    return penman_monteith(w.tmin_c, w.tmax_c, w.rh_mean, w.wind_ms, w.solar_mj, lat=w.lat,
                           elevation=w.elevation_m, doy=doy), "penman_monteith"
