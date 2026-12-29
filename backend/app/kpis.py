"""KPI calculations. Every function returns (numerator, denominator, scale, note); value = scale x n / d."""
from datetime import date, timedelta

from sqlalchemy import select, text

from .models import IrrigationUnit, KpiDefinition, KpiValue, Setting

D = 86400.0


def _one(db, sql, **p):
    return db.execute(text(sql), p).one()


SCOPE = "join irrigation_unit u on u.id=r.unit_id where u.path like :p"


def tail_feed(db, p, a, b):
    th = db.get(Setting, "canal_status").value["tail_fed_ratio"]
    # a day counts when the canal was running or was due to run; a rostered closure does not count against a tail
    n, d = _one(db, f"""select count(*) filter (where q >= :th*design), count(*) from (
        select r.id, r.design_discharge_cumec design, avg(g.q_head_cumec) q from canal_reach r
        join gauge_reading g on g.reach_id=r.id and g.reading_date between :a and :b
        left join lateral (select x.id, x.design_discharge_cumec dq from canal_reach x where x.canal_code=r.canal_code
          order by x.ch_from_km limit 1) h on true
        left join gauge_reading hg on hg.reach_id=h.id and hg.reading_date=g.reading_date {SCOPE} and r.is_tail
        and (coalesce(hg.q_head_cumec >= 0.05*h.dq, true) or exists (select 1 from roster o
          where o.canal_code=r.canal_code and o.roster_date=g.reading_date and o.is_open)) group by r.id) s""",
                th=th, p=p, a=a, b=b)
    tot = _one(db, f"select count(*), 1 from canal_reach r {SCOPE} and r.is_tail", p=p)[0]
    return n, d, 100, f"{tot - d} tails left out: no readings, or closed by roster" if tot > d else ""


def potential(db, p, a, b):
    from .api.crop import season_of
    y, s = season_of(b)
    n, d = _one(db, """select
        (select sum(cs.area_ha) from crop_survey cs join parcel r on r.id=cs.parcel_id join irrigation_unit u on u.id=r.unit_id
          where u.path like :p and cs.origin='irrigated_record' and cs.irrigated and cs.year=:y and cs.season=:s),
        (select sum(r.potential_created_ha) from outlet r join irrigation_unit u on u.id=r.unit_id where u.path like :p)""",
                p=p, y=y, s=s)
    return n, d, 100, f"{s} {y}"


def supply_demand(db, p, a, b):
    """Canal-head supply over gross demand, pro rata for the days a demand run overlaps the period."""
    run = db.execute(text("""select d.id, d.period_start, d.days from demand_run d join irrigation_unit x on x.id=d.unit_id
        where (:p like x.path||'%' or (x.path like :p and not exists (select 1 from outlet o
          join irrigation_unit ou on ou.id=o.unit_id where ou.path like :p and ou.path not like x.path||'%')))
        and d.period_start <= :b and d.period_start + d.days > :a order by d.id desc limit 1"""),
                     {"p": p, "a": a, "b": b}).first()
    if not run:
        return None, None, 1, "No demand run covers this period"
    s, e = max(run[1], a), min(run[1] + timedelta(days=run[2] - 1), b)
    n = _one(db, f"""with m as (select canal_code, exp(sum(ln(conveyance_efficiency))) eff from canal_reach group by 1)
        select sum(g.q_head_cumec*m.eff)*{D}, 1 from gauge_reading g join canal_reach r on r.id=g.reach_id
        join m on m.canal_code=r.canal_code {SCOPE} and g.reading_date between :a and :b and r.canal_type='minor'
        and r.ch_from_km=0""", p=p, a=s, b=e)[0]
    days = _one(db, "select count(distinct reading_date), 1 from gauge_reading where reading_date between :a and :b", a=s, b=e)[0]
    d = _one(db, """select sum(r.at_outlet_m3), 1 from demand_result r join irrigation_unit u on u.id=r.unit_id
        where u.path like :p and r.run_id=:r""", p=p, r=run[0])[0]
    return n, d and d * days / run[2], 1, f"Minor supply less canal loss, against outlet demand of run {run[0]}, {days} days"


