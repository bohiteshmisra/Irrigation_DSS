import { useState } from "react";
import { useTranslation } from "react-i18next";
import { type Any, api, Card, Chart, fmt, Form, isoToday, KV, Modal, Pager, S1, State, Table, Tabs, Tag, useApi, useMe, useName } from "../core";

export default function Crops() {
  const { t } = useTranslation(); const nm = useName(); const { me, meta } = useMe(); const [tab, setTab] = useState("need");
  return <><Tabs value={tab} set={setTab} tabs={[["need", t("requirement")], ["survey", t("survey")], ["kc", t("kc")]]} />
    {tab === "need" ? <Need /> : tab === "survey" ? <Survey /> : <KcTable />}</>;

  function Need() {
    const [level, setLevel] = useState("canal"); const [run, setRun] = useState<number | null>(null); const [make, setMake] = useState(false); const [det, setDet] = useState<string | null>(null);
    const runs = useApi("/crop/demand-runs"); const units = useApi("/units"); const id = run ?? runs.data?.[0]?.id; const d = useApi(id ? `/crop/demand-runs/${id}?level=${level}` : null);
    const inp = useApi(det ? `/crop/demand-runs/${id}/inputs?outlet=${encodeURIComponent(det)}` : null); const sea = useApi("/crop/seasonal");
    return <>
      <Card title={t("requirement")} demo={d.data?.run.is_synthetic} tools={<>
        <select aria-label={t("run_")} value={id ?? ""} onChange={(e) => setRun(Number(e.target.value))}>{(runs.data ?? []).map((r: Any) => <option key={r.id} value={r.id}>#{r.id} · {r.period_start} · {r.days} {t("days")}</option>)}</select>
        <select aria-label={t("unit")} value={level} onChange={(e) => setLevel(e.target.value)}>{[["outlet", "byOutlet"], ["canal", "byCanal"], ["distributary", "byDist"], ["unit", "byUnit"], ["crop", "byCrop"]].map(([a, b]) => <option key={a} value={a}>{t(b)}</option>)}</select>
        {me.perms.includes("demand.run") && <button className="primary" onClick={() => setMake(true)}>{t("newRun")}</button>}</>}>
        {!id && runs.data ? <p className="muted">{t("empty")}</p> : <State q={d}>{(x) => <>
          <p><b>{t("total")}: {fmt(x.total.gross_m3, 0)} m³ · {fmt(x.total.cusec, 1)} cusec</b> · {fmt(x.total.area_ha, 0)} ha · {t("weatherBasis")}: {Object.entries(x.run.params.weather_basis).map(([k, v]) => `${k.replace(/_/g, " ")} (${v} ${t("days")})`).join(", ")}</p>
          <p className="muted">{t("conveyance")} {x.run.params.conveyance} × {t("distribution")} {x.run.params.distribution} × {t("application")} {x.run.params.application}; {t("rainFraction")} {x.run.params.rain_fraction}</p>
          <Table max={420} rows={x.rows} onRow={level === "outlet" ? (r) => setDet(r.code) : undefined} cols={[{ k: "code", h: t("codeCol") }, { k: "area_ha", h: t("area"), num: true, r: (r) => fmt(r.area_ha, 1) }, { k: "etc_mm", h: t("etc"), num: true, r: (r) => fmt(r.etc_mm, 1) }, { k: "net_mm", h: t("net"), num: true, r: (r) => fmt(r.net_mm, 1) }, { k: "gross_mm", h: t("gross"), num: true, r: (r) => fmt(r.gross_mm, 1) }, { k: "gross_m3", h: t("volume"), num: true, r: (r) => fmt(r.gross_m3, 0) }, { k: "cusec", h: t("cusec"), num: true }]} /></>}</State>}
      </Card>
      <Card><State q={sea}>{(x) => <Chart demo={meta.demo_data} label={`${t("seasonal")}, ${t(x.season)} ${x.year}`} option={{ xAxis: { type: "category", data: x.blocks.map((b: Any) => b.start) }, yAxis: { type: "value" }, series: [{ type: "bar", name: t("cusec"), color: S1, barMaxWidth: 26, itemStyle: { borderRadius: [4, 4, 0, 0] }, data: x.blocks.map((b: Any) => b.cusec) }] }} />}</State></Card>
      {make && <Modal title={t("newRun")} onClose={() => setMake(false)}><Form label={t("run")} submit={(v) => api("/crop/demand-runs", { ...v, unit_id: Number(v.unit_id) })} done={(r) => { setMake(false); setRun(r.id); runs.reload(); }} fields={[
        { k: "unit_id", label: t("unit"), options: (units.data ?? []).map((u: Any) => [String(u.id), nm(u)]) }, { k: "period_start", label: t("start"), type: "date", value: isoToday(), required: true }, { k: "days", label: t("days"), type: "number", value: 10, min: 1, max: 31, step: "1", required: true },
        { k: "conveyance", label: t("conveyance"), type: "number", value: 0.75, min: 0.1, max: 1, required: true }, { k: "distribution", label: t("distribution"), type: "number", value: 0.85, min: 0.1, max: 1, required: true }, { k: "application", label: t("application"), type: "number", value: 0.7, min: 0.1, max: 1, required: true }, { k: "rain_fraction", label: t("rainFraction"), type: "number", value: 0.8, min: 0, max: 1, required: true }]} /></Modal>}
      {det && <Modal title={`${t("inputsUsed")}: ${det}`} onClose={() => setDet(null)} wide><State q={inp}>{(rows) => rows.map((r: Any) => <div key={r.id}><h3>{r.crop} · {fmt(r.area_ha, 1)} ha · {r.stage}</h3><Table rows={r.inputs.parts} cols={[{ k: "sowing_date", h: t("sowing") }, { k: "area_ha", h: t("area"), num: true }, { k: "eto_mm", h: "ETo (mm)", num: true }, { k: "mean_kc", h: "Kc", num: true, r: (p) => fmt(p.mean_kc, 3) }, { k: "effective_rain_mm", h: t("rainFraction"), num: true }, { k: "paddy_extra_mm", h: "Paddy (mm)", num: true }, { k: "overall_efficiency", h: "η", num: true, r: (p) => fmt(p.overall_efficiency, 3) }]} /></div>)}</State></Modal>}
    </>;
  }

  function Survey() {
    const s = useApi("/crop/summary"); const [off, setOff] = useState(0); const may = me.perms.includes("land.view") || me.perms.includes("crop.verify"); const mm = useApi(may ? `/crop/mismatches?limit=25&offset=${off}` : null); const [v, setV] = useState<Any>(null); const crops = useApi("/crop/crops");
    return <>
      <Card title={`${t("survey")} ${s.data ? `${t(s.data.season)} ${s.data.year}` : ""}`} demo={meta.demo_data}><State q={s}>{(d) => { const org = ["dcs", "irrigated_record", "satellite", "field"].filter((o) => d.rows.some((r: Any) => r.origin === o)); const cs = [...new Set(d.rows.map((r: Any) => r.crop))] as string[];
        return <Table rows={cs.map((c) => ({ code: c, n: nm(d.rows.find((r: Any) => r.crop === c)), ...Object.fromEntries(org.map((o) => [o, d.rows.find((r: Any) => r.crop === c && r.origin === o)?.area_ha])) }))} cols={[{ k: "n", h: t("crop") }, ...org.map((o) => ({ k: o, h: `${t(o === "field" ? "fieldOrigin" : o)} (ha)`, num: true, r: (r: Any) => fmt(r[o], 0) }))]} />; }}</State></Card>
      {may && <Card title={t("mismatches")} demo={meta.demo_data}><State q={mm}>{(d) => <><Table rows={d.rows} cols={[{ k: "khasra_no", h: t("khasra") }, { k: "survey", h: t("dcs") }, { k: "satellite", h: t("satellite"), r: (r) => r.satellite ? <>{r.satellite} ({Math.round(r.confidence * 100)}%{r.low_confidence ? `, ${t("unconfirmed")}` : ""})</> : "–" }, { k: "irrigated_record", h: t("irrigated_record"), r: (r) => r.irrigated_record ? `${r.irrigated_record}, ${r.record_irrigated ? t("irrigated") : "–"}` : "–" }, ...(me.perms.includes("crop.verify") ? [{ k: "x", h: t("actions"), r: (r: Any) => <button onClick={() => setV(r)}>{t("verifyCrop")}</button> }] : [])]} /><Pager total={d.total} limit={25} offset={off} set={setOff} /></>}</State></Card>}
      {v && s.data && <Modal title={`${t("verifyCrop")}: ${v.khasra_no}`} onClose={() => setV(null)}><Form label={t("save")} submit={(x) => api("/crop/verify", { ...x, parcel_id: v.parcel_id, year: s.data.year, season: s.data.season })} done={() => { setV(null); mm.reload(); s.reload(); }} fields={[{ k: "crop_code", label: t("crop"), options: (crops.data ?? []).map((c: Any) => [c.code, nm(c)]), value: v.survey }, { k: "area_ha", label: t("area"), type: "number", min: 0, required: true }, { k: "sowing_date", label: t("sowing"), type: "date" }, { k: "irrigated", label: t("irrigated"), type: "checkbox", value: true }]} /></Modal>}
    </>;
  }

  function KcTable() {
    const c = useApi("/crop/crops"); const [e, setE] = useState<Any>(null); const edit = me.perms.includes("admin") || me.perms.includes("model.approve");
    return <Card title={t("kc")}><State q={c}>{(d) => <>{d.map((x: Any) => <div key={x.code}><h3>{nm(x)} <span className="muted">· {x.kc[0]?.source}</span></h3><Table rows={x.kc} cols={[{ k: "stage", h: t("stage") }, { k: "day_from", h: t("start"), num: true, r: (r) => `${r.day_from} – ${r.day_to}` }, { k: "kc_start", h: "Kc", num: true, r: (r) => `${r.kc_start} → ${r.kc_end}` }, ...(edit ? [{ k: "x", h: t("actions"), r: (r: Any) => <button onClick={() => setE(r)}>{t("edit")}</button> }] : [])]} /></div>)}</>}</State>
      {e && <Modal title={t("kc")} onClose={() => setE(null)}><KV items={[[t("stage"), <Tag v={e.stage} />]]} /><Form label={t("save")} submit={(v) => api(`/crop/kc/${e.id}`, v, "PUT")} done={() => { setE(null); c.reload(); }} fields={["day_from", "day_to", "kc_start", "kc_end"].map((k) => ({ k, label: k.replace("_", " "), type: "number", value: e[k], required: true }))} /></Modal>}</Card>;
  }
}
