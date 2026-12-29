import { useState } from "react";
import { useTranslation } from "react-i18next";
import { type Any, api, Card, day, fmt, Form, KV, Modal, Pager, State, Table, Tabs, useApi, useMe, useName } from "../core";

export default function Land() {
  const { t, i18n } = useTranslation(); const nm = useName(); const { me, meta } = useMe();
  const [tab, setTab] = useState("parcels"); const [text, setText] = useState(""); const [q, setQ] = useState(""); const [off, setOff] = useState(0); const [id, setId] = useState<number | null>(null);
  const list = useApi(`/land/parcels?limit=25&offset=${off}&q=${encodeURIComponent(q)}`); const one = useApi(id ? `/land/parcels/${id}` : null);
  const [kind, setKind] = useState("area_mismatch"); const [roff, setRoff] = useState(0); const rev = useApi(tab === "review" ? `/land/review?kind=${kind}&limit=25&offset=${roff}` : null);
  const [names, setNames] = useState<Any>(null); const [ask, setAsk] = useState(false); const [dec, setDec] = useState<Any>(null); const [found, setFound] = useState<Any[] | null>(null);
  const open = (n: number) => { setNames(null); setId(n); }; const canReveal = me.perms.includes("land.reveal"), canReview = me.perms.includes("land.review");
  const disc = list.data?.disclaimer?.[i18n.language];
  return <>
    {disc && <p className="msg info">{disc}</p>}
    <Tabs value={tab} set={setTab} tabs={[["parcels", t("parcels")], ["review", t("review")], ...(canReveal ? [["owner", t("searchOwner")] as [string, string]] : [])]} />
    {tab === "parcels" && <Card title={t("parcels")} demo={meta.demo_data} tools={<form className="row" onSubmit={(e) => { e.preventDefault(); setOff(0); setQ(text); }}><input value={text} onChange={(e) => setText(e.target.value)} placeholder={t("khasra")} aria-label={t("khasra")} /><button>{t("search")}</button></form>}>
      <State q={list}>{(d) => <><Table rows={d.rows} onRow={(r) => open(r.id)} cols={[{ k: "khasra_no", h: t("khasra") }, { k: "village_en", h: t("village"), r: (r) => nm(r, "village") }, { k: "record_area_ha", h: t("recordArea"), num: true, r: (r) => fmt(r.record_area_ha, 4) }, { k: "map_area_ha", h: t("mapArea"), num: true, r: (r) => fmt(r.map_area_ha, 4) }, { k: "outlet", h: t("outlet") }, { k: "source", h: t("source") }]} /><Pager total={d.total} limit={25} offset={off} set={setOff} /></>}</State></Card>}
    {tab === "review" && <Card title={t("review")} demo={meta.demo_data} tools={<select aria-label={t("type")} value={kind} onChange={(e) => { setKind(e.target.value); setRoff(0); }}><option value="area_mismatch">{t("area_mismatch")}</option><option value="no_outlet">{t("no_outlet")}</option></select>}>
      <State q={rev}>{(d) => <><Table rows={d.rows} cols={[{ k: "khasra_no", h: t("khasra"), r: (r) => <button className="link" onClick={() => open(r.parcel_id)}>{r.khasra_no}</button> }, { k: "a", h: t("recordArea"), num: true, r: (r) => fmt(r.detail.record_ha, 4) }, { k: "b", h: t("mapArea"), num: true, r: (r) => fmt(r.detail.map_ha, 4) }, { k: "c", h: t("variance"), num: true, r: (r) => r.detail.variance_pct != null ? `${fmt(r.detail.variance_pct, 1)}%` : "–" }, ...(canReview ? [{ k: "x", h: t("actions"), r: (r: Any) => <button onClick={() => setDec(r)}>{t("review")}</button> }] : [])]} /><Pager total={d.total} limit={25} offset={roff} set={setRoff} /></>}</State></Card>}
    {tab === "owner" && <Card title={t("searchOwner")}><Form label={t("search")} submit={(v) => api("/land/search-owner", v)} done={setFound} fields={[{ k: "name", label: t("name"), required: true }, { k: "purpose", label: t("purpose"), required: true }, { k: "legacy_font", label: t("legacyFont"), type: "checkbox" }]} />{found && <Table rows={found} onRow={(r) => open(r.parcel_id)} cols={[{ k: "khasra_no", h: t("khasra") }, { k: "name", h: t("name") }]} />}</Card>}
    {id && <Modal title={t("parcels")} onClose={() => setId(null)} wide><State q={one}>{(d) => <>
      <p className="msg info">{d.disclaimer[i18n.language]}</p>
      <KV items={[[t("khasra"), `${d.parcel.khasra_no}${d.parcel.ulpin ? " / " + d.parcel.ulpin : ""}`], [t("village"), nm(d, "village")], [t("recordArea"), `${fmt(d.parcel.record_area_ha, 4)}${d.local_units.length ? ` (${d.local_units.map((u: Any) => `${fmt(u.value)} ${u.unit}`).join(", ")})` : ""}`], [t("mapArea"), fmt(d.parcel.map_area_ha, 4)], ["Khatauni", `${d.parcel.khatauni_ref ?? "–"} (${day(d.parcel.khatauni_date)})`], [t("outlets"), d.commands.map((c: Any) => `${c.outlet}: ${c.area_ha} ha`).join("; ") || "–"], [t("source"), d.parcel.source]]} />
      <h3>{t("holders")}</h3><Table rows={names ?? d.holders} cols={[{ k: "name", h: t("name") }, { k: "father_name", h: t("father") }, { k: "share", h: t("share"), num: true }]} />
      {canReveal && !names && !ask && <p><button onClick={() => setAsk(true)}>{t("reveal")}</button></p>}
      {ask && <Form label={t("reveal")} submit={(v) => api(`/land/parcels/${id}/reveal`, v)} done={(r) => { setNames(r.holders); setAsk(false); }} fields={[{ k: "purpose", label: t("purpose"), required: true }]} />}
      {d.history.length > 0 && <><h3>{t("history")}</h3><Table rows={d.history} cols={[{ k: "event", h: t("type") }, { k: "effective_date", h: t("date") }, { k: "entered_by", h: t("by") }]} /></>}</>}</State></Modal>}
    {dec && <Modal title={`${t("review")}: ${dec.khasra_no}`} onClose={() => setDec(null)}><Form label={t("save")} submit={(v) => api(`/land/review/${dec.id}`, v)} done={() => { setDec(null); rev.reload(); }} fields={[{ k: "status", label: t("actions"), options: [["accepted", t("accept")], ["field_check", t("field_check")]] }, { k: "note", label: t("note"), type: "textarea", required: true }]} /></Modal>}
  </>;
}