def conveyance(db, p, a, b):
    n, d = _one(db, f"""select sum(g.q_tail_cumec), sum(g.q_head_cumec) from gauge_reading g
        join canal_reach r on r.id=g.reach_id {SCOPE} and g.reading_date between :a and :b and g.q_tail_cumec is not null""",
                p=p, a=a, b=b)
    return n, d, 100, ""


def equity(db, p, a, b):
    """Supply per hectare in tail reaches over supply per hectare in head reaches of minors."""
    n, d = _one(db, f"""with m as (select r.canal_code, sum(r.cca_ha) ha, min(r.id) filter (where r.ch_from_km=0) head_id,
          split_part(r.canal_code,'.',1) dist, row_number() over (partition by split_part(r.canal_code,'.',1) order by r.canal_code) k,
          count(*) over (partition by split_part(r.canal_code,'.',1)) n
          from canal_reach r {SCOPE} and r.canal_type='minor' group by r.canal_code),
        q as (select reach_id, sum(q_head_cumec)*{D} v from gauge_reading where reading_date between :a and :b group by 1)
        select sum(v) filter (where k=n)/nullif(sum(ha) filter (where k=n),0),
               sum(v) filter (where k=1)/nullif(sum(ha) filter (where k=1),0)
        from m join q on q.reach_id=m.head_id where n>1""", p=p, a=a, b=b)
    return n, d, 1, "Last minor against first minor of each distributary, m3 per ha"


def roster_compliance(db, p, a, b):
    n, d = _one(db, """select count(*) filter (where r.is_open = (g.q_head_cumec > 0.05*c.design_discharge_cumec)), count(*)
        from roster r join irrigation_unit u on u.id=r.unit_id join canal_reach c on c.canal_code=r.canal_code and c.ch_from_km=0
        join gauge_reading g on g.reach_id=c.id and g.reading_date=r.roster_date
        where u.path like :p and r.plan_id is not null and r.roster_date between :a and :b""", p=p, a=a, b=b)
    return n, d, 100, "" if d else "No approved roster with readings in this period"


def productivity(db, p, a, b):
    from .api.crop import season_of
    y, s = season_of(b)
    n, ha = _one(db, """select sum(cs.yield_kg_ha*cs.area_ha), sum(cs.area_ha) from crop_survey cs
          join parcel r on r.id=cs.parcel_id join irrigation_unit u on u.id=r.unit_id where u.path like :p
          and cs.yield_kg_ha is not null and cs.origin='field' and cs.year=:y and cs.season=:s""", p=p, y=y, s=s)
    if n is None:
        return None, None, 1, "No yield data for this season"
    v, cca = _one(db, f"""select sum(q)*{D}, sum(ha) from (select r.canal_code, sum(g.q_head_cumec) q,
          (select sum(cca_ha) from canal_reach z where z.canal_code=r.canal_code) ha from gauge_reading g
          join canal_reach r on r.id=g.reach_id {SCOPE} and r.canal_type='minor' and r.ch_from_km=0
          and g.reading_date between :a and :b group by r.canal_code) t""", p=p, a=a, b=b)
    return n, v / cca * ha if v and cca else None, 1, "Yield plots against mean canal supply per hectare in the period"


def groundwater(db, p, a, b):
    n, d = _one(db, """with x as (select w.well_id, extract(year from w.measured_on) y, w.depth_mbgl v from water_level w
          join observation_well r on r.id=w.well_id join irrigation_unit u on u.id=r.unit_id
          where u.path like :p and w.season='pre_monsoon' and w.measured_on <= :b),
        m as (select max(y) y from x)
        select sum(c.v - q.v), count(*) from x c join m on c.y=m.y join x q on q.well_id=c.well_id and q.y=m.y-1""", p=p, b=b)
    return n, d, 1, "Pre-monsoon depth, latest year minus the year before; above zero means falling"


