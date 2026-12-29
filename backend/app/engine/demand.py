"""Crop water requirement. All unit conversions for water volume live here."""
from dataclasses import asdict, dataclass

CUSEC_PER_CUMEC = 35.3147
SECONDS_PER_DAY = 86400


def m3_per_day_to_cusec(v: float) -> float:
    return v / SECONDS_PER_DAY * CUSEC_PER_CUMEC


def mm_ha_to_m3(mm: float, ha: float) -> float:
    return mm * ha * 10.0  # 1 mm over 1 ha = 10 m3


@dataclass
class Requirement:
    etc_mm: float
    paddy_extra_mm: float
    net_mm: float
    gross_mm: float
    at_outlet_mm: float


def requirement(etc_mm: float, effective_rain_mm: float, *, conveyance: float = 1.0, distribution: float = 1.0,
                application: float = 1.0, soil_moisture_mm: float = 0.0, groundwater_mm: float = 0.0,
                paddy_extra_mm: float = 0.0) -> Requirement:
    """Net = ETc + paddy needs - effective rain - soil moisture - groundwater, never below zero.
    Gross = net / (conveyance x distribution x application)."""
    for e in (conveyance, distribution, application):
        if not 0 < e <= 1:
            raise ValueError("Efficiencies must be above 0 and at most 1")
    net = max(etc_mm + paddy_extra_mm - effective_rain_mm - soil_moisture_mm - groundwater_mm, 0.0)
    field = net / (distribution * application)
    return Requirement(etc_mm, paddy_extra_mm, net, field / conveyance, field)


def kc_on(stages, das: int) -> tuple[float, str] | None:
    """Kc and stage for a day after sowing. Linear between the start and end value of the stage."""
    for s in stages:
        if s.day_from <= das <= s.day_to:
            span = max(s.day_to - s.day_from, 1)
            return s.kc_start + (s.kc_end - s.kc_start) * (das - s.day_from) / span, s.stage
    return None


@dataclass
class DemandParams:
    conveyance: float = 0.75
    distribution: float = 0.85
    application: float = 0.70
    rain_fraction: float = 0.8  # effective share of rainfall, capped at ETc + paddy needs
    soil_moisture_mm: float = 0.0
    groundwater_mm: float = 0.0
    paddy_percolation_mm_day: float = 4.0
    paddy_puddling_mm: float = 150.0  # applied once, at transplanting
    paddy_nursery_mm: float = 40.0  # applied over the nursery period, spread on the main field area
    paddy_nursery_days: int = 25

    def dict(self):
        return asdict(self)


def crop_period(stages, sowing, days, eto_by_day, rain_by_day, is_paddy, p: DemandParams) -> dict | None:
    """Requirement for one crop and sowing date over a list of dates. Returns None when the crop is not in the field."""
    etc = extra = 0.0
    first_kc = None
    stage = None
    active = []
    for d in days:
        das = (d - sowing).days
        if is_paddy and -p.paddy_nursery_days <= das < 0:
            extra += p.paddy_nursery_mm / p.paddy_nursery_days
            active.append(d)
            stage = stage or "nursery"
            continue
        k = kc_on(stages, das)
        if k is None:
            continue
        kc, st = k
        first_kc = first_kc if first_kc is not None else kc
        stage = st
        etc += kc * eto_by_day[d]
        active.append(d)
        if is_paddy:
            extra += p.paddy_percolation_mm_day
            if das == 0:
                extra += p.paddy_puddling_mm
    if not active:
        return None
    rain = sum(rain_by_day[d] for d in active)
    eff_rain = min(rain * p.rain_fraction, etc + extra)
    r = requirement(etc, eff_rain, conveyance=p.conveyance, distribution=p.distribution, application=p.application,
                    soil_moisture_mm=p.soil_moisture_mm, groundwater_mm=p.groundwater_mm, paddy_extra_mm=extra)
    eto = sum(eto_by_day[d] for d in active)
    return {"stage": stage, "etc_mm": r.etc_mm, "net_mm": r.net_mm, "gross_mm": r.gross_mm,
            "at_outlet_mm": r.at_outlet_mm,
            "inputs": {"eto_mm": round(eto, 2), "mean_kc": round(etc / eto, 3) if eto else first_kc,
                       "rain_mm": round(rain, 1), "effective_rain_mm": round(eff_rain, 1),
                       "paddy_extra_mm": round(extra, 1), "active_days": len(active),
                       "overall_efficiency": round(p.conveyance * p.distribution * p.application, 4)}}
