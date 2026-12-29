import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { type Any, api, Card, Chart, day, fmt, Form, isoToday, KV, Modal, S1, S2, State, Table, Tag, useApi, useMe, useName, when } from "../core";
import { MapView } from "../map";

export default function Canals() {
  const { t } = useTranslation(); const nm = useName(); const { me, meta } = useMe();
  const hash = () => Number(location.hash.split("/")[2]) || null;
  const [sel, setSel] = useState<number | null>(hash()); const [q, setQ] = useState("");
  const [trace, setTrace] = useState<Any>(null); const [gauge, setGauge] = useState(false); const [msg, setMsg] = useState("");
  useEffect(() => { const f = () => setSel(hash()); addEventListener("hashchange", f); return () => removeEventListener("hashchange", f); }, []);
  const list = useApi("/canals/reaches"); const one = useApi(sel ? `/canals/reaches/${sel}` : null);
  const pick = (id: number) => { setTrace(null); setMsg(""); history.replaceState(null, "", "#/canals/" + id); setSel(id); };
  const run = async (dir: string) => setTrace(await api(`/canals/reaches/${sel}/trace?direction=${dir}`).catch((e) => { setMsg(e.message); return null; }));
  const ids = useMemo(() => trace?.reaches.map((r: Any) => r.id) ?? [], [trace]);
  return <>
    <div className="side">
      <State q={list}>{(d) => <MapView reaches={d} selected={sel} trace={ids} onReach={pick} layers={["reaches", "commands", "outlets", "structures", "sites", "parcels"]} on={["reaches", "commands", "structures"]} height={520} />}</State>
      <Card title={one.data ? one.data.reach.code : t("reach")} demo={one.data?.reach.is_synthetic}>
        {!sel ? <p className="muted">{t("pickReach")}</p> : <State q={one}>{({ reach: r, inspections }) => { const live = list.data?.find((x: Any) => x.id === r.id); return <>
          <strong>{nm(r)}</strong> <Tag v={live?.state} />
          <KV items={[[t("chainage"), `${fmt(r.ch_from_km)} – ${fmt(r.ch_to_km)}`], [t("design"), fmt(r.design_discharge_cumec)], [t("actual"), `${fmt(live?.q_head, 3)} (${day(live?.reading_date)})`], [t("bed"), fmt(r.bed_width_m)], [t("fsd"), fmt(r.fsd_m)], [t("lining"), fmt(r.lining)], [t("cca"), fmt(r.cca_ha)], [t("condition"), <Tag v={r.condition} />], [t("desilted"), day(r.last_desilted)], [t("source"), r.source]]} />
          <div className="row"><button onClick={() => run("upstream")}>{t("upstream")}</button><button onClick={() => run("downstream")}>{t("downstream")}</button>{me.perms.includes("gauge.write") && <button className="primary" onClick={() => setGauge(true)}>{t("addGauge")}</button>}</div>
          {trace && <p className="msg info">{trace.reaches.length} {t("traced")}, {trace.length_km} km{trace.outside_jurisdiction ? `; ${trace.outside_jurisdiction} ${t("outsideScope")}` : ""}. <button className="link" onClick={() => setTrace(null)}>{t("clearTrace")}</button></p>}
          {msg && <p className="msg info" role="status">{msg}</p>}
          {inspections.slice(0, 3).map((i: Any) => <p key={i.id} className="muted">{when(i.inspected_at)}: <Tag v={i.op_status} /> {i.notes} {i.photo_file && <a href={`/api/canals/inspections/${i.id}/photo`} target="_blank" rel="noreferrer">{t("photo")}</a>}</p>)}
        </>; }}</State>}
      </Card>
    </div>
    {one.data && <Card><Chart demo={one.data.reach.is_synthetic} label={`${one.data.reach.code}: ${t("last60")}`} option={{
      legend: { top: 0, right: 0 }, xAxis: { type: "category", data: one.data.readings.map((g: Any) => g.reading_date) }, yAxis: { type: "value", min: 0 },
      series: [{ name: t("head"), type: "line", showSymbol: false, lineStyle: { width: 2 }, color: S1, data: one.data.readings.map((g: Any) => g.q_head_cumec), markLine: { silent: true, symbol: "none", lineStyle: { color: "#566573", type: "dashed" }, label: { formatter: t("design"), position: "insideStartTop" }, data: [{ yAxis: one.data.reach.design_discharge_cumec }] } },
        { name: t("tail"), type: "line", showSymbol: false, lineStyle: { width: 2 }, color: S2, data: one.data.readings.map((g: Any) => g.q_tail_cumec) }] }} /></Card>}
    <Card title={t("canals")} demo={meta.demo_data} tools={<input type="search" placeholder={t("search")} aria-label={t("search")} value={q} onChange={(e) => setQ(e.target.value)} />}>
      <State q={list}>{(d) => <Table max={420} selected={sel} onRow={(r) => pick(r.id)} rows={d.filter((r: Any) => (r.code + r.name_en + r.name_hi).toLowerCase().includes(q.toLowerCase()))} cols={[
        { k: "code", h: t("reach") }, { k: "name_en", h: t("canal"), r: (r) => nm(r) }, { k: "state", h: t("status"), r: (r) => <Tag v={r.state} /> }, { k: "design_discharge_cumec", h: t("design"), num: true }, { k: "q_head", h: t("actual"), num: true, r: (r) => fmt(r.q_head, 3) }, { k: "reading_date", h: t("date") }, { k: "condition", h: t("condition"), r: (r) => <Tag v={r.condition} /> }]} />}</State></Card>
    {gauge && sel && <Modal title={t("addGauge")} onClose={() => setGauge(false)}><Form label={t("save")} submit={(v) => api("/canals/gauges", { ...v, reach_id: sel })} done={(r) => { setGauge(false); setMsg([t("saved"), ...r.warnings].join(". ")); one.reload(); list.reload(); }}
      fields={[{ k: "reading_date", label: t("date"), type: "date", value: isoToday(), required: true }, { k: "q_head_cumec", label: t("qHead"), type: "number", min: 0, required: true }, { k: "q_tail_cumec", label: t("qTail"), type: "number", min: 0 }, { k: "level_m", label: t("level"), type: "number", min: 0 }]} /></Modal>}
  </>;
}
