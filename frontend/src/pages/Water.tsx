import { useState } from "react";
import { useTranslation } from "react-i18next";
import { type Any, Card, Chart, fmt, S1, S2, State, Table, Tag, useApi, useMe, useName } from "../core";
import { MapView } from "../map";

export default function Water() {
  const { t } = useTranslation(); const nm = useName(); const { meta } = useMe();
  const [kind, setKind] = useState("depth"); const [season, setSeason] = useState("pre_monsoon"); const [year, setYear] = useState(""); const [well, setWell] = useState<number | null>(null);
  const s = useApi(`/water/surface?kind=${kind}&season=${season}${year ? "&year=" + year : ""}`); const ws = useApi("/water/wells"); const w1 = useApi(well ? `/water/wells/${well}` : null);
  const blocks = useApi("/water/blocks"); const con = useApi("/water/conjunctive");
  return <>
    <Card title={kind === "depth" ? t("depthMap") : t("changeMap")} demo={s.data?.is_synthetic} tools={<>
      <select aria-label={t("type")} value={kind} onChange={(e) => setKind(e.target.value)}><option value="depth">{t("depthMap")}</option><option value="change">{t("changeMap")}</option></select>
      <select aria-label={t("season")} value={season} onChange={(e) => { setSeason(e.target.value); setYear(""); }}><option value="pre_monsoon">{t("pre_monsoon")}</option><option value="post_monsoon">{t("post_monsoon")}</option></select>
      <select aria-label={t("year")} value={year || s.data?.year || ""} onChange={(e) => setYear(e.target.value)}>{(s.data?.years ?? []).map((y: number) => <option key={y}>{y}</option>)}</select></>}>
      {s.error ? <p className="msg bad">{s.error}</p> : <MapView surface={s.data} layers={["wells", "reaches"]} on={["wells"]} popup={(l, p) => { if (l === "wells") setTimeout(() => setWell(p.id)); return p.code; }} height={460} />}
      {s.data && <p>{t("method")}: <b>{s.data.info.method === "kriging" ? "Ordinary kriging" : "IDW"}</b> · {s.data.info.wells} {t("wells")} · {t("cvError")}: <b>{s.data.info.loo_rmse_m} m</b> · {Math.round(s.data.masked_share * 100)}% {t("masked")}{s.data.base_year ? ` · ${s.data.base_year} → ${s.data.year}` : ""}</p>}
    </Card>
    <div className="grid2">
      <Card title={t("wells")} demo={meta.demo_data}><State q={ws}>{(d) => <Table max={380} rows={d.map((x: Any) => ({ ...x, slope: x.trend.slope }))} selected={well} onRow={(r) => setWell(r.id)} cols={[{ k: "code", h: t("well") }, { k: "block_en", h: t("block"), r: (r) => nm(r, "block") }, { k: "pre_latest", h: t("depth"), num: true }, { k: "slope", h: t("slope"), num: true }, { k: "trend", h: t("status"), r: (r) => r.flags.length ? r.flags.map((f: string) => <div key={f}><Tag v={f} /></div>) : t(r.trend.trend) }]} />}</State></Card>
      <Card title={w1.data?.well.code ?? t("well")} demo={w1.data?.well.is_synthetic}>{!w1.data ? <p className="muted">{t("pickWell")}</p> : <><Chart label={t("depth")} height={300} option={{ legend: { top: 0, right: 0 }, xAxis: { type: "time" }, yAxis: { type: "value", inverse: true, min: 0 },
        series: (["pre_monsoon", "post_monsoon"] as const).map((k, i) => ({ name: t(k), type: "line", color: [S1, S2][i], symbol: ["circle", "rect"][i], symbolSize: 8, lineStyle: { width: 2 }, data: w1.data.levels.filter((l: Any) => l.season === k).map((l: Any) => [l.measured_on, l.depth_mbgl]) })) }} />
        {(() => { const x = ws.data?.find((q: Any) => q.id === well); return x && <p>Mann-Kendall: <b>{t(x.trend.trend)}</b>, {t("pvalue")} {fmt(x.trend.p, 3)}; Sen: <b>{fmt(x.trend.slope, 2)}</b> m/{t("year").toLowerCase()}</p>; })()}</>}</Card>
    </div>
    <div className="grid2">
      <Card title={t("officialCat")} demo={meta.demo_data}><p className="muted">{t("officialNote")}</p><State q={blocks}>{(d) => <Table rows={d} cols={[{ k: "name_en", h: t("block"), r: (r) => nm(r) }, { k: "category", h: t("status"), r: (r) => <Tag v={r.category} /> }, { k: "assessment_year", h: t("year"), r: (r) => r.assessment_year ?? "–" }, { k: "source", h: t("source") }]} />}</State></Card>
      <Card title={t("conjunctive")} demo={meta.demo_data}><State q={con}>{(d) => <Table max={320} rows={d} cols={[{ k: "canal_code", h: t("canal") }, { k: "mean_depth", h: t("depth"), num: true }, { k: "supply_ratio", h: t("supplyRatio"), num: true }, { k: "advice", h: t("actions"), r: (r) => t(r.advice) }]} />}</State></Card>
    </div>
  </>;
}
