import { useState } from "react";
import { useTranslation } from "react-i18next";
import { type Any, api, Card, Form, Modal, Pager, State, Table, Tag, useApi, useMe, when } from "../core";

export default function Alerts() {
  const { t, i18n } = useTranslation(); const { me, meta } = useMe(); const [st, setSt] = useState("active"); const [off, setOff] = useState(0); const q = useApi(`/alerts?status=${st}&limit=50&offset=${off}`); const [c, setC] = useState<Any>(null); const [msg, setMsg] = useState(""); const l = i18n.language; const may = me.perms.includes("alert.manage");
  return <Card title={t("alerts")} demo={meta.demo_data} tools={<><select aria-label={t("status")} value={st} onChange={(e) => { setSt(e.target.value); setOff(0); }}><option value="active">{t("open")}</option><option value="closed">{t("closed")}</option></select>{may && <button onClick={() => api("/jobs", { kind: "alerts" }).then(() => setMsg(t("queued")), (e) => setMsg(e.message))}>{t("checkNow")}</button>}</>}>
    {msg && <p className="msg info" role="status">{msg}</p>}
    <State q={q}>{(d) => <><Table rows={d.rows} cols={[{ k: "severity", h: t("severity"), r: (r) => <Tag v={r.severity} /> }, { k: "rule_en", h: t("type"), r: (r) => r["rule_" + l] }, { k: "text_en", h: t("description"), r: (r) => r.reach_id ? <a href={"#/canals/" + r.reach_id}>{r["text_" + l]}</a> : r["text_" + l] }, { k: "status", h: t("status"), r: (r) => <Tag v={r.status} /> }, { k: "owner_role", h: t("owner"), r: (r) => t(r.owner_role) }, { k: "raised_at", h: t("raised"), r: (r) => when(r.raised_at) }, st === "closed" ? { k: "closure_note", h: t("note") } : { k: "x", h: t("actions"), r: (r) => may ? <button onClick={() => setC(r)}>{t("close")}</button> : "" }]} /><Pager total={d.total} limit={50} offset={off} set={setOff} /></>}</State>
    {c && <Modal title={t("closeAlert")} onClose={() => setC(null)}><p>{c["text_" + l]}</p><Form label={t("closeAlert")} submit={(v) => api(`/alerts/${c.id}/close`, v)} done={() => { setC(null); q.reload(); }} fields={[{ k: "note", label: t("note"), type: "textarea", required: true }]} /></Modal>}</Card>;
}
