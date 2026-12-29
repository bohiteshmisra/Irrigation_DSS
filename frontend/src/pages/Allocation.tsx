import { useState } from "react";
import { useTranslation } from "react-i18next";
import { type Any, api, Card, Chart, day, fmt, Form, Modal, S1, S2, State, Table, Tag, useApi, useMe } from "../core";

function Grid({ days, rows, start, edit, set }: { days: number; rows: { code: string; discharge: number[] }[]; start: string; edit?: Any; set?: (c: string, i: number, v: number) => void }) {
  const { t } = useTranslation(); const d0 = new Date(start + "T00:00:00");
  return <div className="tablewrap"><table className="roster"><thead><tr><th>{t("canal")}</th>{Array.from({ length: days }, (_, i) => { const d = new Date(d0.getTime() + i * 864e5); return <th key={i} className="num">{d.getDate()}/{d.getMonth() + 1}</th>; })}</tr></thead>
    <tbody>{rows.map((r) => <tr key={r.code}><td>{r.code}</td>{r.discharge.map((q, i) => { const v = edit?.[r.code]?.[i] ?? q; return <td key={i} className={v > 0 ? "on" : "off"}>{set ? <input type="number" min={0} step="0.01" aria-label={`${r.code} ${i + 1}`} value={v} onChange={(e) => set(r.code, i, Number(e.target.value))} /> : v > 0 ? v.toFixed(2) : t("closed")}</td>; })}</tr>)}</tbody></table></div>;
}