def availability(db, p, a, b):
    n, d = _one(db, """with s as (select r.id from asset r join irrigation_unit u on u.id=r.unit_id where u.path like :p),
        dn as (select sum(greatest(0, extract(epoch from least(coalesce(w.closed_at, now()), cast(:b as date)+1)
             - greatest(w.opened_at, cast(:a as date))))) sec
             from work_order w join s on s.id=w.asset_id where w.kind='breakdown'
             and w.opened_at < cast(:b as date)+1 and coalesce(w.closed_at, now()) > cast(:a as date))
        select (select count(*) from s)*:sec - coalesce((select sec from dn),0), (select count(*) from s)*:sec""",
                p=p, a=a, b=b, sec=((b - a).days + 1) * 86400)
    return n, d, 100, ""


def mttr(db, p, a, b):
    n, d = _one(db, """select sum(extract(epoch from closed_at-opened_at))/3600, count(*) from work_order r
        join irrigation_unit u on u.id=r.unit_id where u.path like :p and r.kind='breakdown'
        and r.closed_at::date between :a and :b""", p=p, a=a, b=b)
    return n, d, 1, ""


def physical(db, p, a, b):
    n, d = _one(db, """select sum(r.physical_pct*r.sanctioned_inr), sum(r.sanctioned_inr) from works_progress r
        join irrigation_unit u on u.id=r.unit_id where u.path like :p and r.as_of <= :b""", p=p, b=b)
    return n, d, 1, "Weighted by sanctioned amount"


def financial(db, p, a, b):
    n, d = _one(db, """select sum(r.spent_inr), sum(r.sanctioned_inr) from works_progress r
        join irrigation_unit u on u.id=r.unit_id where u.path like :p and r.as_of <= :b""", p=p, b=b)
    return n, d, 100, ""


def completeness(db, p, a, b):
    days = (min(b, date.today()) - a).days + 1
    n, d = _one(db, f"""select (select count(*) from gauge_reading g join canal_reach r on r.id=g.reach_id {SCOPE}
        and g.reading_date between :a and :b), (select count(*) from canal_reach r {SCOPE})*:n""", p=p, a=a, b=b, n=days)
    return n, d, 100, "Daily gauge readings received against expected"


def timeliness(db, p, a, b):
    n, d = _one(db, f"""select count(*) filter (where g.recorded_at::date <= g.reading_date+1), count(*) from gauge_reading g
        join canal_reach r on r.id=g.reach_id {SCOPE} and g.reading_date between :a and :b""", p=p, a=a, b=b)
    return n, d, 100, "Entered by the next day"


FUNCS = {"TAIL_FEED": tail_feed, "POTENTIAL": potential, "SUPPLY_DEMAND": supply_demand, "CONVEYANCE": conveyance,
         "EQUITY": equity, "ROSTER": roster_compliance, "PRODUCTIVITY": productivity, "GW_CHANGE": groundwater,
         "ASSET_AVAIL": availability, "MTTR": mttr, "PHYSICAL": physical, "FINANCIAL": financial,
         "COMPLETENESS": completeness, "TIMELINESS": timeliness}


def compute(db, code: str, unit: IrrigationUnit, a: date, b: date) -> dict:
    n, d, scale, note = FUNCS[code](db, unit.path + "%", a, b)
    n, d = (None if v is None else float(v) for v in (n, d))
    v = None if n is None or not d else round(scale * n / d, 4)
    return {"value": v, "numerator": n, "denominator": d, "note": note or ("" if v is not None else "No data for this period")}


def compute_all(db, unit: IrrigationUnit, a: date, b: date, synthetic: bool) -> int:
    codes = db.scalars(select(KpiDefinition.code)).all()
    for code in codes:
        db.add(KpiValue(kpi_code=code, unit_id=unit.id, period_start=a, period_end=b, source="calculation",
                        quality_status="good", is_synthetic=synthetic, **compute(db, code, unit, a, b)))
    return len(codes)


def has_demo(db) -> bool:
    return bool(db.execute(text("select exists(select 1 from canal_reach where is_synthetic)")).scalar())
