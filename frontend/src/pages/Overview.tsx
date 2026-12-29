import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Card, day, fmt, State, Tag, useApi, useMe, useName } from "../core";
import { MapView } from "../map";

const TOP = ["TAIL_FEED", "SUPPLY_DEMAND", "CONVEYANCE", "EQUITY", "GW_CHANGE", "ASSET_AVAIL"];
export default function Overview() {
  const { t, i18n } = useTranslation(); const nm = useName(); const { me, meta } = useMe();
  const units = useApi("/units"); const [unit, setUnit] = useState(me.unit.id);
  const kpi = useApi(`/kpi?kind=10day&unit_id=${unit}&codes=${TOP.join(",")}`); const reaches = useApi("/canals/reaches"); const alerts = useApi("/alerts?limit=300");
  const paths: Record<number, string> = Object.fromEntries((units.data ?? []).map((u: any) => [u.id, u.path]));
  const inside = (id: number) => !paths[unit] || (paths[id] ?? "").startsWith(paths[unit]);
  const [sel, setSel] = useState<number | null>(null);
  return <>
    <div className="row" style={{ marginBottom: 10 }}><label>{t("unit")}: <select value={unit} onChange={(e) => setUnit(Number(e.target.value))}>
      {(units.data ?? [me.unit]).map((u: any) => <option key={u.id} value={u.id}>{"\u00a0\u00a0".repeat(Math.max(0, (u.path?.split("/").length ?? 3) - 3)) + nm(u)}</option>)}</select></label><span className="muted">{t("last10")}</span></div>
    <State q={kpi}>{(d) => <div className="tiles">{TOP.map((c) => d.rows.find((r: any) => r.code === c)).filter(Boolean).map((k: any) => (
      <div className="tile" key={k.code} title={`${k.formula}. ${k.note}`}><span>{nm(k)}</span><strong>{fmt(k.value, 1)}</strong> <small>{k.value == null ? "" : k.unit}</small><br /><Tag v={k.status} />{k.target != null && <small> · {t("target")} {k.target}</small>}</div>))}</div>}</State>
    <div className="side">
      <Card title={t("canals")} demo={meta.demo_data}><State q={reaches}>{(d) => <MapView reaches={d.filter((r: any) => inside(r.unit_id))} layers={["reaches", "commands", "structures", "wells", "sites"]} on={["reaches", "commands"]} height={470} selected={sel} onReach={(id) => { location.hash = "#/canals/" + id; }} />}</State></Card>
      <Card title={t("needAction")} demo={meta.demo_data} tools={<a href="#/alerts">{t("alerts")}</a>}><State q={alerts}>{(d) => {
        const rows = d.rows.filter((a: any) => inside(a.unit_id)); const w: any = { high: 0, medium: 1, low: 2 };
        return <div style={{ maxHeight: 455, overflow: "auto" }}>{!rows.length && <p className="muted">{t("empty")}</p>}{rows.sort((a: any, b: any) => w[a.severity] - w[b.severity]).slice(0, 30).map((a: any) => (
          <div key={a.id} className={"alert " + a.severity} onMouseEnter={() => setSel(a.reach_id)}><Tag v={a.severity} /> <span className="muted">{i18n.language === "hi" ? a.rule_hi : a.rule_en} · {day(a.raised_at)}</span><br />
            {a.reach_id ? <a href={"#/canals/" + a.reach_id}>{a["text_" + i18n.language]}</a> : a["text_" + i18n.language]}</div>))}</div>; }}</State></Card>
    </div>
  </>;
}