export default function Allocation() {
  const { t } = useTranslation(); const { me } = useMe(); const plans = useApi("/allocation/plans"); const [sel, setSel] = useState<number | null>(null); const id = sel ?? plans.data?.[0]?.id;
  const one = useApi(id ? `/allocation/plans/${id}` : null); const hint = useApi("/allocation/supply-hint"); const runs = useApi("/crop/demand-runs");
  const [make, setMake] = useState(false); const [dec, setDec] = useState<string | null>(null); const [edits, setEdits] = useState<Any>(null);
  const set = (c: string, i: number, v: number) => setEdits((e: Any) => { const base = e?.[c] ?? one.data.result.canals.find((k: Any) => k.code === c).discharge; const n = [...base]; n[i] = v; return { ...e, [c]: n }; });
  return <>
    <p className="msg info">{t("noControl")}</p>
    <div className="side">
      <Card title={t("plan")} tools={me.perms.includes("plan.create") && <button className="primary" onClick={() => setMake(true)}>{t("newPlan")}</button>}><State q={plans}>{(d) => <Table max={230} rows={d} selected={id} onRow={(r) => { setSel(r.id); setEdits(null); }} cols={[{ k: "id", h: "#", r: (r) => "#" + r.id }, { k: "status", h: t("status"), r: (r) => <Tag v={r.status} /> }, { k: "demand_m3", h: t("demand"), num: true, r: (r) => fmt(r.demand_m3, 0) }, { k: "unmet_m3", h: t("unmet"), num: true, r: (r) => fmt(r.unmet_m3, 0) }, { k: "created_by", h: t("by") }, { k: "recorded_at", h: t("created"), r: (r) => day(r.recorded_at) }]} />}</State></Card>
      <Card title={t("forecast")} demo={hint.data?.is_synthetic}><State q={hint}>{(h) => h.available ? <><strong style={{ fontSize: 22 }}>{h.value}</strong> cumec {h.interval_80 && <span className="muted">(80%: {h.interval_80[0]} – {h.interval_80[1]})</span>}<p className="muted">{h.reach} · {h.from} · {h.method}</p><p className="muted">{Object.entries(h.drivers).map(([k, v]) => `${k.replace(/_/g, " ")}: ${fmt(v)}`).join("; ")}</p></> : <p>{h.reason}</p>}</State></Card>
    </div>
    {id && <State q={one}>{(p) => { const r = p.result; const cs = r.canals ?? []; const open = p.status === "proposed" && me.perms.includes("plan.approve"); const cur = Object.fromEntries(p.current_roster.map((c: Any) => [c.code, c]));
      return <>
        <Card title={`${t("plan")} #${p.id} · ${p.period_start}`} demo={p.is_synthetic} tools={open && <><button className="primary" onClick={() => setDec("approve")}>{t("approve")}</button><button onClick={() => setEdits(edits ? null : {})}>{edits ? t("cancel") : t("edit")}</button><button onClick={() => setDec("reject")}>{t("reject")}</button></>}>
          <p><Tag v={p.status} /> {p.decided_by && <>· {p.decided_by} · {day(p.decided_at)} · {p.decision_reason}</>}</p>
          {p.status === "infeasible" ? <p className="msg bad">{r.explanation}</p> : <>
            <p>{t("satisfaction")}: {t("head")} <b>{fmt(r.head_satisfaction * 100, 0)}%</b>, {t("tail")} <b>{fmt(r.tail_satisfaction * 100, 0)}%</b> · {t("unmet")}: <b>{fmt(r.total_unmet_m3, 0)}</b> {t("of")} {fmt(r.total_demand_m3, 0)}</p>
            <p>{t("binding")}: {r.binding.length ? r.binding.map((b: Any) => `${b.constraint.replace(/_/g, " ")} (${b.where}${b.times > 1 ? `, ${b.times}×` : ""})`).join("; ") : "–"}</p>
            <h3>{t("proposedRoster")}</h3><Grid days={p.days} start={p.period_start} rows={cs} edit={edits ?? (r.officer_edits && Object.fromEntries(Object.entries(r.officer_edits).map(([k, v]: Any) => [k, v.to])))} set={edits ? set : undefined} />
            <h3>{t("currentRoster")}</h3>{p.current_short_days > 0 && <p className="msg info">{t("currentShort", { need: fmt(p.current_needs_cumec), days: p.current_short_days })}</p>}{p.current_roster.length ? <Grid days={p.days} start={p.period_start} rows={p.current_roster} /> : <p className="muted">{t("empty")}</p>}</>}
        </Card>
        {cs.length > 0 && <div className="grid2"><Card><Chart demo={p.is_synthetic} label={`${t("satisfaction")} (%)`} height={260} option={{ legend: { top: 0, right: 0 }, xAxis: { type: "category", data: cs.map((c: Any) => c.code) }, yAxis: { type: "value", max: 100 }, series: [{ name: t("proposed"), type: "bar", color: S1, barMaxWidth: 16, itemStyle: { borderRadius: [4, 4, 0, 0] }, data: cs.map((c: Any) => Math.round(c.satisfaction * 100)) }, { name: t("currentRoster"), type: "bar", color: S2, barMaxWidth: 16, itemStyle: { borderRadius: [4, 4, 0, 0] }, data: cs.map((c: Any) => cur[c.code] ? Math.round(cur[c.code].satisfaction * 100) : null) }] }} /></Card>
          <Card title={t("table")}><Table rows={cs} cols={[{ k: "code", h: t("canal") }, { k: "group", h: "", r: (c) => t(c.group) }, { k: "days_open", h: t("openDays"), num: true }, { k: "demand_m3", h: t("demand"), num: true, r: (c) => fmt(c.demand_m3, 0) }, { k: "unmet_m3", h: t("unmet"), num: true, r: (c) => fmt(c.unmet_m3, 0) }, ...(cs.some((c: Any) => c.excess_m3 > 0) ? [{ k: "excess_m3", h: t("excess"), num: true, r: (c: Any) => fmt(c.excess_m3, 0) }] : []), { k: "weight", h: t("priority"), num: true }]} /></Card></div>}
        {dec && <Modal title={t(dec)} onClose={() => setDec(null)}><p>{t("noControl")}</p><Form label={t(dec)} submit={(v) => api(`/allocation/plans/${id}/decision`, { ...v, decision: dec, edits: dec === "approve" && edits && Object.keys(edits).length ? edits : null })} done={() => { setDec(null); setEdits(null); one.reload(); plans.reload(); }} fields={[{ k: "reason", label: t("decisionReason"), type: "textarea", required: true }]} /></Modal>}
      </>; }}</State>}
    {make && <Modal title={t("newPlan")} onClose={() => setMake(false)}><Form label={t("run")} done={(r) => { setMake(false); setSel(r.id); plans.reload(); }} submit={(v) => { const n = String(v.supply).split(",").map(Number); return api("/allocation/plans", { ...v, supply: undefined, demand_run_id: Number(v.demand_run_id), supply_cumec: n.length === 1 ? n[0] : n }); }} fields={[
      { k: "demand_run_id", label: t("requirement"), options: (runs.data ?? []).map((r: Any) => [String(r.id), `#${r.id} · ${r.period_start} · ${r.days} ${t("days")}`]) }, { k: "supply", label: t("supply"), value: hint.data?.value ?? "", required: true, help: t("supplyHelp") }, { k: "fairness_tolerance", label: t("fairness"), type: "number", value: 0.15, min: 0, max: 1, required: true }, { k: "min_flow_ratio", label: t("minFlow"), type: "number", value: 0.6, min: 0, max: 1, required: true }, { k: "min_open_run_days", label: t("openDays") + " (min)", type: "number", step: "1", value: 2, min: 1, max: 7, required: true }, { k: "min_tail_flow_cumec", label: t("minTail"), type: "number", value: 0, min: 0, required: true }]} /></Modal>}
  </>;
}
